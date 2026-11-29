# US-01 approved Admin control — implementation handoff

Current integration update, 2026-11-29: corrected PR193 is included by ordinary merge;
Alembic is0023→0024→0025. The baseline-specific receipts below remain historical evidence
for e527e8d, not new combined-HEAD qualification. Runtime profiles ADR is now0050.

2026-11-29 · Issue191 · same DraftPR192 · frontendPR200 unchanged.
Base target: `cf702764c53b011c5ac4e828b9e5ecb51736dc61`.
Published predecessor: `7a6de9669eeaa70b155c0399612f0a37ee9448a1`.

## Owner input → implemented output

The Owner approved immutable-principal platform grants, additive durable control,
single-active CAS/fencing/recovery, a separate restricted controller and compatible
Admin GET/POST. The implementation reuses `ConversationModel`, existing approved
profile selection/composition and historical/pending receipt readers. No Parser/SO,
Matrix, natural-turn validation, domain State, UI or historical payload contract changed.

New code: `llm_admin.py` (authorization-independent service, selection and leased routing),
`llm_controller.py` (trusted-driver orchestration, persistent physical fence and private
HTTPS client), `llm_controller_app.py` (independently authenticated internal service),
persistence `llm_control.py`, three mapped tables and additive migration0025.
`app.py` adds platform-authorized routes, background accepted-transition reconciliation
and conversation admission. `settings.py` adds strict deny-by-default operator/control
configuration. `pr_routes.json` declares complete ownership for the new scope and updates
shared AST source pairs; it changes no selector/workflow, case cap or qualification gate.
See [ADR0049](../adr/0049-environment-conversation-control.md) for the state machine,
alternatives, startup authority and concrete gated network/driver rollout prerequisites.

## Functional proof (developer verification, not independent acceptance)

| Criterion | Actual evidence | Status before hosted CI |
|---|---|---|
| Platform-only GET/POST | HTTP401 absent/invalid auth; HTTP403 empty/unknown allowlist and actual tenant owner/admin/member; configured existing principal succeeds | VERIFIED PASS |
| Snapshot/CAS | Sanitized compatible GET/POST, opaque UUID revision, stale409; in-flight POST returns202 until background reconciliation | VERIFIED PASS |
| A→B→A/disable | Two independent control instances share state; ordered stop/load trace, ready only after identity proof; disabled has no model | VERIFIED PASS |
| Stale configuration | Mismatched registry hash refuses admission and mutation; startup-selected new binary cannot bypass initialized control row | VERIFIED PASS |
| Crash/failure | Lost completion reconciles without reloading; stale claimant rejected; failed loading stops, stays disabled, requires explicit retry | VERIFIED PASS |
| Expired inference | Expiry cannot bypass failed stop/quiescence; late model result rejected by lease fence | VERIFIED PASS |
| Private controller | Unauthorized401/403, extra shell field422, approved ID-only command, bounded failure without raw payload | VERIFIED PASS (local HTTP/model double) |
| RU/EN persistence | EN through A; accepted async switch; RU through B; exact model provenance and white-gold State; old A response/replay identical after switch and new app instance | VERIFIED PASS (local model double) |
| Historical/pending/security | Nearby source/tenant/CAS, LOCK, atomic failure, old fallback, P1-A RU/EN saved assertions and profile pending identity | VERIFIED PASS |
| PostgreSQL | Upgrade/check, immutable audit/retention, competing administrators and network outside row lock tests added behind unchanged container identity/freshness gate | SKIP locally; hosted exact-head gate required |
| Real private VM/controller/LLM | No shared route, host driver deployment, activation or inference authorized | NOT TESTED |
| Independent acceptance | Separate coordinator/reviewer required | NOT TESTED |

Controller tests use a physically exclusive deterministic driver, not actual Qwen or proof
that the existing VM is connected. The host driver contract requires bounded stop/start/
inspect, real process quiescence and exact artifact/runtime/config identity; its live
integration remains a separate approved operational step. The private inference slot must
reject stale profile identity. All older API binaries must be drained before activation.
These prerequisites are not satisfied by green unit tests or the configuration descriptor.

## Targeted execution ledger

No complete API suite or Full Regression was executed.

| Local command scope | Cases/outcome | Duration | Repeat reason |
|---|---|---|---|
| Initial new control module | 3 PASS, 1 FAIL | 3.69s | Optional sampling hook missing on injected double; diagnosed before rerun |
| Only failed HTTP test | 1 PASS | 6.40s | Wrapper fixed; adapter identity guard added |
| Integrated control checkpoint | 4 PASS | 8.49s | New failure/recovery behavior |
| Added recovery/negative + PG | 3 PASS, 2 SKIP | 1.29s | New scenarios; no Docker/disposable local PG |
| Expanded auth/config/storage only | 3 PASS | 5.96s | Actual tenant-role/unknown UUID and missing-table cases added |
| Integrated current control module | 8 PASS | 11.88s | Internal authenticated app, background progress, RU/EN journey added |
| Two final guard cases | 2 PASS | 1.68s | Final registry mismatch and bounded HTTP client changes |
| Nearby profile/adapter/model + 5 natural-turn targets (all parameters) | 52 PASS | 108.26s | Combined relevant non-regressions, one run |

Repeated successful cases above are development checkpoints, not additional independent
coverage. A separate native collection-only preview found792 mandatory cases: API292,
Auth19, Domain307, CI174; blocked=[]; unchanged800 cap. Collection is not test execution.
Ruff check/format94 files and `git diff --check` PASS. Alembic heads reports0025; offline
0023→0025 SQL generation PASS without DB connection. This does not substitute for PG DDL.
Hosted exact-head run results and commit SHA belong in the PR handoff/evidence manifest.

## Remaining release gates

No real operator UUIDs were fabricated/configured; no catalog/model was newly approved.
Control remains disabled by default. No live route, IAM, TLS, firewall, VM, shared migration,
recurring cost, Qwen default, production or frontend change was made. Merge/deploy/activation
remain prohibited. Real model quality remains a separate unresolved qualification, not a
reason to reopen the approved control contract. PR193's independent0024 migration must be
reconciled with this0025 parent0023 if both are integrated; do not apply a divergent graph.
