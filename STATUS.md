# JewelAI Functional Dispatcher — Live Status

**Updated UTC:** 2026-12-05T01:03:30+00:00
**Runner:** macOS launchd, every 5 minutes while Mac online and awake.
**Source:** approved SHA-pinned local queue; canonical Backlog remains Google Docs.
**Execution:** independent ST-01 backend and PostgreSQL KB2 lanes run concurrently in isolated worktrees. Draft PR updates require exact-SHA review; no auto-merge or deploy.

| Task | Status | Exact SHA | Result |
|---|---|---|---|
| PR193-ACCEPT | REVIEW_READY | 0639d5098819 | Local report reports/PR193-ACCEPT.txt |
| PR200-REVIEW | REVIEW_READY | a150df8837ff | Local report reports/PR200-REVIEW.txt |

## Functional development and review pipeline

| Story / task | Phase | Exact SHA | Result |
|---|---|---|---|
| PR193-P1-REMEDIATION | BLOCKED | 04fb2edb45fe | Independent reviewer still requires changes after bounded rework |
| PR192-CI-ROUTING-P1 | BLOCKED | 4280b3c80be6 | dirty implementation worktree after commit |
| ST01-BACKEND | CI_PASS | 9f780476b336 | Both exact-head Runtime API and Web CI passed; Story E2E/merge/deploy still pending |
| ST01-INTEGRATED | REVIEW_BLOCKED | 7793352c4d3d | Repeated independent rejection: bounded autonomous review requires new diagnosis; other lanes continue |
| ST01-POSITIVE-KB2 | REVIEW_BLOCKED | 8f5bfb262d17 | Repeated independent rejection: bounded autonomous review requires new diagnosis; other lanes continue |

## ST-01 user-outcome gate (verified evidence only)

**Delivery:** NOT_DONE
**Evidence-backed coverage:** 0/100
**Missing:** real_ru_first_turn, real_en_first_turn, qualified_kb2, durable_state_reply_reload, tenant_and_state_protection, exact_head_required_ci, merged_sha, preprod_deployed_sha, preprod_authenticated_https_e2e, owner_acceptance

Score is evidence coverage, not completion by CI or developer claim.

**Current:** none
**Last event:** idle; no approved pending tasks

REVIEW_READY means a report awaits coordinator review, not merged or deployed. PUSHED_DRAFT also needs GitHub exact-head CI and coordinator acceptance.
Google Cloud DevOps Task is separate and not accessed.
