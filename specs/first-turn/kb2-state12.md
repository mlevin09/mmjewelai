# ST-01/ST-02 KB2 / State1.2 integration contract

[Русский перевод](kb2-state12.ru.md).

EN MASTER · local candidate · 2026-12-03. Authority/compatibility:
[ADR0054](../../docs/adr/0054-kb2-only-input-and-neutral-stones.md).

## Existing HTTP interface

Authenticated, tenant-scoped routes remain:

- `GET /v1/sessions/{sid}/prompt-enrichment/first-turn/options`
- `POST /v1/sessions/{sid}/prompt-enrichment/first-turn` with existing schema2 request:
  `schema_version`, `turn_id`, `expected_revision_id`, `original_text`, `selections`,
  optional `transcript`. Only the existing jewelry-type widget is a typed selection.
- `GET /v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0`
- Existing [ST-02 GET/POST contract](../clarification-round/v1.0.0.md), schema1, unchanged.

First-turn response keys remain `schema_version`, `commit_status`, `delivery_status`,
`evidence`, `input_hash`, `delivered_reply`, `current_revision`, `current_brief`,
`is_current_revision`. A delivered model reply remains `origin:model`; a deterministic
fallback remains `origin:fallback`. UI must not describe fallback as model evidence.

`evidence.contract_version = jewelai.us01.first-turn/3.0.0` is new, durable and versioned.
It contains the original request/message hash, unchanged Parser1.3 result, typed semantic
proposal2, `matrix_version:2.0.0`, `knowledge_binding`, and `candidate_outcomes`.
These outcomes are exposed by both POST and GET, not private model-only diagnostics.
Each has `source:{start,end,text}|null`, `proposed_target`, `canonical_target|null`,
`group_id|null`, `group_sources`, JSON-typed `normalized_value`, `outcome`, `reason`,
`qualification` and `matrix|null`. `SAVED` describes an actual canonical commit;
`KEPT` preserves accepted State; `UNRESOLVED` / `NO_COMMIT` must not appear as saved.
A qualification observation (including no claim coverage) is separate from Matrix
write outcome. `lookup_performed:false` must not be displayed as a failed KB search.

`knowledge_binding` pins `contract_version:jewelai.kb2.input-binding/1.0.0`, release ID,
manifest checksum, policy revision IDs, validation profile revision IDs and lexical
SHA-256. Typed exact 18K is `{value:18.0,unit:karat}`, not a string or inferred conversion.

## State and saved details

`current_revision.schema_version` is `1.2.0` after a new accepted write. All old paths are
unchanged. Neutral groups are `design.stone_groups:[{group_id,stones,quantity}]`.
`stones` has the existing `StoneV1_1` typed fields. Every non-null leaf has its own State
availability/origin/value/source/confirmed/locked. `quantity` is
`State[StoneQuantity] | null`; its value is `{value:int,scope:per_side|per_item|per_pair}`.
No count or location follows merely from the presence of a group.

ST-02 `saved_details[].value` remains exact JSON-typed canonical data, not string-only.
`display_value` is optional and comes only from governed localized Dictionary data.
Neutral group labels currently fall back to the canonical target path; the coordinator
can group entries by the stable ID and `current_revision.design.stone_groups` metadata.
For example, one actual-shaped entry is:

```json
{"target":"stone_groups.source_ea934633f5f89f28.stones.shape",
 "label":"stone_groups.source_ea934633f5f89f28.stones.shape","value":"oval"}
```

The ID above is the retained original mixed-prompt fixture ID; use each session’s returned ID.
A typed purity entry can have `value:{"value":18.0,"unit":"karat"}`. Raw unresolved shade,
setting allocation and unsupported style/rendering phrases remain in evidence, not in
saved details. Do not infer a friendly professional group role (center/side) from order.

## Continuation and retirement

After a verified delivered first turn, use existing idempotent `admit` with empty input
for one source-backed initial explicit candidate if needed. GET stays read-only and
provider-free. Ordinary Send submits the current question ID or null for a new explicit
context. Selecting an option has no server effect. Skip/unknown close only that context;
thanks/finish do not reopen it. Fresh source-backed intent can ask one fresh relevant
question or save one allowed missing value. Old question IDs remain stale even if the
revision did not change. No autochain or implicit action.

After HTTP202, preserve the draft/request identity and use `retry_delivery` with retained
request ID; reload GET exposes pending status. Server loads exact retained input and
retries delivery only. Idempotency is checked before CAS.

Old schema1 and retained first-turn contract1/2 return HTTP410 with
`detail.code:retired_knowledge_contract`, `detail.state_changed:false`.
Show an unavailable historical workflow message; never resubmit/reparse it silently.
Stored receipts, messages, replies and State remain untouched. New writes require an
eligible current session and published KB2; no historical Knowledge bundle is loaded.

Published release policy IDs establish binding identity; explicit-source Matrix2 results
carry an empty professional `applicable_policy_ids` tuple. No claim policy is reported
as applied merely because it belongs to the release.
