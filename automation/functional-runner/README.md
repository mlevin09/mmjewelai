# JewelAI functional runner (Mac pilot)

This directory records the actual local scripts installed on the authorized Mac on 2026-11-29, for review and recovery. It is **not** the canonical Feature Backlog, an approved production deployment, or proof of full autonomous Story delivery.

- `dispatcher.py`: launchd-driven, file-locked read-only SHA-pinned review queue, plus orchestration of the approved development queue.
- `pipeline.py`: sequential approved task executor; bounded Codex development, independent exact-SHA reviewer in separate worktree, one bounded rework attempt, guarded fast-forward Draft PR/branch push. It never merges or deploys.
- Canonical task order is **Epic/Feature → User Story → technical Task/PR**. Current user-visible goal: ST-01 full Functional DoD; the local reviewer is for a backend vertical slice, not Story acceptance.
- Local queue and state live under `~/.local/share/jewelai-dispatcher/`. They are not included here to avoid publishing local task metadata or machine-specific paths.
- Runner requires the Mac to be powered and awake, local Codex CLI authentication, `git` credentials and pre-created isolated worktrees. launchd label: `ai.jewelai.functional-dispatcher`, scheduled at 300-second intervals.
- GitHub status branch: `automation/jewelai-functional-status` / `STATUS.md`. This displays runner telemetry, not verified CI or acceptance.
- Stage labels are literal: DEV_COMMITTED, REVIEW_RUNNING, REWORK_REQUIRED, BRANCH_PUBLISHED/PUSHED_DRAFT. GitHub exact-head CI, independent coordinator signoff, permitted merge, preprod deployed SHA, and complete Story DoD remain separate gates.
- No cloud, shared-DB modification, model activation, merge or deploy is performed by these scripts.
- **Known limitations:** reviewer and developer may be interrupted by sleep/offline network; local PostgreSQL acceptance requires the verified disposable CI gate; the Google Docs single Backlog is maintained by the separate ChatGPT automation, not directly by this Mac script. Avoid treating a Codex report as an accepted Story.
