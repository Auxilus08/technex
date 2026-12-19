# Phase 4.4.2.3.3 — Versioned Optimization Contract and Evidence Policy

**Status: DESIGN ONLY — ACCEPT WITH CAVEATS.** This document defines the domain contract required before sequential charging optimization. It does not change the current feasibility selector or activate conditional objectives. `CHARGING_SCHEDULING_FORMULATION.md` §§9.1–9.8 remains authoritative for mathematical order, rounding, bounds and proof rules; this document specifies the request/result/evidence boundary around it. Examples are synthetic.

## 1. Contract boundary and compatibility

Introduce a separate immutable domain API, provisionally named `ChargingOptimizationRequestV1` / `ChargingOptimizationResultV1`. Keep `ChargingSelectionRequest`, `ChargingSelectionResult`, and `solve_charging_selection` as the v2 feasibility API. Do not add objective fields to the current v2 result or interpret its zero-valued float score defaults as evidence.

The version string is exactly `charging-optimization-v1`. A future incompatible field meaning, objective scale, coverage rule, state transition, evidence interpretation, or serialization change requires a new major contract version. Reject unsupported versions; never coerce or silently downgrade. Canonical serialized request/evidence data and candidate IDs are fingerprinted with a versioned canonicalization algorithm. A changed input, library, budget, policy, solver configuration, or version is a distinct run, not a resume of old proof.

All records are frozen value objects. Collections are tuples; identifiers and enum values are validated; timestamps are timezone-aware UTC; decimal policy values retain canonical decimal text before integer conversion. Domain contracts import no FastAPI, SQLAlchemy or frontend modules. Serialization adapters are outside the domain package.

## 2. Typed request schema

The following Python-like schema fixes field meaning. Referenced component records are specified below; fields marked as tagged unions must contain exactly one selected variant.

```python
@dataclass(frozen=True, slots=True)
class ChargingOptimizationRequestV1:
    request_id: str
    contract_version: Literal["charging-optimization-v1"]
    model_version: str  # immutable optimizer/formulation implementation ID
    scope: OptimizationScopeV1
    candidate_library: CandidateLibraryRefV1
    objective_profile: ObjectiveProfileV1
    time_budget: SharedTimeBudgetV1
    solver: SolverPolicyV1
    determinism: DeterminismPolicyV1
    evidence_policy: RequiredEvidencePolicyV1
    energy_comparison: EnergyComparisonPolicyV1 | None
    delay_policy: OpeningDelayPolicyV1 | None
    operational_policy_versions: tuple[PolicyVersionRefV1, ...]
    obligation_classes: tuple[PriorityClassV1, ...]  # empty for mandatory-only MVP
```

### 2.1 Scope and candidate library

```python
class VehicleScopeDisposition(StrEnum):
    INCLUDED = "INCLUDED"
    EXCLUDED = "EXCLUDED"


@dataclass(frozen=True, slots=True)
class VehicleScopeEntryV1:
    vehicle_id: str
    disposition: VehicleScopeDisposition
    exclusion_reason_code: str | None
    expected_pattern_count: int | None  # set only for INCLUDED; derived from library manifest


@dataclass(frozen=True, slots=True)
class OptimizationScopeV1:
    scope_id: str
    planning_horizon: TimeWindow
    vehicles: tuple[VehicleScopeEntryV1, ...]  # complete declared roster; unique IDs
    obligations: tuple[ScopedObligationV1, ...]
    fixed_sessions: tuple[ProposedChargingSession, ...]
    fixed_connectors: tuple[ConnectorAvailabilitySpec, ...]
    station_capacities: tuple[StationCapacitySpec, ...]
    scope_fingerprint: str


@dataclass(frozen=True, slots=True)
class CandidateLibraryRefV1:
    library_id: str
    library_version: str
    candidate_policy_version: str
    scheduling_grid_version: str
    generator_model_version: str
    patterns: tuple[ChargingCandidatePattern, ...]
    generation_outcomes: tuple[VehicleGenerationOutcomeV1, ...]
    candidate_count: int
    library_fingerprint: str
    completeness: LibraryCompletenessV1
```

`ScopedObligationV1` has `obligation_id: str`, `owner_vehicle_id: str`, `kind: ObligationKind` (`MANDATORY` or `OPTIONAL`), `source_version: str`, and `catalogue_fingerprint: str`. Every owner is in the declared included vehicle set. Obligation IDs and ownership are unique. Mandatory obligations must agree with the v2 source and explicit promotions. Optional obligations must be enumerated in full before any optional objective is allowed.

`VehicleGenerationOutcomeV1` has `vehicle_id`, `status: CandidateGenerationStatus`, `diagnostics: tuple[CandidateDiagnostic, ...]`, `candidate_count`, `limit_reached: bool`, and `outcome_fingerprint`. Exactly one outcome exists for every included vehicle and none for excluded vehicles. A successful empty outcome is distinct from a failed or missing outcome. A failure diagnostic is blocking even if a summary status says `NO_CANDIDATES` or `LIMIT_REACHED`.

`LibraryCompletenessV1` has `status: LibraryCompletenessStatus` (`COMPLETE_WITHIN_DECLARED_POLICY`, `TRUNCATED`, `FAILED`, `UNKNOWN`), `declared_search_space_fingerprint`, `generator_policy_fingerprint`, `per_vehicle_outcome_fingerprints`, and `meaning: str` fixed to “complete only within the declared generator search policy and input snapshot.” `limit_reached` or any failed/missing outcome prevents `COMPLETE_WITHIN_DECLARED_POLICY`. Even complete-within-policy never means complete over all real-world schedules.

Included vehicles require at least one pattern, including a validated empty pattern when skipping all opportunities is allowed. Zero patterns for an included vehicle is a valid scoped infeasibility witness only if generation completed under the declared policy, all evidence is valid, and solver establishes the base model infeasible. A vehicle expected in scope but missing from candidates is a request/evidence error, not an implicit omission. Excluded vehicles are enumerated with reason and do not receive a decision variable; they are not counted as served or unserved. An empty scope and empty library can be a valid, vacuously feasible scope with an empty decision vector. Candidate patterns referencing absent/excluded vehicles or undeclared obligations are rejected.

The result states `scope_fingerprint`, `library_fingerprint`, included/excluded IDs, `library_completeness`, candidate counts and per-vehicle generation outcomes. Every optimality claim is explicitly bounded to this frozen finite library and the included scope.

### 2.2 Objective profile and policy records

```python
class ObjectiveId(StrEnum):
    GRID_ENERGY_WH = "G_GRID_ENERGY_WH"
    OPENING_DELAY_SECONDS = "W_OPENING_DELAY_SECONDS"
    POSITIVE_SESSION_COUNT = "N_POSITIVE_SESSION_COUNT"
    CANONICAL_PATTERN_BIT = "X_CANONICAL_PATTERN_BIT"


@dataclass(frozen=True, slots=True)
class ObjectiveProfileV1:
    profile_id: str
    profile_version: str
    ordered_objectives: tuple[ObjectiveId, ...]  # canonical bits are implicit final stage
    policy_approval_refs: tuple[str, ...]
    disabled_objectives: tuple[DisabledObjectiveV1, ...]
    profile_fingerprint: str
```

The approved mandatory-only profile orders `G, W, N, x₁…xₙ`. `X_CANONICAL_PATTERN_BIT` cannot appear before `N` or be disabled. For this version, a request that omits or reorders a required profile stage, silently removes an unavailable stage, enables any unsupported stage (`S`, `U`, `L`, `C`, `B`), or has an unexplained disabled stage is `INVALID_REQUEST` or `MISSING_EVIDENCE` before solver creation. Do not silently substitute `W,N,x` when `G` is unsupported. A later formally approved profile may define a supported alternative as a distinct profile/version with explicit policy approval; it is not inferred at runtime.

`DisabledObjectiveV1` contains `objective_id`, `reason_code`, `evidence_policy_ref`, and `approval_ref | None`. Only objectives outside the V1 MVP can be disabled this way; the profile records their nonparticipation and no fabricated coefficient/value is supplied. For current V1 profile, optional service/shortfall, lateness, tariff and battery stress are unavailable and forbidden from the active tuple.

`SharedTimeBudgetV1` contains `max_wall_time_ns: int` (positive, finite integer nanoseconds) and `budget_policy_version: str`. The clock starts immediately before request validation/model work charged to the optimizer and uses a monotonic clock. Solver calls, model validation, witness checking, extraction and canonicalization all consume this one budget. Per-pass remaining time is `max(0, deadline - monotonic_now)`; no pass resets the deadline.

`SolverPolicyV1` contains `solver_name: Literal["OR-Tools CP-SAT"]`, `solver_version: str` (must match installed runtime and approved pin), `absolute_gap_limit: DecimalText` (exact zero), `relative_gap_limit: DecimalText` (exact zero), `max_time_per_call_ns: int | None` (if non-null, capped by remaining shared budget), `random_seed: int` in solver-supported range, `num_search_workers: Literal[1]`, and `parameter_fingerprint: str`. Reject runtime version mismatch or unsupported settings before solving.

`DeterminismPolicyV1` contains `policy_version`, `random_seed`, `num_search_workers: Literal[1]`, `pattern_id_encoding: Literal["UTF8_STRICT"]`, `pattern_order: Literal["UTF8_BYTES_ASCENDING"]`, and `request_fingerprint_version`. This defines repeatability inputs; it does not promise identical wall time or completion under a deadline.

`RequiredEvidencePolicyV1` contains `policy_version`, `required_provenance_fields: tuple[str, ...]`, `require_generation_outcome_per_included_vehicle: Literal[True]`, `require_complete_catalogue_for_optional_scoring: Literal[True]`, `require_compatible_grid_boundary_for_G: Literal[True]`, and `require_approved_opening_delay_policy_for_W: Literal[True]`. Required provenance includes charging model and curve/fallback version; energy model boundary; candidate policy and grid versions; charging, vehicle, station, connector and availability snapshots; route/energy snapshot references when in scope; capacity validator version; fixed-booking snapshot; source opportunity/catalogue version; generator outcome and truncation evidence. Empty or stale required identifiers fail evidence validation.

`PolicyVersionRefV1` contains `policy_id`, `version`, `approval_status: Literal["APPROVED"]`, `approval_ref`, `effective_from_utc`, and `policy_fingerprint`. Policies affecting scope, energy conversion, delay, priorities and candidate generation must be in force over the horizon. Pending or expired approvals do not activate an objective.

For mandatory-only V1, `obligation_classes` is empty. If optional scoring is introduced later, each `PriorityClassV1` has `class_id`, positive integer `rank` (unique, lower is higher priority), non-empty sorted unique `obligation_ids`, `catalogue_fingerprint`, and `approval_ref`. Classes form an exact partition of all optional obligations, without overlap or omission; one default equal class is permitted only when policy explicitly approves no differentiation. V1 rejects non-empty classes because optional evidence is not yet available.

### 2.3 Energy comparison policy

```python
class GridComparisonMode(StrEnum):
    COMMON_GRID_INPUT_BOUNDARY = "COMMON_GRID_INPUT_BOUNDARY"
    APPROVED_SYNTHETIC_LOSSLESS = "APPROVED_SYNTHETIC_LOSSLESS"
    VALIDATED_UPSTREAM_CONVERSION = "VALIDATED_UPSTREAM_CONVERSION"


@dataclass(frozen=True, slots=True)
class EnergyComparisonPolicyV1:
    policy_version: str
    comparison_quantity: Literal["MODELED_GRID_INPUT"]
    boundary_id: str
    boundary_kind: GridComparisonMode
    power_basis_by_candidate: tuple[tuple[str, PowerBasis], ...]
    efficiency_model_refs: tuple[str, ...]
    upstream_loss_treatment: Literal["MODELED", "EXCLUDED_BY_APPROVED_BOUNDARY"]
    conversion_evidence_refs: tuple[str, ...]
    energy_scale: Literal["WH_PER_PATTERN_ROUND_HALF_EVEN_V1"]
    approval_ref: str
    evidence_fingerprint: str
```

Energy meanings are distinct:

| Quantity | Meaning | Use in `G` |
|---|---|---|
| Battery stored energy | Increase in battery energy/SOC after modeled charging losses | Never use as grid input coefficient. |
| Battery-output energy | Power/energy at battery output boundary (`BATTERY_OUTPUT`) | Not comparable to grid input on its own. |
| Charger-side input | Input at an identified charger conversion boundary | Eligible only if this is the declared common comparison boundary or a validated conversion maps it to that boundary. |
| Station/grid-side energy | Energy at the station/grid boundary represented by `GRID_INPUT` | Candidate for G only when boundary ID and assumptions agree across every selectable pattern. |
| Charging conversion losses | Difference between station-delivered and battery-stored energy within the modeled system | Keep separately for audit; do not add a second loss objective to G. |
| Upstream losses outside model | Distribution/transformer or other losses upstream of declared boundary | Explicitly excluded by boundary approval or represented by a validated, versioned conversion. Never assumed empirically. |

For each session, preserve existing simulator values and additionally bind `g_k` to evidence identifying the measuring boundary. `GRID_INPUT` candidates are comparable only when boundary ID, scope, simulator semantics, units and versions match. `BATTERY_OUTPUT` candidates are eligible only if either (a) every compared candidate shares an explicitly approved synthetic lossless upstream assumption, or (b) a validated, versioned conversion supplies grid input for the same boundary and its provenance. Do not infer conversion from a field named `grid_energy_kwh`, efficiency scalar without declared boundary, or equality of values. Current simulator uses station-delivered energy as the grid field; this alone does not establish cross-boundary comparability.

If any candidate that can be selected lacks or conflicts with the required boundary evidence, reject the requested `G` profile with `MISSING_EVIDENCE` for absent evidence or `INVALID_REQUEST` for contradictory evidence. Do not silently drop the candidate, disable G, mix units, or promote battery stored/output energy to grid input. Upstream losses must be either modeled by a cited approved conversion or declared outside the comparison boundary. No empirical accuracy or measured-telemetry claim follows from this policy.

### 2.4 Opening-relative delay policy

```python
@dataclass(frozen=True, slots=True)
class OpeningDelayPolicyV1:
    policy_version: str
    reference: Literal["SOURCE_OPPORTUNITY_WINDOW_START"]
    aggregation: Literal["SUM_PER_POSITIVE_DURATION_SESSION"]
    unit: Literal["WHOLE_SECONDS_CEIL_PER_SESSION"]
    timezone: Literal["UTC"]
    zero_duration: Literal["EXCLUDED"]
    operational_interpretation: Literal["START_DEFERRAL_FROM_CHARGING_OPPORTUNITY_OPENING"]
    approval_ref: str
    policy_fingerprint: str
```

For each selected pattern `p`, eligible sessions are exactly its candidate sessions with `start < end`; each must retain one validated source `ChargingOpportunity` whose ID equals `session.opportunity_id` and whose window is the authoritative source. Let `o(k)` be that opportunity and `a_k = o(k).window.start`. Both `a_k` and `start_k` must be aware UTC timestamps. Define `d_k = start_k - a_k`; reject a negative duration. Convert exact timestamp difference to integer microseconds; coefficient is `ceil(d_k_microseconds / 1_000_000)` seconds, with zero remaining zero. Then `W_p = Σ_k coefficient_k`. Sum each session separately; do not use first/last session, elapsed span, average, or a different opportunity opening. Zero-duration arcs contribute zero and need no delay evidence beyond valid source identity. Multiple sessions are allowed and counted independently. Missing or contradictory source opening evidence yields `MISSING_EVIDENCE` or `INVALID_REQUEST`, never a zero delay.

Operationally W measures start deferral after the declared charging opportunity opens, including unavoidable delay. It does not measure queue time, actual waiting, vehicle arrival/readiness, lost productivity, or driver preference. An opportunity opening alone does not establish any of those. V1 may activate W only with an approved operational policy reference. Until that approval is recorded, the proposed V1 `G,W,N,x` profile is not executable; do not silently omit W or present it as approved.

### 2.5 Optional obligations and skipped-checkpoint evidence

V1 is mandatory-only. Optional `S`/`U` objectives remain unavailable. A future contract requires the entire upstream optional obligation catalogue, fingerprinted and bound to the scope, with exactly one owner and exactly one approved class per obligation. It must include obligations absent from all candidates and an authoritative disposition explaining why each vehicle/opportunity was generated, excluded or skipped.

For every owner-pattern/optional-obligation pair, evidence must identify the chronological checkpoint state on the actual pattern path: obligation ID, vehicle, pattern ID, source checkpoint/route interval, pre-charge or arrival SOC as appropriate, battery capacity, target and minimum SOC, units/precision, energy-model and route snapshot/version, and source fingerprint. Executed obligations require a valid `COMPLETE` simulator transition agreeing with the requested battery energy and target under v2. Partial transitions do not earn completion credit. Skipped obligations require evidence of SOC at that exact checkpoint along the selected pattern's chained state path; initial SOC cannot be substituted unless the checkpoint is physically the initial state. Required and credited battery energy are converted and rounded per formulation §9.3. Catalogue omissions, missing skipped SOC, inconsistent owners, duplicated evidence, missing class membership or ambiguous chronology block optional scoring (`MISSING_EVIDENCE`); contradictory values are `INVALID_REQUEST`. No optional classes are accepted by V1.

## 3. Proof record and exact reconstruction

```python
class ProofStatus(StrEnum):
    PROVEN_OPTIMAL = "PROVEN_OPTIMAL"
    PROVEN_BY_EXACT_SHORTCUT = "PROVEN_BY_EXACT_SHORTCUT"
    FEASIBLE_UNPROVEN = "FEASIBLE_UNPROVEN"
    INTERRUPTED_NO_PROOF = "INTERRUPTED_NO_PROOF"
    NOT_STARTED = "NOT_STARTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class ObjectiveLockV1:
    objective_id: ObjectiveId
    priority_index: int
    exact_integer_value: int
    coefficient_fingerprint: str
    unit: str
    quantization_policy: str


@dataclass(frozen=True, slots=True)
class ObjectiveProofV1:
    objective_id: ObjectiveId
    priority_index: int
    exact_integer_value: int | None
    unit: str
    quantization_policy: str
    proof_status: ProofStatus
    solver_status: SolverStatus | None
    optimality_established: bool
    elapsed_ns: int
    remaining_budget_ns: int
    previous_locks: tuple[ObjectiveLockV1, ...]
    validation: WitnessValidationV1
    coefficient_fingerprint: str
    witness_fingerprint: str | None
    shortcut_reason: str | None


@dataclass(frozen=True, slots=True)
class WitnessValidationV1:
    status: Literal["VALID", "INVALID", "NOT_RUN"]
    hard_constraint_fingerprint: str | None
    reconstructed_objective_value: int | None
    solver_decision_fingerprint: str | None
    diagnostics: tuple[str, ...]
```

`SolverStatus` is the closed mapping of OR-Tools raw `OPTIMAL`, `FEASIBLE`, `UNKNOWN`, `INFEASIBLE`, `MODEL_INVALID`, and `NOT_RUN`; exceptions are recorded as `EXCEPTION`, solver import absence as `SOLVER_UNAVAILABLE`. Preserve raw status name and approved solver version in the containing result/pass diagnostics.

An objective proof can set `optimality_established=True` only when `proof_status` is `PROVEN_OPTIMAL` with solver status `OPTIMAL`, or `PROVEN_BY_EXACT_SHORTCUT` with a documented exact lower-bound argument validated against a valid witness. `FEASIBLE`, `UNKNOWN`, elapsed budget, a floating best bound, or equality of approximate doubles never proves an objective. Require `exact_integer_value is not None`, `validation.status == VALID`, exact independent reconstruction equal to that value, and `previous_locks` equal to the complete earlier contiguous proven prefix. Only then create an `ObjectiveLockV1`. Locks are immutable once established.

For every pass, compute integer coefficients before model construction under the specified exact conversion and overflow policy. After the solver returns a candidate witness, verify the complete Boolean vector, exactly-one vehicle rows, mandatory rows, conflict rows, fixed-session checks, capacity rows and all previous locks independently using integer arithmetic. Reconstruct `Σ_p a_p x_p` from the validated decision bits using arbitrary-precision integers and compare it to the solver's integer expression value; never use `ObjectiveValue()` or `BestObjectiveBound()` as lock values. Record those solver doubles only as advisory diagnostics if needed. Bound each objective coefficient absolute sum by `2^53−1`; check all constraints, activity bounds, lock RHS and intermediate solver-domain values within `2^62−1`, including all mutually exclusive alternatives as formulation §9.5 requires.

Proof records are in priority order. `objective_proof_prefix_length` counts only contiguous proven operational objectives. A failed or interrupted proof has no lock and no lower objective starts. Canonicalization records separately `canonical_prefix_length`, `canonical_complete`, and one proof record per bit; canonicalization cannot begin until all operational objectives in the enabled profile are proven. A canonical bit can be shortcut-proven zero only when the validated witness has bit zero, an exact lower bound establishes the minimum, and the proof record records the shortcut. A bit one requires proof that zero is infeasible under retained locks. Canonical completion requires all unique IDs in UTF-8 byte ascending order to be fixed.

## 4. Typed result and lifecycle contract

```python
class RunStatus(StrEnum):
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    INTERRUPTED = "INTERRUPTED"
    FAILED = "FAILED"


class FeasibilityStatus(StrEnum):
    NOT_RUN = "NOT_RUN"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"


class OptimizationStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    PROVEN_OPTIMAL = "PROVEN_OPTIMAL"
    INTERRUPTED_UNPROVEN = "INTERRUPTED_UNPROVEN"
    FAILED = "FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class CanonicalStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETE = "COMPLETE"
    INTERRUPTED = "INTERRUPTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class ObligationCoverageV1:
    catalogue_fingerprint: str
    mandatory_ids: tuple[str, ...]
    mandatory_completed_ids: tuple[str, ...]
    optional_ids: tuple[str, ...]
    optional_completed_ids: tuple[str, ...]
    optional_partial_ids: tuple[str, ...]
    optional_skipped_ids: tuple[str, ...]
    coverage_complete: bool | None
    evidence_fingerprint: str


@dataclass(frozen=True, slots=True)
class OptimizationDiagnosticV1:
    code: OptimizationDiagnosticCode
    detail: str
    phase: str
    objective_id: ObjectiveId | None
    solver_status: SolverStatus | None


@dataclass(frozen=True, slots=True)
class ChargingOptimizationResultV1:
    request_id: str
    contract_version: Literal["charging-optimization-v1"]
    model_version: str
    run_status: RunStatus
    feasibility_status: FeasibilityStatus
    optimization_status: OptimizationStatus
    canonical_status: CanonicalStatus
    termination_reason: TerminationReason
    has_validated_incumbent: bool
    incumbent_fingerprint: str | None
    incumbent_usable: bool
    incumbent_source_phase: str | None
    selected_pattern_ids: tuple[str, ...] | None
    objective_proofs: tuple[ObjectiveProofV1, ...]
    objective_proof_prefix_length: int
    canonical_prefix_length: int
    canonical_complete: bool
    scope_fingerprint: str
    library_fingerprint: str
    library_completeness: LibraryCompletenessV1
    included_vehicle_ids: tuple[str, ...]
    excluded_vehicle_ids: tuple[str, ...]
    coverage: ObligationCoverageV1 | None
    elapsed_ns: int
    remaining_budget_ns: int
    diagnostics: tuple[OptimizationDiagnosticV1, ...]
    failure: FailureEvidenceV1 | None
```

`TerminationReason` is one of `SUCCESS`, `INVALID_REQUEST`, `MISSING_EVIDENCE`, `SOLVER_UNAVAILABLE`, `BASE_INFEASIBLE`, `TIME_BUDGET_EXHAUSTED`, `CANCELLED`, `MODEL_INVALID`, `OBJECTIVE_PASS_INFEASIBLE`, `INVALID_INCUMBENT`, `SOLVER_EXCEPTION`, `INTERNAL_FAILURE`. `FailureEvidenceV1` stores phase, objective (if any), raw status/exception type, stable diagnostic code and validation detail without secrets or unstable stack text.

Result invariants:

- `has_validated_incumbent` means a complete decision vector passed independent hard-constraint and all-lock validation and is retained in run evidence, identified by `incumbent_fingerprint`; it does not alone authorize returning or using selected IDs. `incumbent_usable` controls whether the result exposes it. `selected_pattern_ids` is non-null only when `incumbent_usable` is true. An empty tuple is a valid incumbent for an empty scope; `None` means no usable selection.
- `feasibility_status=FEASIBLE` iff a validated incumbent exists. `INFEASIBLE` is reserved for a proven base feasibility model with complete valid request evidence. Missing evidence or failed/truncated generation is not infeasibility. `NOT_RUN` means solver did not establish either.
- `optimization_status=PROVEN_OPTIMAL` only if every enabled operational objective is proven and the objective sequence completed. `canonical_status=COMPLETE` only after every canonical bit is proven. `run_status=COMPLETED` plus both proof states establishes the full lexicographic result. Feasibility solver status `OPTIMAL` alone never implies either.
- `optimization_status=INTERRUPTED_UNPROVEN` means a stage was started but not proven; it may coexist with a validated incumbent and an earlier proof prefix. A later `FEASIBLE` witness can replace the saved incumbent only if it passes all checks and improves the current stage; retain the prior witness on equality. `UNKNOWN` has no readable new witness.
- No objective score or selected IDs are exposed without a validated incumbent. Proof records may contain exact earlier proven values after interruption, but not fabricated suffix scores. `coverage=None` for rejected/missing evidence or before a valid incumbent. V1 optional lists are empty; for V1, `coverage_complete` is true only when all mandatory IDs are complete and all scoped vehicle decisions exist; it does not claim optional catalogue completeness.
- On deliberate cancellation, a previously validated incumbent and proof prefix may be retained internally by fingerprint for diagnostics/audit (`has_validated_incumbent` may be true), but `incumbent_usable` is false and `selected_pattern_ids` is `None`, as required by formulation §9.7. Cancellation cannot expose a plan as a usable result.
- Overall lifecycle, feasibility, optimization and canonical status are independent axes. Diagnostics can coexist with a summary status, so consumers must inspect both status and diagnostic records.

## 5. Status transitions and interruption behavior

```text
validate request/evidence
  ├─ invalid / missing evidence / solver mismatch → REJECTED; feasibility NOT_RUN
  └─ valid → base feasibility solve
       ├─ INFEASIBLE → COMPLETED + feasibility INFEASIBLE + BASE_INFEASIBLE
       ├─ MODEL_INVALID / unavailable / exception → FAILED; no incumbent
       ├─ UNKNOWN / budget exhausted, no validated witness → INTERRUPTED; feasibility NOT_RUN
       └─ FEASIBLE or OPTIMAL + validated witness → feasibility FEASIBLE
            └─ sequential objective proofs; each next stage starts only after proof
                 ├─ OPTIMAL + validated/reconstructed witness → append immutable lock
                 ├─ FEASIBLE / UNKNOWN / budget / cancellation → INTERRUPTED; retain validated incumbent and prefix
                 ├─ INFEASIBLE after witness → FAILED + OBJECTIVE_PASS_INFEASIBLE
                 ├─ invalid witness / MODEL_INVALID / exception → FAILED; retain prior evidence for diagnostics
                 └─ all operational objectives proven → canonical bit sequence
                      ├─ all bits proven → COMPLETED; optimization PROVEN_OPTIMAL; canonical COMPLETE
                      └─ interrupted → INTERRUPTED; keep canonical prefix incomplete
```

Base CP-SAT `FEASIBLE` or `OPTIMAL` establishes a feasibility witness only after independent validation. It does not prove any objective. Base `INFEASIBLE` means no feasible choice in this supplied, validated, bounded candidate library and declared scope; it is not a claim that no operational plan exists. An objective pass returning `INFEASIBLE` after a validated base witness is an invariant failure, including before the first objective lock, and maps to `FAILED`, never base infeasibility.

Timeout before any witness: `INTERRUPTED`, feasibility `NOT_RUN`, no incumbent, no objectives started. Timeout after base witness but before first objective proof: `INTERRUPTED`, feasibility `FEASIBLE`, incumbent retained and usable, objective prefix zero. Timeout after one or more proofs: same, with contiguous earlier proofs and locks retained and suffix `NOT_STARTED`/`INTERRUPTED_NO_PROOF`. A stage `FEASIBLE` result may update incumbent only under the exact validation and current-stage improvement rule; it cannot lock or start a lower priority. `UNKNOWN` contributes no solver assignment. Deliberate cancellation is terminal `INTERRUPTED` with reason `CANCELLED`; retain prior witness/proof evidence for diagnostics only and expose no selected output. Timeout during canonicalization retains full operational proof prefix and any validated canonical bits, but canonical completion is false and overall run is interrupted.

## 6. Validation rules and API compatibility

Preflight rejects before CP-SAT: wrong contract/model/profile version; malformed or duplicate IDs; non-UTC, reversed or over-horizon timestamps; conflicting scope and library rosters; missing included-vehicle outcome; failed generation diagnostics; incomplete mandatory owner map; undeclared pattern references; noncanonical or mismatched fingerprints; invalid snapshot freshness; enabled unsupported objectives; absent objective approval; missing/incompatible energy boundary evidence; unapproved delay policy; solver version/config mismatch; nonzero gap; worker count other than one; invalid budget; missing required provenance; invalid priority catalogue; any integer conversion or bound overflow. Distinguish `MISSING_EVIDENCE` from contradictory `INVALID_REQUEST` and solver absence.

The new domain contract is additive. Existing imports/behavior/tests for charging simulation and v2 feasibility remain stable. No HTTP request/response, DB schema, event, or frontend contract is introduced in this milestone. If later exposed by an API, create an explicit adapter with schema version, serialize large exact integer values as decimal strings if clients may be JavaScript-number consumers, and never round-trip proof integers through JSON floating-point. API results must not collapse separate statuses or omit proof prefix/coverage scope.

## 7. Synthetic contract examples

### Complete mandatory-only result

```text
request: v1 profile G,W,N,x; two included vehicles; one complete pattern per vehicle;
         common approved GRID_INPUT boundary; approved W policy; 10 s total budget
result: run=COMPLETED, feasibility=FEASIBLE, optimization=PROVEN_OPTIMAL,
        canonical=COMPLETE, incumbent=true, G=21000 Wh, W=1800 s, N=2,
        proof_prefix=3, canonical_prefix=2, selected IDs in canonical order
```

All values here are synthetic. A completed profile with no optional obligations reports empty optional lists and does not invent shortfall scores.

### Incomparable energy candidates

```text
request: profile G,W,N,x; one candidate is GRID_INPUT at boundary grid-A;
         another is BATTERY_OUTPUT with no approved lossless policy/conversion
result: run=REJECTED, feasibility=NOT_RUN, optimization=NOT_STARTED,
        incumbent=false, termination=MISSING_EVIDENCE, selected IDs=null
```

The system does not remove the second candidate or silently continue with W.

### Timeout after the first proof

```text
base witness validated; G proved at 21000 Wh and locked; W times out as UNKNOWN
result: run=INTERRUPTED, feasibility=FEASIBLE, optimization=INTERRUPTED_UNPROVEN,
        canonical=NOT_STARTED, incumbent=true, proof_prefix=1,
        selected IDs are the retained validated witness, no W/N/canonical lock
```

### Expected vehicle missing from candidate library

```text
scope includes vehicle V-3; no generation outcome or exclusion exists for V-3
result: REJECTED / MISSING_EVIDENCE; no solver invocation and no infeasibility claim
```

## 8. Test matrix for contract implementation

| Contract area | Required tests |
|---|---|
| Versioning and validation | Exact supported version; reject unknown version; duplicate/mismatched IDs and fingerprints; unsupported objectives; invalid policy approval and solver configuration; no solver call on invalid/evidence failure. |
| Scope and library | Included/excluded roster; missing included vehicle; included empty-pattern generation; complete vs truncated/failed outcomes; empty scope/library; pattern for excluded vehicle; optimality scope reported only for frozen library. |
| Energy evidence | Common GRID_INPUT boundary; mismatched boundary rejection; BATTERY_OUTPUT with approved synthetic lossless reference; validated upstream conversion; missing conversion and contradictory basis; no field alias treated as evidence; preserve separate battery/station/loss quantities. |
| Delay | UTC source opening and start; exact-open zero; fractional second ceiling; multiple sessions sum per source opening; zero-duration excluded; negative and missing opening rejected; approval absent disables execution by rejection. |
| Objective proof/result invariants | FEASIBLE/UNKNOWN cannot prove; exact shortcut criteria; integer reconstruction mismatch; incomplete prior locks; no lower stage without proof; empty selection versus no incumbent; no optimal claim from feasibility OPTIMAL. |
| Lifecycle | Base infeasible vs objective-pass infeasible; timeout before witness/after witness/after prefix/during canonicalization; cancellation; solver unavailable; model invalid; exception; invalid incumbent; preserve prior validated witness. |
| Optional evidence | V1 rejects optional classes; future-gated fixtures for full catalogue, unique owner/class, complete transition, skipped checkpoint SOC and energy shortfall rounding. |
| Architecture/reproducibility | Frozen tuple records; domain imports remain independent from web/DB; canonical fingerprints and UTF-8 byte order; JSON exact integer transport; no API/DB migrations in contract-only task. |
| Mathematical oracle | Tiny-library exhaustive enumeration for `G,W,N,x`; reversed input order; locks and proof prefix; exact conversion/overflow at `2^53−1` and `2^62−1`. |

## 9. Independent specialist review and reconciliation

Independent read-only reviews were completed in five requested areas. More than one reviewer examined delay and contract/numerical details. The prior Phase 4.4.2.3.2 review is not counted as a review of this milestone.

| Specialty | Independent findings | Lead reconciliation |
|---|---|---|
| CP-SAT proof and lifecycle | Separate feasibility, objective, incumbent and canonical statuses; objective-pass `INFEASIBLE` contradicts any validated base witness and is `FAILED`; `UNKNOWN` provides no new assignment; stage `FEASIBLE` cannot advance proof; retain prior witness; cancellation differs from timeout because cancellation exposes no selected output; empty valid witness needs explicit representation. | Adopted. Added separate `incumbent_usable` and retained `incumbent_fingerprint`; cancellation now retains evidence only and suppresses selected IDs per formulation §9.7. |
| Charging physics and energy evidence | Candidate energy fields reconcile internally but common grid boundary is not proven by the `grid_energy_kwh` name. `BATTERY_OUTPUT` requires common approved synthetic lossless assumption or validated upstream conversion. Keep stored energy, station energy, modeled loss and upstream losses distinct. | Adopted. Enabled G rejects missing or incompatible evidence before solver; no candidate dropping or silent profile fallback. |
| Operational delay | Opening timestamp is source opportunity `window.start`; use each positive-duration session's exact start; sum separately; zero duration excluded; negative/missing evidence rejected; W is deferral, not queue/wait. Operational approval remains needed. | Adopted. Fractional-second concern was resolved by the formulation's explicit `sec⁺` definition and microsecond-ceiling rule; exact integer microseconds avoid floats. Approval remains open. |
| Numerical correctness and typed contracts | Float result placeholders cannot represent proof; exact objective reconstruction, strict bounds, immutable nested evidence/fingerprints and versioned policy are required. No locks from CP-SAT double fields. | Adopted. Proof values are integer-only with independent witness reconstruction and `2^53−1` / `2^62−1` guards. |
| API architecture, compatibility and scope | Keep new API in pure charging domain; existing v2 remains stable. Explicit roster and per-vehicle generation outcomes are required; library identity does not prove completeness. Results must bound optimality to finite library; optional catalogue/checkpoint evidence remains gated. | Adopted. Scope enumerates included/excluded vehicles and generation outcomes; no HTTP/DB contract introduced. |

### Reconciliation and disagreements

No specialist disputed the mathematical objective order or boundary distinctions. One delay reviewer requested resolving fractional-second policy before implementation; the formulation already specifies `sec⁺(d) = ceil(max(0, d in integer microseconds) / 1,000,000)`, so this design adopts that exact ceiling conversion. A lifecycle review emphasized that formulation §9.7 treats cancellation differently from timeout: cancellation may retain evidence for diagnostics but exposes no selected output. The initial draft did not encode that usability distinction; it has been corrected with separate retained-incumbent and usable-incumbent fields. This follows the established formulation rather than changing it.

## 10. Unresolved approvals and next milestone gate

The follow-up evidence audit is recorded in
[CHARGING_MVP_EVIDENCE_AUDIT.md](CHARGING_MVP_EVIDENCE_AUDIT.md). It confirms
that current candidate fields reconcile internally but do not establish a
common grid-input boundary for `G`, especially for `BATTERY_OUTPUT` candidates.
It also confirms the W/N reconstruction paths and the ASCII identity behavior
of the current generator.

The detailed typed evidence and conversion semantics are specified in
[CHARGING_GRID_ENERGY_EVIDENCE.md](CHARGING_GRID_ENERGY_EVIDENCE.md). Existing
`grid_energy_kwh` remains a backward-compatible station-energy alias; the
optimization evidence manifest, not that alias, establishes G comparability.

- Obtain explicit operational approval for opening-relative delay as a preference. Until then V1 cannot execute its proposed `G,W,N,x` profile.
- Approve common modeled grid-input boundary and either approved synthetic lossless assumption or validated upstream conversion for every selectable candidate. Verify simulator field semantics at each boundary.
- Approve the immutable scope roster/exclusion authority and what evidence makes generation complete within the declared policy.
- Specialist reviews completed for this contract; resolve any remaining implementation-time validation findings before coding.
- Optional obligation catalogue, checkpoint SOC evidence and priority classes remain absent; optional optimization remains disabled.
- Lateness, tariff-period integration, battery-wear proxy, API/persistence and publication validation remain deferred.
- Benchmark sequential passes and one canonical solve per pattern ID against the shared budget after implementation.

The next milestone can implement the optimizer only after separate authorization and acceptance of this request/result contract, energy and delay approvals, required evidence sources, and specialist review. Its acceptance tests must include this matrix, the authoritative formulation's arithmetic/proof cases, exhaustive tiny-library comparison, and performance benchmarks. No implementation is authorized by this design document.
