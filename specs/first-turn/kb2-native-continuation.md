# KB2-native continuation — candidate interface

Source profile: `jewelai.kb2.native/1.0.0`. This is an additive source variant on
existing URLs, not an L/F record. See [ADR0055](../../docs/adr/0055-kb2-native-source-boundary.md).
A delivered actual contract3 first turn and an available retained published KB2 release
are required. Missing-detail questions/answers/resume also honor the existing ST-02
feature flag and session-created cutoff; this source variant does not activate them. Existing tenant authentication and `X-Organization-ID` apply throughout.

## Read before Send

`GET /v1/sessions/{session_id}/prompt-enrichment/state?workflow_version=4.0.0`
returns a side-effect-free `Kb2State`:

- `schema_version: "4.0.0"`, `contract_profile`, exact `current_frame` and `knowledge_binding`;
- authoritative full `revision`, committed-only `saved_details` with canonical `value`
  and optional governed localized `display_value`, plus deterministic `description`;
- at most one active `question` (`id,target,text,origin,options[{id,label}],can_skip`);
- current unaccepted source `unresolved` (answered uncertainty and explicitly decided
  KEEP intent close without rewriting their original evidence), scoped KEEP `protection`, `pending` with frame-bound `offer_id`,
  explicit `resumable` causes, and boolean `capabilities`;
- `capabilities.complete` is true only when an existing approved registry is configured.

The existing `GET .../conversation` also returns this tagged state for eligible sessions.
Unsupported historical proofs retain their scoped retirement outcome. Failure or a
missing capability must prevent a client from posting an obsolete generic Message.
A stored raw Message alone never proves any design change.

## Existing write routes

For a new Studio command, make **one POST** to the existing command route. Generate
canonical UUIDs for `request_id` and `message_id` once, before the first attempt, and
retain this entire request for retries:

```json
{
  "schema_version": "4.0.0",
  "request_id": "<stable command UUID>",
  "message_id": "<stable new Message UUID>",
  "expected_head": "<the complete current_frame object>",
  "source_mode": "inline-content/1.0.0",
  "content": "Change the metal to platinum."
}
```

The frame placeholder denotes the complete object, not a string in a real request.
`content` is an exact string of1–4000 characters containing at least one non-whitespace
character. It is not trimmed or reinterpreted by transport; Parser source spans/hash
bind its exact stored text. Do **not** POST `/messages` for this mode. Under the existing
authenticated session lock, replay is checked first, then CAS, then a previously unused
Message UUID is inserted together with the decision and any revision in one transaction.
A collision rejects even identical existing text; only exact replay of the original
command may reuse that inline Message. A lost response can therefore be retried with
the same IDs, content and original expected head without an extra Message or turn.
A changed body/principal, stale new command, tenant mismatch or transaction failure
cannot commit an orphan source Message/cycle/revision.

The earlier **message_id-only** form remains valid and its stored JSON/defaults/hashes
retain their original decoder. Omit both `source_mode` and `content` for that form;
it references an already committed actual user Message. Do not add inline fields to
an existing pending message_id-only request or relabel its old receipt. The generic
Message API is unchanged; its separate POST cannot provide the inline atomic guarantee
when its own first response is lost. New Studio commands should use inline mode.

The same source member is available for correction, answer, continuation admission,
resume and configured completion; their additional fields/meaning below are unchanged.
Keep the exact command for retry. Duplicate JSON keys/non-finite numbers are rejected.
Do not reuse a retained first-turn/ST-02 source as a fresh correction.

| Existing suffix under `/v1/sessions/{id}/prompt-enrichment` | Additional version4 fields / behavior |
| --- | --- |
| `/corrections` | No additional fields. Parser → qualified KB2 → Matrix; APPLIED, DEFERRED or NO_CHANGE. An unsupported proposal remains sourced unresolved evidence. |
| `/clarification-answers` | `decision: SELECT_OPTION`, `question_id`, optional `selected_option_id`. The actual Message must normalize to the governed option; disagreement is CLARIFY with no State write. A typed-only answer omits the option ID. SKIP/UNKNOWN close without a value. |
| `/clarification-answers` for KEEP | `decision: ACCEPT\|REJECT`, exact `offer_id`, no question/option ID. ACCEPT revalidates the retained original correction; it cannot release LOCK or another target. |
| `/continuation-admissions` | A fresh actual continuation Message; ADMITTED records the source/frame without changing design. Admission is not required for a read or direct valid correction. |
| `/clarifications/{cause_id}/resume` | `resume_kind: NATIVE\|KEEP_RELEASE`, exact `cause_id` from `resumable`. Explicit resume records RESUMED, reopening only that eligible question/declined intent without saving a value. |
| `/completions` (existing registry gate) | `anything_else: YES\|NO`. Message is exactly YES/NO or да/нет. YES returns EDITING. NO uses the existing approved completion policy; unresolved protected/mandatory decisions return409 without append. No implicit confirmation, image action or canonical default write. |

Commands return `Kb2CommandResponse`: schema4, `command_kind`, `outcome`,
`committed_frame`, verified historical `current_state` at that command and `replayed`.
Exact replay has no duplicate append and is checked before current CAS. A new ID with
an old frame is409. Same ID with different command/input/principal is409. Out-of-tenant
sources are rejected. Current state must be read separately after replaying an older turn.
No native command calls a provider.

After native handoff, new old-profile `/clarification-round` requests/read return409
`kb2_native_handoff`; use state4/current answer capability. Exact delivered old round
requests remain replayable without changing their stored bytes. The transition is fenced
inside the old round transaction as well as at the route.

## Output and reload

`GET .../final-output?output_version=7.0.0` requires `If-Match` equal to the current
`history_root_sha256` (bare or strong quoted). It returns the exact source frame/KB2 pin,
`canonical_revision`, specification, description, source constraints, unresolved evidence,
actual `rule_decision`, truthful readiness and internal prompt. The result includes
`effective_revision`, explicit assumptions, omitted targets and approved completion policy
and checksum when a current explicit NO completed it. Canonical State is not defaulted.
A read with unresolved mandatory rules may return a BLOCKED projection; that is not a
successful finish. Optional closure/bail is not added as an action blocker.

When completion is configured, `GET .../completions/current` returns schema4,
`status: EDITING|FINAL`, the current frame, retained completion command or null and
current final output or null. A later correction makes an earlier finish non-current.
Reopening the app must reproduce the same source binding and persisted corrected State.
Retained model question wording is used only against its verified root revision; after
a design change the current projection uses governed localized policy wording, labelled
`origin: policy`, and preserves the original delivered receipt.

## Coordinator-owned Studio hookup

Keep the existing ST-02 admission/delivery after first-turn acceptance (including
source-binding an already explicitly specified closure). Finish a pending round delivery
before native handoff. Use the tagged conversation/state to select the adapter before
submitting an inline command.
Keep the existing Send control: a dropdown is only a draft; on Send put its visible
approved text in inline `content` and submit the current question/option IDs together. Render only committed
saved details; render unresolved evidence separately. Render KEEP consent/resume only
from the current server offers/causes. Copy/finish must use output7 and the gated current
completion result. Do not display a BLOCKED projection, retired410, conflict409 or a
saved raw Message as a completed correction/final prompt.

Local protocol doubles do not establish actual model wording, production terminology
coverage, authenticated Studio acceptance or publication approval.
