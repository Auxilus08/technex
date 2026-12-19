"""Versioned, fail-closed evidence contracts for charging objective G.

This module is deliberately independent of persistence, APIs and the feasibility
selector.  It validates evidence; it does not compute objective coefficients.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from hashlib import sha256
from typing import cast

from app.charging.candidates import ChargingCandidatePattern, ChargingCandidateSession
from app.charging.types import PowerBasis

EVIDENCE_IDENTITY_VERSION = "charging-evidence-v1"
EVIDENCE_FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"
SIMULATOR_FLOAT_QUANTIZATION_POLICY = "DECIMAL_SHORTEST_ROUNDTRIP_V1"
MAX_EXACT_INTEGER = 2**53 - 1
MAX_SOLVER_INTEGER = 2**62 - 1


class EvidenceCategory(StrEnum):
    METERED = "METERED"
    VALIDATED_MODEL = "VALIDATED_MODEL"
    OPERATOR_DECLARED = "OPERATOR_DECLARED"
    UNVERIFIED = "UNVERIFIED"


class EnergyBoundary(StrEnum):
    BATTERY_STORED = "BATTERY_STORED"
    BATTERY_OUTPUT = "BATTERY_OUTPUT"
    STATION_INPUT = "STATION_INPUT"
    GRID_INPUT = "GRID_INPUT"
    CHARGING_LOSS = "CHARGING_LOSS"


class EnergyUnit(StrEnum):
    KWH = "kWh"


class EvidenceLifecycle(StrEnum):
    DECLARED = "DECLARED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    SUPERSEDED = "SUPERSEDED"


class EvidenceAssessment(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    MISSING = "MISSING"
    INVALID = "INVALID"
    INCOMPATIBLE = "INCOMPATIBLE"


class CoefficientReadiness(StrEnum):
    NOT_EVALUATED = "NOT_EVALUATED"


class ApprovalRole(StrEnum):
    EVIDENCE_OWNER = "ENERGY_EVIDENCE_OWNER"
    POLICY_APPROVER = "OPTIMIZATION_POLICY_APPROVER"


class ConversionDirection(StrEnum):
    BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY = (
        "BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY"
    )


class ConversionKind(StrEnum):
    SCALAR = "SCALAR"
    CONDITION_DEPENDENT = "CONDITION_DEPENDENT"


class EvidenceDiagnosticCode(StrEnum):
    MISSING_SOURCE = "MISSING_SOURCE"
    MISSING_APPROVAL = "MISSING_APPROVAL"
    INVALID_RECORD = "INVALID_RECORD"
    UNAUTHORIZED_APPROVAL = "UNAUTHORIZED_APPROVAL"
    SAME_APPROVER = "SAME_APPROVER"
    STALE_APPROVAL = "STALE_APPROVAL"
    EXPIRED_APPROVAL = "EXPIRED_APPROVAL"
    REVOKED_APPROVAL = "REVOKED_APPROVAL"
    SUPERSEDED_APPROVAL = "SUPERSEDED_APPROVAL"
    INCOMPATIBLE_BOUNDARY = "INCOMPATIBLE_BOUNDARY"
    INCOMPATIBLE_SCOPE = "INCOMPATIBLE_SCOPE"
    INCOMPATIBLE_INTERVAL = "INCOMPATIBLE_INTERVAL"
    MISSING_CONVERSION = "MISSING_CONVERSION"
    INVALID_CONVERSION = "INVALID_CONVERSION"
    UNSUPPORTED_CONVERSION = "UNSUPPORTED_CONVERSION"
    INCONSISTENT_ACCOUNTING = "INCONSISTENT_ACCOUNTING"
    STALE_FINGERPRINT = "STALE_FINGERPRINT"
    CANDIDATE_MISMATCH = "CANDIDATE_MISMATCH"
    METERED_PROSPECTIVE_VALUE = "METERED_PROSPECTIVE_VALUE"
    OVERFLOW = "OVERFLOW"
    UNTRUSTED_REGISTRY = "UNTRUSTED_REGISTRY"
    STALE_REGISTRY = "STALE_REGISTRY"


@dataclass(frozen=True, slots=True)
class ExactRatioV1:
    numerator: int
    denominator: int = 1

    def __post_init__(self) -> None:
        if type(self.numerator) is not int or type(self.denominator) is not int:
            raise ValueError("energy ratio components must be integers")
        if self.numerator < 0 or self.denominator <= 0:
            raise ValueError("energy ratio must be nonnegative with positive denominator")
        if self.numerator > MAX_SOLVER_INTEGER or self.denominator > MAX_SOLVER_INTEGER:
            raise ValueError("energy ratio input components exceed safe integer bounds")
        common = math.gcd(self.numerator, self.denominator)
        reduced_numerator = self.numerator // common
        reduced_denominator = self.denominator // common
        if reduced_numerator > MAX_SOLVER_INTEGER or reduced_denominator > MAX_SOLVER_INTEGER:
            raise ValueError("energy ratio exceeds safe integer bounds")
        object.__setattr__(self, "numerator", reduced_numerator)
        object.__setattr__(self, "denominator", reduced_denominator)

    @classmethod
    def from_decimal(cls, value: Decimal | str | int) -> ExactRatioV1:
        if isinstance(value, (float, bool)):
            raise ValueError("binary floats and booleans are not accepted as exact energy")
        if not isinstance(value, Decimal | str | int):
            raise ValueError("energy value must be Decimal, decimal text, or integer")
        try:
            decimal = Decimal(value) if not isinstance(value, Decimal) else value
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("energy value is not a valid decimal") from exc
        if not decimal.is_finite() or decimal < 0:
            raise ValueError("energy value must be finite and nonnegative")
        decimal_tuple = decimal.as_tuple()
        if not isinstance(decimal_tuple.exponent, int):
            raise ValueError("energy decimal exponent is invalid")
        if len(decimal_tuple.digits) > 256 or abs(decimal_tuple.exponent) > 256:
            raise ValueError("energy decimal representation exceeds safe conversion limits")
        numerator, denominator = decimal.as_integer_ratio()
        return cls(numerator, denominator)

    def as_fraction(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)


@dataclass(frozen=True, slots=True)
class EvidenceScopeV1:
    station_ids: tuple[str, ...]
    connector_ids: tuple[str, ...]
    vehicle_ids: tuple[str, ...]
    path_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("station_ids", "connector_ids", "vehicle_ids", "path_ids"):
            values = getattr(self, name)
            if not values:
                raise ValueError(f"{name} must be explicitly scoped; empty is not a wildcard")
            if tuple(sorted(set(values), key=lambda item: item.encode("utf-8"))) != values:
                raise ValueError(f"{name} must be unique and UTF-8 sorted")
            if any(not value.strip() for value in values):
                raise ValueError(f"{name} cannot contain empty identifiers")

    def covers(self, *, station_id: str, connector_id: str, vehicle_id: str, path_id: str) -> bool:
        return all(
            not allowed or actual in allowed
            for actual, allowed in (
                (station_id, self.station_ids),
                (connector_id, self.connector_ids),
                (vehicle_id, self.vehicle_ids),
                (path_id, self.path_ids),
            )
        )


@dataclass(frozen=True, slots=True)
class EvidenceSourceV1:
    source_id: str
    revision: str
    category: EvidenceCategory
    issuer_id: str
    boundary: EnergyBoundary
    boundary_id: str
    quantity: EnergyBoundary
    unit: EnergyUnit
    power_basis: PowerBasis
    model_id: str
    model_version: str
    scope: EvidenceScopeV1
    valid_from_utc: datetime
    valid_until_utc: datetime
    provenance_ref: str
    supporting_evidence_digest: str
    lifecycle: EvidenceLifecycle = EvidenceLifecycle.DECLARED
    approval: ApprovalSnapshotV1 | None = None

    def __post_init__(self) -> None:
        _validate_interval(self.valid_from_utc, self.valid_until_utc)
        if any(
            not item.strip()
            for item in (self.source_id, self.revision, self.issuer_id, self.boundary_id)
        ):
            raise ValueError("source identity, revision and issuer are required")
        if not self.provenance_ref.strip() or not _is_digest(self.supporting_evidence_digest):
            raise ValueError("source provenance reference and SHA-256 evidence digest are required")
        if self.category is EvidenceCategory.VALIDATED_MODEL and not (
            self.model_id.strip() and self.model_version.strip()
        ):
            raise ValueError("validated model source requires model identity and version")
        if self.boundary is not self.quantity:
            raise ValueError("source boundary and energy quantity are inconsistent")
        if (
            self.boundary is EnergyBoundary.GRID_INPUT
            and self.power_basis is not PowerBasis.GRID_INPUT
        ):
            raise ValueError("GRID_INPUT source must declare GRID_INPUT power basis")
        if (
            self.boundary is EnergyBoundary.BATTERY_OUTPUT
            and self.power_basis is not PowerBasis.BATTERY_OUTPUT
        ):
            raise ValueError("BATTERY_OUTPUT source must declare BATTERY_OUTPUT power basis")


@dataclass(frozen=True, slots=True)
class AuthorityGrantV1:
    principal_id: str
    roles: tuple[ApprovalRole, ...]
    scope_ids: tuple[str, ...]
    valid_from_utc: datetime
    valid_until_utc: datetime
    registry_revision: str

    def __post_init__(self) -> None:
        _validate_interval(self.valid_from_utc, self.valid_until_utc)
        if not self.principal_id.strip() or not self.registry_revision.strip():
            raise ValueError("authority principal and registry revision are required")
        if len(set(self.roles)) != len(self.roles):
            raise ValueError("authority roles must be unique")
        if (
            tuple(sorted(set(self.scope_ids), key=lambda item: item.encode("utf-8")))
            != self.scope_ids
        ):
            raise ValueError("authority scope identifiers must be unique and UTF-8 sorted")


@dataclass(frozen=True, slots=True)
class EvidenceIssuerGrantV1:
    issuer_id: str
    categories: tuple[EvidenceCategory, ...]
    boundary_ids: tuple[str, ...]
    valid_from_utc: datetime
    valid_until_utc: datetime
    registry_revision: str

    def __post_init__(self) -> None:
        _validate_interval(self.valid_from_utc, self.valid_until_utc)
        if not self.issuer_id.strip() or not self.registry_revision.strip():
            raise ValueError("evidence issuer and registry revision are required")
        if not self.categories or len(set(self.categories)) != len(self.categories):
            raise ValueError("issuer categories must be nonempty and unique")
        if (
            tuple(sorted(set(self.boundary_ids), key=lambda item: item.encode("utf-8")))
            != self.boundary_ids
        ):
            raise ValueError("issuer boundary identifiers must be unique and UTF-8 sorted")


@dataclass(frozen=True, slots=True)
class EvidenceRegistrySnapshotV1:
    registry_revision: str
    valid_from_utc: datetime
    valid_until_utc: datetime
    sources: tuple[EvidenceSourceV1, ...]
    conversions: tuple[ConversionApprovalV1, ...]
    authorities: tuple[AuthorityGrantV1, ...]
    issuers: tuple[EvidenceIssuerGrantV1, ...]
    content_digest: str
    registry_attestation: str

    def __post_init__(self) -> None:
        _validate_interval(self.valid_from_utc, self.valid_until_utc)
        if not self.registry_revision.strip() or not self.registry_attestation.strip():
            raise ValueError("registry revision and signed attestation are required")
        for key, items in (
            ("sources", self.sources),
            ("conversions", self.conversions),
            ("authorities", self.authorities),
            ("issuers", self.issuers),
        ):
            if (
                tuple(
                    sorted(items, key=lambda item: _registry_record_id(key, item).encode("utf-8"))
                )
                != items
            ):
                raise ValueError(f"registry {key} must be sorted by UTF-8 identity")
        if not _is_digest(self.content_digest):
            raise ValueError("registry snapshot content digest must be SHA-256")
        if self.content_digest != evidence_registry_snapshot_digest(self):
            raise ValueError("registry snapshot content digest does not match records")


@dataclass(frozen=True, slots=True)
class ApprovalSnapshotV1:
    approval_id: str
    evidence_digest: str
    evidence_revision: str
    evidence_owner_id: str
    policy_approver_id: str
    authority_registry_revision: str
    policy_version: str
    scope_fingerprint: str
    effective_from_utc: datetime
    effective_until_utc: datetime
    lifecycle: EvidenceLifecycle
    audit_attestation: str

    def __post_init__(self) -> None:
        _validate_interval(self.effective_from_utc, self.effective_until_utc)
        if not self.evidence_owner_id.strip() or not self.policy_approver_id.strip():
            raise ValueError("both evidence owner and policy approver identities are required")
        if self.evidence_owner_id == self.policy_approver_id:
            raise ValueError("evidence owner and policy approver must be different principals")
        if any(
            not value.strip()
            for value in (
                self.approval_id,
                self.evidence_revision,
                self.authority_registry_revision,
                self.policy_version,
                self.scope_fingerprint,
            )
        ):
            raise ValueError("approval identifiers and policy/scope versions are required")
        if not _is_digest(self.evidence_digest):
            raise ValueError("approval must bind a SHA-256 evidence digest")


@dataclass(frozen=True, slots=True)
class ConversionApprovalV1:
    conversion_id: str
    revision: str
    kind: ConversionKind
    source_boundary: EnergyBoundary
    target_boundary: EnergyBoundary
    source_boundary_id: str
    target_boundary_id: str
    direction: ConversionDirection
    efficiency: ExactRatioV1 | None
    evidence_source_id: str
    evidence_digest: str
    issuer_id: str
    scope: EvidenceScopeV1
    path_id: str
    operating_envelope_ref: str
    valid_from_utc: datetime
    valid_until_utc: datetime
    policy_version: str
    lifecycle: EvidenceLifecycle
    approval: ApprovalSnapshotV1 | None

    def __post_init__(self) -> None:
        _validate_interval(self.valid_from_utc, self.valid_until_utc)
        if self.source_boundary is not EnergyBoundary.BATTERY_OUTPUT:
            raise ValueError("conversion source must be BATTERY_OUTPUT")
        if self.target_boundary is not EnergyBoundary.GRID_INPUT:
            raise ValueError("conversion target must be GRID_INPUT")
        if not all(
            value.strip()
            for value in (
                self.source_boundary_id,
                self.target_boundary_id,
                self.path_id,
                self.operating_envelope_ref,
                self.evidence_source_id,
                self.issuer_id,
                self.conversion_id,
                self.revision,
                self.policy_version,
            )
        ):
            raise ValueError("conversion identities, path, envelope and policy are required")
        if not _is_digest(self.evidence_digest):
            raise ValueError("conversion evidence must have a SHA-256 digest")
        if self.kind is ConversionKind.SCALAR:
            if self.efficiency is None:
                raise ValueError("scalar conversion requires efficiency")
            if (
                self.efficiency.numerator <= 0
                or self.efficiency.numerator > self.efficiency.denominator
            ):
                raise ValueError("efficiency must satisfy 0 < eta <= 1")
        elif self.efficiency is not None:
            raise ValueError("condition-dependent conversion cannot carry a scalar efficiency")


@dataclass(frozen=True, slots=True)
class SessionEvidenceV1:
    candidate_session_id: str
    simulator_result_digest: str
    session_start_utc: datetime
    session_end_utc: datetime
    opportunity_id: str
    path_id: str
    quantity: EnergyBoundary
    energy: ExactRatioV1
    unit: EnergyUnit
    power_basis: PowerBasis
    source_id: str
    source_revision: str
    source_snapshot_digest: str
    source_approval_digest: str
    conversion_id: str | None = None
    conversion_revision: str | None = None
    conversion_snapshot_digest: str | None = None
    conversion_approval_digest: str | None = None

    def __post_init__(self) -> None:
        _validate_interval(self.session_start_utc, self.session_end_utc, allow_empty=True)
        if not self.candidate_session_id.strip() or not self.opportunity_id.strip():
            raise ValueError("session and opportunity identities are required")
        if not _is_digest(self.simulator_result_digest):
            raise ValueError("simulator result identity must be a SHA-256 digest")
        if (self.conversion_id is None) != (self.conversion_revision is None):
            raise ValueError("conversion identity and revision must be supplied together")
        if not _is_digest(self.source_snapshot_digest) or not _is_digest(
            self.source_approval_digest
        ):
            raise ValueError("manifest must bind source and source approval snapshots")
        if (self.conversion_id is None) != (self.conversion_snapshot_digest is None):
            raise ValueError("conversion snapshot digest must match conversion reference")
        if (self.conversion_id is None) != (self.conversion_approval_digest is None):
            raise ValueError("conversion approval digest must match conversion reference")
        if self.conversion_snapshot_digest is not None and not _is_digest(
            self.conversion_snapshot_digest
        ):
            raise ValueError("conversion snapshot digest must be SHA-256")
        if self.conversion_approval_digest is not None and not _is_digest(
            self.conversion_approval_digest
        ):
            raise ValueError("conversion approval digest must be SHA-256")


@dataclass(frozen=True, slots=True)
class CandidateEvidenceManifestV1:
    candidate_id: str
    candidate_identity_version: str
    simulator_model_id: str
    simulator_model_version: str
    policy_version: str
    source_registry_revision: str
    sessions: tuple[SessionEvidenceV1, ...]
    simulator_numeric_policy: str = SIMULATOR_FLOAT_QUANTIZATION_POLICY
    fingerprint_version: str = EVIDENCE_IDENTITY_VERSION
    fingerprint_algorithm: str = EVIDENCE_FINGERPRINT_ALGORITHM
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.candidate_id.strip() or not self.candidate_identity_version.strip():
            raise ValueError("candidate identity and version are required")
        if (
            not self.simulator_model_id.strip()
            or not self.simulator_model_version.strip()
            or not self.policy_version.strip()
        ):
            raise ValueError("simulator model identity/version and policy version are required")
        if not self.source_registry_revision.strip():
            raise ValueError("evidence source registry revision is required")
        if self.simulator_numeric_policy != SIMULATOR_FLOAT_QUANTIZATION_POLICY:
            raise ValueError("unsupported simulator numeric quantization policy")
        ids = tuple(session.candidate_session_id for session in self.sessions)
        if len(set(ids)) != len(ids):
            raise ValueError("manifest session identities must be unique")
        if ids != tuple(sorted(ids, key=lambda item: item.encode("utf-8"))):
            raise ValueError("manifest sessions must be UTF-8 sorted")
        if self.fingerprint and not _is_digest(self.fingerprint):
            raise ValueError("manifest fingerprint must be a SHA-256 digest")


@dataclass(frozen=True, slots=True)
class EvidenceDiagnostic:
    code: EvidenceDiagnosticCode
    assessment: EvidenceAssessment
    candidate_id: str
    session_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class CandidateEvidenceAssessment:
    candidate_id: str
    assessment: EvidenceAssessment
    fingerprint: str | None
    diagnostics: tuple[EvidenceDiagnostic, ...]


@dataclass(frozen=True, slots=True)
class GPreflightResult:
    assessment: EvidenceAssessment
    boundary_id: str
    candidate_assessments: tuple[CandidateEvidenceAssessment, ...]
    diagnostics: tuple[EvidenceDiagnostic, ...]
    coefficient_readiness: CoefficientReadiness = CoefficientReadiness.NOT_EVALUATED
    registry_revision: str = ""
    registry_digest: str = ""
    library_fingerprint: str | None = None


def _validate_interval(start: datetime, end: datetime, *, allow_empty: bool = False) -> None:
    start_offset = start.utcoffset()
    end_offset = end.utcoffset()
    if start.tzinfo is None or end.tzinfo is None or start_offset is None or end_offset is None:
        raise ValueError("evidence timestamps must be timezone-aware")
    if start_offset.total_seconds() != 0 or end_offset.total_seconds() != 0:
        raise ValueError("evidence timestamps must be normalized to UTC")
    if start > end or (start == end and not allow_empty):
        raise ValueError("evidence interval must be ordered and positive")


def _is_digest(value: str) -> bool:
    if len(value) != 64:
        return False
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return value.lower() == value


def _canonical(value: object) -> object:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("cannot fingerprint a naive timestamp")
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("cannot fingerprint non-finite decimal")
        decimal_tuple = value.as_tuple()
        if len(decimal_tuple.digits) > 256:
            raise ValueError("cannot fingerprint oversized decimal digit sequence")
        digits = list(decimal_tuple.digits)
        exponent = decimal_tuple.exponent
        if not isinstance(exponent, int):
            raise ValueError("cannot fingerprint decimal with nonnumeric exponent")
        if abs(exponent) > 256:
            raise ValueError("cannot fingerprint oversized decimal exponent")
        if not any(digits):
            return {"decimal": {"sign": 0, "digits": "0", "exponent": 0}}
        while digits and digits[-1] == 0:
            digits.pop()
            exponent += 1
        return {
            "decimal": {
                "sign": decimal_tuple.sign,
                "digits": "".join(str(digit) for digit in digits),
                "exponent": exponent,
            }
        }
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("cannot fingerprint non-finite float")
        return {"binary64": value.hex()}
    if isinstance(value, int | str | bool) or value is None:
        return value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _canonical(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("fingerprint mapping keys must be strings")
        return {
            key: _canonical(value[key])
            for key in sorted(value, key=lambda item: item.encode("utf-8"))
        }
    if isinstance(value, (tuple, list)):
        return [_canonical(item) for item in value]
    if isinstance(value, (set, frozenset)):
        normalized = [_canonical(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(
                item, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8"),
        )
    raise TypeError(f"unsupported fingerprint value: {type(value).__name__}")


def _digest(value: object) -> str:
    payload = json.dumps(
        _canonical(value), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8", errors="strict")
    return sha256(payload).hexdigest()


def _registry_record_id(collection: str, record: object) -> str:
    attribute = {
        "sources": "source_id",
        "conversions": "conversion_id",
        "authorities": "principal_id",
        "issuers": "issuer_id",
    }[collection]
    return cast(str, getattr(record, attribute))


def evidence_registry_content_digest(
    registry_revision: str,
    valid_from_utc: datetime,
    valid_until_utc: datetime,
    sources: tuple[EvidenceSourceV1, ...],
    conversions: tuple[ConversionApprovalV1, ...],
    authorities: tuple[AuthorityGrantV1, ...],
    issuers: tuple[EvidenceIssuerGrantV1, ...],
) -> str:
    return _digest(
        {
            "registry_revision": registry_revision,
            "valid_from_utc": valid_from_utc,
            "valid_until_utc": valid_until_utc,
            "sources": sources,
            "conversions": conversions,
            "authorities": authorities,
            "issuers": issuers,
        }
    )


def evidence_registry_snapshot_digest(snapshot: EvidenceRegistrySnapshotV1) -> str:
    return evidence_registry_content_digest(
        snapshot.registry_revision,
        snapshot.valid_from_utc,
        snapshot.valid_until_utc,
        snapshot.sources,
        snapshot.conversions,
        snapshot.authorities,
        snapshot.issuers,
    )


def _approval_signature_valid(
    verifier: Callable[[ApprovalSnapshotV1], bool], approval: ApprovalSnapshotV1
) -> bool:
    try:
        return verifier(approval)
    except Exception:
        return False


def approval_snapshot_digest(approval: ApprovalSnapshotV1) -> str:
    return _digest(approval)


def evidence_source_digest(source: EvidenceSourceV1) -> str:
    """Digest source claims independently of their approval snapshot."""
    from dataclasses import replace

    return _digest(replace(source, approval=None))


def conversion_snapshot_digest(conversion: ConversionApprovalV1) -> str:
    from dataclasses import replace

    return _digest(replace(conversion, approval=None))


def simulator_result_digest(session: object) -> str:
    """Bind to all session fields, including simulator output and provenance."""
    return _digest(session)


def candidate_energy_path_id(session: object) -> str:
    """Stable charging path identity derivable from immutable candidate equipment."""
    payload = (
        session.station_id,  # type: ignore[attr-defined]
        session.connector_id,  # type: ignore[attr-defined]
        session.connector_type,  # type: ignore[attr-defined]
        session.mode,  # type: ignore[attr-defined]
    )
    return f"charging-path-v1-{_digest(payload)}"


def candidate_evidence_fingerprint(
    candidate: ChargingCandidatePattern, manifest: CandidateEvidenceManifestV1
) -> str:
    if candidate.pattern_id != manifest.candidate_id:
        raise ValueError("manifest candidate identity does not match candidate")
    for session in candidate.sessions:
        _validate_interval(session.start, session.end, allow_empty=True)
    return _digest(
        {
            "fingerprint_version": manifest.fingerprint_version,
            "algorithm": manifest.fingerprint_algorithm,
            "candidate_identity_version": manifest.candidate_identity_version,
            "candidate": candidate,
            "manifest": {
                "candidate_id": manifest.candidate_id,
                "simulator_model_id": manifest.simulator_model_id,
                "simulator_model_version": manifest.simulator_model_version,
                "policy_version": manifest.policy_version,
                "source_registry_revision": manifest.source_registry_revision,
                "simulator_numeric_policy": manifest.simulator_numeric_policy,
                "sessions": manifest.sessions,
            },
        }
    )


def candidate_library_evidence_fingerprint(
    candidates: tuple[ChargingCandidatePattern, ...],
    manifests: tuple[CandidateEvidenceManifestV1, ...],
) -> str:
    """Fingerprint the complete exact tuple submitted to a future optimizer."""
    by_id = {manifest.candidate_id: manifest for manifest in manifests}
    ordered = sorted(candidates, key=lambda item: item.pattern_id.encode("utf-8"))
    if len(by_id) != len(manifests) or {item.pattern_id for item in ordered} != set(by_id):
        raise ValueError("candidate and evidence manifest rosters must match exactly")
    return _digest(
        {
            "library_identity_version": EVIDENCE_IDENTITY_VERSION,
            "patterns": [
                {
                    "candidate_id": item.pattern_id,
                    "evidence_fingerprint": candidate_evidence_fingerprint(
                        item, by_id[item.pattern_id]
                    ),
                }
                for item in ordered
            ],
        }
    )


def seal_candidate_manifest(
    candidate: ChargingCandidatePattern, manifest: CandidateEvidenceManifestV1
) -> CandidateEvidenceManifestV1:
    from dataclasses import replace

    return replace(manifest, fingerprint=candidate_evidence_fingerprint(candidate, manifest))


def _approval_diagnostic(
    approval: ApprovalSnapshotV1 | None,
    *,
    expected_digest: str,
    now_utc: datetime,
    authorities: tuple[AuthorityGrantV1, ...],
    approval_verifier: Callable[[ApprovalSnapshotV1], bool],
    candidate_id: str,
    session_id: str,
) -> EvidenceDiagnostic | None:
    def bad(
        code: EvidenceDiagnosticCode, assessment: EvidenceAssessment, detail: str
    ) -> EvidenceDiagnostic:
        return EvidenceDiagnostic(code, assessment, candidate_id, session_id, detail)

    if approval is None:
        return bad(
            EvidenceDiagnosticCode.MISSING_APPROVAL,
            EvidenceAssessment.MISSING,
            "approval snapshot is absent",
        )
    if approval.evidence_digest != expected_digest:
        return bad(
            EvidenceDiagnosticCode.STALE_APPROVAL,
            EvidenceAssessment.INVALID,
            "approval digest does not match evidence",
        )
    if approval.evidence_owner_id == approval.policy_approver_id:
        return bad(
            EvidenceDiagnosticCode.SAME_APPROVER,
            EvidenceAssessment.INVALID,
            "approval roles require distinct principals",
        )
    if approval.lifecycle is EvidenceLifecycle.REVOKED:
        return bad(
            EvidenceDiagnosticCode.REVOKED_APPROVAL,
            EvidenceAssessment.INCOMPATIBLE,
            "approval is revoked",
        )
    if approval.lifecycle is EvidenceLifecycle.SUPERSEDED:
        return bad(
            EvidenceDiagnosticCode.SUPERSEDED_APPROVAL,
            EvidenceAssessment.INCOMPATIBLE,
            "approval is superseded",
        )
    if approval.lifecycle is EvidenceLifecycle.EXPIRED or not (
        approval.effective_from_utc <= now_utc < approval.effective_until_utc
    ):
        return bad(
            EvidenceDiagnosticCode.EXPIRED_APPROVAL,
            EvidenceAssessment.INCOMPATIBLE,
            "approval is expired or not effective",
        )
    if approval.lifecycle is not EvidenceLifecycle.APPROVED:
        return bad(
            EvidenceDiagnosticCode.MISSING_APPROVAL,
            EvidenceAssessment.MISSING,
            "approval is not approved",
        )
    for principal_id, role in (
        (approval.evidence_owner_id, ApprovalRole.EVIDENCE_OWNER),
        (approval.policy_approver_id, ApprovalRole.POLICY_APPROVER),
    ):
        grant = next((item for item in authorities if item.principal_id == principal_id), None)
        if (
            grant is None
            or role not in grant.roles
            or not (grant.valid_from_utc <= now_utc < grant.valid_until_utc)
            or grant.registry_revision != approval.authority_registry_revision
            or approval.scope_fingerprint not in grant.scope_ids
        ):
            return bad(
                EvidenceDiagnosticCode.UNAUTHORIZED_APPROVAL,
                EvidenceAssessment.INVALID,
                "approval principal lacks a current matching authority grant",
            )
    attestation_valid = _approval_signature_valid(approval_verifier, approval)
    if not approval.audit_attestation.strip() or not attestation_valid:
        return bad(
            EvidenceDiagnosticCode.INVALID_RECORD,
            EvidenceAssessment.INVALID,
            "approval attestation failed trusted verification",
        )
    return None


def transition_lifecycle(
    current: EvidenceLifecycle,
    target: EvidenceLifecycle,
    *,
    source_complete: bool = False,
    dual_approval: ApprovalSnapshotV1 | None = None,
    supported_policy_versions: tuple[str, ...] = (),
    authorities: tuple[AuthorityGrantV1, ...] = (),
    now_utc: datetime | None = None,
    approval_verifier: Callable[[ApprovalSnapshotV1], bool] | None = None,
    actor_id: str = "",
    actor_role: ApprovalRole | None = None,
    scope_fingerprint: str = "",
    reason_ref: str = "",
    expiration_at_utc: datetime | None = None,
    record_valid_until_utc: datetime | None = None,
    replacement_approval: ApprovalSnapshotV1 | None = None,
) -> EvidenceLifecycle:
    """Validate lifecycle transition; approval is never a direct mutable flag."""
    allowed = {
        EvidenceLifecycle.DECLARED: {
            EvidenceLifecycle.PENDING_APPROVAL,
            EvidenceLifecycle.REJECTED,
        },
        EvidenceLifecycle.PENDING_APPROVAL: {
            EvidenceLifecycle.APPROVED,
            EvidenceLifecycle.REJECTED,
        },
        EvidenceLifecycle.APPROVED: {
            EvidenceLifecycle.EXPIRED,
            EvidenceLifecycle.REVOKED,
            EvidenceLifecycle.SUPERSEDED,
        },
        EvidenceLifecycle.REJECTED: set(),
        EvidenceLifecycle.EXPIRED: set(),
        EvidenceLifecycle.REVOKED: set(),
        EvidenceLifecycle.SUPERSEDED: set(),
    }
    if target not in allowed[current]:
        raise ValueError(f"lifecycle transition {current.value}->{target.value} is not permitted")
    if target is EvidenceLifecycle.PENDING_APPROVAL and not source_complete:
        raise ValueError("complete source evidence is required before approval review")
    if target is EvidenceLifecycle.APPROVED:
        if dual_approval is None or dual_approval.lifecycle is not EvidenceLifecycle.APPROVED:
            raise ValueError("approved transition requires an immutable dual-approval snapshot")
        if dual_approval.evidence_owner_id == dual_approval.policy_approver_id:
            raise ValueError("approval identities must be distinct")
        if dual_approval.policy_version not in supported_policy_versions:
            raise ValueError("approval references an unsupported policy version")
        if not source_complete:
            raise ValueError("complete evidence is required for approval")
        if (
            now_utc is None
            or approval_verifier is None
            or not _approval_signature_valid(approval_verifier, dual_approval)
        ):
            raise ValueError("approval trust verification is required")
        _validate_interval(now_utc, now_utc, allow_empty=True)
        if not dual_approval.effective_from_utc <= now_utc < dual_approval.effective_until_utc:
            raise ValueError("approval is outside its effective interval")
        for principal_id, role in (
            (dual_approval.evidence_owner_id, ApprovalRole.EVIDENCE_OWNER),
            (dual_approval.policy_approver_id, ApprovalRole.POLICY_APPROVER),
        ):
            grant = next((item for item in authorities if item.principal_id == principal_id), None)
            if (
                grant is None
                or role not in grant.roles
                or dual_approval.scope_fingerprint not in grant.scope_ids
                or not (grant.valid_from_utc <= now_utc < grant.valid_until_utc)
                or grant.registry_revision != dual_approval.authority_registry_revision
            ):
                raise ValueError("approval roles lack applicable trusted authority grants")
    elif target is EvidenceLifecycle.EXPIRED:
        if now_utc is None or expiration_at_utc is None or record_valid_until_utc is None:
            raise ValueError("expiry transition requires current time and expiry timestamp")
        _validate_interval(now_utc, now_utc, allow_empty=True)
        _validate_interval(expiration_at_utc, expiration_at_utc, allow_empty=True)
        _validate_interval(record_valid_until_utc, record_valid_until_utc, allow_empty=True)
        if expiration_at_utc != record_valid_until_utc or now_utc < record_valid_until_utc:
            raise ValueError("evidence expiry must match the record validity end and have elapsed")
    elif target in {
        EvidenceLifecycle.REJECTED,
        EvidenceLifecycle.REVOKED,
        EvidenceLifecycle.SUPERSEDED,
    }:
        if now_utc is None or not actor_id.strip() or actor_role is None or not reason_ref.strip():
            raise ValueError(
                "review transition requires authenticated actor, role, time and reason"
            )
        _validate_interval(now_utc, now_utc, allow_empty=True)
        grant = next((item for item in authorities if item.principal_id == actor_id), None)
        if (
            grant is None
            or actor_role not in {ApprovalRole.EVIDENCE_OWNER, ApprovalRole.POLICY_APPROVER}
            or actor_role not in grant.roles
            or scope_fingerprint not in grant.scope_ids
            or not grant.valid_from_utc <= now_utc < grant.valid_until_utc
        ):
            raise ValueError("transition actor lacks an applicable trusted reviewer grant")
        if target is EvidenceLifecycle.SUPERSEDED and (
            replacement_approval is None
            or replacement_approval.lifecycle is not EvidenceLifecycle.APPROVED
            or replacement_approval.scope_fingerprint != scope_fingerprint
            or approval_verifier is None
            or approval_verifier is None
            or not _approval_signature_valid(approval_verifier, replacement_approval)
            or now_utc < replacement_approval.effective_from_utc
            or now_utc >= replacement_approval.effective_until_utc
        ):
            raise ValueError("supersession requires a replacement approved for the same scope")
    return target


def _session_energy_matches(session: object, energy: ExactRatioV1, *, battery: bool) -> bool:
    result = session.result  # type: ignore[attr-defined]
    value = result.battery_stored_energy_kwh if battery else result.station_delivered_energy_kwh
    if not math.isfinite(value) or value < 0:
        raise ValueError("simulator energy must be finite and nonnegative")
    # Simulator binary64 values are interpreted through a named decimal policy.
    return energy == ExactRatioV1.from_decimal(Decimal(repr(value)))


def assess_g_preflight(
    candidates: tuple[ChargingCandidatePattern, ...],
    manifests: tuple[CandidateEvidenceManifestV1, ...],
    registry: EvidenceRegistrySnapshotV1,
    registry_verifier: Callable[[EvidenceRegistrySnapshotV1], bool],
    trusted_current_registry_revision: str,
    approval_verifier: Callable[[ApprovalSnapshotV1], bool],
    conversion_applicability_verifier: Callable[
        [ConversionApprovalV1, ChargingCandidateSession], bool
    ],
    *,
    boundary_id: str,
    now_utc: datetime,
    required_policy_version: str,
) -> GPreflightResult:
    """Assess all selectable candidates; never filters or computes G coefficients."""
    _validate_interval(now_utc, now_utc, allow_empty=True)
    if not boundary_id.strip():
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.INVALID_RECORD,
            EvidenceAssessment.INVALID,
            "",
            "",
            "requested comparison boundary is empty",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    if not required_policy_version.strip():
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.INVALID_RECORD,
            EvidenceAssessment.INVALID,
            "",
            "",
            "required evidence policy version is empty",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    try:
        registry_verified = registry_verifier(registry)
    except Exception:
        registry_verified = False
    if not registry_verified or registry.content_digest != evidence_registry_snapshot_digest(
        registry
    ):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.UNTRUSTED_REGISTRY,
            EvidenceAssessment.INVALID,
            "",
            "",
            "evidence registry snapshot failed digest or trusted attestation verification",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    if registry.registry_revision != trusted_current_registry_revision or not (
        registry.valid_from_utc <= now_utc < registry.valid_until_utc
    ):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.STALE_REGISTRY,
            EvidenceAssessment.INCOMPATIBLE,
            "",
            "",
            "registry snapshot is stale or outside its validity interval",
        )
        return GPreflightResult(EvidenceAssessment.INCOMPATIBLE, boundary_id, (), (diagnostic,))
    sources = registry.sources
    conversions = registry.conversions
    authorities = registry.authorities
    issuers = registry.issuers
    diagnostics: list[EvidenceDiagnostic] = []
    per_candidate: list[CandidateEvidenceAssessment] = []
    manifests_by_id = {item.candidate_id: item for item in manifests}
    sources_by_id = {item.source_id: item for item in sources}
    conversions_by_id = {item.conversion_id: item for item in conversions}
    issuers_by_id = {item.issuer_id: item for item in issuers}
    if (
        len(manifests_by_id) != len(manifests)
        or len(sources_by_id) != len(sources)
        or len(conversions_by_id) != len(conversions)
        or len(issuers_by_id) != len(issuers)
    ):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.INVALID_RECORD,
            EvidenceAssessment.INVALID,
            "",
            "",
            "duplicate registry identity",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    if any(grant.registry_revision != registry.registry_revision for grant in authorities) or any(
        issuer.registry_revision != registry.registry_revision for issuer in issuers
    ):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.STALE_REGISTRY,
            EvidenceAssessment.INCOMPATIBLE,
            "",
            "",
            "authority and issuer grants do not match the current registry snapshot revision",
        )
        return GPreflightResult(EvidenceAssessment.INCOMPATIBLE, boundary_id, (), (diagnostic,))
    candidate_ids = tuple(item.pattern_id for item in candidates)
    if not candidates:
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.MISSING_SOURCE,
            EvidenceAssessment.MISSING,
            "",
            "",
            "candidate library is empty",
        )
        return GPreflightResult(EvidenceAssessment.MISSING, boundary_id, (), (diagnostic,))
    if len(set(candidate_ids)) != len(candidate_ids):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.CANDIDATE_MISMATCH,
            EvidenceAssessment.INVALID,
            "",
            "",
            "candidate library contains duplicate identity",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    if set(manifests_by_id) != set(candidate_ids):
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.CANDIDATE_MISMATCH,
            EvidenceAssessment.INVALID,
            "",
            "",
            "manifest roster does not exactly match candidate library",
        )
        return GPreflightResult(EvidenceAssessment.INVALID, boundary_id, (), (diagnostic,))
    model_contracts = {
        (item.simulator_model_id, item.simulator_model_version, item.policy_version)
        for item in manifests
    }
    if len(model_contracts) != 1 or next(iter(model_contracts))[2] != required_policy_version:
        diagnostic = EvidenceDiagnostic(
            EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY,
            EvidenceAssessment.INCOMPATIBLE,
            "",
            "",
            "candidate library mixes simulator model or evidence policy contracts",
        )
        return GPreflightResult(EvidenceAssessment.INCOMPATIBLE, boundary_id, (), (diagnostic,))
    for candidate in sorted(candidates, key=lambda item: item.pattern_id.encode("utf-8")):
        candidate_diags: list[EvidenceDiagnostic] = []
        manifest = manifests_by_id.get(candidate.pattern_id)
        if manifest is None:
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.MISSING_SOURCE,
                    EvidenceAssessment.MISSING,
                    candidate.pattern_id,
                    "",
                    "candidate evidence manifest is absent",
                )
            )
            per_candidate.append(
                CandidateEvidenceAssessment(
                    candidate.pattern_id, EvidenceAssessment.MISSING, None, tuple(candidate_diags)
                )
            )
            diagnostics.extend(candidate_diags)
            continue
        if manifest.source_registry_revision != registry.registry_revision:
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.STALE_REGISTRY,
                    EvidenceAssessment.INCOMPATIBLE,
                    candidate.pattern_id,
                    "",
                    "candidate manifest references another evidence registry revision",
                )
            )
        if (
            manifest.fingerprint_version != EVIDENCE_IDENTITY_VERSION
            or manifest.fingerprint_algorithm != EVIDENCE_FINGERPRINT_ALGORITHM
        ):
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.INVALID_RECORD,
                    EvidenceAssessment.INVALID,
                    candidate.pattern_id,
                    "",
                    "unsupported evidence identity or fingerprint algorithm version",
                )
            )
        try:
            expected_fingerprint = candidate_evidence_fingerprint(candidate, manifest)
        except (TypeError, ValueError) as exc:
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.INVALID_RECORD,
                    EvidenceAssessment.INVALID,
                    candidate.pattern_id,
                    "",
                    str(exc),
                )
            )
            expected_fingerprint = ""
        if not expected_fingerprint or manifest.fingerprint != expected_fingerprint:
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.STALE_FINGERPRINT,
                    EvidenceAssessment.INVALID,
                    candidate.pattern_id,
                    "",
                    "manifest fingerprint does not match current candidate and evidence",
                )
            )
        manifest_sessions = {item.candidate_session_id: item for item in manifest.sessions}
        if set(manifest_sessions) != {item.candidate_session_id for item in candidate.sessions}:
            candidate_diags.append(
                EvidenceDiagnostic(
                    EvidenceDiagnosticCode.CANDIDATE_MISMATCH,
                    EvidenceAssessment.INVALID,
                    candidate.pattern_id,
                    "",
                    "manifest session roster differs from candidate",
                )
            )
        for candidate_session in candidate.sessions:
            evidence = manifest_sessions.get(candidate_session.candidate_session_id)
            if evidence is None:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.MISSING_SOURCE,
                        EvidenceAssessment.MISSING,
                        candidate.pattern_id,
                        candidate_session.candidate_session_id,
                        "session evidence is absent",
                    )
                )
                continue
            if (
                evidence.session_start_utc != candidate_session.start
                or evidence.session_end_utc != candidate_session.end
                or evidence.opportunity_id != candidate_session.opportunity_id
                or evidence.simulator_result_digest != simulator_result_digest(candidate_session)
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.CANDIDATE_MISMATCH,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        candidate_session.candidate_session_id,
                        "session interval, opportunity, or simulator result differs",
                    )
                )
                continue
            if evidence.path_id != candidate_energy_path_id(candidate_session):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        candidate_session.candidate_session_id,
                        "manifest charging path does not match candidate station and connector",
                    )
                )
                continue
            if candidate_session.start == candidate_session.end:
                if evidence.energy.numerator != 0:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCONSISTENT_ACCOUNTING,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "zero-duration session must have zero energy",
                        )
                    )
                continue
            source = sources_by_id.get(evidence.source_id)
            if source is None:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.MISSING_SOURCE,
                        EvidenceAssessment.MISSING,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "energy evidence source is absent",
                    )
                )
                continue
            if source.revision != evidence.source_revision:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.STALE_APPROVAL,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source revision differs from manifest",
                    )
                )
                continue
            if evidence.source_snapshot_digest != evidence_source_digest(source):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.STALE_FINGERPRINT,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source record differs from fingerprint-bound snapshot",
                    )
                )
                continue
            if (
                source.approval is None
                or evidence.source_approval_digest != approval_snapshot_digest(source.approval)
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.STALE_APPROVAL,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source approval differs from fingerprint-bound snapshot",
                    )
                )
                continue
            if source.approval.scope_fingerprint != _digest(source.scope):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INVALID_RECORD,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source approval scope fingerprint does not match source scope",
                    )
                )
                continue
            if source.lifecycle is not EvidenceLifecycle.APPROVED:
                code = {
                    EvidenceLifecycle.EXPIRED: EvidenceDiagnosticCode.EXPIRED_APPROVAL,
                    EvidenceLifecycle.REVOKED: EvidenceDiagnosticCode.REVOKED_APPROVAL,
                    EvidenceLifecycle.SUPERSEDED: EvidenceDiagnosticCode.SUPERSEDED_APPROVAL,
                }.get(source.lifecycle, EvidenceDiagnosticCode.MISSING_APPROVAL)
                assessment = (
                    EvidenceAssessment.MISSING
                    if source.lifecycle
                    in {EvidenceLifecycle.DECLARED, EvidenceLifecycle.PENDING_APPROVAL}
                    else EvidenceAssessment.INCOMPATIBLE
                )
                candidate_diags.append(
                    EvidenceDiagnostic(
                        code,
                        assessment,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        f"source lifecycle is {source.lifecycle.value}",
                    )
                )
                continue
            if source.category is EvidenceCategory.METERED:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.METERED_PROSPECTIVE_VALUE,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "metered measurements cannot supply prospective candidate coefficients",
                    )
                )
                continue
            if source.category is not EvidenceCategory.VALIDATED_MODEL:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.MISSING_APPROVAL,
                        EvidenceAssessment.MISSING,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "operator-declared or unverified source is not G authority",
                    )
                )
                continue
            issuer = issuers_by_id.get(source.issuer_id)
            if issuer is None:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.MISSING_SOURCE,
                        EvidenceAssessment.MISSING,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source issuer is absent from trusted issuer registry",
                    )
                )
                continue
            if (
                source.category not in issuer.categories
                or source.boundary_id not in issuer.boundary_ids
                or issuer.registry_revision != manifest.source_registry_revision
                or not (issuer.valid_from_utc <= now_utc < issuer.valid_until_utc)
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.UNAUTHORIZED_APPROVAL,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "issuer grant does not authorize source category, boundary or registry revision",
                    )
                )
                continue
            if evidence.quantity is EnergyBoundary.GRID_INPUT and source.boundary_id != boundary_id:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "direct source boundary differs from requested comparison boundary",
                    )
                )
                continue
            if (
                source.model_id != manifest.simulator_model_id
                or source.model_version != manifest.simulator_model_version
                or source.model_version != candidate_session.result.model_version
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source model version does not match simulator result",
                    )
                )
                continue
            if (
                not source.valid_from_utc <= now_utc < source.valid_until_utc
                or not source.valid_from_utc <= candidate_session.start < source.valid_until_utc
                or candidate_session.end > source.valid_until_utc
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_INTERVAL,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source validity does not cover session interval",
                    )
                )
                continue
            if not source.scope.covers(
                station_id=candidate_session.station_id,
                connector_id=candidate_session.connector_id,
                vehicle_id=candidate_session.vehicle_id,
                path_id=evidence.path_id,
            ):
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source does not cover candidate equipment, vehicle and path",
                    )
                )
                continue
            if source.approval is None or source.approval.policy_version != required_policy_version:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.MISSING_APPROVAL,
                        EvidenceAssessment.MISSING,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source lacks a supported approval snapshot",
                    )
                )
                continue
            if source.approval.evidence_revision != source.revision:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.STALE_APPROVAL,
                        EvidenceAssessment.INVALID,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "source approval revision does not match source",
                    )
                )
                continue
            approval_issue = _approval_diagnostic(
                source.approval,
                expected_digest=evidence_source_digest(source),
                now_utc=now_utc,
                authorities=authorities,
                approval_verifier=approval_verifier,
                candidate_id=candidate.pattern_id,
                session_id=evidence.candidate_session_id,
            )
            if approval_issue is not None:
                candidate_diags.append(approval_issue)
                continue
            if evidence.quantity is EnergyBoundary.GRID_INPUT:
                if (
                    source.boundary is not EnergyBoundary.GRID_INPUT
                    or source.quantity is not EnergyBoundary.GRID_INPUT
                    or source.power_basis is not PowerBasis.GRID_INPUT
                    or source.boundary_id != boundary_id
                    or evidence.power_basis is not PowerBasis.GRID_INPUT
                    or candidate_session.power_basis is not PowerBasis.GRID_INPUT
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "direct GRID_INPUT evidence has incompatible source boundary or power basis",
                        )
                    )
                    continue
                try:
                    energy_matches = _session_energy_matches(
                        candidate_session, evidence.energy, battery=False
                    )
                except ValueError:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.OVERFLOW,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "station-input energy exceeds exact ratio safety bounds",
                        )
                    )
                    continue
                if not energy_matches or source.quantity is not EnergyBoundary.GRID_INPUT:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCONSISTENT_ACCOUNTING,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "GRID_INPUT energy does not match validated simulator station-input quantity",
                        )
                    )
                    continue
            elif evidence.quantity is EnergyBoundary.BATTERY_OUTPUT:
                conversion = conversions_by_id.get(evidence.conversion_id or "")
                if conversion is None:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.MISSING_CONVERSION,
                            EvidenceAssessment.MISSING,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "approved BATTERY_OUTPUT to GRID_INPUT conversion is absent",
                        )
                    )
                    continue
                if conversion.revision != evidence.conversion_revision:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.STALE_APPROVAL,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion revision differs from manifest",
                        )
                    )
                    continue
                if evidence.conversion_snapshot_digest != conversion_snapshot_digest(conversion):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.STALE_FINGERPRINT,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion record differs from fingerprint-bound snapshot",
                        )
                    )
                    continue
                if (
                    conversion.approval is None
                    or evidence.conversion_approval_digest
                    != approval_snapshot_digest(conversion.approval)
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.STALE_APPROVAL,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion approval differs from fingerprint-bound snapshot",
                        )
                    )
                    continue
                if conversion.approval.scope_fingerprint != _digest(conversion.scope):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INVALID_RECORD,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion approval scope fingerprint does not match conversion scope",
                        )
                    )
                    continue
                if conversion.kind is ConversionKind.CONDITION_DEPENDENT:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.UNSUPPORTED_CONVERSION,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "condition-dependent conversion is unsupported by scalar MVP",
                        )
                    )
                    continue
                if (
                    conversion.lifecycle is not EvidenceLifecycle.APPROVED
                    or conversion.approval is None
                ):
                    conversion_code = {
                        EvidenceLifecycle.EXPIRED: EvidenceDiagnosticCode.EXPIRED_APPROVAL,
                        EvidenceLifecycle.REVOKED: EvidenceDiagnosticCode.REVOKED_APPROVAL,
                        EvidenceLifecycle.SUPERSEDED: EvidenceDiagnosticCode.SUPERSEDED_APPROVAL,
                    }.get(conversion.lifecycle, EvidenceDiagnosticCode.MISSING_APPROVAL)
                    conversion_assessment = (
                        EvidenceAssessment.MISSING
                        if conversion.lifecycle
                        in {EvidenceLifecycle.DECLARED, EvidenceLifecycle.PENDING_APPROVAL}
                        else EvidenceAssessment.INCOMPATIBLE
                    )
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            conversion_code,
                            conversion_assessment,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            f"conversion lifecycle is {conversion.lifecycle.value}",
                        )
                    )
                    continue
                conversion_issuer = issuers_by_id.get(conversion.issuer_id)
                if (
                    conversion_issuer is None
                    or EvidenceCategory.VALIDATED_MODEL not in conversion_issuer.categories
                    or conversion.source_boundary_id not in conversion_issuer.boundary_ids
                    or conversion_issuer.registry_revision != manifest.source_registry_revision
                    or not (
                        conversion_issuer.valid_from_utc
                        <= now_utc
                        < conversion_issuer.valid_until_utc
                    )
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.UNAUTHORIZED_APPROVAL,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion issuer is not authorized for boundary and registry revision",
                        )
                    )
                    continue
                if (
                    conversion.policy_version != required_policy_version
                    or conversion.approval.policy_version != conversion.policy_version
                    or conversion.approval.evidence_revision != conversion.revision
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.STALE_APPROVAL,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion approval policy or revision is unsupported/mismatched",
                        )
                    )
                    continue
                if (
                    conversion.path_id != evidence.path_id
                    or conversion.scope != source.scope
                    or conversion.source_boundary_id != source.boundary_id
                    or conversion.target_boundary_id != boundary_id
                    or not (
                        conversion.valid_from_utc <= now_utc < conversion.valid_until_utc
                        and conversion.valid_from_utc <= candidate_session.start
                        and candidate_session.end <= conversion.valid_until_utc
                    )
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion path, scope or validity does not cover candidate",
                        )
                    )
                    continue
                conversion_issue = _approval_diagnostic(
                    conversion.approval,
                    expected_digest=conversion_snapshot_digest(conversion),
                    now_utc=now_utc,
                    authorities=authorities,
                    approval_verifier=approval_verifier,
                    candidate_id=candidate.pattern_id,
                    session_id=evidence.candidate_session_id,
                )
                if conversion_issue is not None:
                    candidate_diags.append(conversion_issue)
                    continue
                try:
                    conversion_applies = conversion_applicability_verifier(
                        conversion, candidate_session
                    )
                except Exception:
                    conversion_applies = False
                if not conversion_applies:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "trusted conversion validation did not verify physical support and operating envelope",
                        )
                    )
                    continue
                if (
                    evidence.power_basis is not PowerBasis.BATTERY_OUTPUT
                    or source.boundary is not EnergyBoundary.BATTERY_OUTPUT
                    or source.power_basis is not PowerBasis.BATTERY_OUTPUT
                    or candidate_session.power_basis is not PowerBasis.BATTERY_OUTPUT
                ):
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion source is not BATTERY_OUTPUT",
                        )
                    )
                    continue
                if conversion.evidence_source_id != source.source_id:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE,
                            EvidenceAssessment.INCOMPATIBLE,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "conversion source does not match battery-output evidence source",
                        )
                    )
                    continue
                try:
                    energy_matches = _session_energy_matches(
                        candidate_session, evidence.energy, battery=True
                    )
                except ValueError:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.OVERFLOW,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "battery-output energy exceeds exact ratio safety bounds",
                        )
                    )
                    continue
                if not energy_matches:
                    candidate_diags.append(
                        EvidenceDiagnostic(
                            EvidenceDiagnosticCode.INCONSISTENT_ACCOUNTING,
                            EvidenceAssessment.INVALID,
                            candidate.pattern_id,
                            evidence.candidate_session_id,
                            "battery-output evidence differs from simulator battery energy",
                        )
                    )
                    continue
            else:
                candidate_diags.append(
                    EvidenceDiagnostic(
                        EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY,
                        EvidenceAssessment.INCOMPATIBLE,
                        candidate.pattern_id,
                        evidence.candidate_session_id,
                        "energy quantity cannot supply G",
                    )
                )
        if candidate_diags:
            rank = {
                EvidenceAssessment.INVALID: 0,
                EvidenceAssessment.INCOMPATIBLE: 1,
                EvidenceAssessment.MISSING: 2,
                EvidenceAssessment.ELIGIBLE: 3,
            }
            assessment = min((item.assessment for item in candidate_diags), key=rank.__getitem__)
        else:
            assessment = EvidenceAssessment.ELIGIBLE
        candidate_diags.sort(
            key=lambda item: (item.code.value, item.session_id.encode("utf-8"), item.detail)
        )
        per_candidate.append(
            CandidateEvidenceAssessment(
                candidate.pattern_id, assessment, manifest.fingerprint, tuple(candidate_diags)
            )
        )
        diagnostics.extend(candidate_diags)
    diagnostics.sort(
        key=lambda item: (
            item.candidate_id.encode("utf-8"),
            item.session_id.encode("utf-8"),
            item.code.value,
            item.detail,
        )
    )
    overall = (
        EvidenceAssessment.ELIGIBLE
        if all(item.assessment is EvidenceAssessment.ELIGIBLE for item in per_candidate)
        else next(
            (
                status
                for status in (
                    EvidenceAssessment.INVALID,
                    EvidenceAssessment.INCOMPATIBLE,
                    EvidenceAssessment.MISSING,
                )
                if any(item.assessment is status for item in per_candidate)
            ),
            EvidenceAssessment.MISSING,
        )
    )
    return GPreflightResult(
        overall,
        boundary_id,
        tuple(per_candidate),
        tuple(diagnostics),
        registry_revision=registry.registry_revision,
        registry_digest=registry.content_digest,
        library_fingerprint=(
            candidate_library_evidence_fingerprint(candidates, manifests)
            if overall is EvidenceAssessment.ELIGIBLE
            else None
        ),
    )
