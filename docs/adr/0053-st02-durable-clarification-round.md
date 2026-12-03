# ADR 0053 — Additive ST-02 durable clarification round

Status: Owner-authorized branch candidate; default OFF; no release/merge/deployment approval.
EN MASTER · 2026-12-03. Supersedes the in-process runtime of [ADR 0052](0052-st02-isolated-clarification-candidate.md).

## Context and authorized boundary

The original pilot could read the genuine schema-2 first turn but could not append a
native continuation: existing L/F workflow guards intentionally reject that receipt.
The Owner subsequently authorized a versioned additive API, isolated additive storage,
existing State1.1 admission and one clarification in this branch. They also authorized
an idempotent admission of at most one independently proven original explicit value,
and durable delivery retry after reload. Existing first-turn fields, receipt, source,
Parser version, readers, active catalogs, canonical field definitions and shared data
must stay unchanged. The exact live baseline is `df4651f7dfc007c82f39b6b910409f1687c38477`.

## Decision

Use one opt-in `clarification-round` GET/POST API with [wire contract 1.0.0](../../specs/clarification-round/v1.0.0.md).
Remove the superseded `apps/api/pilots/st02` runtime and its tests. Default
`ST02_CLARIFICATION_ENABLED=false`; enabling it loads only the new versioned branch
candidate. No second active production flow or legacy guard exemption is introduced.

GET verifies the delivered first-turn source/receipt and retained continuation chain,
then projects committed explicit State plus the current optional question/reply. It
never infers, calls a provider, upgrades State or writes a receipt. Saved machine values
remain exact; optional display values use localized Dictionary terms only.

`admit` reuses the actual initial MessageRow and explicit human Submit, makes a bounded
ST-02 interpretation of that original source against governed field data, and retains
it separately. ST-01 need not propose construction targets. It can bind at most one
missing, applicable, unprotected, independently source-backed value. Exact quote
anchoring plus scoped existing Parser/Dictionary evidence reject uncertain, negative,
questioned, suggested, repeated or competing source values. No ST-01 receipt/parse is
backfilled or reinterpreted. Its exact MessageSource identity and recorded time are
used for any resulting value. Admission creates no new user Message.

Subsequent Send/Skip creates one source Message and one immutable decision, even for
no-State-change outcomes. Selection alone has no API operation. Whole-answer Dictionary
normalization, unique source evidence and the untrusted semantic DTO share the same
value authority as a governed option; conflicting text/selection has no disputed write.
SKIPPED/UNKNOWN suppress the question in the retained context without replacing it.
One accepted value remains unconfirmed and cannot confirm the design or trigger actions.

The generic candidate selector uses current canonical applicability, missingness,
locked ancestors, source ownership/relevance, exact source spans and versioned rule
priority. No product switch, target allowlist or Story sentence belongs in the algorithm.
The two current applicability sets are disjoint, so no new relative priority is invented.
Existing color/shape rule data (600/900) is a unit control, not an expanded product flow.
No approved action requirement exists in this candidate; optional gaps never block.

The first-turn's existing SO/Matrix/qualified-release verification still executes.
ST-02 uses new candidate applicability/rule/Question/Dictionary data, not old Question2
or registry membership as writable authority. Canonical changes invoke the existing
exact `migrate_design_revision_v1_to_v1_1` and `revise_design` boundaries. Only an accepted
write can upgrade State1.0; upgrade plus one field edit are atomic (two immutable
revisions, one answer). No schema definition or historical artifact changes.

Migration 0026 adds only `clarification_round_turn`: session/request primary key,
sequence uniqueness, tenant/source/revision FKs, canonical input/delivery hashes,
immutable decision payload and write-once delivery. Session lock plus revision CAS,
precommit verification and source/State/receipt transaction prevent partial appends.
Idempotency precedes CAS; identical delivered replays need no inference. Reads reproduce
scope, source, options, decision, revision deltas, response and hashes, not only hashes.
A populated downgrade refuses retention loss. No migration is applied to shared data.

Reply delivery is a separate write-once transaction. A committed decision with storage
failure returns pending without a generated-but-unretained reply. Reload GET exposes
request ID; `retry_delivery` loads that server-verified request and repeats only delivery.
A pending operation blocks a new command. Runtime admission uses the existing fenced
model lease; an immutable old first-turn reply is not an exemption for a new model call.

The existing model interface owns natural phrasing. Shared Qwen/OpenAI transport gains
only a contract-gated ST-02 field/question/outcome projection and prompt version
`jewelai.st02.reply/1.0.0`; legacy ST-01 payloads/prompts remain unchanged. Drafts are
revision-bound and validated before retention; failure receives an explicitly labelled
fallback. Both question and ordinary reply validation use existing Parser/verified compiled
Knowledge recognition plus candidate Dictionary/options. Questions additionally reject
declarative prefixes; ordinary truthful save replies remain declarative. This is the
exact retained Knowledge1.x compiled binding checked by `natural_turn._evaluate_record`,
separate from additional KB2 qualification. Recognition supplies no option/write authority
and does not activate catalog content. Injected models and mocked transports are developer evidence, never real
provider/browser or independent acceptance.

## Alternatives and consequences

- Reusing old frozen L/F or initial-receipt envelopes would misrepresent history; rejected.
- Removing native-workflow guards would grant unrelated writer authority; rejected.
- Continuing the in-memory pilot in parallel would make reload/save claims misleading;
  removed in favor of the single new additive boundary.
- GET mutation would make selection/reload an implicit user action; rejected. Admission
  is an explicit idempotent POST tied to the already retained human Submit.
- Pending delivery without server-retained recovery would strand users after reload;
  addressed by the narrowly scoped retry action.
- Candidate terminology is branch application data, not production Knowledge activation.
  The Story grounds screw backs; JA glossary grounds bail/friction terminology; RU terms
  remain candidate translations requiring domain/locale review before release.
- Existing ST-01 interpretation gaps are observable but remain out of scope. ST-02 saved
  summaries cannot invent missing first-turn metal/color. ST-05 review/confirmation and
  PILOT-VIZ-001 visualization remain separate.
- Targeted file-SQLite HTTP/reload, negative tests and mocked transport are local evidence.
  PostgreSQL trigger/concurrency qualification requires the unchanged independently
  verified disposable gate; no local bypass. CI/independent acceptance/live provider/
  authenticated Studio/publication remain separate statuses.

## Same-interaction reuse amendment (2026-12-03)

A closed context previously suppressed every later question and discarded explicit new
values. The same approved API now accepts one bounded new context from a new user Send.
It reuses the exact answer validator and candidate selector; no new fields, catalog
rules, tables or public DTOs are added. The internal `jewelai.st02.reuse/1.0.0` tag opts
only new no-question Sends into this behavior. Deriving behavior for all old rows was
rejected because it would reinterpret already delivered NO_CHANGE decisions. Deriving
new question identity from the original first message was rejected because retired
question IDs could remain valid at an unchanged revision. New identity uses the retained
new message/source and current revision. Read/replay remains model-free, old receipts
remain immutable, and optional closure never automatically opens a replacement.
