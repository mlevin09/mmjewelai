# JewelAI Functional Dispatcher — Live Status

**Updated UTC:** 2026-11-30T08:03:20+00:00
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
| PR193-P1-REMEDIATION | BLOCKED | 04fb2edb45fe | Independent reviewer still requires changes after bounded rework |
| PR192-CI-ROUTING-P1 | BLOCKED | 4280b3c80be6 | dirty implementation worktree after commit |
| ST01-BACKEND | BLOCKED | 9de012e2463d | Independent reviewer still requires changes after bounded rework |
| ST01-KNOWLEDGE | BLOCKED | — | uncommitted files outside approved task: ['apps/api/src/jewelai_api/prompt_enrichment_composition.py', 'apps/api/src/jewelai_api/prompt_enrichment_runtime.py', 'docs/adr/0035-knowledge-v1-1-session-integration.md', 'apps/api/tests/test_st01_knowledge_consumer.py', 'apps/api/tests |

**Current:** none
**Last event:** idle; no approved pending tasks

REVIEW_READY means a report awaits coordinator review, not merged or deployed. PUSHED_DRAFT also needs GitHub exact-head CI and coordinator acceptance.
Google Cloud DevOps Task is separate and not accessed.
