from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest
from app.charging import PowerBasis, generate_charging_candidate_patterns
from app.charging.evidence import (
    ApprovalRole,
    ApprovalSnapshotV1,
    AuthorityGrantV1,
    CandidateEvidenceManifestV1,
    CoefficientReadiness,
    ConversionApprovalV1,
    ConversionDirection,
    ConversionKind,
    EnergyBoundary,
    EnergyUnit,
    EvidenceAssessment,
    EvidenceCategory,
    EvidenceDiagnosticCode,
    EvidenceIssuerGrantV1,
    EvidenceLifecycle,
    EvidenceRegistrySnapshotV1,
    EvidenceScopeV1,
    EvidenceSourceV1,
    ExactRatioV1,
    SessionEvidenceV1,
    approval_snapshot_digest,
    assess_g_preflight,
    candidate_evidence_fingerprint,
    candidate_library_evidence_fingerprint,
    conversion_snapshot_digest,
    evidence_registry_content_digest,
    evidence_source_digest,
    seal_candidate_manifest,
    simulator_result_digest,
    transition_lifecycle,
)

from tests.energy.test_charging_candidates import _request

START = datetime(2025, 1, 1, 8, tzinfo=UTC)
END = START + timedelta(hours=1)
NOW = START - timedelta(days=1)
PATH_ID = "charging-path-v1-071e0c3eb2c406e98686e8e393c05e44eb723ff2524cf68a5f4d4ae2d4be66c8"
SCOPE = EvidenceScopeV1(("station-1",), ("connector-1",), ("vehicle-1",), (PATH_ID,))
POLICY = "grid-evidence-policy-v1"
REGISTRY = "test-source-registry-v1"


def _sha(label: str) -> str:
    from hashlib import sha256

    return sha256(label.encode()).hexdigest()


def _candidate(power_basis: PowerBasis = PowerBasis.GRID_INPUT):
    request = _request()
    generated = generate_charging_candidate_patterns(request)
    assert generated.patterns
    candidate = generated.patterns[0]
    if power_basis is PowerBasis.BATTERY_OUTPUT:
        candidate = replace(
            candidate,
            sessions=tuple(
                replace(session, power_basis=power_basis) for session in candidate.sessions
            ),
        )
    return candidate


def _approved(
    identity: str,
    digest: str,
    revision: str = "rev-1",
    lifecycle: EvidenceLifecycle = EvidenceLifecycle.APPROVED,
) -> ApprovalSnapshotV1:
    return ApprovalSnapshotV1(
        approval_id=f"test-approval-{identity}",
        evidence_digest=digest,
        evidence_revision=revision,
        evidence_owner_id="principal-owner",
        policy_approver_id="principal-policy",
        authority_registry_revision=REGISTRY,
        policy_version=POLICY,
        scope_fingerprint=_scope_digest(),
        effective_from_utc=NOW,
        effective_until_utc=END + timedelta(days=10),
        lifecycle=lifecycle,
        audit_attestation=f"test-attestation-{identity}",
    )


def _scope_digest() -> str:
    from app.charging.evidence import _digest

    return _digest(SCOPE)


def _authority() -> tuple[AuthorityGrantV1, ...]:
    return (
        AuthorityGrantV1(
            "principal-owner",
            (ApprovalRole.EVIDENCE_OWNER,),
            (_scope_digest(),),
            NOW,
            END + timedelta(days=10),
            REGISTRY,
        ),
        AuthorityGrantV1(
            "principal-policy",
            (ApprovalRole.POLICY_APPROVER,),
            (_scope_digest(),),
            NOW,
            END + timedelta(days=10),
            REGISTRY,
        ),
    )


def _issuers():
    return (
        EvidenceIssuerGrantV1(
            "test-only-issuer",
            (EvidenceCategory.VALIDATED_MODEL,),
            ("battery-boundary-v1", "grid-boundary-v1"),
            NOW,
            END + timedelta(days=10),
            "test-source-registry-v1",
        ),
    )


def _direct_evidence(
    candidate,
    *,
    category: EvidenceCategory = EvidenceCategory.VALIDATED_MODEL,
    lifecycle: EvidenceLifecycle = EvidenceLifecycle.APPROVED,
):
    session = candidate.sessions[0]
    # Synthetic test source explicitly exercises the contract; it is not a project approval.
    source = EvidenceSourceV1(
        source_id="test-model-source",
        revision="rev-1",
        category=category,
        issuer_id="test-only-issuer",
        boundary=EnergyBoundary.GRID_INPUT,
        boundary_id="grid-boundary-v1",
        quantity=EnergyBoundary.GRID_INPUT,
        unit=EnergyUnit.KWH,
        power_basis=PowerBasis.GRID_INPUT,
        model_id="synthetic-model",
        model_version=session.result.model_version,
        scope=SCOPE,
        valid_from_utc=START - timedelta(days=1),
        valid_until_utc=END + timedelta(days=1),
        provenance_ref="test-only-artifact",
        supporting_evidence_digest=_sha("source-artifact"),
        lifecycle=lifecycle,
    )
    source = replace(
        source, approval=_approved("source", evidence_source_digest(source), lifecycle=lifecycle)
    )
    evidence = SessionEvidenceV1(
        candidate_session_id=session.candidate_session_id,
        simulator_result_digest=simulator_result_digest(session),
        session_start_utc=session.start,
        session_end_utc=session.end,
        opportunity_id=session.opportunity_id,
        path_id=PATH_ID,
        quantity=EnergyBoundary.GRID_INPUT,
        energy=ExactRatioV1.from_decimal(Decimal(str(session.result.station_delivered_energy_kwh))),
        unit=EnergyUnit.KWH,
        power_basis=PowerBasis.GRID_INPUT,
        source_id=source.source_id,
        source_revision=source.revision,
        source_snapshot_digest=evidence_source_digest(source),
        source_approval_digest=approval_snapshot_digest(source.approval),
    )
    manifest = CandidateEvidenceManifestV1(
        candidate_id=candidate.pattern_id,
        candidate_identity_version="legacy-candidate-reference-v1",
        simulator_model_id="synthetic-model",
        simulator_model_version=session.result.model_version,
        policy_version=POLICY,
        source_registry_revision="test-source-registry-v1",
        sessions=(evidence,),
    )
    return source, seal_candidate_manifest(candidate, manifest)


def _battery_evidence(
    candidate,
    kind: ConversionKind = ConversionKind.SCALAR,
    conversion_issuer: str = "test-only-issuer",
):
    session = candidate.sessions[0]
    source = EvidenceSourceV1(
        source_id="test-battery-model-source",
        revision="rev-1",
        category=EvidenceCategory.VALIDATED_MODEL,
        issuer_id="test-only-issuer",
        boundary=EnergyBoundary.BATTERY_OUTPUT,
        boundary_id="battery-boundary-v1",
        quantity=EnergyBoundary.BATTERY_OUTPUT,
        unit=EnergyUnit.KWH,
        power_basis=PowerBasis.BATTERY_OUTPUT,
        model_id="synthetic-battery-model",
        model_version=session.result.model_version,
        scope=SCOPE,
        valid_from_utc=START - timedelta(days=1),
        valid_until_utc=END + timedelta(days=1),
        provenance_ref="test-only-battery-artifact",
        supporting_evidence_digest=_sha("battery-source"),
        lifecycle=EvidenceLifecycle.APPROVED,
    )
    source = replace(source, approval=_approved("battery-source", evidence_source_digest(source)))
    conversion = ConversionApprovalV1(
        conversion_id="test-conversion",
        revision="conv-rev-1",
        kind=kind,
        source_boundary=EnergyBoundary.BATTERY_OUTPUT,
        target_boundary=EnergyBoundary.GRID_INPUT,
        source_boundary_id="battery-boundary-v1",
        target_boundary_id="grid-boundary-v1",
        direction=ConversionDirection.BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY,
        efficiency=ExactRatioV1(9, 10) if kind is ConversionKind.SCALAR else None,
        evidence_source_id=source.source_id,
        evidence_digest=_sha("conversion-supporting-evidence"),
        issuer_id=conversion_issuer,
        scope=SCOPE,
        path_id=PATH_ID,
        operating_envelope_ref="synthetic-envelope-v1",
        valid_from_utc=START - timedelta(days=1),
        valid_until_utc=END + timedelta(days=1),
        policy_version=POLICY,
        lifecycle=EvidenceLifecycle.APPROVED,
        approval=None,
    )
    conversion = replace(
        conversion,
        approval=_approved(
            "conversion",
            conversion_snapshot_digest(conversion),
            "conv-rev-1",
        ),
    )
    evidence = SessionEvidenceV1(
        candidate_session_id=session.candidate_session_id,
        simulator_result_digest=simulator_result_digest(session),
        session_start_utc=session.start,
        session_end_utc=session.end,
        opportunity_id=session.opportunity_id,
        path_id=PATH_ID,
        quantity=EnergyBoundary.BATTERY_OUTPUT,
        energy=ExactRatioV1.from_decimal(Decimal(str(session.result.battery_stored_energy_kwh))),
        unit=EnergyUnit.KWH,
        power_basis=PowerBasis.BATTERY_OUTPUT,
        source_id=source.source_id,
        source_revision=source.revision,
        source_snapshot_digest=evidence_source_digest(source),
        source_approval_digest=approval_snapshot_digest(source.approval),
        conversion_id=conversion.conversion_id,
        conversion_revision=conversion.revision,
        conversion_snapshot_digest=conversion_snapshot_digest(conversion),
        conversion_approval_digest=approval_snapshot_digest(conversion.approval),
    )
    manifest = CandidateEvidenceManifestV1(
        candidate_id=candidate.pattern_id,
        candidate_identity_version="legacy-candidate-reference-v1",
        simulator_model_id="synthetic-battery-model",
        simulator_model_version=session.result.model_version,
        policy_version=POLICY,
        source_registry_revision="test-source-registry-v1",
        sessions=(evidence,),
    )
    return source, conversion, seal_candidate_manifest(candidate, manifest)


def _registry(sources, conversions=()):
    source_items = tuple(sorted(sources, key=lambda item: item.source_id.encode("utf-8")))
    conversion_items = tuple(
        sorted(conversions, key=lambda item: item.conversion_id.encode("utf-8"))
    )
    authority_items = tuple(
        sorted(_authority(), key=lambda item: item.principal_id.encode("utf-8"))
    )
    issuer_items = tuple(sorted(_issuers(), key=lambda item: item.issuer_id.encode("utf-8")))
    valid_until = END + timedelta(days=10)
    digest = evidence_registry_content_digest(
        "test-source-registry-v1",
        NOW,
        valid_until,
        source_items,
        conversion_items,
        authority_items,
        issuer_items,
    )
    return EvidenceRegistrySnapshotV1(
        "test-source-registry-v1",
        NOW,
        valid_until,
        source_items,
        conversion_items,
        authority_items,
        issuer_items,
        digest,
        "test-registry-attestation-v1",
    )


def _assess(
    candidates,
    manifests,
    sources,
    conversions=(),
    *,
    approval_verifier=lambda approval: True,
    conversion_applicability_verifier=lambda conversion, session: True,
    registry=None,
    current_revision="test-source-registry-v1",
):
    active_registry = registry or _registry(sources, conversions)
    return assess_g_preflight(
        candidates,
        manifests,
        active_registry,
        lambda item: item.registry_attestation.startswith("test-registry-attestation-"),
        current_revision,
        approval_verifier,
        conversion_applicability_verifier,
        boundary_id="grid-boundary-v1",
        now_utc=START,
        required_policy_version=POLICY,
    )


def _preflight(candidate, source, manifest, **kwargs):
    conversions = kwargs.get("conversions", ())
    return _assess(
        (candidate,),
        (manifest,),
        (source,),
        conversions,
        approval_verifier=lambda approval: approval.audit_attestation.startswith(
            "test-attestation-"
        ),
    )


def test_direct_grid_input_is_eligible_only_with_bound_approved_evidence() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    result = _preflight(candidate, source, manifest)
    assert result.assessment is EvidenceAssessment.ELIGIBLE
    assert result.coefficient_readiness is CoefficientReadiness.NOT_EVALUATED
    assert result.library_fingerprint == candidate_library_evidence_fingerprint(
        (candidate,), (manifest,)
    )
    assert not result.diagnostics


def test_approved_scalar_battery_conversion_is_eligible_without_reconstructing_g() -> None:
    candidate = _candidate(PowerBasis.BATTERY_OUTPUT)
    source, conversion, manifest = _battery_evidence(candidate)
    result = _preflight(candidate, source, manifest, conversions=(conversion,))
    assert result.assessment is EvidenceAssessment.ELIGIBLE
    assert not result.diagnostics


def test_conversion_requires_trusted_operating_envelope_applicability() -> None:
    candidate = _candidate(PowerBasis.BATTERY_OUTPUT)
    source, conversion, manifest = _battery_evidence(candidate)
    result = _assess(
        (candidate,),
        (manifest,),
        (source,),
        (conversion,),
        conversion_applicability_verifier=lambda approved_conversion, session: False,
    )
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[-1].code is EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE
    failed_verifier = _assess(
        (candidate,),
        (manifest,),
        (source,),
        (conversion,),
        conversion_applicability_verifier=lambda approved_conversion, session: (
            _ for _ in ()
        ).throw(RuntimeError("unavailable")),
    )
    assert failed_verifier.assessment is EvidenceAssessment.INCOMPATIBLE


def test_conversion_issuer_must_be_in_current_trusted_registry() -> None:
    candidate = _candidate(PowerBasis.BATTERY_OUTPUT)
    source, conversion, manifest = _battery_evidence(
        candidate, conversion_issuer="unregistered-conversion-issuer"
    )
    result = _preflight(candidate, source, manifest, conversions=(conversion,))
    assert result.assessment is EvidenceAssessment.INVALID
    assert result.diagnostics[-1].code is EvidenceDiagnosticCode.UNAUTHORIZED_APPROVAL


def test_condition_dependent_conversion_is_incompatible_with_scalar_mvp() -> None:
    candidate = _candidate(PowerBasis.BATTERY_OUTPUT)
    source, conversion, manifest = _battery_evidence(candidate, ConversionKind.CONDITION_DEPENDENT)
    result = _preflight(candidate, source, manifest, conversions=(conversion,))
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.UNSUPPORTED_CONVERSION


def test_battery_conversion_cannot_be_replayed_on_grid_basis_candidate() -> None:
    battery_candidate = _candidate(PowerBasis.BATTERY_OUTPUT)
    source, conversion, manifest = _battery_evidence(battery_candidate)
    grid_candidate = _candidate(PowerBasis.GRID_INPUT)
    session_evidence = replace(
        manifest.sessions[0],
        simulator_result_digest=simulator_result_digest(grid_candidate.sessions[0]),
    )
    rebound = seal_candidate_manifest(
        grid_candidate, replace(manifest, sessions=(session_evidence,), fingerprint="")
    )
    result = _preflight(grid_candidate, source, rebound, conversions=(conversion,))
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY in {
        item.code for item in result.diagnostics
    }


def test_unapproved_manifest_path_cannot_define_candidate_path() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    session_evidence = replace(manifest.sessions[0], path_id="claimed-other-path")
    changed_manifest = replace(manifest, sessions=(session_evidence,), fingerprint="")
    changed_manifest = seal_candidate_manifest(candidate, changed_manifest)
    result = _preflight(candidate, source, changed_manifest)
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.INCOMPATIBLE_SCOPE


def test_mutated_candidate_and_stale_fingerprint_are_rejected() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    mutated = replace(candidate, provenance=replace(candidate.provenance, source="mutated"))
    result = _preflight(mutated, source, manifest)
    assert result.assessment is EvidenceAssessment.INVALID
    assert EvidenceDiagnosticCode.STALE_FINGERPRINT in {item.code for item in result.diagnostics}
    assert candidate_evidence_fingerprint(mutated, manifest) != manifest.fingerprint


def test_candidate_and_session_substitution_fail_closed() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    other = replace(candidate, pattern_id="pattern-other")
    result = _assess((candidate, other), (manifest,), (source,))
    assert result.assessment is EvidenceAssessment.INVALID
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.CANDIDATE_MISMATCH
    changed_session = replace(candidate.sessions[0], candidate_session_id="session-other")
    changed = replace(candidate, sessions=(changed_session,))
    check = _preflight(changed, source, manifest)
    assert check.assessment is EvidenceAssessment.INVALID


def test_unapproved_and_metered_records_never_supply_prospective_g() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    unapproved = replace(source, lifecycle=EvidenceLifecycle.DECLARED, approval=None)
    result = _preflight(candidate, unapproved, manifest)
    assert result.assessment is EvidenceAssessment.INVALID
    metered, metered_manifest = _direct_evidence(candidate, category=EvidenceCategory.METERED)
    result = _preflight(candidate, metered, metered_manifest)
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.METERED_PROSPECTIVE_VALUE


def test_pending_expired_and_revoked_evidence_have_explicit_classifications() -> None:
    candidate = _candidate()
    pending, pending_manifest = _direct_evidence(
        candidate, lifecycle=EvidenceLifecycle.PENDING_APPROVAL
    )
    result = _preflight(candidate, pending, pending_manifest)
    assert result.assessment is EvidenceAssessment.MISSING
    expired, expired_manifest = _direct_evidence(candidate, lifecycle=EvidenceLifecycle.EXPIRED)
    result = _preflight(candidate, expired, expired_manifest)
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.EXPIRED_APPROVAL
    revoked, revoked_manifest = _direct_evidence(candidate, lifecycle=EvidenceLifecycle.REVOKED)
    result = _preflight(candidate, revoked, revoked_manifest)
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.REVOKED_APPROVAL


def test_unverified_approval_attestation_is_invalid() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    result = _assess((candidate,), (manifest,), (source,), approval_verifier=lambda approval: False)
    assert result.assessment is EvidenceAssessment.INVALID
    assert result.diagnostics[-1].code is EvidenceDiagnosticCode.INVALID_RECORD
    raised = _assess(
        (candidate,),
        (manifest,),
        (source,),
        approval_verifier=lambda approval: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )
    assert raised.assessment is EvidenceAssessment.INVALID


def test_registry_snapshot_signature_and_current_revision_fail_closed() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    registry = _registry((source,))
    forged = replace(registry, registry_attestation="untrusted")
    result = _assess((candidate,), (manifest,), (source,), registry=forged)
    assert result.assessment is EvidenceAssessment.INVALID
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.UNTRUSTED_REGISTRY
    stale = _assess(
        (candidate,), (manifest,), (source,), registry=registry, current_revision="newer-revision"
    )
    assert stale.assessment is EvidenceAssessment.INCOMPATIBLE
    assert stale.diagnostics[0].code is EvidenceDiagnosticCode.STALE_REGISTRY


def test_scope_or_model_policy_mismatch_rejects_entire_library() -> None:
    candidate = _candidate()
    other = replace(candidate, pattern_id="pattern-second")
    source, manifest = _direct_evidence(candidate)
    other_manifest = replace(
        manifest, candidate_id=other.pattern_id, policy_version="other-policy", fingerprint=""
    )
    other_manifest = seal_candidate_manifest(other, other_manifest)
    result = _assess((candidate, other), (manifest, other_manifest), (source,))
    assert result.assessment is EvidenceAssessment.INCOMPATIBLE
    assert result.diagnostics[0].code is EvidenceDiagnosticCode.INCOMPATIBLE_BOUNDARY


def test_authority_requires_distinct_current_roles_and_approved_policy() -> None:
    with pytest.raises(ValueError, match="different principals"):
        replace(
            _approved("same", _sha("evidence")), evidence_owner_id="one", policy_approver_id="one"
        )
    with pytest.raises(ValueError, match="unsupported policy"):
        transition_lifecycle(
            EvidenceLifecycle.PENDING_APPROVAL,
            EvidenceLifecycle.APPROVED,
            dual_approval=_approved("transition", _sha("evidence")),
            supported_policy_versions=("other-policy",),
        )
    with pytest.raises(ValueError, match="not permitted"):
        transition_lifecycle(EvidenceLifecycle.APPROVED, EvidenceLifecycle.DECLARED)
    with pytest.raises(ValueError, match="authenticated actor"):
        transition_lifecycle(EvidenceLifecycle.PENDING_APPROVAL, EvidenceLifecycle.REJECTED)
    with pytest.raises(ValueError, match="expiry must match"):
        transition_lifecycle(
            EvidenceLifecycle.APPROVED,
            EvidenceLifecycle.EXPIRED,
            now_utc=START,
            expiration_at_utc=END,
            record_valid_until_utc=END,
        )
    assert (
        transition_lifecycle(
            EvidenceLifecycle.PENDING_APPROVAL,
            EvidenceLifecycle.APPROVED,
            source_complete=True,
            dual_approval=_approved("valid-transition", _sha("approved-evidence")),
            supported_policy_versions=(POLICY,),
            authorities=_authority(),
            now_utc=START,
            approval_verifier=lambda approval: True,
        )
        is EvidenceLifecycle.APPROVED
    )
    with pytest.raises(ValueError, match="trust verification"):
        transition_lifecycle(
            EvidenceLifecycle.PENDING_APPROVAL,
            EvidenceLifecycle.APPROVED,
            source_complete=True,
            dual_approval=_approved("raising-transition", _sha("approved-evidence")),
            supported_policy_versions=(POLICY,),
            authorities=_authority(),
            now_utc=START,
            approval_verifier=lambda approval: (_ for _ in ()).throw(RuntimeError("unavailable")),
        )


def test_exact_ratios_and_scalar_efficiency_bounds() -> None:
    assert ExactRatioV1.from_decimal(Decimal("0.125")) == ExactRatioV1(1, 8)
    assert ExactRatioV1(1, 3).as_fraction() == Fraction(1, 3)
    assert ExactRatioV1.from_decimal("1.25").as_fraction().numerator == 5
    assert ExactRatioV1.from_decimal("1.25").as_fraction().denominator == 4
    with pytest.raises(ValueError, match="finite"):
        ExactRatioV1.from_decimal("NaN")
    with pytest.raises(ValueError, match="0 < eta"):
        ConversionApprovalV1(
            conversion_id="c",
            revision="v1",
            kind=ConversionKind.SCALAR,
            source_boundary=EnergyBoundary.BATTERY_OUTPUT,
            target_boundary=EnergyBoundary.GRID_INPUT,
            source_boundary_id="battery",
            target_boundary_id="grid",
            direction=ConversionDirection.BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY,
            efficiency=ExactRatioV1(0, 1),
            evidence_source_id="source",
            evidence_digest=_sha("e"),
            issuer_id="issuer",
            scope=SCOPE,
            path_id="path-1",
            operating_envelope_ref="env-v1",
            valid_from_utc=NOW,
            valid_until_utc=END,
            policy_version=POLICY,
            lifecycle=EvidenceLifecycle.DECLARED,
            approval=None,
        )


def test_condition_dependent_conversion_cannot_be_scalar() -> None:
    with pytest.raises(ValueError, match="cannot carry a scalar"):
        ConversionApprovalV1(
            conversion_id="c",
            revision="v1",
            kind=ConversionKind.CONDITION_DEPENDENT,
            source_boundary=EnergyBoundary.BATTERY_OUTPUT,
            target_boundary=EnergyBoundary.GRID_INPUT,
            source_boundary_id="battery",
            target_boundary_id="grid",
            direction=ConversionDirection.BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY,
            efficiency=ExactRatioV1(9, 10),
            evidence_source_id="source",
            evidence_digest=_sha("e"),
            issuer_id="issuer",
            scope=SCOPE,
            path_id="path-1",
            operating_envelope_ref="curve-v1",
            valid_from_utc=NOW,
            valid_until_utc=END,
            policy_version=POLICY,
            lifecycle=EvidenceLifecycle.DECLARED,
            approval=None,
        )


def test_fingerprint_canonicalizes_utc_and_numeric_binary_representation() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    assert candidate_evidence_fingerprint(candidate, manifest) == manifest.fingerprint
    utc_candidate = replace(
        candidate,
        sessions=tuple(
            replace(session, start=session.start.astimezone(UTC), end=session.end.astimezone(UTC))
            for session in candidate.sessions
        ),
    )
    assert candidate_evidence_fingerprint(utc_candidate, manifest) == manifest.fingerprint
    offset = timezone(timedelta(hours=5, minutes=30))
    shifted = replace(
        candidate,
        sessions=tuple(
            replace(
                session,
                start=session.start.astimezone(offset),
                end=session.end.astimezone(offset),
            )
            for session in candidate.sessions
        ),
    )
    with pytest.raises(ValueError, match="normalized to UTC"):
        candidate_evidence_fingerprint(shifted, manifest)


def test_scope_identifiers_require_utf8_byte_order_and_ratio_has_solver_bounds() -> None:
    EvidenceScopeV1(("a", "é"), ("c",), ("v",), ("p",))
    with pytest.raises(ValueError, match="UTF-8 sorted"):
        EvidenceScopeV1(("é", "a"), ("c",), ("v",), ("p",))
    with pytest.raises(ValueError, match="empty is not a wildcard"):
        EvidenceScopeV1(("a",), (), ("v",), ("p",))
    with pytest.raises(ValueError, match="safe integer bounds"):
        ExactRatioV1(2**62, 1)
    with pytest.raises(ValueError, match="input components"):
        ExactRatioV1(10**1000, 10**1000)
    with pytest.raises(ValueError, match="binary floats"):
        ExactRatioV1.from_decimal(0.1)
    with pytest.raises(ValueError, match="safe conversion limits"):
        ExactRatioV1.from_decimal("1e-1000000")


def test_decimal_fingerprint_ignores_context_precision_without_collapsing_values() -> None:
    from app.charging.evidence import _digest

    with localcontext() as context:
        context.prec = 2
        first = _digest(Decimal("1.23456789"))
        second = _digest(Decimal("1.23456788"))
        equivalent = _digest(Decimal("1.2345678900"))
    assert first != second
    assert first == equivalent
    with pytest.raises(ValueError, match="oversized decimal exponent"):
        _digest(Decimal("1e-1000000"))
    assert ExactRatioV1(2, 4) == ExactRatioV1(1, 2)


def test_missing_library_and_duplicate_identities_are_rejected() -> None:
    candidate = _candidate()
    source, manifest = _direct_evidence(candidate)
    empty = _assess((), (), (source,))
    assert empty.assessment is EvidenceAssessment.MISSING
    duplicate = _assess((candidate, candidate), (manifest,), (source,))
    assert duplicate.assessment is EvidenceAssessment.INVALID
