"""Typed route input validation and deterministic drive-cycle normalization."""

from dataclasses import dataclass
from math import isfinite

from app.energy.types import (
    BatteryParameters,
    DriveCyclePoint,
    EnergyModelConfig,
    EstimateReliability,
    InputClassification,
    InputProvenance,
    ProvenanceEntry,
    RouteQuality,
    SimulationInputs,
    VehiclePhysicalParameters,
)


def _finite_optional(name: str, value: float | None) -> None:
    if value is not None and not isfinite(value):
        raise ValueError(f"{name} must be finite when provided")


@dataclass(frozen=True, slots=True)
class RouteValidationPolicy:
    """Explicit acceptance and fallback policy for incomplete route data."""

    max_abs_acceleration_m_s2: float = 15.0
    max_abs_grade_fraction: float = 1.5
    distance_relative_tolerance: float = 0.0
    grade_consistency_tolerance: float = 0.01
    allow_missing_grade_assumption: bool = False
    allow_missing_wind_assumption: bool = False

    def __post_init__(self) -> None:
        if not isfinite(self.max_abs_acceleration_m_s2) or self.max_abs_acceleration_m_s2 <= 0:
            raise ValueError("max_abs_acceleration_m_s2 must be positive and finite")
        if not isfinite(self.max_abs_grade_fraction) or self.max_abs_grade_fraction <= 0:
            raise ValueError("max_abs_grade_fraction must be positive and finite")
        if not isfinite(self.distance_relative_tolerance) or self.distance_relative_tolerance < 0:
            raise ValueError("distance_relative_tolerance must be finite and non-negative")
        if not isfinite(self.grade_consistency_tolerance) or self.grade_consistency_tolerance < 0:
            raise ValueError("grade_consistency_tolerance must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class RouteSample:
    """One route sample. Wind is signed along-route air motion: headwind is negative."""

    timestamp_s: float
    speed_m_s: float
    elevation_m: float | None = None
    grade_fraction: float | None = None
    segment_distance_m: float | None = None
    wind_along_route_m_s: float | None = None

    def __post_init__(self) -> None:
        if not isfinite(self.timestamp_s) or self.timestamp_s < 0:
            raise ValueError("timestamp_s must be finite and non-negative")
        if not isfinite(self.speed_m_s) or self.speed_m_s < 0:
            raise ValueError("speed_m_s must be finite and non-negative")
        _finite_optional("elevation_m", self.elevation_m)
        _finite_optional("grade_fraction", self.grade_fraction)
        _finite_optional("segment_distance_m", self.segment_distance_m)
        _finite_optional("wind_along_route_m_s", self.wind_along_route_m_s)
        if self.segment_distance_m is not None and self.segment_distance_m < 0:
            raise ValueError("segment_distance_m must be non-negative")


@dataclass(frozen=True, slots=True)
class RouteQualityAssessment:
    """Quality and limitations derived from route inputs, not physical feasibility."""

    classification: RouteQuality
    reliability: EstimateReliability
    issues: tuple[str, ...]
    derived_fields: tuple[str, ...]
    fallback_assumptions: tuple[str, ...]
    usable_for_simulation: bool


@dataclass(frozen=True, slots=True)
class NormalizedRoute:
    """Validated drive-cycle representation plus quality/provenance metadata."""

    drive_cycle: tuple[DriveCyclePoint, ...]
    assessment: RouteQualityAssessment
    provenance: InputProvenance


@dataclass(frozen=True, slots=True)
class RouteInput:
    """Route contract accepted by the energy engine before normalization."""

    source: str
    samples: tuple[RouteSample, ...]
    provenance: tuple[ProvenanceEntry, ...] = ()

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("source cannot be empty")
        if len(self.samples) < 2:
            raise ValueError("route must contain at least two samples")
        if self.samples[0].segment_distance_m is not None:
            raise ValueError("first route sample cannot have segment_distance_m")
        allowed_fields = {
            "timestamp_s",
            "speed_m_s",
            "elevation_m",
            "grade_fraction",
            "segment_distance_m",
            "wind_along_route_m_s",
        }
        seen_fields: set[str] = set()
        for entry in self.provenance:
            if entry.field_name not in allowed_fields:
                raise ValueError(f"unknown provenance field: {entry.field_name}")
            if entry.field_name in seen_fields:
                raise ValueError(f"ambiguous duplicate provenance: {entry.field_name}")
            seen_fields.add(entry.field_name)
            values = [getattr(sample, entry.field_name) for sample in self.samples]
            if entry.field_name == "segment_distance_m":
                values = values[1:]
            has_missing = any(value is None for value in values)
            has_present = any(value is not None for value in values)
            if (
                entry.classification
                in (
                    InputClassification.UNAVAILABLE,
                    InputClassification.CONFIGURED_ASSUMPTION,
                )
                and has_present
            ):
                raise ValueError(
                    f"{entry.classification.value} provenance contradicts supplied value: "
                    f"{entry.field_name}"
                )
            if entry.classification is InputClassification.DERIVED:
                raise ValueError(
                    "DERIVED provenance is reserved for values produced by route normalization"
                )
            if has_missing and entry.classification not in (
                InputClassification.UNAVAILABLE,
                InputClassification.CONFIGURED_ASSUMPTION,
            ):
                raise ValueError(
                    f"provenance for partially unavailable field must be UNAVAILABLE: {entry.field_name}"
                )
            if not has_present and entry.classification not in (
                InputClassification.UNAVAILABLE,
                InputClassification.CONFIGURED_ASSUMPTION,
            ):
                raise ValueError(f"provenance contradicts unavailable field: {entry.field_name}")
        for previous, current in zip(self.samples, self.samples[1:], strict=False):
            if current.timestamp_s <= previous.timestamp_s:
                raise ValueError("route timestamps must be strictly increasing")

    def normalize(self, policy: RouteValidationPolicy | None = None) -> NormalizedRoute:
        policy = policy or RouteValidationPolicy()
        issues: list[str] = []
        derived: list[str] = []
        fallbacks: list[str] = []
        normalized: list[DriveCyclePoint] = []
        grades: list[float | None] = [sample.grade_fraction for sample in self.samples]
        distances: list[float] = [0.0]
        derived_grades: list[float | None] = [None] * len(self.samples)
        distance_reconciliation_issues: list[str] = []

        for index in range(1, len(self.samples)):
            previous = self.samples[index - 1]
            current = self.samples[index]
            duration_s = current.timestamp_s - previous.timestamp_s
            speed_distance_m = (previous.speed_m_s + current.speed_m_s) * duration_s / 2.0
            segment_distance_m = current.segment_distance_m
            if segment_distance_m is None:
                segment_distance_m = speed_distance_m
                derived.append("segment_distance_m")
            elif max(segment_distance_m, speed_distance_m) > 0:
                difference = abs(segment_distance_m - speed_distance_m)
                scale = max(segment_distance_m, speed_distance_m)
                if difference / scale > policy.distance_relative_tolerance:
                    raise ValueError(
                        f"segment distance inconsistent with speed and time at sample {index}"
                    )
                if difference > 0:
                    distance_reconciliation_issues.append(
                        f"segment distance reconciled within tolerance at sample {index}"
                    )
            distances.append(segment_distance_m)

            acceleration = (current.speed_m_s - previous.speed_m_s) / duration_s
            if abs(acceleration) > policy.max_abs_acceleration_m_s2:
                raise ValueError(f"physically implausible acceleration at sample {index}")

            if previous.elevation_m is not None and current.elevation_m is not None:
                if segment_distance_m <= 0 and current.elevation_m != previous.elevation_m:
                    raise ValueError(f"cannot derive grade from zero distance at sample {index}")
                derived_grade = (
                    0.0
                    if segment_distance_m == 0
                    else (current.elevation_m - previous.elevation_m) / segment_distance_m
                )
                derived_grades[index] = derived_grade
                explicit_grade = grades[index]
                if (
                    explicit_grade is not None
                    and abs(explicit_grade - derived_grade) > policy.grade_consistency_tolerance
                ):
                    raise ValueError(f"grade conflicts with elevation at sample {index}")
                if explicit_grade is None:
                    grades[index] = derived_grade
                    derived.append("grade_fraction")

        if (
            derived_grades[1] is not None
            and grades[0] is not None
            and abs(grades[0] - derived_grades[1]) > policy.grade_consistency_tolerance
        ):
            raise ValueError("grade conflicts with elevation at sample 0")
        if grades[0] is None and derived_grades[1] is not None:
            grades[0] = derived_grades[1]
            derived.append("grade_fraction")
        for index, grade in enumerate(grades):
            if grade is not None and abs(grade) > policy.max_abs_grade_fraction:
                raise ValueError(f"grade_fraction exceeds configured bound at sample {index}")
        missing_grade = [index for index, grade in enumerate(grades) if grade is None]
        if missing_grade:
            if not policy.allow_missing_grade_assumption:
                raise ValueError(
                    "grade is unavailable; provide grade/elevation or enable an explicit assumption"
                )
            grades = [0.0 if grade is None else grade for grade in grades]
            fallbacks.append("missing grade represented by configured zero-grade assumption")
            issues.append("grade was unavailable and assumed zero")

        wind_values = [sample.wind_along_route_m_s for sample in self.samples]
        if any(value is None for value in wind_values):
            if not policy.allow_missing_wind_assumption:
                raise ValueError(
                    "wind is unavailable; provide wind or enable an explicit assumption"
                )
            wind_values = [0.0 if value is None else value for value in wind_values]
            fallbacks.append("missing wind represented by configured zero-wind assumption")
            issues.append("wind was unavailable and assumed zero")

        for sample, grade, wind in zip(self.samples, grades, wind_values, strict=True):
            if grade is None or wind is None:
                raise AssertionError("route normalization left an unresolved value")
            normalized.append(
                DriveCyclePoint(
                    timestamp_s=sample.timestamp_s,
                    speed_m_s=sample.speed_m_s,
                    grade_fraction=grade,
                    wind_along_route_m_s=wind,
                    segment_distance_m=None if len(normalized) == 0 else distances[len(normalized)],
                )
            )

        elevation_missing = any(sample.elevation_m is None for sample in self.samples)
        geometry_missing = any(sample.segment_distance_m is None for sample in self.samples[1:])
        provided_fields = {
            field_name
            for field_name in (
                "timestamp_s",
                "speed_m_s",
                "elevation_m",
                "grade_fraction",
                "segment_distance_m",
                "wind_along_route_m_s",
            )
            if any(getattr(sample, field_name) is not None for sample in self.samples)
        }
        provenance_fields = {entry.field_name for entry in self.provenance}
        missing_provenance = tuple(sorted(provided_fields - provenance_fields))
        has_estimates = any(
            entry.classification is InputClassification.PROVIDER_ESTIMATED
            for entry in self.provenance
        )
        has_non_measured = any(
            entry.classification not in (InputClassification.MEASURED,) for entry in self.provenance
        )
        wind_missing = any(sample.wind_along_route_m_s is None for sample in self.samples)
        if missing_provenance:
            classification = RouteQuality.PROVENANCE_INCOMPLETE
            reliability = EstimateReliability.LOW
            issues.append("provenance is unavailable for: " + ", ".join(missing_provenance))
        elif elevation_missing:
            classification = RouteQuality.MISSING_ELEVATION
            reliability = EstimateReliability.LOW
            issues.append("elevation is missing for at least one sample")
        elif wind_missing:
            classification = RouteQuality.MISSING_WIND
            reliability = EstimateReliability.LOW
        elif geometry_missing:
            classification = RouteQuality.INCOMPLETE_ROUTE_GEOMETRY
            reliability = EstimateReliability.MODERATE
            issues.append("segment geometry was derived from speed and time")
        elif has_estimates:
            classification = RouteQuality.PARTIALLY_ESTIMATED_DRIVE_CYCLE
            reliability = EstimateReliability.LOW
        elif has_non_measured or derived:
            classification = RouteQuality.COMPLETE_MIXED_DRIVE_CYCLE
            reliability = EstimateReliability.MODERATE
        else:
            classification = RouteQuality.COMPLETE_MEASURED_DRIVE_CYCLE
            reliability = EstimateReliability.HIGH
        if wind_missing and "wind is missing for at least one sample" not in issues:
            issues.append("wind is missing for at least one sample")
        issues.extend(distance_reconciliation_issues)

        if derived and "derived values are present" not in issues:
            issues.append("one or more route fields were derived")
        assessment = RouteQualityAssessment(
            classification=classification,
            reliability=reliability,
            issues=tuple(dict.fromkeys(issues)),
            derived_fields=tuple(sorted(set(derived))),
            fallback_assumptions=tuple(fallbacks),
            usable_for_simulation=True,
        )
        provenance_entries = list(self.provenance)

        def set_provenance(entry: ProvenanceEntry) -> None:
            provenance_entries[:] = [
                existing
                for existing in provenance_entries
                if existing.field_name != entry.field_name
            ]
            provenance_entries.append(entry)

        for field_name in sorted(set(derived)):
            set_provenance(
                ProvenanceEntry(
                    field_name,
                    InputClassification.DERIVED,
                    "route normalizer",
                    "derived from elevation_m and segment_distance_m"
                    if field_name == "grade_fraction"
                    else "derived from timestamp_s and speed_m_s",
                )
            )
        for field_name in missing_provenance:
            set_provenance(
                ProvenanceEntry(
                    field_name,
                    InputClassification.UNAVAILABLE,
                    self.source,
                    "provenance was not supplied for a present value",
                )
            )
        if elevation_missing:
            set_provenance(
                ProvenanceEntry("elevation_m", InputClassification.UNAVAILABLE, self.source)
            )
        if wind_missing:
            set_provenance(
                ProvenanceEntry(
                    "wind_along_route_m_s", InputClassification.UNAVAILABLE, self.source
                )
            )
        for field_name, assumption, detail in (
            (
                "grade_fraction",
                "missing grade represented by configured zero-grade assumption",
                "zero-grade configured assumption",
            ),
            (
                "wind_along_route_m_s",
                "missing wind represented by configured zero-wind assumption",
                "zero-wind configured assumption",
            ),
        ):
            if assumption in fallbacks:
                set_provenance(
                    ProvenanceEntry(
                        field_name,
                        InputClassification.CONFIGURED_ASSUMPTION,
                        "route validation policy",
                        detail,
                    )
                )
        provenance = InputProvenance(
            vehicle_parameter_source="provided separately",
            route_profile_source=self.source,
            measured_inputs=tuple(
                entry.field_name
                for entry in self.provenance
                if entry.classification is InputClassification.MEASURED
            ),
            estimated_inputs=tuple(
                entry.field_name
                for entry in self.provenance
                if entry.classification is InputClassification.PROVIDER_ESTIMATED
            ),
            fallback_assumptions=assessment.fallback_assumptions,
            uncertainty_indicators=assessment.issues,
            entries=tuple(provenance_entries),
        )
        return NormalizedRoute(tuple(normalized), assessment, provenance)

    def to_simulation_inputs(
        self,
        *,
        vehicle: VehiclePhysicalParameters,
        battery: BatteryParameters,
        payload_mass_kg: float,
        policy: RouteValidationPolicy | None = None,
        config: EnergyModelConfig | None = None,
    ) -> SimulationInputs:
        """Normalize this route into the simulator's immutable input contract."""

        normalized = self.normalize(policy)
        return SimulationInputs(
            vehicle=vehicle,
            payload_mass_kg=payload_mass_kg,
            battery=battery,
            drive_cycle=normalized.drive_cycle,
            provenance=normalized.provenance,
            config=config or EnergyModelConfig(),
            route_quality=normalized.assessment.classification,
            quality_issues=normalized.assessment.issues,
            estimate_reliability=normalized.assessment.reliability,
        )
