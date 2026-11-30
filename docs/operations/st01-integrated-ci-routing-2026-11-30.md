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
