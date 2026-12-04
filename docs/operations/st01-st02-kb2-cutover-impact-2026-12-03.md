# Draft KB2 cutover: existing-workflow impact

EN MASTER · 2026-12-03 · read-only audit and proposal, not a retirement/release decision.
[Русский перевод](st01-st02-kb2-cutover-impact-2026-12-03.ru.md).

## Evidence boundary

The live `origin/jewelai-v2` ref was reverified as
`23ebff2ca6bd732cd82d008ca095454d602d713f`. The audited unpublished draft is
`2639d6aecc7bab3f8a873c74c8c3172c1d3f5885`. This is source reachability and declared
deployment configuration, not a fresh authenticated preprod/browser execution. No live
customer session, provider or shared database was queried. The private handoff retains
the source ranges/hashes in `workflow-reachability-source.json`.

The baseline's `App.tsx:668–678` mounts `EnrichmentWorkspace` for Studio. Its workspace
and `enrichment.ts` client are byte-identical in the draft. Baseline preprod
`services.tf:37–57` enables Prompt Enrichment, Questions/Rules2 and completion when the
configured release JSON is nonempty; `deploy-preprod.yml:66` supplies a nonempty default.
Thus the following existing controls are source-reachable for eligible native L/F
sessions with the required current frame. This does not assert every session has every
control, or that a fresh schema2 first turn can bypass the baseline's native guards.

## Existing user-visible behavior the draft would remove

Paths below share `/v1/sessions/{sid}/prompt-enrichment/`.

| Existing behavior and baseline reachability | Draft effect |
| --- | --- |
| Reopen a native design and read its conversation/current brief. `EnrichmentWorkspace.tsx:77` calls `EnrichmentClient.read()` → `GET conversation` (`enrichment.ts:213–216`, baseline `app.py:1748`). | `conversation.py:39–41` calls `_require_native_workflow` for a retained Knowledge-bound session. The facade always raises the scoped retired-contract error. Existing workspace refresh handles 404 as absence, not 410. Raw message/revision storage is not deleted, but this native current-view route is unavailable. |
| Add/change details in an existing native design. `EnrichmentClient.send()` posts a user Message, then `POST corrections` (`enrichment.ts:235–249`; baseline `app.py:1921`). | Both facade correction methods retire immediately; native V3 correction reads the same retired native frame. No KB2 replacement for the existing correction workflow is supplied by ST02's one-missing-value round. |
| Answer/Skip/Unknown a native clarification, reopen a clarification or protected change, or admit protected continuation. Client methods `answer/admit/resume` (`enrichment.ts:344–434`) are called by workspace clarification cards and buttons (`EnrichmentWorkspace.tsx:958–994`). Routes are `clarification-answers`, `clarifications/{cause}/resume`, `continuation-admissions`. | Old facade answer/resume paths retire. V3 continuation traverses `continuation_history.read_native_frame`, which now only calls the retirement guard. This is broader than the new ST02 clarification-round API. |
| Finish/refine an existing design, inspect completion sources and copy the authoritative final prompt. Workspace uses `currentCompletion`, `complete` and `final` (`EnrichmentWorkspace.tsx:136,172,1099–1179`; `enrichment.ts:438–499`). Baseline routes are `completions[/current]` and `final-output` (`app.py:1521,1535,2039`). | Draft preprod removes `PROMPT_COMPLETION_*` configuration, so the guarded completion routes are absent (404). Restoring only that flag would not fix the retired native source dependency. `final-output` also traverses the retired current-state/native-frame reader. |

There is an additional API dependency, not a proven Studio button path:
`POST /sessions/{sid}/generation-preparations` calls
`GenerationPreparationService.create` → `runtime.build_preparation_source`, which the
draft retires. This audit found no direct Web caller for that preparation endpoint.
The separate visualization workspace uses prompt-revision/visualization-iteration
routes; this audit does not claim those routes or providers were tested or disabled.

## Smallest route that preserves the architecture

Do not publish this draft as a global replacement while the table remains unresolved.
That avoids shipping a regression and does not restore or activate Knowledge1.

The bounded compatibility work is to keep the existing routes, composer actions,
canonical Matrix, protection/CAS and immutable history, and adapt their native source
boundary to a verified KB2-backed current State. Reuse qualified KB2 evidence and the
existing command semantics; do not add later-Story behavior, defaults or providers.
L/F records bind old source contracts/hashes, so do not put KB2 identity into those old
envelopes or silently replay their decisions. An old proof that cannot open without
Knowledge1 must retain the explicitly authorized no-mutation outcome and a clear UI
state, while its stored messages and versioned State remain intact.

A concrete compatibility design must identify the new-write source/proof binding and
test the existing read/correct/answer/resume/finish/output behaviors before activation.
If that needs a new durable contract, obtain the existing architecture approval before
implementing it. The current typed-ownership repair does not grant that approval and
does not implement the compatibility work. An alternative explicit retirement of these
capabilities is also not authorized by the current Story or State1.2 approval.

References: [draft ADR0054](../adr/0054-kb2-only-input-and-neutral-stones.md),
[current draft facade](../../apps/api/src/jewelai_api/prompt_enrichment_runtime.py),
[current native-frame boundary](../../apps/api/src/jewelai_api/continuation_history.py),
[completion route guard](../../apps/api/src/jewelai_api/app.py),
[Studio client](../../apps/web/src/enrichment.ts).
