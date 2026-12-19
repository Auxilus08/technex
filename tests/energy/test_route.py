import pytest
from app.energy import (
    BatteryParameters,
    InputClassification,
    ProvenanceEntry,
    RouteInput,
    RouteQuality,
    RouteSample,
    RouteValidationPolicy,
    VehiclePhysicalParameters,
)


def measured_provenance() -> tuple[ProvenanceEntry, ...]:
    return (
        ProvenanceEntry("timestamp_s", InputClassification.MEASURED, "telemetry"),
        ProvenanceEntry("speed_m_s", InputClassification.MEASURED, "telemetry"),
        ProvenanceEntry("elevation_m", InputClassification.MEASURED, "survey"),
        ProvenanceEntry("wind_along_route_m_s", InputClassification.MEASURED, "weather station"),
    )


def complete_provenance() -> tuple[ProvenanceEntry, ...]:
    return measured_provenance() + (
        ProvenanceEntry("grade_fraction", InputClassification.MEASURED, "grade sensor"),
        ProvenanceEntry("segment_distance_m", InputClassification.MEASURED, "odometer"),
    )


def complete_route(*, provenance: tuple[ProvenanceEntry, ...] = ()) -> RouteInput:
    return RouteInput(
        "complete fixture",
        (
            RouteSample(
                0.0,
                10.0,
                elevation_m=100.0,
                grade_fraction=0.1,
                wind_along_route_m_s=0.0,
            ),
            RouteSample(
                10.0,
                10.0,
                elevation_m=110.0,
                grade_fraction=0.1,
                segment_distance_m=100.0,
                wind_along_route_m_s=0.0,
            ),
        ),
        provenance,
    )


def test_route_derives_grade_and_preserves_machine_readable_provenance() -> None:
    route = RouteInput(
        "survey fixture",
        (
            RouteSample(0.0, 10.0, elevation_m=100.0, wind_along_route_m_s=0.0),
            RouteSample(10.0, 10.0, elevation_m=110.0, wind_along_route_m_s=0.0),
        ),
        measured_provenance(),
    )

    normalized = route.normalize()

    assert normalized.drive_cycle[0].grade_fraction == pytest.approx(0.1)
    assert normalized.drive_cycle[1].grade_fraction == pytest.approx(0.1)
    assert normalized.assessment.classification is RouteQuality.INCOMPLETE_ROUTE_GEOMETRY
    assert "grade_fraction" in normalized.assessment.derived_fields
    assert normalized.provenance.entries[:4] == measured_provenance()
    assert any(
        entry.classification is InputClassification.DERIVED and entry.field_name == "grade_fraction"
        for entry in normalized.provenance.entries
    )


def test_complete_route_without_provenance_is_not_measured() -> None:
    assessment = complete_route().normalize().assessment

    assert assessment.classification is RouteQuality.PROVENANCE_INCOMPLETE
    assert assessment.reliability.value == "LOW"
    assert any("provenance is unavailable" in issue for issue in assessment.issues)


def test_partially_documented_route_is_not_measured() -> None:
    assessment = complete_route(provenance=measured_provenance()).normalize().assessment

    assert assessment.classification is RouteQuality.PROVENANCE_INCOMPLETE
    assert "grade_fraction" in " ".join(assessment.issues)


def test_grade_and_elevation_conflict_is_rejected() -> None:
    route = complete_route()
    conflicting = RouteInput(
        route.source,
        (
            route.samples[0],
            RouteSample(
                10.0,
                10.0,
                elevation_m=100.0,
                grade_fraction=0.1,
                segment_distance_m=100.0,
                wind_along_route_m_s=0.0,
            ),
        ),
        (
            ProvenanceEntry("timestamp_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("speed_m_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("elevation_m", InputClassification.MEASURED, "survey"),
            ProvenanceEntry("grade_fraction", InputClassification.MEASURED, "grade sensor"),
            ProvenanceEntry("segment_distance_m", InputClassification.MEASURED, "odometer"),
            ProvenanceEntry("wind_along_route_m_s", InputClassification.MEASURED, "weather"),
        ),
    )

    with pytest.raises(ValueError, match="grade conflicts with elevation"):
        conflicting.normalize()


def test_grade_elevation_consistency_tolerance_is_inclusive() -> None:
    route = RouteInput(
        "grade tolerance",
        (
            RouteSample(
                0.0, 10.0, elevation_m=100.0, grade_fraction=0.11, wind_along_route_m_s=0.0
            ),
            RouteSample(
                10.0,
                10.0,
                elevation_m=110.0,
                grade_fraction=0.11,
                segment_distance_m=100.0,
                wind_along_route_m_s=0.0,
            ),
        ),
        (
            ProvenanceEntry("timestamp_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("speed_m_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("elevation_m", InputClassification.MEASURED, "survey"),
            ProvenanceEntry("grade_fraction", InputClassification.MEASURED, "grade sensor"),
            ProvenanceEntry("segment_distance_m", InputClassification.MEASURED, "odometer"),
            ProvenanceEntry("wind_along_route_m_s", InputClassification.MEASURED, "weather"),
        ),
    )

    assert route.normalize().assessment.classification is RouteQuality.COMPLETE_MEASURED_DRIVE_CYCLE


def test_first_grade_is_bounds_validated() -> None:
    route = RouteInput(
        "invalid first grade",
        (
            RouteSample(0.0, 10.0, grade_fraction=2.0),
            RouteSample(10.0, 10.0, grade_fraction=0.0, wind_along_route_m_s=0.0),
        ),
    )

    with pytest.raises(ValueError, match="grade_fraction exceeds"):
        route.normalize(RouteValidationPolicy(allow_missing_wind_assumption=True))


def test_first_segment_distance_is_rejected_and_accepted_distance_is_preserved() -> None:
    with pytest.raises(ValueError, match="first route sample"):
        RouteInput(
            "bad first distance",
            (RouteSample(0.0, 10.0, segment_distance_m=1.0), RouteSample(10.0, 10.0)),
        )

    route = RouteInput(
        "distance fixture",
        (
            RouteSample(0.0, 10.0, grade_fraction=0.0, wind_along_route_m_s=0.0),
            RouteSample(
                10.0, 10.0, grade_fraction=0.0, segment_distance_m=100.0, wind_along_route_m_s=0.0
            ),
        ),
        (
            ProvenanceEntry("timestamp_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("speed_m_s", InputClassification.MEASURED, "telemetry"),
            ProvenanceEntry("grade_fraction", InputClassification.MEASURED, "grade sensor"),
            ProvenanceEntry("segment_distance_m", InputClassification.MEASURED, "odometer"),
            ProvenanceEntry("wind_along_route_m_s", InputClassification.MEASURED, "weather"),
        ),
    )
    normalized = route.normalize()
    assert normalized.drive_cycle[1].segment_distance_m == pytest.approx(100.0)


def test_duplicate_provenance_and_derived_grade_source_are_explicit() -> None:
    with pytest.raises(ValueError, match="ambiguous duplicate provenance"):
        RouteInput(
            "duplicate provenance",
            (RouteSample(0.0, 10.0), RouteSample(10.0, 10.0)),
            (
                ProvenanceEntry("speed_m_s", InputClassification.MEASURED, "a"),
                ProvenanceEntry("speed_m_s", InputClassification.PROVIDER_ESTIMATED, "b"),
            ),
        )

    route = RouteInput(
        "derived grade",
        (
            RouteSample(0.0, 10.0, elevation_m=100.0, wind_along_route_m_s=0.0),
            RouteSample(
                10.0, 10.0, elevation_m=110.0, segment_distance_m=100.0, wind_along_route_m_s=0.0
            ),
        ),
        measured_provenance(),
    )
    derived = route.normalize().provenance.entries
    grade_entry = next(entry for entry in derived if entry.field_name == "grade_fraction")
    assert grade_entry.classification is InputClassification.DERIVED
    assert "elevation_m" in grade_entry.detail


@pytest.mark.parametrize(
    "classification",
    (
        InputClassification.UNAVAILABLE,
        InputClassification.CONFIGURED_ASSUMPTION,
    ),
)
def test_present_values_cannot_use_unavailable_assumed_or_unresolved_derived_provenance(
    classification: InputClassification,
) -> None:
    with pytest.raises(ValueError, match="provenance contradicts supplied value|complete derived"):
        RouteInput(
            "provenance conflict",
            (RouteSample(0.0, 10.0), RouteSample(10.0, 10.0)),
            (ProvenanceEntry("speed_m_s", classification, "source"),),
        )


def test_missing_grade_and_wind_require_explicit_fallback_policy() -> None:
    route = RouteInput(
        "provider route",
        (RouteSample(0.0, 10.0), RouteSample(10.0, 10.0)),
    )

    with pytest.raises(ValueError, match="grade is unavailable"):
        route.normalize()

    normalized = route.normalize(
        RouteValidationPolicy(
            allow_missing_grade_assumption=True,
            allow_missing_wind_assumption=True,
        )
    )
    assert normalized.drive_cycle[0].grade_fraction == 0.0
    assert normalized.drive_cycle[0].wind_along_route_m_s == 0.0
    assert len(normalized.assessment.fallback_assumptions) == 2
    assert normalized.assessment.classification is RouteQuality.PROVENANCE_INCOMPLETE
    wind_entries = [
        entry
        for entry in normalized.provenance.entries
        if entry.field_name == "wind_along_route_m_s"
    ]
    assert len(wind_entries) == 1
    assert wind_entries[0].classification is InputClassification.CONFIGURED_ASSUMPTION


def test_route_rejects_duplicate_timestamps_implausible_acceleration_and_distance_mismatch() -> (
    None
):
    with pytest.raises(ValueError, match="strictly increasing"):
        RouteInput("x", (RouteSample(0.0, 1.0), RouteSample(0.0, 1.0)))

    with pytest.raises(ValueError, match="implausible acceleration"):
        RouteInput("x", (RouteSample(0.0, 0.0), RouteSample(1.0, 100.0))).normalize(
            RouteValidationPolicy(
                allow_missing_grade_assumption=True, allow_missing_wind_assumption=True
            )
        )

    with pytest.raises(ValueError, match="distance inconsistent"):
        RouteInput(
            "x",
            (RouteSample(0.0, 10.0), RouteSample(10.0, 10.0, segment_distance_m=500.0)),
        ).normalize(
            RouteValidationPolicy(
                allow_missing_grade_assumption=True, allow_missing_wind_assumption=True
            )
        )


def test_route_to_simulation_inputs_carries_quality_to_result() -> None:
    vehicle = VehiclePhysicalParameters(
        curb_mass_kg=1_600.0,
        frontal_area_m2=2.4,
        drag_coefficient=0.29,
        rolling_resistance_coefficient=0.01,
        drivetrain_efficiency=0.92,
        regenerative_efficiency=0.7,
        max_regen_power_kw=50.0,
        max_battery_charge_power_kw=40.0,
    )
    route = RouteInput(
        "estimated provider",
        (RouteSample(0.0, 10.0, grade_fraction=0.02), RouteSample(10.0, 10.0, grade_fraction=0.02)),
        (ProvenanceEntry("grade_fraction", InputClassification.PROVIDER_ESTIMATED, "provider"),),
    )

    inputs = route.to_simulation_inputs(
        vehicle=vehicle,
        battery=BatteryParameters(20.0, 0.8, 0.2),
        payload_mass_kg=100.0,
        policy=RouteValidationPolicy(allow_missing_wind_assumption=True),
    )

    assert inputs.route_quality is RouteQuality.PROVENANCE_INCOMPLETE
    assert inputs.estimate_reliability.value == "LOW"
