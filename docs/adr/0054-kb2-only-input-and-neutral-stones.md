# ADR 0054 — KB2-only ST-01/ST-02 input and neutral stone groups

EN MASTER · 2026-12-03 · Owner-authorized local candidate, not release approval.
Status: draft; existing-workflow compatibility remains a release gate.
Base: `23ebff2ca6bd732cd82d008ca095454d602d713f` (`jewelai-v2`).
[Русский перевод](0054-kb2-only-input-and-neutral-stones.ru.md).

## Context and authority

The Owner requires published PostgreSQL Knowledge2 as the only active jewelry Knowledge
source, all explicitly sourced applicable original parameters, and one genuine ST-02
continuation. This supersedes the historical Knowledge1 reader exception in ADR0048 /
issue204, the old three-field first-turn cap, and ADR0053's compiled Knowledge1 reply
recognition. It does not approve a catalog audit, professional claims, ST-03+, release,
shared migration or provider calls. The Owner separately approved additive State1.2
neutral groups: exact group identity/typed attributes, optional quantity, and lossless
upgrade only for a new accepted write. Existing records and field contracts stay intact.

Approval source: the direct user response at **2026-12-03 18:36:57.814
Asia/Jerusalem** selected **“Approve additive State1.2 neutral groups (Recommended)”**.
The question explicitly named stable `group_id`, existing typed attributes, optional
quantity, group-aware targets/source evidence, lossless new-write upgrade and unchanged
old records. It is user message `msg_01a23cc4-2756-7db1-b398-521410011bde` in chat
`01a23b0b-c30e-76e0-90fb-31ca3c302909`, replying to
`request_user_input_async` call `call_b918b70f7030497297faa2cb221203fe`, question0.
The private handoff retains the original request/response records and their line hashes.
This source approves that bounded extension, not a release or blanket removal of other
existing workflows. It is not a substitute for a canonical backlog or release update.

The current draft also disables existing native correction, clarification/resume,
protected continuation and completion/final-output paths. Those losses are not approved
by the State1.2 response or by putting later Stories on hold. They remain a known release
blocker, distinct from the authorized no-mutation response for an old proof that cannot
open without Knowledge1. See the [read-only cutover impact audit](../operations/st01-st02-kb2-cutover-impact-2026-12-03.md).

State1.1 only has center/side stone allocation. The original professional request names
oval sapphires, round brilliant-cut diamonds and pear-shaped diamonds without assigning
center/side or counts. Using those old locations would invent design decisions.

## Decision

1. Compose the active ST-01/ST-02 path from the configured published KB2 release and
   exact manifest checksum. Every new input binds release ID, checksum, policy revision
   IDs, validation profile IDs, and a lexical content hash covering the complete frozen
   Dictionary and published term metadata. Readback reopens that retained published
   release; it never silently switches to today's pin. Missing/unpublished/mismatched
   Knowledge fails without writes or a filesystem fallback.
2. Use Dictionary only for lexical normalization. Published reviewed terms admit exact
   identity only with `curated` / `source_match`; collisions, ambiguous resolution,
   false equivalence and review-needed terms remain unresolved. Existing exact typed
   literals and Dictionary-normalized explicit user facts retain their established
   source authority. Professional claim permission is a separate recorded result, not
   a universal veto on an explicit user fact. No professional defaults or conversions
   are introduced. Unknown shade performs a real published terminology lookup; no
   result, no lookup, missing proposal and Matrix rejection remain distinct.
3. The existing model interface proposes typed meaning first, with exact source quotes
   and group quotes. Parser1.3 independently checks lexical/source/component evidence.
   Group anchors must be explicit affirmative selections, not question/KEEP/prohibition,
   alternatives or guessed locations. Material/shape association identifies separate
   groups; an explicit common noun may support two independently identified coordinated
   groups. Global prong wording does not allocate a setting to all groups.
   Parser-backed typed evidence must also retain the Parser's writable target, source subject and
   concrete group before Matrix. Dimensions or another matching value shape alone
   cannot authorize a different field. The existing unlocated-stone alias requires
   evidence for its own neutral group and no named center/side owner. An explicit
   product measurement without a writable Parser binding remains unresolved; it is
   not reassigned to a stone or admitted merely because Product State has that field.
   The existing exact `metal.purity` literal rule retains its own source/owner checks;
   it does not require a Parser update.
4. State1.2 adds only `design.stone_groups[] = {group_id, stones: StoneV1_1,
   quantity: State[StoneQuantity] | null}`. `StoneQuantity` is the existing
   `{value: positive integer, scope: per_side | per_item | per_pair}` type. IDs are stable
   source-associated identifiers, never positional indices. Paths are
   `stone_groups.<group_id>.stones.<attribute>` and `stone_groups.<group_id>.quantity`.
   Missing quantity/location stays absent. Existing 1.0/1.1 model definitions remain
   exact; old revisions are parsed by their exact versions. A new accepted write may
   append a lossless 1.2 upgrade then one edit in the same source/State/receipt transaction.
   No-value turns do not upgrade. No table or shared migration is needed.
5. Reuse the canonical source-selection Matrix kernel (version2.0.0), exact canonical
   replacement validation, locked-ancestor checks, precedence and `revise_design`.
   `state_policy.py` extracts that kernel from the retired loader module. Known,
   confirmed and locked values are preserved; conflicting proposed values are not
   partially selected. Every proposal and unmatched recognized Parser candidate gets
   an explicit outcome. Registry membership alone is not authority.
6. Keep HTTP first-turn schema2 keys and ST-02 schema1 requests/responses. New retained
   first-turn evidence is `jewelai.us01.first-turn/3.0.0`, semantic proposal/meaning2,
   reply2. Retain `candidate_outcomes` in the existing hashed evidence object and expose
   them on schema2 GET. Old first-turn evidence contracts return scoped HTTP410
   `retired_knowledge_contract`, `state_changed:false` before history reconstruction or
   any Knowledge lookup. No backfill, reparse or old reply reinterpretation occurs.
7. ST-02 keeps its existing additive API/storage/admission/Skip/retry/reuse mechanics,
   candidate1.1 applicability/relevance/options and exact CAS/idempotency protections.
   It consumes the real delivered evidence3 and State1.2. Questions remain generic,
   source-relevant, at most one, with no preselected value or autochain. Candidate
   rules are not approved professional Knowledge. Optional fields do not authorize
   blockers, confirmation, review or visualization actions.
8. Natural replies belong to the configured model. Server validation binds accepted
   State, source associations, runtime identity and outcome; rejected drafts produce
   an explicitly labeled fallback. Recognition for rejection includes all terms of
   the exact published KB2 release, including unreviewed terms, without granting write
   authority. This replaces the old compiled recognition dependency. Pending delivery
   retains the existing commit-aware retry path and never reapplies a decision.
9. Remove the old runtime modules from shipping wheels, retaining pure immutable record
   DTOs in `knowledge_record_*` and historical source in Git. Retired execution exports
   throw; they cannot load/activate/replay old Knowledge. Parser's old compiled matcher
   is excluded; current parsing takes the KB2 lexical view. Remove the old parametric
   Knowledge file from artifact boot, preserving old version metadata as metadata.
   Exclude historical Knowledge data from the API image; remove preprod private overlay
   fetch/build and TF release-json dependency. Preserve exact KB2 pins, security/release
   guards, Questions/Rules2 configuration; do not enable later completion features.

## Alternatives and consequences

Reusing center/side groups, guessing quantities, keeping a Knowledge1 fallback, silently
replaying old receipts under KB2, and activating test terminology are rejected. A
synthetic first receipt would miss the integration defect, so tests call real HTTP and
SQL first-turn writes, then the real continuation and a newly opened application.

The read model exposes JSON-typed values and raw group paths; Studio must render group
labels from State1.2 metadata rather than treating every saved value as a string.
No UI changes are included. See [the integration contract](../../specs/first-turn/kb2-state12.md).

Historical CI owners remain unchanged. Exact new source-pair mappings register this
candidate, but existing unpinned complete legacy owners still union into selection.
Replacing obsolete Knowledge1 expectations needs a reviewed CI ownership change;
this candidate does not weaken the selector, >800-case cap or release qualification.

Local SQLite published test fixtures and deterministic/injected or mocked models are
not PostgreSQL, live catalog qualification, real provider, browser, independent review,
merge or deployment acceptance. The disposable PostgreSQL tests use the unchanged
independently verified fresh-container safety gate; local missing Docker/PostgreSQL is
an explicit SKIP. A release still needs that authorized CI proof and current exact-HEAD
independent acceptance. No shared database or release is changed by this ADR.

Published release policy IDs establish binding identity; explicit-source Matrix2 results
carry an empty professional `applicable_policy_ids` tuple. No claim policy is reported
as applied merely because it belongs to the release.
