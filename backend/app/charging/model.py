"""Deterministic, infrastructure-independent charging session simulation."""

from __future__ import annotations

from datetime import datetime, timedelta
from math import isfinite, log

from app.charging.types import (
    ChargingAvailability,
    ChargingCompletion,
    ChargingCurve,
    ChargingDiagnostic,
    ChargingDiagnosticCode,
    ChargingFeasibility,
    ChargingMode,
    ChargingModelConfig,
    ChargingPowerInterval,
    ChargingSessionRequest,
    ChargingSessionResult,
    ChargingStatus,
    ChargingValidity,
    PowerBasis,
    TimeWindow,
)


def _diagnostic(code: ChargingDiagnosticCode, detail: str) -> ChargingDiagnostic:
    return ChargingDiagnostic(code=code, detail=detail)


def _result(
    *,
    request: ChargingSessionRequest,
    config: ChargingModelConfig,
    status: ChargingStatus,
    validity: ChargingValidity,
    availability: ChargingAvailability,
    feasibility: ChargingFeasibility,
    completion: ChargingCompletion | None,
    initial_soc: float,
    target_soc: float,
    diagnostics: tuple[ChargingDiagnostic, ...],
    start: datetime | None = None,
    end: datetime | None = None,
    requested_energy_kwh: float = 0.0,
    stored_energy_kwh: float = 0.0,
    station_energy_kwh: float = 0.0,
    duration_s: float = 0.0,
    trace: tuple[ChargingPowerInterval, ...] = (),
    curve_source: str | None = None,
    curve_model_version: str | None = None,
    assumptions: tuple[str, ...] = (),
) -> ChargingSessionResult:
    stored_energy_kwh = max(0.0, stored_energy_kwh)
    station_energy_kwh = max(0.0, station_energy_kwh)
    if isfinite(request.vehicle.usable_capacity_kwh) and request.vehicle.usable_capacity_kwh > 0:
        final_soc = initial_soc + stored_energy_kwh / request.vehicle.usable_capacity_kwh
    else:
        final_soc = initial_soc
    final_soc = min(1.0, max(0.0, final_soc))
    unserved = max(0.0, requested_energy_kwh - stored_energy_kwh)
    return ChargingSessionResult(
        status=status,
        validity=validity,
        availability=availability,
        feasibility=feasibility,
        completion=completion,
        start=start,
        end=end,
        initial_soc=initial_soc,
        final_soc=final_soc,
        target_soc=target_soc,
        requested_battery_energy_kwh=requested_energy_kwh,
        battery_stored_energy_kwh=stored_energy_kwh,
        unserved_battery_energy_kwh=unserved,
        station_delivered_energy_kwh=station_energy_kwh,
        grid_energy_kwh=station_energy_kwh,
        charging_loss_kwh=max(0.0, station_energy_kwh - stored_energy_kwh),
        duration_s=max(0.0, duration_s),
        effective_power_trace=trace,
        diagnostics=diagnostics,
        model_version=config.model_version,
        curve_source=curve_source,
        curve_model_version=curve_model_version,
        assumptions=assumptions,
        provenance=request.provenance,
    )


def _invalid(
    request: ChargingSessionRequest,
    config: ChargingModelConfig,
    diagnostics: tuple[ChargingDiagnostic, ...],
) -> ChargingSessionResult:
    vehicle = request.vehicle
    initial_soc = vehicle.initial_soc if isfinite(vehicle.initial_soc) else 0.0
    initial_soc = min(1.0, max(0.0, initial_soc))
    target = request.target_soc if isfinite(request.target_soc) else 0.0
    target = min(1.0, max(0.0, target))
    return _result(
        request=request,
        config=config,
        status=ChargingStatus.INVALID_INPUT,
        validity=ChargingValidity.INVALID,
        availability=ChargingAvailability.UNKNOWN,
        feasibility=ChargingFeasibility.NOT_EVALUATED,
        completion=None,
        initial_soc=initial_soc,
        target_soc=target,
        diagnostics=diagnostics,
    )


def _valid_float(value: float | None, *, positive: bool = False) -> bool:
    return value is not None and isfinite(value) and (value > 0 if positive else value >= 0)


def _valid_datetime(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _validate_window(window: TimeWindow) -> bool:
    return (
        _valid_datetime(window.start) and _valid_datetime(window.end) and window.start < window.end
    )


def _window_end_at(start: datetime, windows: tuple[TimeWindow, ...]) -> datetime | None:
    if not windows:
        return None
    for window in windows:
        if window.start <= start < window.end:
            return window.end
    return None


def _curve_power(curve: ChargingCurve, soc: float) -> float:
    points = curve.points
    if soc <= points[0].soc_fraction:
        return points[0].max_battery_power_kw
    for left, right in zip(points, points[1:], strict=False):
        if soc <= right.soc_fraction:
            fraction = (soc - left.soc_fraction) / (right.soc_fraction - left.soc_fraction)
            return left.max_battery_power_kw + fraction * (
                right.max_battery_power_kw - left.max_battery_power_kw
            )
    return points[-1].max_battery_power_kw


def _validate_curve(curve: ChargingCurve, mode: ChargingMode) -> ChargingDiagnostic | None:
    if curve.mode is not mode:
        return _diagnostic(
            ChargingDiagnosticCode.CHARGING_MODE_MISMATCH,
            "charging curve mode does not match connector mode",
        )
    if not curve.source.strip() or not curve.model_version.strip() or len(curve.points) < 2:
        return _diagnostic(
            ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
            "curve requires a source, version and at least two points",
        )
    previous_soc = -1.0
    for point in curve.points:
        if not isfinite(point.soc_fraction) or not 0.0 <= point.soc_fraction <= 1.0:
            return _diagnostic(
                ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
                "curve SOC breakpoints must be finite fractions in [0, 1]",
            )
        if not _valid_float(point.max_battery_power_kw, positive=True):
            return _diagnostic(
                ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
                "curve power must be finite and positive",
            )
        if point.soc_fraction <= previous_soc:
            return _diagnostic(
                ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
                "curve SOC breakpoints must be strictly increasing",
            )
        previous_soc = point.soc_fraction
    if curve.points[0].soc_fraction != 0.0 or curve.points[-1].soc_fraction != 1.0:
        return _diagnostic(
            ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
            "curve must cover the complete SOC domain [0, 1]",
        )
    for left, right in zip(curve.points, curve.points[1:], strict=False):
        if right.max_battery_power_kw > left.max_battery_power_kw:
            return _diagnostic(
                ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
                "charging curve power must be non-increasing with SOC",
            )
    return None


def _power_at_battery_boundary(power_kw: float, basis: PowerBasis, efficiency: float) -> float:
    return power_kw * efficiency if basis is PowerBasis.GRID_INPUT else power_kw


def _time_for_soc(
    soc_start: float,
    soc_end: float,
    capacity_kwh: float,
    curve_start_soc: float,
    curve_start_power_kw: float,
    curve_slope_kw_per_soc: float,
    cap_kw: float,
) -> float:
    """Return seconds for one monotone SOC interval with linear power."""
    delta_soc = soc_end - soc_start
    if delta_soc <= 0:
        return 0.0
    if cap_kw <= 0:
        return float("inf")
    p0 = curve_start_power_kw + curve_slope_kw_per_soc * (soc_start - curve_start_soc)
    p1 = curve_start_power_kw + curve_slope_kw_per_soc * (soc_end - curve_start_soc)
    if p0 <= cap_kw and p1 <= cap_kw:
        if abs(curve_slope_kw_per_soc) < 1e-15:
            integral = delta_soc / p0
        else:
            integral = log(p1 / p0) / curve_slope_kw_per_soc
    elif p0 >= cap_kw and p1 >= cap_kw:
        integral = delta_soc / cap_kw
    else:
        # This function is called on a subinterval split at a limit crossing.
        # The fallback keeps numerical behavior safe at a tolerance boundary.
        midpoint_power = min(cap_kw, max(1e-15, (p0 + p1) / 2.0))
        integral = delta_soc / midpoint_power
    return capacity_kwh * integral * 3600.0


def _integrate_piece(
    *,
    soc_start: float,
    soc_end: float,
    segment_soc_start: float,
    segment_power_start: float,
    segment_slope: float,
    capacity_kwh: float,
    cap_kw: float,
) -> tuple[float, float]:
    """Return (seconds, battery average power) for a curve piece."""
    duration_s = _time_for_soc(
        soc_start,
        soc_end,
        capacity_kwh,
        segment_soc_start,
        segment_power_start,
        segment_slope,
        cap_kw,
    )
    if not isfinite(duration_s) or duration_s <= 0:
        return duration_s, 0.0
    energy_kwh = capacity_kwh * (soc_end - soc_start)
    return duration_s, energy_kwh * 3600.0 / duration_s


def _split_soc_interval(
    soc_start: float,
    soc_end: float,
    segment_start: float,
    segment_power: float,
    slope: float,
    cap_kw: float,
) -> tuple[float, ...]:
    cuts = [soc_start, soc_end]
    if abs(slope) > 1e-15:
        crossing = segment_start + (cap_kw - segment_power) / slope
        if soc_start < crossing < soc_end:
            cuts.append(crossing)
    return tuple(sorted(cuts))


def _result_for_unavailable(
    request: ChargingSessionRequest,
    config: ChargingModelConfig,
    diagnostics: tuple[ChargingDiagnostic, ...],
) -> ChargingSessionResult:
    initial = request.vehicle.initial_soc if isfinite(request.vehicle.initial_soc) else 0.0
    initial = min(1.0, max(0.0, initial))
    target = request.target_soc if isfinite(request.target_soc) else initial
    target = min(1.0, max(0.0, target))
    return _result(
        request=request,
        config=config,
        status=ChargingStatus.UNAVAILABLE,
        validity=ChargingValidity.VALID,
        availability=ChargingAvailability.UNAVAILABLE,
        feasibility=ChargingFeasibility.NOT_EVALUATED,
        completion=None,
        initial_soc=initial,
        target_soc=target,
        requested_energy_kwh=max(0.0, request.vehicle.usable_capacity_kwh * (target - initial)),
        diagnostics=diagnostics,
    )


def simulate_charging_session(
    request: ChargingSessionRequest,
    config: ChargingModelConfig | None = None,
) -> ChargingSessionResult:
    """Simulate one fixed charging session without infrastructure access."""
    config = config or ChargingModelConfig()
    if (
        not config.model_version.strip()
        or not _valid_float(config.soc_tolerance)
        or not _valid_float(config.energy_tolerance_kwh)
        or not _valid_float(config.power_tolerance_kw)
        or not _valid_float(config.time_tolerance_s)
    ):
        return _invalid(
            request,
            ChargingModelConfig(),
            (_diagnostic(ChargingDiagnosticCode.INVALID_POWER, "invalid model configuration"),),
        )
    vehicle = request.vehicle
    station = request.station
    diagnostics: list[ChargingDiagnostic] = []
    if not _valid_float(vehicle.usable_capacity_kwh, positive=True):
        diagnostics.append(
            _diagnostic(ChargingDiagnosticCode.INVALID_CAPACITY, "usable capacity must be positive")
        )
    if not _valid_float(vehicle.initial_soc) or vehicle.initial_soc > 1.0:
        diagnostics.append(
            _diagnostic(ChargingDiagnosticCode.INVALID_SOC, "initial SOC must be in [0, 1]")
        )
    if not _valid_float(request.target_soc) or request.target_soc > 1.0:
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.TARGET_SOC_OUT_OF_RANGE, "target SOC must be in [0, 1]"
            )
        )
    if vehicle.initial_soc < 0 or request.target_soc < 0:
        diagnostics.append(
            _diagnostic(ChargingDiagnosticCode.INVALID_SOC, "SOC cannot be negative")
        )
    if request.minimum_soc_after_session is not None and (
        not _valid_float(request.minimum_soc_after_session)
        or request.minimum_soc_after_session > 1.0
    ):
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.TARGET_SOC_OUT_OF_RANGE, "minimum SOC must be in [0, 1]"
            )
        )
    if not _valid_datetime(request.requested_start) or not _valid_datetime(request.latest_end):
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.INVALID_TIME_WINDOW, "timestamps must be timezone-aware"
            )
        )
    elif request.latest_end <= request.requested_start:
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.INVALID_TIME_WINDOW,
                "latest_end must be after requested_start",
            )
        )
    if diagnostics:
        return _invalid(request, config, tuple(diagnostics))

    if request.target_soc < vehicle.initial_soc:
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.INFEASIBLE,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.INFEASIBLE,
            completion=None,
            initial_soc=vehicle.initial_soc,
            target_soc=request.target_soc,
            requested_energy_kwh=0.0,
            diagnostics=(
                _diagnostic(
                    ChargingDiagnosticCode.TARGET_BELOW_INITIAL_SOC, "charging cannot lower SOC"
                ),
            ),
        )

    connector_matches = [c for c in station.connectors if c.connector_id == request.connector_id]
    if len(connector_matches) != 1:
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_POWER,
                    "connector_id is not unique in station snapshot",
                ),
            ),
        )
    connector = connector_matches[0]
    if connector.station_id != station.station_id:
        return _invalid(
            request,
            config,
            (_diagnostic(ChargingDiagnosticCode.INVALID_POWER, "connector station mismatch"),),
        )
    if station.status.lower() not in {"active", "available"}:
        return _result_for_unavailable(
            request,
            config,
            (_diagnostic(ChargingDiagnosticCode.STATION_UNAVAILABLE, "station is not active"),),
        )
    if connector.status.lower() not in {"active", "available"}:
        return _result_for_unavailable(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.CONNECTOR_UNAVAILABLE, "connector is not available"
                ),
            ),
        )
    if (
        connector.connector_type not in vehicle.compatible_connector_types
        or connector.mode not in vehicle.supported_modes
    ):
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.INFEASIBLE,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.INFEASIBLE,
            completion=None,
            initial_soc=vehicle.initial_soc,
            target_soc=request.target_soc,
            diagnostics=(
                _diagnostic(
                    ChargingDiagnosticCode.INCOMPATIBLE_CONNECTOR,
                    "vehicle cannot use this connector",
                ),
            ),
        )
    if not _valid_float(connector.rated_power_kw, positive=True) or not _valid_float(
        connector.efficiency
    ):
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_POWER, "connector power must be positive"
                ),
            ),
        )
    if not 0.0 < connector.efficiency <= 1.0:
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_EFFICIENCY, "efficiency must be in (0, 1]"
                ),
            ),
        )
    if connector.power_basis is PowerBasis.BATTERY_OUTPUT and connector.efficiency != 1.0:
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_EFFICIENCY,
                    "BATTERY_OUTPUT connectors require efficiency 1; upstream losses need GRID_INPUT",
                ),
            ),
        )
    if station.shared_power_limit_kw is None or station.shared_power_basis is None:
        return _result_for_unavailable(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.MISSING_STATION_POWER_LIMIT,
                    "station power basis and limit are required",
                ),
            ),
        )
    if station.shared_power_basis is not connector.power_basis:
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_POWER,
                    "station and connector power bases must match in Phase 4.2",
                ),
            ),
        )
    if not _valid_float(station.shared_power_limit_kw, positive=True):
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_POWER, "station power limit must be positive"
                ),
            ),
        )
    if not station.operating_windows or any(
        not _validate_window(w) for w in station.operating_windows
    ):
        return _result_for_unavailable(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.OUTSIDE_OPERATING_WINDOW,
                    "valid station operating windows are required",
                ),
            ),
        )
    if any(not _validate_window(w) for w in connector.availability_windows):
        return _invalid(
            request,
            config,
            (
                _diagnostic(
                    ChargingDiagnosticCode.INVALID_TIME_WINDOW,
                    "invalid connector availability window",
                ),
            ),
        )
    station_end = _window_end_at(request.requested_start, station.operating_windows)
    connector_end = _window_end_at(request.requested_start, connector.availability_windows)
    if station_end is None or connector_end is None and connector.availability_windows:
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.INFEASIBLE,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.INFEASIBLE,
            completion=None,
            initial_soc=vehicle.initial_soc,
            target_soc=request.target_soc,
            diagnostics=(
                _diagnostic(
                    ChargingDiagnosticCode.OUTSIDE_OPERATING_WINDOW,
                    "session start is outside an operating window",
                ),
            ),
        )
    available_end = min(request.latest_end, station_end, connector_end or request.latest_end)

    effective_target = max(request.target_soc, request.minimum_soc_after_session or 0.0)
    requested_energy = vehicle.usable_capacity_kwh * (effective_target - vehicle.initial_soc)
    if requested_energy <= config.energy_tolerance_kwh:
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.COMPLETE,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.FEASIBLE,
            completion=ChargingCompletion.COMPLETE,
            initial_soc=vehicle.initial_soc,
            target_soc=effective_target,
            start=request.requested_start,
            end=request.requested_start,
            requested_energy_kwh=0.0,
            diagnostics=(
                _diagnostic(ChargingDiagnosticCode.ALREADY_AT_TARGET, "initial SOC meets target"),
            ),
        )

    curve = vehicle.charging_curve
    curve_diagnostic: ChargingDiagnostic | None = None
    assumptions: list[str] = []
    if curve is None:
        fallback = request.curve_fallback_policy
        if fallback.enabled and (
            not _valid_float(fallback.constant_power_kw, positive=True)
            or not fallback.source.strip()
            or not fallback.justification.strip()
        ):
            return _invalid(
                request,
                config,
                (
                    _diagnostic(
                        ChargingDiagnosticCode.INVALID_CHARGING_CURVE,
                        "enabled curve fallback requires positive power, source and justification",
                    ),
                ),
            )
        if fallback.enabled:
            from app.charging.types import ChargingCurvePoint

            curve = ChargingCurve(
                mode=connector.mode,
                points=(
                    ChargingCurvePoint(0.0, fallback.constant_power_kw or 0.0),
                    ChargingCurvePoint(1.0, fallback.constant_power_kw or 0.0),
                ),
                source=fallback.source,
                model_version="configured-fallback-v1",
            )
            diagnostics.append(
                _diagnostic(
                    ChargingDiagnosticCode.CONFIGURED_CURVE_FALLBACK, fallback.justification
                )
            )
            assumptions.append(f"curve fallback: {fallback.source}; {fallback.justification}")
        else:
            return _result_for_unavailable(
                request,
                config,
                (
                    _diagnostic(
                        ChargingDiagnosticCode.MISSING_CHARGING_CURVE,
                        "no curve or explicit fallback is available",
                    ),
                ),
            )
    curve_diagnostic = _validate_curve(curve, connector.mode)
    if curve_diagnostic is not None:
        return _invalid(request, config, (curve_diagnostic,))

    limits = {
        "connector": _power_at_battery_boundary(
            connector.rated_power_kw, connector.power_basis, connector.efficiency
        ),
        "station": _power_at_battery_boundary(
            station.shared_power_limit_kw, station.shared_power_basis, connector.efficiency
        ),
    }
    interface_limit = (
        vehicle.max_ac_input_power_kw
        if connector.mode is ChargingMode.AC
        else vehicle.max_dc_input_power_kw
    )
    if interface_limit is not None:
        if not _valid_float(interface_limit, positive=True):
            return _invalid(
                request,
                config,
                (
                    _diagnostic(
                        ChargingDiagnosticCode.INVALID_POWER,
                        "vehicle interface power must be positive",
                    ),
                ),
            )
        limits["vehicle_interface"] = _power_at_battery_boundary(
            interface_limit, connector.power_basis, connector.efficiency
        )
    if vehicle.maximum_battery_charge_power_kw is not None:
        if not _valid_float(vehicle.maximum_battery_charge_power_kw, positive=True):
            return _invalid(
                request,
                config,
                (
                    _diagnostic(
                        ChargingDiagnosticCode.INVALID_POWER, "battery power limit must be positive"
                    ),
                ),
            )
        limits["battery_acceptance"] = vehicle.maximum_battery_charge_power_kw
    constant_cap = min(limits.values())
    # Keep declared station-side limits in their original units for peaks.
    # A round trip through efficiency can move an exact limit above a watt boundary.
    station_cap = min(connector.rated_power_kw, station.shared_power_limit_kw)
    if interface_limit is not None:
        station_cap = min(station_cap, interface_limit)
    if vehicle.maximum_battery_charge_power_kw is not None:
        station_cap = min(
            station_cap, vehicle.maximum_battery_charge_power_kw / connector.efficiency
        )
    available_duration_s = (available_end - request.requested_start).total_seconds()
    if available_duration_s <= config.time_tolerance_s:
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.INFEASIBLE,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.INFEASIBLE,
            completion=None,
            initial_soc=vehicle.initial_soc,
            target_soc=effective_target,
            start=request.requested_start,
            requested_energy_kwh=requested_energy,
            diagnostics=(
                _diagnostic(
                    ChargingDiagnosticCode.INSUFFICIENT_TIME,
                    "no positive charging interval is available",
                ),
            ),
        )

    soc = vehicle.initial_soc
    now = request.requested_start
    stored = 0.0
    station_energy = 0.0
    trace: list[ChargingPowerInterval] = []
    points = curve.points
    try:
        for left, right in zip(points, points[1:], strict=False):
            if soc >= effective_target - config.soc_tolerance:
                break
            segment_start = max(soc, left.soc_fraction)
            segment_end = min(effective_target, right.soc_fraction)
            if segment_end <= segment_start:
                continue
            slope = (right.max_battery_power_kw - left.max_battery_power_kw) / (
                right.soc_fraction - left.soc_fraction
            )
            for piece_start, piece_end in zip(
                _split_soc_interval(
                    segment_start,
                    segment_end,
                    left.soc_fraction,
                    left.max_battery_power_kw,
                    slope,
                    constant_cap,
                ),
                _split_soc_interval(
                    segment_start,
                    segment_end,
                    left.soc_fraction,
                    left.max_battery_power_kw,
                    slope,
                    constant_cap,
                )[1:],
                strict=False,
            ):
                if piece_end <= piece_start:
                    continue
                duration_s, battery_power_kw = _integrate_piece(
                    soc_start=piece_start,
                    soc_end=piece_end,
                    segment_soc_start=left.soc_fraction,
                    segment_power_start=left.max_battery_power_kw,
                    segment_slope=slope,
                    capacity_kwh=vehicle.usable_capacity_kwh,
                    cap_kw=constant_cap,
                )
                if not isfinite(duration_s) or battery_power_kw <= 0:
                    break
                remaining_s = available_duration_s - (now - request.requested_start).total_seconds()
                actual_end_soc = piece_end
                actual_duration_s = duration_s
                if duration_s > remaining_s:
                    low, high = piece_start, piece_end
                    for _ in range(80):
                        midpoint = (low + high) / 2.0
                        midpoint_time, _ = _integrate_piece(
                            soc_start=piece_start,
                            soc_end=midpoint,
                            segment_soc_start=left.soc_fraction,
                            segment_power_start=left.max_battery_power_kw,
                            segment_slope=slope,
                            capacity_kwh=vehicle.usable_capacity_kwh,
                            cap_kw=constant_cap,
                        )
                        if midpoint_time <= remaining_s:
                            low = midpoint
                        else:
                            high = midpoint
                    actual_end_soc = low
                    actual_duration_s, battery_power_kw = _integrate_piece(
                        soc_start=piece_start,
                        soc_end=actual_end_soc,
                        segment_soc_start=left.soc_fraction,
                        segment_power_start=left.max_battery_power_kw,
                        segment_slope=slope,
                        capacity_kwh=vehicle.usable_capacity_kwh,
                        cap_kw=constant_cap,
                    )
                if actual_end_soc <= piece_start + config.soc_tolerance:
                    continue
                stored_piece = vehicle.usable_capacity_kwh * (actual_end_soc - piece_start)
                station_piece = stored_piece / connector.efficiency
                interval_end = now + timedelta(seconds=actual_duration_s)
                midpoint_soc = (piece_start + actual_end_soc) / 2.0
                active_limits = dict(limits)
                # The validated curve is non-increasing and the other limits
                # are constant. The left endpoint bounds even a truncated piece.
                station_peak = min(
                    station_cap, _curve_power(curve, piece_start) / connector.efficiency
                )
                active_limits["charging_curve"] = _curve_power(curve, midpoint_soc)
                effective_limit = min(active_limits.values())
                limiting_factors = tuple(
                    name
                    for name, value in active_limits.items()
                    if abs(value - effective_limit) <= config.power_tolerance_kw
                )
                trace.append(
                    ChargingPowerInterval(
                        now,
                        interval_end,
                        piece_start,
                        actual_end_soc,
                        battery_power_kw,
                        battery_power_kw / connector.efficiency,
                        stored_piece,
                        station_piece,
                        limiting_factors,
                        station_peak_power_kw=station_peak,
                    )
                )
                stored += stored_piece
                station_energy += station_piece
                now = interval_end
                soc = actual_end_soc
                if actual_duration_s < duration_s - config.time_tolerance_s:
                    break
            if now >= available_end - timedelta(seconds=config.time_tolerance_s):
                break
    except (ArithmeticError, ValueError):
        return _result(
            request=request,
            config=config,
            status=ChargingStatus.FAILED,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.AVAILABLE,
            feasibility=ChargingFeasibility.NOT_EVALUATED,
            completion=ChargingCompletion.FAILED,
            initial_soc=vehicle.initial_soc,
            target_soc=effective_target,
            requested_energy_kwh=requested_energy,
            stored_energy_kwh=stored,
            station_energy_kwh=station_energy,
            duration_s=(now - request.requested_start).total_seconds(),
            trace=tuple(trace),
            diagnostics=(
                _diagnostic(
                    ChargingDiagnosticCode.NUMERICAL_FAILURE, "charging integration failed"
                ),
            ),
        )

    reached = soc >= effective_target
    if reached:
        status = ChargingStatus.COMPLETE
        completion = ChargingCompletion.COMPLETE
        feasibility = ChargingFeasibility.FEASIBLE
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.TARGET_REACHED, "target SOC reached without overshoot"
            )
        )
    elif stored > config.energy_tolerance_kwh:
        status = ChargingStatus.PARTIAL
        completion = ChargingCompletion.PARTIAL
        feasibility = ChargingFeasibility.INFEASIBLE
        diagnostics.extend(
            [
                _diagnostic(
                    ChargingDiagnosticCode.INSUFFICIENT_TIME,
                    "session window ended before target SOC",
                ),
                _diagnostic(
                    ChargingDiagnosticCode.PARTIAL_CHARGE,
                    "partial stored energy is explicitly reported",
                ),
            ]
        )
    else:
        status = ChargingStatus.INFEASIBLE
        completion = None
        feasibility = ChargingFeasibility.INFEASIBLE
        diagnostics.append(
            _diagnostic(
                ChargingDiagnosticCode.INSUFFICIENT_POWER,
                "effective charging power cannot increase SOC",
            )
        )
    return _result(
        request=request,
        config=config,
        status=status,
        validity=ChargingValidity.VALID,
        availability=ChargingAvailability.AVAILABLE,
        feasibility=feasibility,
        completion=completion,
        initial_soc=vehicle.initial_soc,
        target_soc=effective_target,
        start=request.requested_start,
        end=now,
        requested_energy_kwh=requested_energy,
        stored_energy_kwh=stored,
        station_energy_kwh=station_energy,
        duration_s=(now - request.requested_start).total_seconds(),
        trace=tuple(trace),
        diagnostics=tuple(diagnostics),
        curve_source=curve.source,
        curve_model_version=curve.model_version,
        assumptions=tuple(assumptions),
    )


def simulate_charging_session_safe(
    request: ChargingSessionRequest,
    config: ChargingModelConfig | None = None,
) -> ChargingSessionResult:
    """Return a typed FAILED result for unexpected simulator exceptions."""
    try:
        return simulate_charging_session(request, config)
    except Exception as exc:  # pragma: no cover - final safety boundary
        effective_config = config or ChargingModelConfig()
        return _result(
            request=request,
            config=effective_config,
            status=ChargingStatus.FAILED,
            validity=ChargingValidity.VALID,
            availability=ChargingAvailability.UNKNOWN,
            feasibility=ChargingFeasibility.NOT_EVALUATED,
            completion=ChargingCompletion.FAILED,
            initial_soc=0.0,
            target_soc=0.0,
            diagnostics=(_diagnostic(ChargingDiagnosticCode.NUMERICAL_FAILURE, str(exc)),),
        )
