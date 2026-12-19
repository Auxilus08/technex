# Phase 4.4.2.3.2 — Implementation Readiness and Contract Verification

**Verdict: ACCEPT WITH CAVEATS.** This is a design and code audit of the checkout on 2026-12-19. Phase 4.4.2.3.1 remains the authority for objective order and arithmetic. The current selector is a bounded feasibility selector; it does not implement the objective optimizer described by that authority.

## Verified repository state

- Branch `master`; HEAD `e78eff1c83531279b2dfb5574378a009bff2ed68`; branch reports `ahead 1` of `origin/master`.
- No staged changes were present. Existing unstaged tracked changes: `.github/workflows/quality.yml`, `OPTIMIZATION_MODEL.md`, `README.md`, `TASKS.md`, `backend/Dockerfile`, and `pyproject.toml`.
- Existing untracked work includes the Phase 4 charging docs, `PHASE_4_PLAN.md`, `backend/app/charging/`, and four charging test modules. This audit preserved that work.
- OR-Tools is pinned as `ortools==9.15.6755` in `pyproject.toml`. The selector's test asserts the installed runtime version as `9.15.6755`.
- Current quality gates: `pytest -q` — 207 passed, 1 warning; Ruff format — 71 files formatted; Ruff lint — passed; mypy — 31 source files passed; compileall — passed; `git diff --check` — passed. The warning is pytest-asyncio's deprecated `asyncio.get_event_loop_policy()` use.

## Existing charging selection flow

1. `generate_charging_candidate_patterns` in `backend/app/charging/candidates.py` validates a `CandidateGenerationRequest`, enumerates bounded 15-minute opportunities and station/connector alternatives, invokes the deterministic simulator in `backend/app/charging/model.py`, passes candidate intervals to the Phase 4.3 availability/capacity validator, deduplicates stable pattern IDs and returns diagnostics, truncation/bound information, provenance, and route evidence. Pattern count and candidate generation are policy-bounded; library completeness is not guaranteed.
2. Candidate contracts (`ChargingCandidateSession`, `ChargingCandidatePattern`) retain simulator outputs, SOC and station/grid/battery energy traces, source opportunity, route status, and snapshot provenance. Validation rejects contradictory SOC/energy accounting and ensures the simulator's grid input equals station-delivered energy for this model.
3. `solve_charging_selection` in `backend/app/charging/selection.py` validates request/configuration, station and connector snapshots, fixed bookings, candidate timestamps/horizon/grid, source opportunities and obligation ownership, common per-vehicle snapshots/state, and integer power bounds. It sorts patterns by `pattern_id` before creating Boolean variables.
4. `_capacity_rows` sweeps every candidate trace and fixed-profile event boundary at each station. It rounds station capacity down to W and demands up to W, aggregates co-active candidate profiles by pattern, subtracts fixed load, checks bounds, then adds one inequality per elementary interval. Fixed load beyond station capacity is invalid input.
5. `_solve` creates one Boolean per pattern. It requires exactly one pattern for each vehicle represented in the library; exactly one selected complete pattern for each mandatory obligation; prohibits conflicts against fixed sessions and between patterns; and applies shared station capacity inequalities. It validates the model, calls CP-SAT once, with configured maximum time, seed and one worker, and maps solver status to current `SelectionStatus`.
6. Current result `ChargingSelectionResult` reports selected pattern IDs/patterns, diagnostics, model/solver versions, wall time, status and incumbent presence. `objective_name="feasibility"`, `objective_value=0`, and `best_bound=0` are default placeholders, not computed optimization evidence. There is no cancellation input or separate objective pass budget; the time limit applies to the single feasibility solve.

## Constraint-to-code traceability

| Formulation constraint | Existing implementation | Inputs and current adequacy | Readiness, validation and regression tests |
|---|---|---|---|
| Mandatory obligations are hard; no preference can relax them | `_validate_patterns`, `_solve` in `selection.py`; mandatory IDs and explicit owners | Full mandatory IDs/owners supplied by request; each has a complete candidate alternative or model infeasibility | Preserve. Add tests for proof optimizer retaining hard rows in every pass, missing alternatives and malformed owner maps. Existing selection tests cover ownership and infeasibility. |
| Physical charging feasibility | `model.py`; `_validate_candidate` in `selection.py`; candidate simulator trace in `candidates.py` | Vehicle, curve, station, connector, opportunity and simulator inputs are present in the candidate; candidate generation validates physical session outputs | Revalidate retained candidates at optimizer boundary; test tampered traces and exact selected-plan re-simulation. Existing validator does not publish a schedule. |
| Exactly one pattern per scoped vehicle | `_solve`: `sum(x_p for p of v) == 1` | Scope inferred from vehicles represented by pattern library; no patterns means no vehicle is modeled | Document scope explicitly in versioned request; test empty scope, a vehicle omitted from candidate library, and equality under all objective locks. |
| Mandatory complete obligation coverage | `_validate_patterns` infers mandatory opportunity IDs, checks explicit owner; `_solve` requires one complete opportunity-owning pattern | Complete simulator result and opportunity source are checked; all mandatory obligations upstream must be supplied explicitly | Maintain and independently recheck selected coverage. Tests for duplicate IDs, partial mandatory candidate and no complete alternative. |
| Conflicting pattern exclusion | `_conflict`, `_solve` | Vehicle/connector IDs and half-open UTC intervals; within-pattern ordering validated by pattern contract | Keep pairwise exclusions; optimizer must share these exact rows. Test boundary adjacency and conflict alternatives across objective stages. |
| Fixed-session conflict exclusion | `_validate_fixed`, `_solve` | Fixed bookings, connector snapshots, profile and vehicle IDs required | Existing validator rejects conflicting fixed bookings; candidate-fixed overlap disables pattern. Add objective-pass invariant test that fixed conflicts cannot become feasible after locks. |
| Station shared capacity on exact elementary power intervals | `_capacity_rows` | Simulator peak/station-side traces, fixed power profiles and station capacity. Upper envelopes in W with conservative rounding | Existing formulation calls this exact elementary trace-event intervals (not energy averaging). Retain all event splits and fixed load. Add sweep oracle/property tests, multi-profile and near-boundary overflow tests. |
| Candidate/library bounds and snapshots | `candidates.py` generation policies and provenance; `_validate_patterns` | Pattern identity is stable and scope-bound; generator can truncate and reports generation diagnostics | Optimization result must carry library fingerprint, policy version, counts/truncation and snapshots; reject incomplete evidence when needed. Test differing input order and IDs. |

## MVP objective readiness

MVP order from formulation §9: `lexmin (G, W, N, x₁, …, xₙ)` only when values are supported. Objective optimization is not implemented today.

| Component | Definition and existing candidate data | Gap / proposed implementation area | Validation and regression tests |
|---|---|---|---|
| `G` modeled grid input, Wh | Sum `ChargingCandidateSession.grid_energy_kwh`, currently floating-point simulator output. Session result reconciles grid input with station-delivered energy and separately stores battery energy/loss. | Trace values alone do not establish cross-candidate comparability of upstream boundary, model assumptions or precision. Battery stored energy is not interchangeable with grid input. Add frozen objective-policy/provenance contract and exact integer quantization in a separate optimizer module alongside `selection.py`. | Exact decimal-ratio conversion then documented round-to-even; independently reconstruct selected total; test grid vs stored energy rankings, fractional Wh ties and incompatible boundary rejection. |
| `W` opening-relative start delay, seconds | `ChargingOpportunity.window.start`, candidate session `start`; UTC-aware, 15-minute start grid and opportunity association exist. | No explicit approved operational preference or exact integer delay contract. Use retained opening start for every positive-duration session; reject missing/negative offset under formulation. Add objective extraction in optimizer module. | Test starts at opening, later starts, zero-duration exclusion, multiple sessions, UTC offsets and exact boundaries. Obtain operational approval before activation. |
| `N` positive-duration session count | `ChargingCandidatePattern.session_count` counts `start < end`. | Supports the definition including permitted partial sessions; ensure optimizer recomputes from selected session intervals rather than an untrusted aggregate. | Test zero-duration/empty patterns, positive partial session, and independent result reconstruction. |
| Canonical `x₁…xₙ` | Unique non-empty IDs are validated; patterns are sorted by Python string order before variables. | Required order is ascending case-sensitive UTF-8 bytes; Python Unicode code-point order may differ for non-ASCII IDs. Current sort is not proven equivalent. Must canonicalize bytes explicitly, reject or define invalid ID encoding, then minimize/fix one bit at a time after operational objectives. | Test non-ASCII IDs where UTF-8 byte and code-point order differ, duplicate IDs, bit-zero proof shortcut, interrupted canonical prefix, and final completion flag. |

All MVP objectives need integer-coefficient objective contracts, exact reconstruction and objective-specific preflight. The current `float` score fields must not be reused as proof values.

## Solver contract findings

- Runtime dependency is pinned to OR-Tools 9.15.6755. CP-SAT is imported optionally; absence yields `SOLVER_UNAVAILABLE` before model creation.
- Configuration defaults are 30 seconds, seed 0, one search worker, no search log. Validation rejects any worker count other than one. These are suitable deterministic baseline settings, not performance evidence.
- Current status mapping covers OPTIMAL, FEASIBLE, INFEASIBLE, MODEL_INVALID and UNKNOWN; exceptions become FAILED. Current status semantics describe feasibility of one model only.
- Current single solve has no absolute/relative gap settings. New sequential objective passes must explicitly set both to zero, share one monotonic deadline across base feasibility, objective proofs and canonical bit solves, and account for model reconstruction/validation overhead.
- Existing `_bounded` and `_scale_power` protect power and aggregate capacity arithmetic using `2^62-1`, with decimal string ratio and conservative directional rounding. There is no objective coefficient-sum guard at `2^53-1`, objective quantization/reconstruction, or objective lock implementation.
- `model.Validate()` is called before the current solve only. Future changes/locks require validation after each model mutation. Current solver result extraction checks status before reading values, but there is no independent full witness/lock/objective reconstruction.
- Base INFEASIBLE currently maps to INFEASIBLE. A versioned optimizer must retain that meaning only for the base hard-feasibility model. INFEASIBLE after an established witness on any objective pass (even first) is an invariant failure and must map to FAILED. MODEL_INVALID, UNKNOWN, FEASIBLE and proof-prefix semantics require separate overall status/evidence.
- Result/request changes are necessary: frozen objective profile and disabled-stage reasons; stage/pass evidence; integer objectives and proof flags; overall status, termination reason, incumbent source and validity; operational proof prefix; canonical prefix/completion; remaining/shared budget; optional coverage evidence if activated. Keep versioned separation from v2 feasibility contract as specified in `CHARGING_OBJECTIVE_REVIEW.md`.
- No time-based cancellation or explicit cancellation contract exists. Preserve the last independently validated incumbent on timeout/cancellation as defined by formulation, with no unproved output implied.

## Required implementation sequence

1. Freeze the separate versioned request/result, objective profile, input boundaries/scales, disabled reasons, snapshot/library identity and proof-record schema; obtain approvals for opening-relative delay and comparable grid energy assumptions.
2. Add exact objective input parsing, integer conversion/rounding and per-objective coefficient/domain preflight independently of model construction. Validate every alternative's unrestricted activity bounds.
3. Preserve the existing hard feasible set; factor or reuse it without behavior changes. Validate base model, solve for a witness, and independently verify the selected vector and every hard row.
4. Build enabled `G`, `W`, `N` objective coefficients and check sums ≤ `2^53−1`; reconstruct from integer decisions. Do not enable optional service, lateness, tariff or battery wear without their specified evidence and approvals.
5. Run each objective to proven optimality with zero gaps and shared monotonic budget; validate and lock only a proven integer optimum. Stop on FEASIBLE/UNKNOWN/timeout and preserve the last validated witness and proof prefix.
6. Canonicalize by UTF-8 byte sorted IDs, one bit per solve; fix only a proven bit. Report partial prefix accurately.
7. Validate result status combinations and independent reconstruction; benchmark policy-scale candidate counts before claiming readiness for production use.

## Proposed test matrix

| Area | Required cases |
|---|---|
| Mathematical priority | Small exhaustive libraries proving `G` dominates `W`, `W` dominates `N`, each dominates canonical tie-break; compare CP-SAT result with brute force. |
| Sequential proof | OPTIMAL lock, FEASIBLE stops, UNKNOWN with/without prior witness, timeout at each stage, zero-bit shortcut, no lower stage before proof, objective-pass INFEASIBLE becomes FAILED. |
| Witness and result | Recompute all hard rows and integer scores from selected IDs; invalid solver incumbent; prior witness preserved; empty scoped library distinguished from no witness. |
| Objective inputs | Grid vs battery energy distinction; incompatible grid provenance; exact ratio/half-even; opening-relative delay; zero-duration exclusion; positive partial session count. |
| Canonicalization | UTF-8 byte ordering including non-ASCII; duplicate IDs; interrupted prefix; proven complete only after all bits. |
| Numerical bounds | Each objective separately at `2^53−1` and overflow; unrestricted alternatives at `2^62−1`; signed rows, locks, intermediate products and rounding edges. |
| Hard constraints | All existing constraints persist through every pass; exact event-boundary capacity and fixed bookings; mandatory coverage cannot trade off. |
| Budget/reproducibility | Shared monotonic budget, zero gaps, one worker, seed, solver version, stage elapsed/remaining, repeated identical snapshot. |
| Integration and architecture | Pure domain module remains free of FastAPI/SQLAlchemy; versioned contracts; no API/database/frontend changes in optimizer milestone absent separate approval. |

## Performance and scalability risks

Current candidate policy caps at 32 alternatives per opportunity, two sessions per pattern, 64 patterns per vehicle, 96 start slots, one-day horizon and one CP-SAT worker. Pairwise conflict checks are quadratic in pattern count and pairwise session comparisons; canonicalization adds up to one solve per unique pattern ID, on top of every enabled objective pass. Model validation/rebuild and exact witness checks consume shared wall time. Benchmark typical and upper-bound libraries, record variable/row counts and per-stage timing, and define a supported operating bound before extending policy caps.

## Independent specialist reviews

Four independent read-only specialists inspected the actual repository and authoritative documents. No reviewer modified files.

| Review | Independent finding | Lead reconciliation |
|---|---|---|
| CP-SAT mathematics and semantics | Existing hard-constraint model matches the current v2 feasibility formulation. A valid sequential “prove, lock, continue” scheme is sound only when each pass retains the original feasible set and prior proven equalities. Current result cannot retain pass proofs, validated incumbents or prefix state; objective-pass infeasibility after a witness must be FAILED. | Agrees with code trace. No mathematical disagreement. Preserve current v2 feasibility semantics and create a distinct versioned optimization contract. |
| Charging physics and operational objective correctness | `N` is reconstructible; `W` can be computed from retained opportunity opening and session start but still needs approval; `G` is conditional on common upstream boundary and validated assumptions. `BATTERY_OUTPUT` station energy cannot be assumed comparable grid input. Served ID membership is not completion evidence; provenance omits some future optimization scope/freshness evidence. | Agrees with objective matrix. Explicitly gate `G` on comparable boundary evidence, derive completion from complete simulator transitions, and retain library/snapshot provenance. |
| Numerical correctness and overflow | Current exact decimal-ratio and `2^62−1` guards cover power/capacity, not objective inputs. Objective reconstruction, per-objective `2^53−1` coefficient-sum checks and unrestricted alternatives bounds are absent. Existing float summaries cannot become proof values. | Agrees. Keep solver coefficients and locks as exact integers; introduce objective-specific conversions and independent reconstruction. No current implementation defect is inferred because these features are not claimed to exist. |
| Architecture, API contracts and test strategy | Charging package remains a pure domain boundary with no charging HTTP adapter. Existing tests cover feasibility but not sequential objectives. Separate versioned request/result, exhaustive tiny-library comparisons, timeout/proof-prefix tests and benchmarking are needed before API integration. | Agrees. Optimize and test at domain boundary first; API/persistence remain later milestones. |

### Reconciliation and disagreements

There were no material disagreements among the four reports or with the lead audit. Reviewers independently emphasized the same scope boundary: current selection is feasibility-only and its existing hard constraints align with the v2 formulation. One refinement is explicit: Python string sorting is not the stated UTF-8 byte-order proof for all possible Unicode IDs; implement the byte ordering directly and test non-ASCII identities. The physics reviewer additionally distinguished `GRID_INPUT` from `BATTERY_OUTPUT` candidates: the common field name `grid_energy_kwh` is insufficient evidence of comparability.

## Unresolved decisions and caveats

- Operational approval for opening-relative delay.
- Verified comparability and model/boundary assumptions for upstream grid-energy candidates.
- Complete optional-obligation catalogue, checkpoint evidence and priority-class mapping before optional service/shortfall stages.
- Delivery completion evidence and soft policy before lateness; complete tariff-period energy integration before tariff cost; validated battery-stress model before wear.
- UTF-8 byte canonical ordering needs explicit implementation and tests.
- Runtime benchmark for sequential solves and canonicalization.
- Current candidate library is bounded and potentially truncated; optimality can only be claimed over that supplied library, not fleet-wide operational alternatives.

## Next milestone acceptance criteria

The next implementation milestone may begin under separate instruction only after request/result and policy contracts are reviewed. Acceptance requires: (a) hard-feasibility model matches current v2 behavior; (b) exact `G,W,N` integer objectives have documented evidence and reconstruction; (c) each stage has zero optimality gaps and a shared monotonic budget; (d) no stage proceeds without proof; (e) every incumbent passes independent hard-row and objective checks; (f) timeout/UNKNOWN/FEASIBLE preserve the prior validated witness and exact proof prefix; (g) objective-pass infeasibility becomes FAILED; (h) canonical byte ordering and partial completion are accurate; (i) per-objective and solver arithmetic bounds are tested; (j) the test matrix and upper-bound runtime benchmark pass; and (k) optional/deferred stages remain unavailable unless evidence and approval are supplied.
