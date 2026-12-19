# Phase 4.4.2.3.1 — Charging objective design review

**ACCEPT WITH CAVEATS for mathematical design.** Implementation,
product policy approval, performance validation and schedule publication
remain open. [Formulation §9](CHARGING_SCHEDULING_FORMULATION.md#9-lexicographic-objective-hierarchy)
defines the proposed contract. This record explains the choices and gives
test oracles. The examples are synthetic calculations.

## What exists today

| Evidence | Consequence |
|---|---|
| [Selection v2](backend/app/charging/selection.py) validates the snapshot, builds Boolean rows and calls Solve once without an objective | OPTIMAL establishes feasibility within the supplied library. The scalar objective and bound default to zero and carry no operational proof. |
| [Candidate generation](backend/app/charging/candidates.py) attaches source opportunities to sessions and builds the served-ID tuple from each session’s opportunity ID | A partial is listed. Only the validated COMPLETE transition earns service credit. |
| Optional skips can leave no session. Empty patterns are disabled by default and expose no initial SOC. Generation has policy bounds. | A library alone cannot reconstruct the original scope, missed demand or its completeness. |
| [Simulator](backend/app/charging/model.py) retains station and grid energy at the declared boundary. [Trace contract](backend/app/charging/types.py) separates average and peak power. | Use peaks for capacity and comparable integrated energy for scoring. A battery-output rating provides no upstream loss evidence. |
| [Delivery model](backend/app/models/master_data.py) stores preferred deadlines and priority. The selector receives neither pattern-specific delivery completions nor a charging priority mapping. | No delivery priority transfer, lateness score or route decision is implicit. |
| The original formulation ordered counts, shortfall, lateness, cost, grid energy/loss, delay, sessions, wear and a binary tie-break. The broader fleet sketch includes a weighted score. | Preserve the charging order. Treat the joint score and legacy scheduling sketch as historical context. |

## Decisions and rejected alternatives

1. **Eligibility precedes preference.** Keep v2 mandatory coverage, including
   promoted IDs. Neither a price nor a diagnostic relaxation can buy a miss.
   The older validation plan mentions a partial schedule missing a hard
   obligation. That interpretation is excluded from normal selection.
   Optional coverage can be incomplete even when every objective is proved.
2. **Rank all class counts before any class shortfalls.** Interleaving
   count and energy by class could sacrifice a lower-class completion to
   improve a higher-class partial. That changes the prior order. An equal
   class is the baseline until explicitly ranked classes are supplied.
3. **Require evidence for omissions.** Do not sum only the residuals on
   retained sessions. Skipping a 10 kWh opportunity would then appear
   better than charging 9 kWh and leaving 1 kWh unmet. Never silently omit
   S and U for an optional library. Demand is measured at each checkpoint,
   so recurring deficits need a separate physical-energy report.
4. **Use comparable grid input once.** Loss is an audit quantity. Combining
   it with grid input would count losses twice. Use opening-relative delay
   as an explicit planning preference. An opportunity opening alone does
   not establish queueing. Count positive sessions after delay.
5. **Lock exact proved integers.** Reject arbitrary weights, normalized
   weighted scores and powers-of-two encodings. Even provably dominating
   weights would require scenario-specific aggregate bounds and can
   overflow. A sequence of unit bit locks avoids exponential coefficients.
6. **Keep coverage, proof and execution separate.** A good incumbent can
   be retained after an inconclusive search. Unsupported data, validation
   failures and solver exceptions cannot be reported as economic optima.

## Worked examples

All rows below are feasible alternatives after hard screening unless a
case explicitly says otherwise. Each example compares only the stated
alternatives. No solver or real charger measurements are involved.

### 1. One completion outranks a smaller shortfall

Two vehicles have the same 15-minute opportunity on one exclusive connector.
Their optional targets require 1 and 10 stored kWh respectively. On this
synthetic lossless fixture the first vehicle can take 4 kW for 15 minutes.
The second can take 36 kW for 15 minutes and explicitly allows partial service.
Assume the connector and station both support 36 kW. Each vehicle can also skip.

| Choice | Complete count S | Shortfall U in Wh | Naive U − 1,000 S |
|---|---:|---:|---:|
| A charges, B skips | 1 | 10,000 | 9,000 |
| A skips, B charges | 0 | 2,000 | 2,000 |
| Both skip | 0 | 11,000 | 11,000 |

Maximizing S selects A. Fixing S = 1 excludes both remaining choices.
Minimizing the weighted score would choose B and lose a completion.
If B is promoted to mandatory, every alternative fails its complete
coverage row. The correct result on this library is INFEASIBLE.

### 2. Delay can break an energy tie but cannot trade away energy

One vehicle must store 9 kWh. Three positive-duration patterns satisfy
the same target and fit the window. The simulated input efficiencies for
A and C are 0.90 and for B are 0.80. All starts are on the grid and
there are no optional obligations.

| Pattern | G in Wh | W in s | N | Naive G + W |
|---|---:|---:|---:|---:|
| A | 10,000 | 2,700 | 1 | 12,700 |
| B | 11,250 | 0 | 1 | 11,250 |
| C | 10,000 | 1,800 | 1 | 11,800 |

The first pass fixes G = 10,000. Only A and C remain. The delay pass
fixes W = 1,800 and selects C. The unit-weight sum would select B and
spend 1,250 additional Wh. Changing the display unit from seconds to
minutes would change that weighted result without changing the schedules.

### 3. Canonical binary order

One vehicle has two equivalent patterns with IDs A and B. Both score
(G, W, N) = (10,000, 0, 1). Ascending ID order yields vectors (1,0)
and (0,1). The minimum first bit is zero. Its lock forces the second
bit to one by the vehicle equality. **B wins**, including when input
order is reversed. Minimizing the selected ID instead would choose A.
If the budget expires after N and before either bit is proved, the
operational prefix is complete and the overall result remains FEASIBLE.

### 4. A later timeout cannot invalidate an earlier witness

Reuse example 2. After proving G = 10,000 with A, a delay pass may find
C at 1,800 s and report FEASIBLE. Return C with only G proved. If that
pass reports UNKNOWN instead, retain A, record the interruption and
leave W unproved. In neither case start N or tie resolution. If the first
objective pass reports INFEASIBLE after a valid base witness, return FAILED
because the unchanged feasible set contains that witness.

## Minimum future contract additions

Use a separate versioned domain request and result around the validated v2
facts. No change to the current Python or HTTP interface is implied.

| Record | Required content |
|---|---|
| Optimization scope | Immutable vehicle and owned opportunity catalogue, vehicle state and capacity, v2 request, per-vehicle generation outcomes and diagnostics, limits, counts, snapshot/library fingerprints and evidence provenance |
| Objective policy | Ordered stage identifiers, approved class membership, boundary assumptions, unit and scale versions, rounding rules, shared time limit, solver configuration, explicit reasons for disabled components |
| Optional evidence | Per-pattern skipped checkpoint state, validated chronology and source reference. Future stages separately need delivery completion evidence, integrated price-period energy or an approved wear score. |
| Pass evidence | Component and index, scale, direction, coefficient fingerprint, raw status or proof shortcut, integer incumbent, advisory bound, proved equality if any, witness source, time spent and remaining |
| Selection outcome | Overall status and reason, selected IDs if valid, optional coverage and misses, full integer score with proof flags, operational prefix, canonical prefix and completion, versioned diagnostics |

Do not overload the existing scalar feasibility fields with a vector or
use a lifecycle status as an optimality certificate. Rerunning with a
changed library, budget, scope or policy creates separate run evidence.

## Independent review and reconciliation

Four read-only specialists challenged the draft against the repository.
The lead reconciled their findings in the authoritative formulation.

| Review | Finding and disposition |
|---|---|
| CP-SAT mathematics | The prefix argument and class order hold. Any objective-pass infeasibility contradicts the base witness, including before the first lock. A zero bit already witnessed proves its own lower bound. §§9.1, 9.6–9.8 cover both and distinguish empty patterns from zero-duration service. |
| Charging operations and physics | The grid alias can understate upstream cost for BATTERY_OUTPUT. Both G and C now require the same comparable energy. Skipped records must follow the actual path from the authoritative initial state. Delay measures deferral only. §§9.3–9.4. |
| QA and numerical correctness | Independent floating demand calculations could add a phantom Wh. Both branches now use the same decimal-ratio inputs. Completed fractional Wh are exempt from outward deficit rounding. Per-pattern rounding can reverse close fleet totals. §§7.5, 9.3 and 9.5 document the rules and error bounds. |
| Architecture and API contracts | A FAILED diagnostic can coexist with a summary such as NO_CANDIDATES or LIMIT_REACHED. Inspect both before inferring infeasibility. A separate optimization outcome distinguishes unavailable data, missing solver, cancellation, optional misses and unproved suffixes. §§9.3 and 9.7. |

## Future acceptance checks and open policy

- Enumerate small fixture libraries independently and compare the complete
  ordered tuple, including each canonical bit. Repeat with permuted inputs.
  Test two classes where the lower-class count competes with a higher-class
  shortfall. Include a valid empty library, a missing mandatory alternative,
  all optional skips and an explicit zero-duration completion.
- Check half-even rounding at 1,000.5 and 1,001.5 Wh, giving 1,000 and
  1,002 Wh. For two selected patterns, raw Wh pairs (1,001.49, 1,001.49)
  and (1,001.51, 1,000.51) sum to 2,002.98 and 2,002.02 but score 2,002
  and 2,003. Confirm the documented integer preference. A 1.0001 kWh
  complete transition has zero shortfall.
- At a future tariff boundary, 0.25 kWh at 0.123456 currency/kWh and
  0.75 kWh at 0.20 total 180,864 microcurrency. Reject missing splits,
  price gaps, duplicate coverage and unsupported grid conversions.
- Test the objective coefficient sum at 2⁵³ − 1 and 2⁵³, even across
  mutually exclusive alternatives. Check station aggregates at 2⁶² − 1
  and above. Reject malformed decimals before allocating large powers.
- Exercise budget exhaustion before feasibility, before the first lock and
  during the final bit. Inject a failed generation diagnostic hidden by a
  truncation summary, invalid model, invalid witness, cancellation and
  solver failure. Verify no continuation on unproved priorities.
- Before implementation, review operational acceptance of the opening-based
  delay measure, any common grid-boundary assumptions and input precision
  limits. Multiclass mappings, actual queue time, tariff integration, soft
  delivery evidence and wear calibration remain unsupported. Benchmark the
  complete sequence against the shared budget before making runtime claims.
