# 0055 — KB2-native source boundary for existing conversation operations

Status: Draft implementation; independent review and release are separate gates.
Date: 2026-12-04.

## Context and authorization

The Owner authorized the smallest typed KB2 source/frame and output binding needed
for a fresh ST-01/ST-02 session to continue, correct an accepted fact and reopen the
persisted result. This supersedes the earlier source-contract implementation gate.
It does not authorize Knowledge 1.x execution, rewriting old proofs, new professional
policy, canonical fields, shared migrations or later Stories.

A delivered contract3 first turn has State1.2, a published KB2 binding and actual
source/reply evidence. It has no native L/F cycle, plan or Knowledge1 release pin.
Those identities must not be manufactured. The earlier cutover impact audit remains
a record of the pre-repair behavior, not evidence that this candidate is released.

## Decision

Use the explicitly tagged `jewelai.kb2.native/1.0.0` source member on the existing
route URLs. Workflow/command version4 and output version7 distinguish it from every
retained L/F decoder. The first-turn and ST-02 contracts and canonical State remain
unchanged. GET derives its initial frame without writing an admission.

The initial frame binds the delivered first-turn input/reply, the fully verified
ST-02 prefix, current canonical revision, published KB2 release/manifest/policy/profile
and lexical identity, server artifact hashes, current Matrix evaluation version and
candidate catalog hash. Each later frame binds a real cycle UUID, sequence, parent
frame and reconstructed result revision. No initial cycle UUID or old plan is invented.

Commands use the current Parser with the retained, published KB2 lexicon, source
qualification and canonical Matrix. The LLM cannot write or define policy. Unsupported,
ambiguous and rejected candidates remain explicit evidence; they are not saved facts.
Known unconfirmed facts can change under USER_EXPLICIT_LATEST. Confirmation/LOCK and
existing scoped center KEEP rules remain authoritative. An overlapping KEEP batch is
not partially applied. Exact consent re-evaluates the original source, releases only
the offered target and retains the original value's source Message. A different later
value requires new consent. A KEEP stated in the same new correction protects the
existing value before evaluation; statement order cannot settle that dispute. Explicit resume can reopen an eligible suppressed question
or a declined sourced KEEP intent; omission and thanks cannot do so.

Use the existing session-first authenticated transaction and existing `enrichment_cycle`
JSON container. New rows have source_contract above, enrichment_version4 and
knowledge_contract_version2; an exact new decoder is mandatory. The legacy-named index
columns mirror the real KB2 release ID, artifact family2 and manifest checksum under
this discriminator. They are **not** a Knowledge1 runtime/report pin and may never be
passed to an L/F decoder. The complete KB2 binding and artifact identities in the typed
payload are authoritative. No table/constraint/migration or historical row is changed.
A new canonical revision and its source/decision ledger append atomically. The additive
`inline-content/1.0.0` request member also inserts its exact bounded Message in that same
transaction. A client chooses a fresh canonical Message UUID and stable request UUID
once; this avoids another ID namespace/derivation and uses existing FK/source mechanics.
Only the original exact command may replay that Message UUID; existing UUIDs are never
adopted as inline sources. Exact request replay precedes CAS and source insertion;
changing input, operation or principal conflicts. No optional inline defaults are added
to older message_id-only DTOs. Explicit transport decoders preserve old payload/hash
spelling and validate new inline content and creation time against the actual Message.

The ST-02 prefix is frozen after native handoff. Its old delivered responses remain
verifiable/replayable through a revision-pinned read view; new writes require the new
frame. The ST-02 transaction verification also enforces this fence, including a race
where the native command did not change State. No model context/hash is amended on
an already stored receipt. Existing ST-02 feature/cutoff gates still apply to missing
detail question actions. A changed design uses policy wording instead of claiming the
old model wording was newly verified. Current source projection closes only answered
uncertainty or exactly decided KEEP intent; rejected/conflicting sources otherwise
remain visible and participate in the existing completion guard.

Output7 binds the actual canonical revision and accepted neutral groups. Optional
completion remains enabled only with the existing approved server registry. Its
projection reuses the existing completion policy interpreter with typed KB2 policy
inputs, never an invented L/F proof. Approved assumptions remain an explicit effective
overlay, not a canonical write. Pending consent, unbound requests and mandatory gaps
cannot be silently discharged by NO. The existing no-defaults preprod registry is
unchanged; no new product applicability, omission or default rule is introduced.

## Alternatives and consequences

Relabelling contract3 as L/F, restoring Knowledge1, fabricating plan/cycle IDs and
reparsing old submissions were rejected. A new table/migration is unnecessary for
this tagged JSON member. Old unsupported proofs retain their scoped no-mutation
retirement outcome and never load1.x.

Clients must explicitly use the source profile and read current capabilities. New
Studio commands use the inline member in one POST, retaining the entire command on
response loss rather than creating another generic Message. The message_id-only member
and generic Message API remain unchanged for existing consumers/records; their separate
two-POST transport cannot roll back an earlier raw Message or deduplicate its lost
response. A raw Message alone is not an accepted correction. No history is deleted or
rewritten to conceal this legacy transport distinction.

## Validation boundary

Focused tests exercise real authenticated HTTP, published disposable KB2, canonical
writes/readback, EN/RU, three neutral groups, clarification, KEEP, existing completion
policy, replay/CAS/tenant rejection, an in-flight ST-02 fence and tampered-source
rollback. Deterministic identity/model doubles are local evidence only. Guarded PG
cases retain the existing independently verified disposable-target gate; local
collection is not PostgreSQL execution. Real Studio/provider acceptance, exact-head
independent review and deployment remain separate.

See [wire contract](../../specs/first-turn/kb2-native-continuation.md).
