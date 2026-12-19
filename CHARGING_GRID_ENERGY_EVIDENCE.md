# Phase 4.4.2.3.5 — Grid Energy Evidence Contract Closure

**Status: DESIGN ONLY — ACCEPT WITH CAVEATS.** This contract defines evidence required for G. It does not change simulator outputs or implement objective calculation. Project-owner decisions listed in the assignment are recorded as proposed policy; no human approval is claimed. G remains unavailable for current candidates until compatible boundary evidence is supplied.

The evidence-origin audit and independent-review reconciliation are recorded
in [CHARGING_EVIDENCE_ORIGIN_AUDIT.md](CHARGING_EVIDENCE_ORIGIN_AUDIT.md).
Authority classes, approvals, lifecycle and G eligibility are governed by
[CHARGING_ENERGY_EVIDENCE_GOVERNANCE.md](CHARGING_ENERGY_EVIDENCE_GOVERNANCE.md);
its normative policy supersedes earlier illustrative boundary wording here.

## 1. Verified energy path and evidence gap

The current flow is `ChargingSessionRequest` → `simulate_charging_session` in `backend/app/charging/model.py` → `ChargingSessionResult` and trace in `backend/app/charging/types.py` → `ChargingCandidateSession` validation/properties and `ChargingCandidatePattern` aggregates in `backend/app/charging/candidates.py` → feasibility-only `selection.py`.

| Quantity | Current location | Semantics and invariant |
|---|---|---|
| Battery stored energy | Per trace and `ChargingSessionResult.battery_stored_energy_kwh` | Integrated energy added to battery and used for SOC. It is not station/grid input. |
| Station-delivered energy | Trace and `ChargingSessionResult.station_delivered_energy_kwh` | Integrated energy at the declared connector/station boundary. Candidate validation checks trace reconciliation. |
| `grid_energy_kwh` | `ChargingSessionResult.grid_energy_kwh` | `model.py` assigns it directly from station energy for both power bases. Candidate validation requires equality to station-delivered energy. It is a legacy alias, not proof of an upstream grid boundary. |
| Charging loss | `ChargingSessionResult.charging_loss_kwh` | `max(0, station_energy - stored_energy)` within the simulator's modeled boundary. Candidate validation checks station = stored + loss within tolerance. Keep separately; do not add to G again. |
| Power basis | `ChargingConnectorSpec.power_basis`, candidate session `power_basis`, station/connector availability snapshots | `GRID_INPUT` means supplied connector power is grid/charger input under model semantics. `BATTERY_OUTPUT` means battery-boundary power; simulator requires efficiency 1.0. It provides no upstream grid conversion. |
| Efficiency | Connector `efficiency`; charging provenance has `efficiency_source` and assumptions | For GRID_INPUT it maps input power to battery power in the simulator. For BATTERY_OUTPUT the required value 1.0 is a model constraint, not evidence of upstream efficiency. Provenance does not currently retain a typed, boundary-directed upstream conversion. |
| Provenance | `ChargingProvenance`, `CandidateProvenance`, result model/curve versions and candidate policy/grid/snapshot IDs | Useful source/version evidence, but no explicit common objective boundary ID, quantity-at-boundary tag, or upstream conversion record/output. |
| Objective G | Not implemented in selector | No current objective conversion, comparable-boundary validation, integer coefficient or reconstruction exists. |

The precise ambiguity occurs at simulator result construction: `grid_energy_kwh = station_energy_kwh` regardless of `PowerBasis`. Candidate validation then verifies this alias, not whether station energy lies at the common grid-input comparison boundary. The binary equality makes values internally consistent but does not establish compatible meanings across candidates.

## 2. Immutable evidence types for the future optimization boundary

Use the following separate immutable records in the optimizer domain contract. They are design types, not code changes in this milestone. Do not duplicate the simulator's stored/station/loss quantities; this evidence references their validated result fields and adds only missing boundary and conversion semantics.

```python
class EnergyQuantity(StrEnum):
    BATTERY_STORED = "BATTERY_STORED"
    BATTERY_OUTPUT = "BATTERY_OUTPUT"
    STATION_INPUT = "STATION_INPUT"
    GRID_INPUT = "GRID_INPUT"
    CHARGING_LOSS = "CHARGING_LOSS"


class EnergyUnit(StrEnum):
    KWH = "kWh"


class EnergyBoundaryKind(StrEnum):
    BATTERY_TERMINALS = "BATTERY_TERMINALS"
    CONNECTOR_INPUT = "CONNECTOR_INPUT"
    STATION_BUS = "STATION_BUS"
    GRID_METER = "GRID_METER"
    DECLARED_MODEL_BOUNDARY = "DECLARED_MODEL_BOUNDARY"


class EnergyEvidenceStatus(StrEnum):
    VALID = "VALID"
    MISSING = "MISSING"
    INCOMPATIBLE = "INCOMPATIBLE"
    INVALID = "INVALID"


@dataclass(frozen=True, slots=True)
class ExactEnergyRatioV1:
    numerator: int
    denominator: int  # strictly positive; quantity is numerator / denominator kWh


@dataclass(frozen=True, slots=True)
class EnergyBoundaryRefV1:
    boundary_id: str
    kind: EnergyBoundaryKind
    quantity: EnergyQuantity
    unit: EnergyUnit
    power_basis: PowerBasis
    model_id: str
    model_version: str
    semantics_fingerprint: str


@dataclass(frozen=True, slots=True)
class EfficiencyConversionV1:
    conversion_id: str
    version: str
    input_boundary_id: str  # GRID_INPUT boundary
    input_quantity: EnergyQuantity
    output_boundary_id: str  # BATTERY_OUTPUT boundary
    output_quantity: EnergyQuantity
    direction: Literal["OUTPUT_EQUALS_INPUT_TIMES_EFFICIENCY"]
    efficiency_decimal: str
    evidence_source: str
    approval_ref: str
    valid_for_scope_fingerprint: str
    valid_from_utc: datetime
    valid_until_utc: datetime
    path_fingerprint: str
    conversion_fingerprint: str


@dataclass(frozen=True, slots=True)
class SessionEnergyEvidenceV1:
    candidate_session_id: str
    simulator_result_fingerprint: str
    session_start_utc: datetime
    session_end_utc: datetime
    station_boundary: EnergyBoundaryRefV1
    battery_boundary: EnergyBoundaryRefV1
    source_origin_ref: str
    source_value_fingerprint: str
    conversion: EfficiencyConversionV1 | None
    grid_objective_boundary: EnergyBoundaryRefV1
    upstream_loss_policy: Literal["INCLUDED_BY_CONVERSION", "EXCLUDED_AT_DECLARED_BOUNDARY"]
    validation_status: EnergyEvidenceStatus
    evidence_fingerprint: str


@dataclass(frozen=True, slots=True)
class GridEnergyCoefficientV1:
    candidate_session_id: str
    source_quantity: EnergyQuantity
    source_energy_kwh: ExactEnergyRatioV1
    grid_input_energy_kwh: ExactEnergyRatioV1
    conversion_fingerprint: str | None
    grid_boundary_id: str


@dataclass(frozen=True, slots=True)
class PatternGridEnergyCoefficientV1:
    pattern_id: str
    grid_input_wh: int
    quantization_policy: Literal["PATTERN_SUM_KWH_TO_WH_ROUND_HALF_EVEN_V1"]
    source_session_ids: tuple[str, ...]
    evidence_fingerprint: str
```

`PowerBasis` remains the existing enum for rated-power semantics. It does not by itself fully identify an energy measurement boundary. `EnergyBoundaryRefV1` is authoritative for quantity and boundary. Do not add a second efficiency scalar outside `EfficiencyConversionV1`; the charging simulator's local connector efficiency remains a different field with its existing defined direction and behavior.

`SessionEnergyEvidenceV1.validation_status` is a derived result of current
preflight validation, never a caller-asserted trust value. It is recomputed
from the evidence payload, candidate/result digests, active approval snapshot
and applicable policy at each new run.

For each session, reference existing simulator result/trace values using `simulator_result_fingerprint`, and validate accounting against existing tolerance rules before making evidence VALID. `source_origin_ref` must identify an authoritative station/connector/model declaration for direct GRID_INPUT or an approved conversion source; a boundary label supplied only by the caller is insufficient. `source_value_fingerprint` binds the exact source-side quantity and source boundary. Bind evidence to the session interval, candidate session ID, full simulator result, model version, scope and path. Conversion validity must cover the exact session interval and declared path. The conversion is only for mapping a source quantity to the common objective quantity; it never mutates simulator output or stored/station/loss accounting.

## 3. Boundary and conversion rules

### 3.1 Direct GRID_INPUT

~~
Direct evidence is valid only when the simulator input/output contract explicitly says the station-delivered quantity is measured at the declared common objective boundary, `quantity=GRID_INPUT`, `power_basis=GRID_INPUT`, boundary ID and semantics fingerprint match every candidate, and no undeclared upstream losses are being inferred. The coefficient source is the validated session station-delivered/grid-alias amount at that boundary. The field name `grid_energy_kwh` alone is not the evidence.
~~

Normative rule: direct model-derived GRID_INPUT may support G only when an
approved simulator contract defines the exact station-delivered quantity at
the common boundary and an authoritative source record binds that declaration
to the exact candidate result. This is modeled energy, not a meter reading. A
metered value is calibration/validation evidence unless a separately approved
retrospective objective establishes an exact observed-session match. Boundary
labels or `grid_energy_kwh` alone are insufficient.

### 3.2 BATTERY_OUTPUT conversion

`BATTERY_OUTPUT` is never directly accepted as G. It needs a scope-approved, validated conversion from the common grid input boundary to the battery output boundary. This version supports an explicit multiplicative energy efficiency only:

```text
measured_battery_output_kWh = grid_input_kWh × η
grid_input_kWh = measured_battery_output_kWh / η
```

The normative record keys are `input_boundary_id`/`input_quantity` for the
grid-side input and `output_boundary_id`/`output_quantity` for the battery-side
output. The direction is always forward GRID_INPUT → BATTERY_OUTPUT; only the
arithmetic used to reconstruct G from an observed battery-side quantity is
inverted.

**Schema precedence:** the immediately following legacy explanatory paragraph
uses conceptual `source`/`target` wording and names that are not the record
fields. Where it conflicts with the typed schema above, the typed
`input_boundary_id`/`output_boundary_id` schema and forward direction above
are normative; do not implement the conceptual field names.
~~

where the conversion record explicitly defines `target_equals_source_times_efficiency`, source is grid-input and target is battery-output; algebraically the recorded direction gives `battery_output = grid_input × η`, so conversion to grid input divides source battery-output energy by η. Conversion records therefore store `source_boundary_id=GRID_INPUT`, `source_quantity=GRID_INPUT`, `target_boundary_id=BATTERY_OUTPUT`, `target_quantity=BATTERY_OUTPUT`, despite the value being reconstructed from the latter quantity. To avoid direction ambiguity, the future schema should use explicit `input_quantity/input_boundary` and `output_quantity/output_boundary`: for this case input is grid, output is battery, with `battery = grid × η`. The optimizer applies the inverse only to derive grid input from battery output.

`η` is parsed from bounded canonical decimal text to an exact integer ratio. Require `0 < η ≤ 1`, finite canonical text, declared conversion direction, source and target boundary IDs/quantities, model/version, evidence source, approval, scope binding and fingerprint. No inference from connector efficiency, curve, station rating, model assumptions or matching numeric values is allowed. A declared synthetic lossless conversion uses exactly η=1 and an explicit approval/reference; it is still an assumption, not empirical evidence.

**Direction correction for schema implementers:** the data record must say conversion maps GRID_INPUT → BATTERY_OUTPUT; the optimizer may invert that mapping to compute G from a BATTERY_OUTPUT measurement. Reject a conversion record whose declared direction is BATTERY_OUTPUT → GRID_INPUT unless it defines the forward physical mapping precisely; do not ambiguously store a reciprocal “efficiency.”

Upstream conversion losses included by η are accounted for once through the conversion. Charging loss between station and battery remains the simulator's separate `charging_loss_kwh`. Losses upstream of the declared grid boundary are excluded only by explicit boundary policy; no further losses are inferred.

~~

Normative rule: parse η from bounded canonical decimal text as an exact ratio
and require `0 < η ≤ 1`. Bind the approval, source, scope, model/version,
validity interval and conversion path to the session evidence. Do not infer η
from connector efficiency or simulator assumptions. Apply the inverse only to
reconstruct grid input from battery output. Conversion losses are accounted
once by that conversion; simulator charging loss remains a separate quantity.
No unmodeled upstream loss is inferred.

## 4. Evidence decision matrix

| Evidence case | Classification | G behavior |
|---|---|---|
| Valid GRID_INPUT energy at the same declared boundary, model semantics and unit for all alternatives; trace accounting valid | `VALID` | Accept direct station/grid input value. |
| BATTERY_OUTPUT with valid approved GRID_INPUT→BATTERY_OUTPUT conversion, matching scope/boundaries/version, invertible η | `VALID` | Reconstruct grid input by exact division by η. |
| BATTERY_OUTPUT without conversion record | `MISSING` | Reject G-enabled request before solver. |
| Mixed power bases, each mapped by valid evidence to the same target grid boundary | `VALID` | Accept normalized grid coefficients; preserve original basis per session. |
| Mixed power bases with no common target boundary or inconsistent boundary IDs | `INCOMPATIBLE` | Reject G-enabled request. |
| Missing efficiency for a conversion | `MISSING` | Reject G-enabled request. |
| η nonnumeric, noncanonical, nonfinite, zero, negative or >1 | `INVALID` | Reject evidence/request; never repair or clamp. |
| Conversion evidence conflicts with connector efficiency, provenance source/version, scope fingerprint or declared boundary | `INCOMPATIBLE` or `INVALID` according to contradiction | Reject before solver. |
| Unknown/unsupported boundary kind or quantity | `INCOMPATIBLE` | Reject; no generic alias/fallback. |
| Missing simulator/model version, curve version where used, evidence source or required fingerprint | `MISSING` | Reject G-enabled request. |
| `grid_energy_kwh != station_delivered_energy_kwh` beyond existing candidate tolerance | `INVALID` | Existing candidate validation rejects; no objective coefficient. |
| Station energy does not reconcile to battery stored energy + charging loss under existing tolerance | `INVALID` | Reject candidate before objective construction. |
| Battery/station trace integral does not reconcile to corresponding session result | `INVALID` | Reject candidate before objective construction. |
| Existing `ChargingProvenance.efficiency_source` string without directed conversion semantics | `MISSING` | Insufficient for converting BATTERY_OUTPUT to grid input. |

Aggregate evidence classification over all candidate sessions selectable by the profile: all must be valid and normalize to the identical `grid_objective_boundary` fingerprint. Any MISSING yields a missing-evidence rejection; any incompatible or invalid item rejects the request with that classification. Do not drop the offending candidate, disable G, compare raw source quantities, or substitute a different profile.

## 5. Energy accounting and objective arithmetic

Retain existing simulator invariants unchanged:

```text
trace battery integrals = result.battery_stored_energy_kwh
trace station integrals = result.station_delivered_energy_kwh
requested battery energy = stored + unserved
station delivered = stored + charging_loss
legacy grid_energy_kwh = station_delivered_energy_kwh (compatibility invariant only)
```

The last equality is not a declaration that both values are grid-input energy for every `PowerBasis`. Do not silently change its meaning. Keep station/battery charging losses separately represented; G is the normalized grid-input energy only, not grid input plus charging loss.

For every session, parse raw simulator float energy using the formulation's shortest round-trip decimal representation. Parse efficiency from bounded canonical decimal text into an exact numerator/denominator ratio. Carry source and normalized grid energy as exact rational kWh (`ExactEnergyRatioV1`); do not round conversion output per session or serialize a rounded decimal as the arithmetic source. Add exact rational session quantities per pattern, then convert the pattern total to Wh and round once, half-even: `G_p = roundEven(1000 × Σ_k g_k)`. Store integer Wh only on `PatternGridEnergyCoefficientV1`, not on a per-session record. Retain source value fingerprint, exact normalized ratio, conversion fingerprint, and pattern integer coefficient for audit. Objective reconstruction sums selected integer pattern coefficients, not floating aggregates.

Apply formulation bounds independently: every coefficient/constraint activity and intermediate domain value within `2^62−1`; each objective's absolute coefficient sum ≤ `2^53−1`, including mutually exclusive alternatives. Preflight numerator/denominator multiplication, division and rounding before model creation. Reject overflow, malformed values, excessive precision/exponents, Boolean inputs and nonfinite values; never wrap or saturate. Exact round-half-even rule: divide absolute numerator by denominator, compare twice the remainder with denominator, increment above half or at half only when quotient is odd, then restore sign (energy inputs are nonnegative). No floating coefficients enter CP-SAT.

## 6. Backward compatibility and migration

- Preserve `ChargingSessionResult.grid_energy_kwh` and its existing equality to `station_delivered_energy_kwh` for current simulator/candidate consumers. Do not reinterpret existing stored objects or rename fields as part of this design.
- Existing candidate patterns lack an explicit common energy boundary and directed upstream conversion evidence. They remain valid inputs to the v2 feasibility selector, but a G-enabled optimizer must reject them unless a separate immutable `SessionEnergyEvidenceV1` manifest is supplied and fingerprint-bound to the exact candidate session/result, scope and model versions.
- Candidate contract evolution may add optional evidence metadata in a future explicitly versioned candidate-library format. The safer initial integration is an optimizer-side evidence manifest keyed uniquely by `candidate_session_id` plus result fingerprint, then bind its fingerprint into the optimization request and result. Missing manifest entries reject G. Never infer old data's evidence from its field names.
- If the candidate generation contract itself changes, increment its version and update pattern identity/fingerprints so old and new evidence cannot be mixed. No DB migration is justified: this is immutable optimization evidence in the domain/library contract, not persisted schema. Persistence is a later milestone.

## 7. Deterministic regression test matrix

| Test group | Required cases |
|---|---|
| Accepted evidence | Direct GRID_INPUT common boundary; BATTERY_OUTPUT converted with approved η and scope; mixed bases both normalized to identical target boundary; approved η=1 synthetic lossless case. |
| Rejected evidence | BATTERY_OUTPUT without conversion; missing η; unknown boundary; incompatible boundary IDs; mismatched version/scope; conflicting provenance; unsupported conversion direction; legacy string provenance only. Assert pre-solver rejection. |
| Accounting invariants | Existing trace integrals, stored/station/loss equality, grid alias equality, SOC reconciliation; perturb each field independently beyond tolerance and assert INVALID. |
| Conversion semantics | η is grid→battery; inverse calculation divides battery-side observation by η; tests catch accidental multiply, double application, use of connector efficiency as upstream η and double-counting modeled charging loss. |
| Efficiency validation | Exact 0, negative, >1, nonfinite, bool, malformed decimal and allowed endpoints; validate provenance source/version and approval. |
| Decimal and rounding | Exact ratios around Wh half ties; half-even examples 1000.5→1000 and 1001.5→1002 Wh; conversion repeating ratios; deterministic re-run; session sum before per-pattern rounding. |
| Overflow | `2^53−1` objective coefficient-sum boundary and `2^53` rejection; `2^62−1` solver-domain boundary and above-bound rejection; intermediate conversion numerator/denominator and all alternative patterns. |
| Aggregation/reconstruction | Multiple sessions in one pattern; different source boundaries normalized to same target; per-pattern round once; reconstruct G from selected bits and integer coefficients independently; candidate input permutation invariance. |
| Versioning/backward compatibility | Existing v2 simulator/candidates unchanged; missing manifest rejected only by G profile; manifest fingerprint bound to exact session result; candidate-library version mismatch rejected; no API/DB changes. |

## 8. Independent review status

Four read-only reviewer specialties were requested: charging physics/energy boundaries, numerical arithmetic/rounding, candidate architecture/backward compatibility, and CP-SAT objective integration. The agent service again reported its thread limit reached. **No independent reviews completed for Phase 4.4.2.3.5.** Findings in this document are the lead's direct repository and formulation audit only; prior milestone reviews are not counted as approval of this contract. The independent-review acceptance gate remains open.

## 9. Decision and remaining gates

The evidence contract is implementable as a versioned optimizer-side evidence manifest without changing existing simulator semantics or database schema. Direct GRID_INPUT may be accepted only after explicit common-boundary evidence is supplied; BATTERY_OUTPUT requires validated directed conversion. Existing candidates alone do not close G evidence. Before optimizer implementation: obtain the four independent reviews; approve the evidence semantics and common comparison boundary; add a source of validated session-level boundary/conversion manifests; and preserve the separate operational approval still needed for W. No implementation authorization is implied by this document.
