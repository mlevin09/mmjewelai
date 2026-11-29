# JewelAI local functional dispatcher

This branch carries the **operations status and executable configuration**, not a parallel product Backlog. The authoritative source of priority and acceptance is the existing JewelAI Single Feature Backlog and User Stories ST-01..ST-07.

## Runner

On authorized Mac `MLMBPro.local`, macOS LaunchAgent `ai.jewelai.functional-dispatcher` invokes `dispatcher.py` every 300 seconds while the user is logged in and the machine is awake. The dispatcher uses a nonblocking `flock` and refuses concurrent duplicate cycles. The live operational status is `/STATUS.md` on this branch.

`queue.json` lists completed SHA-pinned read-only reviews. `development_queue.json` holds explicitly approved, narrow development tasks in priority order. `pipeline.py` runs one functional development/review task at a time in an isolated local Git worktree. A development task can commit locally, then a separate Codex session performs independent read-only review. One bounded same-scope rework pass is allowed. Only after a positive independent review, clean scope-checked diff, verified SHA, and unchanged remote PR HEAD does the runner push a fast-forward update to the existing Draft PR.

Automatic merge, preprod deployment, shared PostgreSQL migrations, cloud writes, VM operations, or new product Story authorization are disabled. Source code changes and independent review are not self-certified functional Story acceptance. Exact-head GitHub CI and coordinator acceptance remain separate gates.

On review failure, missing evidence, changed remote head, dirty worktree, failed Codex command, or failed push, the pipeline reports BLOCKED rather than guessing or overriding a gate. It can move on to the next independent, already approved task. Local process logs and reports stay on the Mac; do not commit credentials, customer data, or private logs.

## Monitor

- Status: https://github.com/mlevin09/mmjewelai/blob/automation/jewelai-functional-status/STATUS.md
- Product Backlog: https://docs.google.com/document/d/168r6pekANdZZjymQpGTIkP_3qv53VqAMSGSw9uxDbfg/edit
- PRs: https://github.com/mlevin09/mmjewelai/pulls
- CI: https://github.com/mlevin09/mmjewelai/actions

This runner depends on macOS being awake and the authenticated Codex CLI and Git credentials remaining usable. It is not a cloud service and cannot run while the machine is unavailable.
