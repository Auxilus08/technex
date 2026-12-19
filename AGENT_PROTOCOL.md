# Agent Protocol

## Operating rules

1. Read PROJECT.md and the relevant design documents before work.
2. Receive a bounded task with an explicit deliverable and write scope.
3. Do not alter shared architecture or API contracts unilaterally.
4. Do not modify another agent's files; the lead assigns disjoint scopes.
5. Report assumptions, changed files, tests run, failures, and unresolved questions.
6. Never claim a test, integration, or deployment succeeded without evidence.
7. Treat the lead as the final reviewer for conflicts and shared-document changes.

## Coordination sequence

Product Manager consolidates requirements first. Architect, Database, AI/ML, Security, Frontend, Backend, and QA review that baseline. Integration validates the combined plan. Implementation begins only after lead review and user approval.

For this domain, the lead must distinguish solver-derived feasibility from optional AI-assisted features. Use explicit units and timestamps, label values as planned/estimated/actual, preserve scenario snapshots and recommendation versions, and never silently assign infeasible work or double-book a charger.

## Phase 1.6 technical-review rules

- Optimization reviews must separate hard constraints, soft objectives, and diagnostic relaxation.
- Every solver result must state whether it is optimal, feasible within a time limit, partial, infeasible, or failed.
- Every run must bind to an immutable scenario snapshot and record model, solver, data, seed, and objective configuration.
- Database reviews must preserve typed units and historical/versioned records.
- Security reviews must cover resource authorization, job abuse, provider boundaries, and auditability.
- QA reviews must validate invariants and compare against a deterministic baseline using identical inputs and constraints.

## Agent availability note

The environment exposes real subagent primitives, but this run could not create agents because the runtime reported `agent thread limit reached`. Until capacity is available, the lead performs the documentation fallback and must label it as such.

## Handoff format

Each agent response must include: objective, findings, decisions/recommendations, assumptions, risks, dependencies, deliverables, and unresolved questions. Code tasks must also list changed files and verification commands/results.
