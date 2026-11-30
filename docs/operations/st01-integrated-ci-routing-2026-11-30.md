# ST-01 integrated CI routing correction (EN MASTER)

Status: local routing repair; **CI BLOCKED / STORY NOT DELIVERED**.
Independent review and final-head hosted CI remain pending. No push, merge,
deployment, shared database operation or model invocation is part of this repair.
[RU translation](st01-integrated-ci-routing-2026-11-30.ru.md).

## Exact source and observed failure

Read Working Protocol v2.0, Architecture v0.5/D3, Boundary v1.1 approved decisions,
US-01, the live Backlog/Handoff, and ADRs 0045/0047/0048/0049 before editing.
Live GitHub target: `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`.
PR206/branch `coordinator/st01-integrated-20261130` starts this repair at
`e67cc0b7324e6c1289fd284026d04f8966d3e122`; working tree was clean.
The actual PR merge base is `cf702764c53b011c5ac4e828b9e5ecb51736dc61`.
Git ancestry independently confirms inclusion of the observed dependency heads:
PR203 `9f780476b336a43802e619c1124c9ee15ba8dac1`,
PR205 `f099890bd533f034f8301bb91517be0258323571`,
PR193 `8705701aef0dd3b50a6249b7a3ac5bbe81b65502`,
PR192 `c1941e8a4f7bb0084e894b68306e258169a2f20d`,
PR200 `cf355aaf0894e1ba564cb7670344b34b3ac29406`.
These PRs are draft/unmerged, not accepted deliveries.

[Runtime run 46472513678](https://github.com/mlevin09/mmjewelai/actions/runs/46472513678),
job `142037887748`, was inspected through the complete job log and all job steps.
Lint, disposable PostgreSQL verification and migration checks succeeded.
The selected-check runner reported `automatic_pr_risk_budget_exceeded` after
13.135s: API697 + Auth19 + Domain320 + CI174 = **1210 collected, zero test bodies
executed**. No product assertion failed in that step; this is a pre-execution
routing-budget block, not a test timeout or model failure.
[Original artifact](https://github.com/mlevin09/mmjewelai/actions/runs/46472513678/artifacts/15404107242)
is linked for reproducibility; its contents were not downloaded in this repair.
The complete decoded job log is retained locally at
`/private/tmp/st01-integrated-ci-46472513678/runtime-full.log`, SHA256
`2c6faac8eec6a9b80ccca78e9d6151749562bc59a6cbb6c533d289fb76b55424`.

## Smallest supported correction

The exact pinned app/settings diff adds KB2 HTTP composition, Qwen profiles,
single-active LLM control and STT telemetry. It does not modify role catalogs,
role selection, question selection or rule algorithms. Its inherited `roles`
ownership incorrectly adds five complete domain algorithm modules (217 cases).
Replace that ownership only for these two exact source pairs with
`role_composition`: retain complete current-role HTTP/catalog/restart/CAS and
PostgreSQL modules. Direct role/question/rule edits retain their original owners.
Source-pair hashes, selector algorithms, runner, cap800, workflows, release gate,
PostgreSQL gate and product code are unchanged.

Regression coverage compares the entire immutable failing-head selection before
and after: exactly those five targets disappear and every other target remains.
A second test changes a role-setting constraint and verifies that the exact-source
guard still blocks. Actual RED: **1 failed, 1 passed**; GREEN: **2 passed**.
The complete directly affected CI-tooling suite passed: **176 passed in203.91s**,
zero skips/failures. Ruff lint/format and diff checks passed. These are tooling
results, not application or PostgreSQL execution evidence.
The original full selected collection was reproduced locally (collection only),
with the same 697/19/320/174 counts. The first local collection attempt lacked
`workers/generation/src` on PYTHONPATH; after adding that current-checkout source
path it collected successfully. This local harness error was not the CI cause.

Reproduce focused tooling checks with:

```sh
python3 -m pytest -c apps/api/pyproject.toml tools/ci/tests -q -p no:cacheprovider
python3 -m ruff check tools/ci/tests/test_declaration_ownership.py
python3 -m ruff format --check tools/ci/tests/test_declaration_ownership.py
git diff --check
```

## Residual gate and functional truth

The correction leaves **993 existing cases**, plus the two new regression cases.
The unchanged 800-case gate must still block the integrated selection. This repair
does not claim green hosted CI or authorization to drop any remaining contract
coverage. The coordinator needs independent coverage review or separately
Owner-authorized exact-SHA Full qualification under the existing workflow.
Full Regression was not dispatched or run locally.

Real RU/EN Qwen/Studio US-01 remains **NOT DELIVERED**. The supplied integration
evidence reports Qwen3-1.7B semantic latency74.68s and sapphire→emerald error;
this repair did not repeat inference or qualify model quality. Private API VPC to
loopback-only Qwen connectivity, approved controller/physical-driver integration,
KB2 positive journey and authenticated Studio/reload acceptance remain separate
unverified gates. Current deployment SHA was not independently verified here.
No public ingress, IAM/VPC, shared DB, migration, catalog activation, historical
API removal or Google-text substitution was introduced. Source/history/CAS/tenant,
unresolved sapphire scope/origin and A-B-A/platform-admin authority are untouched.

The final local commit and actual tooling results belong in the handoff; the
commit containing this report is its code identity. Local targeted PASS is neither
exact-head hosted CI PASS nor independent functional acceptance.

The source worktree's Git index resides outside the writable sandbox; `git add`
was denied at `repo/.git/worktrees/ST01-INTEGRATED/index.lock`. A separate writable
local checkout at `/private/tmp/st01-integrated-ci-local-20261130`, branch
`fix/st01-integrated-ci-routing`, holds the requested commit without changing the
original Git metadata or any remote. The source worktree retains the same scoped
edits for review. No permission escalation was attempted.

## Independent-review follow-through at `1e5cf033` (EN MASTER)

This section supersedes the earlier repair status, not its historical evidence.
Starting local HEAD: `1e5cf033655d479b6b4efdafe57d9a97cba45e3a`, clean tree.
Fresh GitHub reads confirm target `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`,
PR206 at `e67cc0b7324e6c1289fd284026d04f8966d3e122`, and the five dependency
heads listed above, all Draft/unmerged and ancestors of the local HEAD.
GitHub commit lookup for `1e5cf033` returns **422: No commit found**; its workflow
list is empty. No hosted result certifies this local candidate or this repair.
The current assignment requires a local commit only, with no push or live changes.

Current contents read before editing: canonical Working Protocol v2.0 including
the 30 November addendum, Architecture v0.5/D3, approved Boundary v1.1 decisions,
US-01 v0.2, the single Backlog/Live Handoff, issue204 and ADR0035/0045/0047/0048/0049.
Some Drive titles still name earlier versions; the decisions are in the contents.
Actual deployed SHA and live migration/model status were not verified.

### Complete hosted diagnosis and minimal fix

The complete Runtime job log was retrieved again, not inferred from its summary.
It has the same SHA256 recorded above, now also at
`/private/tmp/st01-review-runtime-full.log`. Its disposable-PG upgrade and Alembic
check passed on the **remote** source; selected test bodies never ran.

The second failure was previously omitted:
[Infrastructure run46472513600](https://github.com/mlevin09/mmjewelai/actions/runs/46472513600),
Terraform job `142037882462`, checked the PR merge commit
`c2de33dd4037b6929d9ea2387b135fd77e8bb545`. `terraform fmt -check -recursive
infra/terraform` failed on `preprod/services.tf`; later validate/invariant steps
were skipped. The containers job passed. Complete Terraform log:
`/private/tmp/st01-review-infrastructure-full.log`, SHA256
`49fadad427bd2c5f2644ccba57b71e8ed57f6b921abeb0b8dbd616f136bd4700`.

Reproduced with the same Terraform version **1.16.4**: scoped fmt check **RED,
exit3**. The only executable-file change is formatter whitespace on three lines
in `infra/terraform/preprod/services.tf`. Recursive fmt check **GREEN, exit0**;
`python3 infra/terraform/check_invariants.py` **PASS, exit0**. Configuration values,
controller/profile precedence and Google image-worker settings are unchanged.
No provider initialization, plan/apply, network, database or model call was run.

### Independent coverage disposition: still blocked

A separate read-only reviewer regenerated selection on `1e5cf033`: 38 targets,
no unmapped impacts, PostgreSQL and Full obligations retained. Native collection
is **API697 + Auth19 + Domain103 + CI176 = 995**, zero test bodies executed.
Selection SHA256:
`0fc4371524db9605136cf0195cd1f467b7e834ae45755f1e0690bd41ef898fa3`.
Reproduce with `tools/ci/pr_selection.py --base 5a6eab430fbfe1b0d50d82c6347a0e966eddf86c
--head 1e5cf033655d479b6b4efdafe57d9a97cba45e3a --output <local-file>`, then
native `pytest --collect-only` for each complete selected group using checkout
package/API/worker source paths. Collection is not a passing test run.

No justified metadata-only reduction below800 was established. CI-tool changes
unconditionally own the full tooling suite; narrowing that requires a selector
change with its own coverage. Legacy intent helpers are consumed by the changed
semantic arbiter; lock/revision checks protect the changed authority path. Directly
changed/new product tests alone are444 cases, which is not sufficient coverage.
No additional coverage was removed. Cap, runner, selector and assertions remain
unchanged. A reviewed executable selection or separately authorized exact-SHA
Full qualification remains necessary; no Full run is authorized or performed here.

Focused existing routing-positive, source-drift-negative and budget-boundary tests:
**3 passed in19.24s** (`test_integrated_composition_keeps_runtime_contracts_without_unchanged_role_algorithms`,
`test_composition_registration_does_not_cover_future_role_setting_changes`,
`test_automatic_risk_budget_rejects_oversized_selection_before_execution`). These
prove their tooling boundaries only. No new test is needed for formatter whitespace.

### KB2 delivery: precise remaining contract and content constraints

A separate read-only reviewer independently confirmed the delivery gap. New turns
still use artifact Knowledge in `natural_turn.execute`, `matrix_transition`, the
receipt's `knowledge_binding`, `_evaluate_record` and `deliver_pending`.
`KnowledgeReleaseBinding` accepts only1.0/1.1 artifact identities, and runtime
configuration rejects2.0. The reader recomputes Parser, whole arbitration, Matrix,
State and reply context; replacing its grounding without retained KB2 evidence
would break full replay or silently reinterpret history.

[Issue204](https://github.com/mlevin09/mmjewelai/issues/204) explicitly permits a
bounded published-release read demonstration and defers the durable binding.
It does not authorize presenting transient KB2 reads plus a1.x commit as completed
KB2-backed persistence. No ceremonial retrieval or new durable contract was added.
The precise remaining decision is an additive US-01 KB2 receipt/binding reader
variant retaining release ID, checksum/manifest, policies and retrieved term/claim/
evidence revisions, with unchanged historical readers and an explicit Matrix-policy
source. Existing JSON storage may suffice; a new SQL migration is not assumed.
ADR0048 assigns that binding to phaseC and rejects compiling KB2 into1.1 artifacts.

Relevant tracked seed inspection, not live qualification: pilot13 curated terms;
corpus13 curated plus4217 unreviewed. Curated sapphire is singular `sapphire` /
`сапфир`; exact normalized lookup does not match `sapphires` / `сапфирами` by itself.
No curated earrings/white-gold term or `dictionary_domain_id` link exists in these
seeds. Dictionary supplies gold/white but only ring/pendant and diamond/emerald
IDs in those categories. Current earrings acceptance uses1.x mappings. Missing
qualified mappings must remain unresolved; no catalog rewrite, invented mapping,
scope, origin or qualification was introduced. This is not a new catalog audit.

### Final boundary

Independent integrated verdict: **CHANGES REQUIRED**. The supported formatting fix
does not resolve the995/800 Runtime gate or KB2 delivery. Status remains
**CI BLOCKED / US-01 NOT DELIVERED**, not CI_PASS. Real Qwen74.68s and false emerald
remain supplied prior evidence, not newly reproduced results. Real RU/EN semantics
and reply, approved single-active A-B-A controller/driver, private cross-VPC route,
qualified live Knowledge and authenticated Studio reload remain unaccepted.
No public ingress, direct-lab bypass, Google text substitution, historical API
removal, shared DB/migration, activation, push, merge or deployment occurred.

The local repair commit is retained in a separate writable checkout because the
source worktree's Git metadata is outside the permitted writable roots. Exact
checkout/branch/SHA and final diff review are reported in the task handoff.
