# Phase 4.4.2.3.7 — Authoritative Energy Evidence Governance

**Status: DESIGN PROPOSAL — ACCEPT WITH CAVEATS.** This document defines governance for G evidence and conversion approval; it does not assert project-owner or human approval. Existing simulator/candidate semantics and identity hashes remain unchanged. See [the evidence-origin audit](CHARGING_EVIDENCE_ORIGIN_AUDIT.md) and [grid-energy evidence contract](CHARGING_GRID_ENERGY_EVIDENCE.md) for current implementation gaps and typed evidence structures.

## 1. Authority model

Authority is established by an evidence source, validated scope, independent approval and immutable versioned record—not by storage location, user role alone, field name or a successful accounting equality. Keep the evidence class on every energy evidence record; do not collapse distinct origins into a generic `VALID` flag.

| Evidence class | What it establishes | G use |
|---|---|---|
| `MEASURED_METER` | Metered energy for a real interval at a documented meter boundary, with meter identity, location, unit, interval semantics, calibration/certification evidence and source chain. | Suitable for model validation/calibration and historical realized-energy reporting. Not a direct coefficient for hypothetical future candidate sessions. It may support G indirectly only after approval creates a versioned model/calibration artifact used to generate modeled candidates; then the coefficient is model-derived, not measured. |
| `VALIDATED_MODEL` | Deterministic energy calculation at a defined model boundary, with approved model identity/version, frozen inputs/assumptions, reproducible execution/result fingerprint and validated accounting. | Supports **modeled G** if every selectable candidate uses the same approved model boundary and compatible policy. It does not claim meter accuracy or real-world fidelity. This is the intended MVP evidence class. |
| `OPERATOR_DECLARED` | A human declaration of boundary/asset metadata or assumption, with actor, time, source references and stated scope. | Never sufficient by itself for G. It can nominate a declared boundary and link authoritative source records. It becomes usable only after independent engineering approval and linkage to validated model or conversion evidence. |
| `UNVERIFIED` | Missing source record, caller-supplied assertion, unknown origin or unvalidated interpretation. | Reject G as `MISSING` or `INVALID` according to whether evidence is absent or contradictory. |

### 1.1 Metered data governance

Meter evidence must contain: immutable meter ID and owning source system; measurement point/boundary ID and physical location; diagram or equivalent authoritative boundary reference; whether charger conversion, station auxiliaries, cooling, standby, transformer and upstream distribution loads fall inside the meter boundary; unit and sign convention; interval start/end in UTC and whether values are interval energy or cumulative register deltas; raw value and quality flags; meter firmware/model; calibration/certification identifier, issuer and effective dates; extraction time, source record ID and content digest. Reject gaps, overlaps, resets, invalid quality status, ambiguous interval semantics or calibration outside its validity period.

Meter data describes actual past energy over its measured interval. A prospective candidate session has a different schedule and is simulated. Do not copy metered kWh into a hypothetical candidate objective. Use metering only to validate or calibrate a named model under a separate validation protocol; record dataset, calibration procedure, holdout scope, acceptance criteria and model version. No such validation is claimed here.

### 1.2 Validated model evidence

For modeled G, the evidence source is an approved deterministic simulator contract and exact run, not an assertion that a connector has a “grid” label. Require:

- Declared grid-input comparison boundary ID/kind and a controlled boundary definition that states meter-equivalent point and included/excluded loads.
- Model ID/version, code/config fingerprint, curve/fallback version, unit and quantity definitions, and versioned power-basis semantics.
- Exact source request/snapshot references, connector/station/vehicle IDs, numeric efficiency and its direction/source, SOC, session interval, trace and complete result fingerprint.
- A deterministic energy path that maps each candidate result to the same grid boundary. For `GRID_INPUT`, the model must establish that station-delivered energy is at that boundary. If that is not a documented, approved simulator semantic, a boundary declaration cannot retrofit the value.
- Reproduction/check evidence: recompute or verify the result fingerprint from canonical input/output content; validate trace integrals and existing stored/station/loss invariants; reject unsupported or stale model/config versions.

An approved model can support ranking *modeled* energy even without meter measurements, subject to its stated assumptions. It cannot support claims of real-world accuracy. A measured dataset may inform a later model version, but the G record must still identify the model that generated each candidate coefficient.

### 1.3 Operator and administrator roles

An administrator may enter boundary and source references, submit conversion evidence, manage effective dates and initiate review. This is `OPERATOR_DECLARED`, never authority by itself. A designated **Energy Evidence Owner** (engineering role responsible for boundary semantics) reviews the physical path and supporting records. A separate **Optimization Policy Approver** approves the use of that evidence in G and the resulting comparison scope. The submitter cannot approve their own evidence; require two distinct authenticated identities for approval. Role assignments, delegation and revocation are controlled outside the charging domain and referenced by immutable approval IDs.

Approval must bind the exact evidence digest, source records, target boundary, assets/path scope, model versions, conversion data, uncertainty statement, effective interval and policy version. Edits create a new draft/revision and return to `PENDING_APPROVAL`; an approved record is immutable. No live configuration edit mutates a past approval.

An implementation should resolve references against a controlled authority
registry, not trust free-form IDs. Minimum immutable authority records:

```python
@dataclass(frozen=True, slots=True)
class EvidenceIssuerV1:
    issuer_id: str
    issuer_class: Literal[
        "METER_OPERATOR", "MODEL_OWNER", "EQUIPMENT_SOURCE", "INTERNAL_ENGINEERING"
    ]
    authority_scope_ids: tuple[str, ...]
    credential_ref: str
    valid_from_utc: datetime
    valid_until_utc: datetime
    registry_revision: str


@dataclass(frozen=True, slots=True)
class EvidenceApprovalV1:
    approval_id: str
    evidence_digest: str
    evidence_revision: str
    decision: Literal["APPROVE", "REJECT", "REVOKE", "SUPERSEDE"]
    principal_id: str
    authority_role: Literal["ENERGY_EVIDENCE_OWNER", "OPTIMIZATION_POLICY_APPROVER"]
    authority_registry_revision: str
    scope_fingerprint: str
    policy_version: str
    effective_from_utc: datetime
    effective_until_utc: datetime
    reason_ref: str
    signature_or_audit_attestation: str
```

At runtime, resolve the issuer and approval revision, verify credential/role
scope and validity at the run's evidence evaluation time, verify the approval
attestation, and recompute the evidence digest. Unresolvable IDs, invalid
attestation, revoked credentials, or changed scope fail closed. Approval
records are immutable; transition events reference prior approval IDs and
never overwrite them.

### 1.4 Audit access and retention

Restrict raw meter and equipment artifacts to authorized evidence reviewers;
optimization runs retain stable artifact references, content digests and
relevant extracted fields. Append-only audit events record submission,
validation, review, approval, use by each run, failed verification, expiry,
revocation and supersession. The evidence owner sets an explicit retention
period and access policy before production use. Audit storage must detect
unauthorized edits through access control and digest/signature verification;
no particular storage technology or external compliance certification is
assumed here.

## 2. BATTERY_OUTPUT conversion approval

### 2.1 Direction and evidence

The physical forward relation is:

```text
grid_input_energy = E_grid
battery_output_energy = E_battery
E_battery = E_grid × η
G_from_battery = E_battery / η
```

`0 < η ≤ 1`. The conversion record names source GRID_INPUT boundary/quantity and target BATTERY_OUTPUT boundary/quantity, direction `BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY`, unit, efficiency as canonical decimal, source document or validated model, scope/path, model/version, approval, validity and digest. `η=1` is allowed only when source evidence and approval explicitly establish that lossless mapping for the exact path; the simulator's BATTERY_OUTPUT efficiency guard does not establish it.

The conversion must bind the exact candidate session and simulator result, source and target boundaries, charging opportunity/path, session start/end interval, relevant asset identities, model/firmware and operating-domain inputs. Validity must cover the session interval and scope. A conversion for a different charger, firmware, connector, energy path, temperature/SOC range, power range, site auxiliary load or time interval is not transferable unless its approved scope explicitly covers those differences.

### 2.2 Scalar versus condition-dependent efficiency

A single scalar is defensible only when an authoritative source supports a constant mapping across the entire approved operating envelope represented by all affected candidate sessions. The approval must state that envelope and provide evidence that variation over power, SOC, temperature, charger mode, firmware, station auxiliaries and other material conditions is either absent or bounded within an explicitly accepted tolerance. The project must approve how that uncertainty affects the optimization value. A numeric scalar with no domain and uncertainty basis is insufficient.

If conversion varies materially with conditions, reject scalar evidence. A future conversion model must be versioned and deterministic, state its inputs/domain, use an approved curve/table/function with defined interpolation and extrapolation rejection, bind each exact session's operating point, and provide a documented uncertainty policy. Out-of-domain inputs are `INCOMPATIBLE`; no extrapolation or default efficiency. This richer conversion is not part of the present MVP contract until separately reviewed and approved.

Connector-local efficiency in the simulator remains distinct. It may describe the modeled GRID_INPUT-to-battery relationship at its declared connector boundary. It cannot be reused as upstream conversion for a BATTERY_OUTPUT result unless a separate approved evidence source proves it is exactly the relevant physical path and direction.

## 3. Approval lifecycle and validation assessments

Keep **record lifecycle** separate from **validation assessment**. `MISSING` means no evidence record exists; it is not a persisted record state. `INVALID` and `INCOMPATIBLE` are validation outcomes, not approval lifecycle states.

```text
MISSING
  └─ evidence submitted → DECLARED
       ├─ schema/source checks pass and reviewer requested → PENDING_APPROVAL
       │    ├─ two distinct authorized approvals → APPROVED
       │    ├─ rejection with reasons → REJECTED
       │    └─ effective end reached → EXPIRED
       └─ malformed/tampered → validation INVALID; remain unusable
APPROVED
  ├─ explicit authorized withdrawal → REVOKED
  ├─ effective end or source certification lapse → EXPIRED
  ├─ replacement approved → SUPERSEDED (prior record retained)
  └─ scope/model mismatch at use → validation INCOMPATIBLE; approval unchanged
```

| State/assessment | Meaning | Who/what may cause it |
|---|---|---|
| `MISSING` | Required source or approval record is absent. | Preflight detects absent required record. |
| `DECLARED` | Submitter has recorded source, scope and claim; not trusted for G. | Authenticated submitter/admin creates immutable draft revision. |
| `PENDING_APPROVAL` | Required source/schema checks pass; approval signatures outstanding. | Evidence service/workflow after validation; not a G-eligible state. |
| `APPROVED` | Required distinct approvers accepted exact digest and scope, effective time active. | Authorized Energy Evidence Owner plus Optimization Policy Approver. |
| `REJECTED` | Review declined the exact revision with reason; cannot be used. | Authorized reviewer. A corrected submission gets a new revision. |
| `EXPIRED` | Effective end passed or required source certification/model approval expired. | Deterministic time/version validity check; no manual refresh of old record. |
| `REVOKED` | Authorized owner withdrew approval because source, scope or safety basis is invalid. | Authorized approver; reason, actor and time mandatory. |
| `SUPERSEDED` | A newer approved revision replaced this one for future runs. | Approval workflow; old revision remains auditable. |
| `INVALID` assessment | Malformed, tampered, digest mismatch, impossible values, invalid efficiency/accounting or unauthorized signature. | Deterministic validator; reject request and raise integrity/security diagnostic. |
| `INCOMPATIBLE` assessment | Valid record does not cover candidate asset/path/boundary/model/time/scope or common objective boundary. | Deterministic applicability validation; reject G request. |

Every transition appends an audit event containing prior/new state, evidence revision/digest, actor or validator version, UTC timestamp, reason and approval references. No transition edits an existing event. `APPROVED` becomes unusable for new runs if expired, revoked, superseded, source certification lapses, or any bound model/policy/scope digest differs. Model or policy version changes require a new evidence revision and review unless the approval explicitly scopes a compatible version set.

Historical results retain the exact evidence, approval and policy revisions/fingerprints that were active at run time. Revocation/expiry blocks new runs; it does not rewrite past solver decisions or erase evidence. If an approval is later found invalid, append a risk/revocation event linked to affected run IDs and mark them for human review; do not silently relabel historical results as if they had used the new state.

## 4. Candidate-bound evidence identity and migration

The current `pattern-` / `session-` IDs remain unchanged. They are truncated hashes over a partial payload, use `json.dumps(..., default=str)`, omit required evidence fields, and are not recomputed by selection. They identify current candidate objects for existing behavior; they do not attest to evidence integrity.

Future G evidence uses a new **candidate evidence identity version**, separate from legacy candidate IDs and optimizer contract version. Define a canonical serialization version with explicit field ordering and types; strict UTF-8 strings; timestamps normalized to UTC with fixed precision; enums by stable wire value; decimal coefficients as canonical decimal text/exact numerator-denominator; no `default=str`; no NaN/Infinity; immutable tuple ordering rules; and a full SHA-256 digest (or stronger approved digest) with algorithm/version recorded.

The digest graph is:

```text
simulator_result_digest = H(canonical full request + model/config/curve + complete result + ordered trace)
session_evidence_digest = H(candidate-session identity + interval + opportunity/path + simulator_result_digest
                            + source/target boundary evidence + conversion revision + approvals + scope)
pattern_evidence_digest = H(legacy pattern ID + all ordered session digests + pattern decisions/energy evidence)
library_evidence_digest = H(candidate identity version + ordered pattern evidence digests + generation outcomes)
optimization_request_digest = H(scope + library evidence digest + objective profile + active policies + solver config)
```

At use, recompute every digest from immutable canonical content and compare to the submitted manifest. A mismatch, missing session, duplicate key, changed interval/path/opportunity, other candidate/session/result, different model/curve, approval revision, expired/revoked approval, scope mismatch or stale library digest rejects G before model construction. Bind conversion validity to exact session time and declared path. A boundary label without trusted origin reference and authority chain is insufficient.

Migration is additive:

1. Existing IDs and libraries remain valid for v2 feasibility; do not rewrite or infer new evidence for them.
2. A future manifest adapter may reference a legacy candidate/session ID but must compute and store full result/session/pattern evidence digests from the exact current payload. Until present and verified, G is unavailable for that library.
3. New candidate-generation format emits both legacy identity (for compatibility where needed) and versioned evidence identity. Any change to hashed payload or canonicalization increments the candidate identity version; old and new IDs are never silently compared as equivalent.
4. Duplicate legacy IDs, digest collisions, or mismatched manifests reject evidence use. Database migration is not required for in-memory/domain evidence; persistence design is separate.

## 5. G eligibility policy

`G` means modeled grid-input Wh at the one declared comparison boundary, with formulation §9.5/§9.4 exact arithmetic. A G request is all-or-nothing across every selectable alternative: all must normalize to the same evidence class policy, boundary fingerprint, units and compatible model/conversion policy. Do not drop a candidate or fall back to W/N.

| Candidate evidence | G eligibility | Required authority/evidence | Failure classification; feasibility-only |
|---|---|---|---|
| Direct GRID_INPUT modeled candidate | **Eligible in principle** after evidence governance is implemented and approved. Current candidates are not eligible because boundary origin/completeness is absent. | Approved simulator semantic maps exact `station_delivered_energy_kwh` to declared grid boundary; authoritative asset/boundary sources; exact model/result and candidate evidence digests; common scope, path, units and loss treatment. | Missing origin is `MISSING`; conflict is `INCOMPATIBLE`/`INVALID`. Existing v2 feasibility remains available. |
| Direct GRID_INPUT metered candidate | **Not a direct prospective G coefficient.** | Meter packet can validate/calibrate an approved model, but measured historic interval cannot represent energy for a hypothetical candidate interval. If a future candidate is an exact replay of an observed session, it is a separate retrospective product/profile requiring new approval. | `INCOMPATIBLE` for prospective optimization; feasibility-only remains available. |
| BATTERY_OUTPUT with approved scalar conversion | **Conditionally eligible**, not with current code/evidence. | Independent evidence validates constant grid→battery efficiency over the entire scoped operating envelope; exact path/session/model/approval binding; approved uncertainty treatment; exact rational inverse. | Missing approval/evidence `MISSING`; out-of-domain/scope `INCOMPATIBLE`; malformed η `INVALID`. Feasibility-only remains available. |
| BATTERY_OUTPUT needing condition-dependent conversion | **Not eligible under scalar MVP.** | A future approved versioned deterministic curve/map/model with full condition inputs, validity domain, interpolation rules and uncertainty policy is required. | `INCOMPATIBLE` with V1 G profile; feasibility-only remains available. |
| Mixed boundaries/evidence classes | **Eligible only if every source is independently normalized by approved evidence to the identical grid boundary and model comparison semantics.** Do not mix historic measured coefficients with prospective modeled coefficients. | Complete per-session evidence, common target boundary, approved compatible model/conversion policy and one library digest. | Missing path `MISSING`; boundary/policy mismatch `INCOMPATIBLE`; feasibility-only remains available. |

Current MVP recommendation: enable G only for validated model-derived candidates whose exact simulator evidence is explicitly bound to one approved GRID_INPUT boundary. Treat metering as model-validation input, not candidate score. Keep BATTERY_OUTPUT excluded unless an independently reviewed scalar conversion and condition envelope are approved; condition-dependent conversions require a later profile. G-enabled requests with incomplete evidence are rejected before CP-SAT model construction. Until the approved model boundary is available, all current candidates are rejected for G; v2 feasibility selection is unaffected.

## 6. Limits, audit and future measured validation

No source category confers empirical accuracy. Keep energy terms as modeled quantities. A future validation program may compare model predictions against time-aligned, quality-controlled meters across charger/vehicle/temperature/SOC/power regimes, reserve holdout data, define error metrics and acceptance thresholds in advance, then issue a versioned model approval with scope and uncertainty. That work must be independently reviewed and does not retroactively convert meter values into hypothetical optimizer coefficients.

All G coefficients continue to follow `CHARGING_SCHEDULING_FORMULATION.md`: exact decimal/integer-ratio conversion, sum unrounded rational session energy per pattern, round pattern total to Wh half-even, enforce `2^53−1` objective coefficient-sum and `2^62−1` solver-domain bounds, independently reconstruct from validated selected bits. Conversion uncertainty cannot be hidden by exact arithmetic; policy must approve the deterministic value and scope first.

## 7. Test and audit requirements before implementation acceptance

- Role/approval tests: submitter cannot self-approve; both approval roles required; approval digest/scope changes invalidate; rejection/revision, expiry, revocation and supersession are append-only.
- Authority-source tests: measured interval boundaries/quality/calibration; model declaration/version/input-result reproducibility; operator assertion alone rejected; source references stale/missing/contradictory.
- Conversion tests: exact direction, scalar operating envelope, uncertainty approval, expiry, scope and exact interval/path; η at 1 and domain limits; condition-dependent input rejected by scalar policy.
- Fingerprint tests: change every energy/provenance/trace/status/interval/model/policy/approval field and assert digest changes; copy evidence between candidates/results; stale digest; candidate after fingerprint mutation; canonical ordering and numeric/timestamp representation.
- Eligibility tests: all five G matrix cases; mixed classes; all-alternative preflight before `CpModel`; feasibility-only remains available on G rejection.
- History tests: historical result retains approval revision after supersession/revocation; new run rejects revoked evidence; affected prior run receives audit annotation without rewrite.
- Arithmetic: exact ratio conversion without intermediate rounding; per-pattern half-even; `2^53−1`/`2^62−1` edges; deterministic independent reconstruction.

## 8. Independent review status

Four independent read-only specialists inspected the current repository and
governance proposal. No reviewer changed files.

| Specialty | Findings | Reconciliation |
|---|---|---|
| Energy systems / charging physics | Direct GRID_INPUT is model-derived, not meter-measured; model semantics must establish the common boundary. BATTERY_OUTPUT local efficiency 1.0 is not upstream evidence. Scalar η is valid only over the exact supported operating envelope. | Adopted. Governance distinguishes modeled and measured classes; scalar conversion requires scoped condition envelope and uncertainty approval. |
| Evidence provenance / auditability | Current string references and fingerprints are not verified authority. Bind approval and evidence to exact result/path/scope; preserve immutable historical snapshots; version canonical identity. | Adopted. Added authority registry and approval artifact schema, result-bound evidence digests, explicit lifecycle and vNext migration. |
| Security / approval governance | Require separation of duties, authenticated authority, immutable decisions, expiry/revocation/supersession, access/audit controls and source applicability. Self-approval and opaque approval references are insufficient. | Adopted. Separate Energy Evidence Owner and Optimization Policy Approver, no self-approval, registry resolution, audit events, and new revisions for changes. |
| Optimization / CP-SAT integration | Reject G before model construction if any selectable pattern lacks compatible evidence. Do not filter candidates or mix measured and modeled coefficients. Keep feasibility-only available. State distinctions across MISSING_EVIDENCE/INVALID/INCOMPATIBLE. | Adopted. G matrix is all-or-nothing; measured data is calibration by default; per-run validation classification is distinct from approval lifecycle. |

### Reconciliation and remaining review caveat

No reviewer supported using metered historic energy as a coefficient for a
hypothetical candidate. All agree the current selector cannot enforce this
governance and the document is a design, not an implemented control. A
potentially confusing sentence in the Phase 4.4.2.3.5 contract called the
GRID_INPUT value “measured”; the governing interpretation here is modeled at a
declared boundary, never meter-measured absent a separate meter record. The
older text is explicitly superseded by the normative sections of this design.

## 9. Decisions still required

- Name the accountable Energy Evidence Owner and Optimization Policy Approver roles in project governance; authorize separation of duties and audit retention.
- Approve the modeled GRID_INPUT boundary definition and authoritative source registry for station/connector declarations.
- Decide evidence issuer/certification acceptance rules and expiration/revocation authority.
- Approve scalar conversion evidence standard, uncertainty acceptance and eligible operating envelope—or leave BATTERY_OUTPUT excluded.
- Approve candidate evidence identity vNext and additive migration policy before implementation.
- Obtain separate W operational approval; this governance proposal does not supply it.

No human approvals or measured validation are claimed by this design.
