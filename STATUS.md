# JewelAI Functional Dispatcher — Live Status

**Updated UTC:** 2026-11-29T17:35:46+00:00
**Runner:** macOS launchd, every 5 minutes while Mac online and awake.
**Source:** approved SHA-pinned local queue; canonical Backlog remains Google Docs.
**Execution:** one approved development/review task at a time. Independent acceptance gates Draft PR updates; no auto-merge or deploy.

| Task | Status | Exact SHA | Result |
|---|---|---|---|
| PR193-ACCEPT | REVIEW_READY | 0639d5098819 | Local report reports/PR193-ACCEPT.txt |
| PR200-REVIEW | REVIEW_READY | a150df8837ff | Local report reports/PR200-REVIEW.txt |

## Functional development and review pipeline

| Story / task | Phase | Exact SHA | Result |
|---|---|---|---|
| PR193-P1-REMEDIATION | DEV_COMMITTED | 04fb2edb45fe | Rework Codex returned; independent review queued |
| PR192-CI-ROUTING-P1 | DEV_RUNNING | — | uncommitted work after Codex exited; no automatic publish |

**Current:** PR192-CI-ROUTING-P1
**Last event:** idle; no approved pending tasks

REVIEW_READY means a report awaits coordinator review, not merged or deployed. PUSHED_DRAFT also needs GitHub exact-head CI and coordinator acceptance.
Google Cloud DevOps Task is separate and not accessed.
