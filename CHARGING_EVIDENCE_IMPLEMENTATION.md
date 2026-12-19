# Phase 4.4.2.3.8 — Evidence registry and candidate-bound validation

**Status: ACCEPT WITH CAVEATS.** This is an in-memory, immutable domain
layer for validating objective G evidence. It does not create G coefficients,
build an optimizer, persist registry state, or integrate with an API. An
`ELIGIBLE` preflight means evidence passed this validator; `coefficient_readiness`
is always `NOT_EVALUATED`. Exact coefficient reconstruction and the formulation's
`2^53−1` objective-sum and `2^62−1` solver-domain checks remain mandatory before
any solver model can use G.

## 1. Implementation boundary

The implementation lives in `backend/app/charging/evidence.py` and is exported
additively from `backend/app/charging/__init__.py`. Tests are in
`tests/energy/test_charging_evidence.py`. Existing simulator accounting,
candidate IDs, feasibility selection, database contracts and APIs were not
changed. `selection.py` does not depend on the evidence module, so legacy
feasibility-only requests retain their existing contract.

## 2. Registry and approval contracts

`EvidenceSourceV1` records the source category (`METERED`, `VALIDATED_MODEL`,
`OPERATOR_DECLARED`, `UNVERIFIED`), issuer, energy quantity/boundary, boundary
ID, unit, power basis, model identity/version, equipment/vehicle/path scope,
valid interval, provenance reference, supporting-artifact digest, lifecycle and
optional approval snapshot. Pending and unverified records can be represented;
they do not grant authority. For G, only approved `VALIDATED_MODEL` records are
accepted. Metered history is rejected as a prospective candidate coefficient.

`EvidenceRegistrySnapshotV1` binds sorted source, conversion, issuer and
authority records to a content digest, revision and validity interval. Preflight
requires both an approval-attestation verifier and a registry-attestation
verifier, a conversion-applicability verifier, plus the trusted current
registry revision. The conversion verifier resolves approved supporting
evidence and checks that the candidate session falls inside the approved
operating envelope; a nonempty envelope reference alone is insufficient. It
rejects unverifiable, stale, expired or mismatched snapshots. The verifier and current revision must
come from trusted backend configuration; neither belongs in an optimization
request. This repository has no authentication/key service, trusted registry,
signature format, persistence, revocation feed or audit-event store, so tests
use explicitly synthetic trust verifiers. No test source or identity is a real
approval.

One snapshot revision is used for the manifest, authority grants and issuer
grants. A revision mismatch is `INCOMPATIBLE`; a registry content or signature
mismatch is `INVALID`. The trusted current-revision lookup is required so an
old signed snapshot cannot authorize new runs after revocation or supersession.

`ApprovalSnapshotV1` binds a SHA-256 evidence digest, revision, two distinct
principals, authority-registry revision, policy, scope fingerprint, UTC
effective interval and attestation. Preflight validates the owner and policy
approver roles against the trusted registry and calls the injected verifier.
The verifier must authenticate the approval signature and current credentials;
a nonempty string alone is not trusted. Lifecycle transitions are limited to
the documented graph. Approval requires complete evidence, supported policy,
two authorized distinct principals and verifier success. Rejection, revocation
and supersession require an authorized reviewer, scope, time and reason;
expiry requires an elapsed expiry instant. The immutable snapshots retain
historical state, but durable append-only transition events remain the
responsibility of the future registry service.

## 3. Conversion contract

`ConversionApprovalV1` only represents the direction
`BATTERY_OUTPUT_EQUALS_GRID_INPUT_TIMES_EFFICIENCY`, with BATTERY_OUTPUT source
and GRID_INPUT target boundary IDs, exact rational efficiency, supporting
evidence digest, issuer, scope/path, operating-envelope reference, validity,
policy, lifecycle and approval snapshot. Scalar efficiency must satisfy
`0 < η ≤ 1`. A condition-dependent conversion cannot carry a scalar and is
rejected by this MVP. Local connector efficiency and the `grid_energy_kwh`
alias are never used to infer an upstream conversion. Preflight checks source
energy against simulator battery-stored energy, but does not divide by η or
otherwise reconstruct G.

The charging-path ID is derived from the candidate's station, connector,
connector type and charging mode using versioned canonical serialization.
Manifest path evidence must equal this independently derived candidate path,
and source/conversion approval scope must cover it. Opportunity ID and exact
session interval are separately bound and checked.

## 4. Candidate manifest and identity

`CandidateEvidenceManifestV1` binds the full frozen candidate payload,
candidate identity version, simulator model identity/version, evidence policy,
source-registry revision, and UTF-8-sorted session evidence. Each session binds
candidate session and opportunity IDs, UTC interval, simulator-result digest,
energy quantity/value/unit/power basis, path, source revision and digest,
approval digest, and optional conversion revision/digests.

`charging-evidence-v1` uses SHA-256 over canonical compact UTF-8 JSON. Strings
and identifiers are deterministically ordered by UTF-8 bytes where order is
not semantic. Timestamps in evidence and candidates must be UTC; serialization
uses fixed microsecond precision. Decimal values are encoded by a context-free,
trailing-zero-normalized decimal tuple with bounded digits/exponent; binary64
candidate fields are represented using `float.hex()`. Simulator energy values
are compared under the explicit
`DECIMAL_SHORTEST_ROUNDTRIP_V1` policy (`Decimal(repr(value))`); this does not
claim the simulator's floats are physical measurements. Exact ratios remain
integer numerator/denominator pairs are reduced to canonical form and expose an
exact `Fraction` view, never a context-rounded decimal conversion. Direct float inputs to exact-ratio parsing
are rejected, and extreme decimal digit/exponent forms are rejected before
large integer construction.

The evidence fingerprint is separate from the legacy truncated candidate ID.
Legacy IDs are referenced but not rewritten or treated as evidence proofs.
Preflight recomputes candidate, source, approval, conversion and registry
digests. It also produces an all-library fingerprint on success so a future
optimizer can require the exact same candidate tuple. The selector does not yet
consume that fingerprint; integration must validate scope/library completeness
first, run preflight on the exact tuple, and construct solver variables from
that unchanged tuple.

## 5. G preflight classifications

`assess_g_preflight` validates all submitted candidates and requires exact
candidate/manifest roster equality, one simulator model contract and one
required evidence-policy version. It returns `ELIGIBLE`, `MISSING`, `INVALID`
or `INCOMPATIBLE`, plus stable candidate/session diagnostics, registry digest,
and a library fingerprint only when all candidates pass.

- Direct modeled GRID_INPUT may pass only when the approved source boundary,
  power basis, model, session/result, scope, interval and requested boundary
  all match.
- Metered evidence is `INCOMPATIBLE` for prospective candidate scoring.
- BATTERY_OUTPUT can pass evidence preflight only with a separately approved,
  current scalar conversion whose source, target, path, scope, issuer and
  operating envelope apply.
- Missing source/approval/conversion is `MISSING`; contradictory or tampered
  records are `INVALID`; stale/revoked/expired/scope/boundary mismatches are
  `INCOMPATIBLE` (integrity mismatches classify `INVALID`).
- Mixed libraries are accepted only when every candidate passes under the same
  evidence policy, simulator model version and requested comparison boundary.
  No candidate is filtered out.
- A legacy candidate without a manifest is `MISSING` for G and remains usable
  by the existing feasibility-only selector.

This preflight only establishes evidence eligibility for the tuple passed to
it. It cannot prove that the tuple includes every candidate implied by an
optimization scope; Phase 4.4 request/library completeness validation must do
that. It also cannot atomically prevent a caller from preflighting one tuple
and later handing another tuple to a selector. The future optimizer boundary
must pin the returned library fingerprint and use the exact frozen inputs.

## 6. Regression coverage

The new tests cover direct GRID_INPUT, approved scalar conversion, unsupported
condition-dependent conversion, unapproved/metered/pending/expired/revoked
records, distinct approval identities and lifecycle transitions, trusted
registry attestation and current revision, unsupported policy/model mixing,
source and conversion snapshots, candidate/session/path substitution, stale
fingerprints, UTC enforcement, UTF-8 scope ordering, exact ratios and range
checks, and full-library roster checks. Existing selector tests exercise
feasibility-only compatibility; the full repository suite is run separately
for this milestone.

Final verification: `pytest -q` passed 228 tests with one existing
pytest-asyncio deprecation warning; Ruff format check reported 80 files already
formatted; Ruff lint passed; `mypy backend` passed for 32 source files;
`python -m compileall -q backend` passed; and `git diff --check` passed.

## 7. Independent review reconciliation

Four independent read-only review areas participated: charging physics,
numerical/fingerprint semantics, approval security, and selector integration.
The first review found missing candidate power-basis checks, conversion issuer
authorization and candidate-side path binding; these were added with regression
tests. The numerical review found a rounded `Decimal` view, undocumented
float-to-rational conversion, ambiguous set ordering and non-UTC candidate
fingerprinting; the decimal view was replaced by exact `Fraction`, the float
policy was named, set ordering uses canonical UTF-8 bytes, and candidate
timestamps are rejected unless UTC. Objective coefficient limits are not
preflighted because this milestone does not reconstruct G; the result says
`NOT_EVALUATED` and the next optimizer must perform those bounds checks before
model construction.

The security review correctly leaves production trust unresolved: domain code
cannot authenticate identities by parsing IDs. The implementation requires
trusted registry and approval verifiers plus an externally supplied current
registry revision, and binds approval roles and scope to those verified
records. A separate conversion-applicability verifier resolves supporting
evidence and checks the session against the approved operating envelope. These
callables are injectable by design; an API/request caller must never control
them or the trusted current revision. No trust root, user authentication,
signed-registry provider, append-only persistence, or live revocation resolver
is implemented here. Lifecycle transition validation returns a state decision,
not a durable signed event; the trusted registry service must append and retain
those events. Those controls are required before production callers may provide
the trust context. The selector integration review noted scope completeness and exact
preflight-to-solver input binding; the library fingerprint is now returned, but
the optimizer is intentionally not implemented in this phase. No review
disputed the preserved simulator accounting or the prohibition on inferring
conversion from the connector efficiency.

## 8. Remaining gates

- Configure real evidence issuers, evidence owners, policy approvers, approved
  boundary semantics, signed/current registry snapshots and revocation rules.
- Implement trusted signature verification, authorization lookups and durable
  append-only lifecycle history in the appropriate service/persistence phase.
- Obtain explicit project-owner approval for source policy, conversion scope,
  and operational W delay policy; this milestone does not grant those approvals.
- Establish planning-scope and candidate-generation completeness upstream.
- Implement separate exact G reconstruction, per-objective overflow checks and
  integer coefficient validation before CP-SAT.
- Integrate the evidence preflight result and exact library fingerprint into
  the future optimization request without changing feasibility-only selection.
- Add a higher-level test proving that no solver model is built for any
  non-eligible library.

No real source, issuer, approval or empirical charging-accuracy claim is
provided by this implementation.
