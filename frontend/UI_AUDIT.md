# EVOLVE frontend audit

Audit scope: `App.tsx`, `RouteMap.tsx`, feedback components, styles, and the
operations API contracts on the current working tree. The local browser host is
unavailable, so the visual assessment is source-based; it is not presented as a
browser-rendered review.

| Issue | Severity | Current behaviour | Why it is bad | Proposed improvement |
|---|---|---|---|---|
| Retry controls are dead | P0 | `ErrorState` always renders a button without a handler; data pages do not pass a retry action | Operators can click a control that does nothing after a failed API call | Make retry opt-in and connect it to the owning fetch callback |
| API errors lose useful detail | P0 | Frontend reads only `detail`; backend safe errors use an `error` envelope | Planning failures collapse to generic HTTP text | Parse both envelopes and show actionable request errors |
| Date form offers unsupported dates | P0 | Date input accepts any date while the demo service only supports 2026-01-15 | Users can submit a doomed run | Constrain the fixture date and explain the supported horizon |
| Overview hides readiness | P1 | Decorative hero precedes four similarly weighted metrics; no low-SOC or holdout count | A manager cannot identify battery risk quickly | Put readiness and low-SOC counts first; add a compact SOC distribution and alerts |
| Operational tables omit key fields and controls | P1 | Fleet lacks SOC; deliveries lack location, priority and assignment; no search/filter | Operators cannot find or triage records efficiently | Add supported fields, assignment joins, search and status/priority filters |
| Route results are one long scroll | P1 | Map, every vehicle route, 50 assignments, diagnostics, and charging are stacked | The key decision is difficult to scan | Add dedicated Routes, Planning and Validation pages; collapse detailed rows |
| Charging page is infrastructure-only | P1 | Stations/connectors are shown without the latest plan's sessions | Planned charger use is invisible | Show session table and clearly labeled plan-level connector use |
| Mobile navigation loses labels | P1 | At tablet widths CSS reduces all nav labels to zero-size dots | Navigation is not understandable or accessible | Retain labels in a responsive menu or bottom navigation |
| Map stops are mouse-only | P1 | SVG groups have no keyboard semantics or focus | Keyboard and assistive-technology users cannot inspect stops | Add button semantics, tab stops, Enter/Space handling and focus styles |
| Visual system is inconsistent | P2 | Dark neon palette, low-contrast micro-labels, oversized gradient hero, mixed radii, dense one-line CSS | The UI looks like a prototype and slows reading | Introduce semantic tokens, restrained color, readable type and a spacing scale |
| Status and evidence hierarchy is weak | P2 | Solver, validation, feasibility and approval are small textual details | Distinct technical states can be conflated | Use explicit, separate status badges and explain synthetic/proposed provenance |
| No history or approval capability | Deferred | API exposes only latest/id lookup and no approval endpoint | Adding menu/actions would imply unsupported backend behavior | Do not add fake pages or approval controls; disclose capability limits |

No charts existed before the redesign, so there were no misleading axes to
correct. SOC distribution is derived from latest seed-state records, not live
telemetry. Planned charging utilization is derived only from the latest plan.
