# EVOLVE Phase 4 Plan — Charging Simulation and Scheduling

## Phase 4.1 — charging domain design and contracts — design complete

Deliverables:

- charging physics and typed session contract;
- AC/DC boundary and loss semantics;
- SOC-dependent curve representation and explicit fallback policy;
- connector, vehicle, battery and station power constraints;
- deterministic simulator versus CP-SAT scheduler boundary;
- scheduling variables, occupancy and shared-capacity constraints;
- validation invariants, edge-case matrix and requirement traceability.

This milestone made no implementation changes to the Phase 3 engine, database
schema, API, frontend or optimizer. Its verdict is **ACCEPT WITH CAVEATS** as a
design baseline. It is not evidence that charging behavior has been
implemented or empirically validated.

## Phase 4.2 — deterministic charging session simulator — implemented

Implemented a pure `backend/app/charging` domain module with immutable typed
inputs/results, explicit AC/DC boundaries, curve validation/interpolation,
analytical session simulation, typed diagnostics, deterministic model
versioning and focused tests. The module imports no FastAPI, SQLAlchemy or
OR-Tools.

Acceptance requires the accounting and limit invariants in
`CHARGING_VALIDATION.md`, including partial-session semantics and exact target
handling.

The implementation is isolated and does not allocate shared connectors,
schedule multiple vehicles, persist sessions or claim empirical charging
accuracy. Its verdict is **ACCEPT WITH CAVEATS** pending independent review.

## Phase 4.3 — connector availability and shared station capacity — implemented

Implemented `backend/app/charging/availability.py` with immutable snapshots
and deterministic validation for connector exclusivity, vehicle/station/
connector windows, maintenance and reservations, compatibility, variable
station-side power profiles and shared station capacity. It uses half-open
timezone-aware intervals and event-boundary aggregation and never reschedules
sessions. It independently validates connector rated power and power basis,
rejects duplicate vehicle IDs, classifies known incompatibility as infeasible,
and exposes validator model version `charging-capacity-v1`. Focused tests cover
temporal, power, classification and snapshot invariants.

The milestone is **ACCEPT WITH CAVEATS** pending independent review. It does
not implement CP-SAT, connector allocation, route reachability, persistence,
API behavior or empirical station validation.

## Phase 4.4.1 — charging scheduling mathematical formulation — accepted with caveats

CHARGING_SCHEDULING_FORMULATION.md is the authoritative implementation-ready
mathematical contract for the future scheduler. It defines simulator-backed
candidate generation, CP-SAT variables, hard/soft constraints, lexicographic
objectives, UTC/half-open 15-minute time semantics, conservative integer
scaling, SOC/checkpoint state transitions, result classifications,
reproducibility metadata, and adversarial validation requirements.

This milestone changes documentation only. It does not implement candidate
generation, CP-SAT, persistence, APIs, or frontend behavior. Its acceptance
dependency is the existing Phase 4.2 simulator and Phase 4.3 validator.

## Phase 4.4.2.1 — candidate pattern contracts and deterministic generation — accepted with caveats

Implemented in `backend/app/charging/candidates.py` with focused tests in
`tests/energy/test_charging_candidates.py`. This slice defines immutable
request, session, pattern, result, diagnostic, provenance and route-evidence
contracts. It generates bounded, simulator-backed candidates on the versioned
15-minute UTC grid, validates each candidate through Phase 4.3, preserves exact
SOC/energy/power traces, reports structured rejections, and deduplicates with
stable canonical IDs. Default policy bounds are explicit and bound hits are
reported; the resulting library is not claimed complete beyond the policy.

The generator does not select alternatives, implement CP-SAT, persist plans,
or expose APIs. Missing route context remains unresolved/unavailable according
to request policy, and final publication still requires Phase 3 route
re-simulation, exact charging simulation and Phase 4.3 validation.

## Phase 4.4.2.2 — CP-SAT selection and hard constraints — accepted with caveats

Implemented in `backend/app/charging/selection.py` with focused tests in
`tests/energy/test_charging_selection.py`. This slice selects complete
simulator-backed patterns using binary CP-SAT variables and enforces vehicle
and connector exclusivity, fixed-session conflicts, mandatory obligation
ownership, planning-horizon validity, and conservative static station capacity
using simulator station-side traces. It records typed solver status and never
fabricates a schedule after timeout or solver failure.

The objective hierarchy, schedule publication, exact final re-simulation,
route validation, persistence, and API integration remain future work. This
milestone is not the complete Phase 4.4.2 scheduler.

## Phase 4.4.2.2-C — corrective verification and contract stabilization

The simulator now exposes a station power peak alongside each energy average.
Candidate generation and selection consume the peak. Selection validates source
obligations, fixed resources, UTC intervals, aggregate integer bounds and solver
configuration. Pattern IDs bind vehicle and snapshot scope even for empty plans.
The runtime manifest includes the solver. See CHARGING_VALIDATION.md for the
regression matrix and CHARGING_SCHEDULING_FORMULATION.md for the v2 contracts.

## Phase 4.4.2.3.1 — objective formulation and review — accepted with caveats

[Section 9](CHARGING_SCHEDULING_FORMULATION.md#9-lexicographic-objective-hierarchy)
defines the proposed priorities, hard feasible set, integer arithmetic,
sequential proofs, shared budget and canonical tie resolution. The
[decision record](CHARGING_OBJECTIVE_REVIEW.md) covers the four independent
reviews, mathematical examples, contract gaps and future test cases.
This milestone changes documentation only. Selection v2 still solves
feasibility.

## Phase 4.4.2.3.2 — implementation readiness and contract verification — accepted with caveats

`CHARGING_IMPLEMENTATION_READINESS.md` records the verified checkout state,
current candidate-to-feasibility-selector flow, constraint and MVP-objective
traceability, solver/result contract gaps, implementation sequence, test
matrix, scalability risks, unresolved approvals, and four independent
read-only specialist reviews. Current v2 hard feasibility matches its
formulation; the objective optimizer remains unimplemented. Quality gates
reported 207 passing tests and the existing pytest-asyncio deprecation warning.
This is a documentation-only milestone; objective implementation requires a
separate instruction and the acceptance criteria in the readiness report.

## Phase 4.4.2.3.3 — versioned optimization contract and evidence policy — design complete with caveats

`CHARGING_OPTIMIZATION_CONTRACT.md` specifies a separate immutable v1 domain
request/result, objective proof records, lifecycle/status invariants, explicit
vehicle scope and candidate-library completeness bounds, energy-boundary
evidence, opening-relative delay semantics, and optional-obligation gates.
It preserves the formulation's `G,W,N,x` order and exact proof rules. Five
independent review areas were covered; cancellation semantics were refined to
retain evidence for diagnostics while exposing no selected output. Opening
delay approval and common grid-boundary evidence remain prerequisites to
execution. This milestone changes documentation only. Optimizer implementation
requires separate authorization.

## Phase 4.4.2.3.4 — MVP objective evidence closure — accepted with caveats

`CHARGING_MVP_EVIDENCE_AUDIT.md` traces energy values through simulator,
candidate and selector; formalizes the proposed common grid/station-input
boundary, loss separation, W timestamp aggregation, N reconstruction and
canonical ID ordering. Source opportunity/session times and positive-duration
counts are reconstructible after selector validation. Candidate `grid_energy_kwh`
is currently an alias of station-delivered energy at either power basis and
does not prove common grid-side provenance; G remains blocked until evidence
records or validated upstream conversion are supplied. The proposed W policy
is not human-approved. Independent reviews were not available at the agent
thread limit. Documentation only; no optimizer implementation.

## Phase 4.4.2.3.5 — grid energy evidence contract closure — accepted with caveats

`CHARGING_GRID_ENERGY_EVIDENCE.md` defines immutable session boundary and
conversion evidence, explicit acceptance/rejection classifications, exact
conversion and G quantization rules, backward compatibility for the legacy
`grid_energy_kwh` alias, and a regression matrix. The simulator aliases
station-delivered energy as grid energy for both power bases, while candidate
provenance does not establish a common grid boundary or directed upstream
conversion. Existing candidates remain valid for feasibility but cannot
support G without a fingerprint-bound evidence manifest. Four new independent
reviews could not be completed because of the agent-service thread limit.
Implementation and human policy approval remain separate gates.

## Phase 4.4.2.3.6 — evidence origin audit and independent review closure — accepted with caveats

`CHARGING_EVIDENCE_ORIGIN_AUDIT.md` traces input power basis and efficiency
through simulator trace/results, candidate validation/identity, and the
feasibility selector. GRID_INPUT produces modeled station-input energy but
current candidates do not certify a common origin/boundary; BATTERY_OUTPUT
has no upstream conversion evidence. Candidate IDs cover many result values
but omit evidence provenance/conversion and are not recomputed as integrity
proofs. Four independent read-only reviews completed; the contract was refined
to bind source/path/session/result and keep exact rational session quantities
separate from pattern-level rounded Wh. Evidence source, conversion approval,
fingerprint implementation, and W operational approval remain open. No code
or existing fingerprint behavior changed.

## Phase 4.4.2.3.7 — authoritative energy evidence governance — accepted with caveats

`CHARGING_ENERGY_EVIDENCE_GOVERNANCE.md` separates metered, validated
model-derived, operator-declared and unverified evidence; defines independent
approval roles, authority records, conversion scope, scalar-efficiency limits,
append-only lifecycle/revocation and historical-run handling; and specifies
candidate evidence identity vNext migration. Four independent read-only
reviews completed and were reconciled. G is recommended only for reproducible
modeled candidates at one approved boundary; historical meter values are for
validation/calibration, not hypothetical candidate coefficients. No human
approval, production evidence control or optimizer implementation is claimed.

## Phase 4.4.2.3.8 — evidence registry core and candidate-bound validation — implemented with caveats

`backend/app/charging/evidence.py` adds immutable source, authority, issuer,
approval, conversion, registry-snapshot and candidate-manifest contracts; a
versioned SHA-256 evidence identity; and all-library fail-closed G evidence
preflight. It rejects legacy candidates without manifests for G while leaving
the feasibility selector unchanged. Preflight does not reconstruct G and
reports coefficient readiness as `NOT_EVALUATED`. Four independent reviewers
identified path/power-basis/issuer, numeric canonicalization, trust-root and
preflight-to-selector binding issues. Corrections added candidate-derived path
binding, source/conversion issuer checks, exact numeric representation and
trusted-verifier/current-registry hooks. Real identity verification,
persistence, live revocation, planning-scope completeness, project-owner
approvals and optimizer integration remain open. See
`CHARGING_EVIDENCE_IMPLEMENTATION.md`. Final gates passed: 228 tests, Ruff
format/lint, mypy (32 files), compileall and diff check; verdict is ACCEPT WITH
CAVEATS because trusted identity/registry services and optimizer integration
remain outside this phase.

## Phase 4.4.2.3 — optimization implementation — pending

Before implementation, agree on the versioned scope and result contracts
and the operational interpretation of delay and comparable grid energy.
Keep optional scoring gated on explicit skipped-checkpoint evidence.
Require separate verification of prefix proofs, arithmetic, interruptions
and canonical solutions on bounded libraries. Lateness, tariff and wear
remain disabled without the approved data and policy described in §9.

## Later schedule validation and publication — planned

Extract proposed sessions, repeat exact charging simulation from the chained
SOC states, run Phase 4.3 capacity validation and Phase 3 route validation,
and require human review before publication. None of these gates has run
as part of the feasibility selector.

## Phase 4.7 — API, persistence and review workflow — planned

Only after domain and scheduling acceptance, integrate plan persistence,
FastAPI contracts, human review/approval and operational diagnostics.

## Deferred and out of scope for Phase 4.1

No charging code, database migration, API endpoint, frontend work, live routing,
fleet assignment, autonomous control, degradation model or real-world charging
accuracy claim is included in Phase 4.1.
