# ADR 0047 — US-01 dual interpretation and commit-aware natural reply

Status: implementation for independent review in Draft PR #185; not a release,
activation, deployment or independent acceptance. EN MASTER, 2026-11-19.

## Context and authority

Owner-confirmed Architecture v0.5 and D3 require the installed machine LLM to
interpret original text, with Parser 1.3 independently interpreting that **same**
text. D2-A requires a validated scoped State commit and receipt **before** the
natural reply. D5-B permits development with incomplete qualified Library coverage;
recognition or recommendations never constitute user consent.

References: [Architecture v0.5](https://docs.google.com/document/d/1ACoRQmcR23R9f512H77UKS_IhEfTA343gig5ej7XeeY/edit),
[Boundary v1.1 EN](https://docs.google.com/document/d/1gNM4M4acB8VljTWOkry_wWogZbuOSz6yPb3RG3GXEZw/edit),
[stories](https://docs.google.com/document/d/172ZGSU9G8N2WP6Aq7obbjQ4cnlMs7ST02VQM1lvPsog/edit).
Unapproved portions of proposed Boundary v1.1 do not supersede approved v1.0.

ADR 0046's schema1 receipt is immutable and permits only deterministic fallback.
It cannot represent D2-A delivery after commit. On 19 November the Owner explicitly
approved the narrow additive versioned turn receipt and code-only migration in this
PR, retaining old receipt 0022, original bytes/hashes and readers. This supersedes
ADR 0046's single-transaction reply construction **only for the new schema2 path**.
It does not reinterpret or mutate old sessions. Shared migration is not authorized.

## Decision

Reuse the same backend, authorization, canonical DesignRevision, Parser, qualified
Library matcher, Matrix/Policy and revision-CAS machinery. No new service, Parser,
canonical store, provider selection framework or professional catalog is created.

1. Schema2 first-turn input retains exact original text, turn identity and expected
   revision. Optional typed product selection remains separate from text; edited
   transcript provenance is explicitly user-reported, not proof of ASR capture.
2. `QwenConversationAdapter.interpret` sends original input, scoped current State,
   role/locale and typed selections to the existing llama.cpp chat-completions
   interface. It does not send Parser candidates or preselected semantic answers.
   `SemanticProposal` is an internal untrusted versioned DTO, not Parser evidence.
3. The existing current Parser independently reads original text. SO arbitrates
   intent, source spans, DIRECT qualified mappings/existing Dictionary, component
   ownership, competing values and existing State. A missing Parser candidate is
   not an automatic veto: independent exact source/mapping proof can suffice.
   Agreement is not authority. Each proposal receives ACCEPT, CLARIFY or NO_COMMIT;
   Matrix can still block source-eligible changes before State writes.
4. Only the existing three approved initial bindings are writable here: product
   type, product-body metal material and adjacent metal color. The existing source
   ownership proof is shared, without changing historical Parser governance.
   Unallocated sapphires/counts are retained as evidence with unresolved attachment
   and quantity scope. No group, EACH/PAIR/TOTAL, weight, origin or shape is guessed.
5. One transaction locks the scoped session, checks current artifacts/revision and
   first-turn eligibility, appends original Message, optional next revision and
   immutable input/interpretation/Matrix receipt. Full read verification runs
   before commit; a rejected result leaves no partial source or State.
6. After commit, SO reads the actual retained revision. The reply request contains
   committed facts plus accepted/unresolved outcomes and versioned grounding
   references. The model authors natural wording, not a selected deterministic
   template. Critical validation checks recognized jewelry facts, quantities,
   components, confirmation/protection and source-only ambiguity against State.
   Successful text is retained unchanged; invalid/unavailable output gets an
   explicitly labelled fallback, never a model-success claim.
7. Delivery is write-once in a second transaction, bound to input/revision/context
   hashes. PostgreSQL rejects source mutation, delivery overwrite and deletion.
   Pending delivery is distinguishable from committed input/State. Repeating a
   turn cannot append a second State revision or regenerate a delivered answer.
   An explicit identical POST may finish a pending reply only; GET never invokes
   the model. Concurrent delivery returns the retained winner, never an unsaved draft.
   GET and process restart verify source/Matrix/revision/provenance and return the
   exact retained response without invoking a model. Downgrade refuses retained data.

The added `initial_conversation_turn` stores a derived audit/delivery receipt,
**not** a second Product State. Existing specification revisions remain authoritative.
Legacy F04 correction/planning entrypoints refuse this new workflow rather than
silently executing an older story. Multi-turn continuation is separate work.

## Runtime and security

The adapter reuses existing httpx and llama.cpp `/v1/chat/completions`, with explicit
model/digest/build pins, private literal-IP endpoint, no URL credentials, no redirects,
no automatic retries and bounded response size/tokens/time. It has no VM-lifecycle,
cloud credential, shell-execution or State-write capability. Provider errors expose
bounded codes, never raw bodies/messages. No Google conversational adapter or
Google-first understanding fallback is selected for schema2. Legacy routes retain
their existing behavior. Configuration is opt-in and disabled by default; no cloud,
production, worker, IAM, firewall or deployment configuration changes are included.
A configured artifact pin is not remote attestation; release qualification must
verify the actual running model and the authorized private connection.

## Alternatives and consequences

- Rewriting receipt1/0022 or assistant text into user Messages breaks immutable
  history and is rejected.
- Model or Parser direct writes bypass source/Matrix/State authority and are rejected.
- Calling a model under database locks makes network failure a transaction/liveness
  risk and is rejected.
- Suppressing post-commit failures as apparent success is rejected. Degraded delivery
  remains explicit; a valid State commit is not undone by model failure.
- A vocabulary whitelist/template selector cannot establish natural conversation and
  is not the successful-model path. Critical checking remains bounded by current
  extractors, so arbitrary professional prose is not claimed fully verified. No
  ungrounded professional recommendation is qualified by these tests.

Focused mocked and real-model receipts must be distinguished. SQLite is not
PostgreSQL trigger qualification; only the unchanged disposable-PG gate can authorize
PG DDL. Hosted exact-head checks, model quality, coordinator-owned UI integration,
private runtime connectivity, live authentication and deployment are separate gates.
No coverage/clarification-answer engine, Final Brief confirmation, IFP handoff, image
provider, new research campaign or Full Regression is introduced.

## Owner-directed verification boundary, 19 November 2026

The Owner stopped further Qwen probing/configuration work and directed continued
functional integration. The VM is TERMINATED; unused additional inference calls
will not be consumed. Current mocked HTTP/SQLite tests establish orchestration,
not final real-model quality, interactive latency or deployed private connectivity.
The existing R1 operational reference is not a professionally qualified winning
preset. No server configuration or deployed runtime is changed by this PR.

Compact quoted proposals retain the original LLM evidence. SO derives a span only
from one exact occurrence; repeated/missing quotes require clarification. Component
ownership is checked for each source occurrence, including repeated equal values.
Source-only mentions cannot justify false claims that unresolved facts were saved.

## ST-01 backend followthrough, 29 November 2026

Context: the approved full-ST-01 assignment at `cf702764c53b011c5ac4e828b9e5ecb51736dc61`
exposed inconsistent source ownership when an optional product widget accompanied
the complete original description. The pilot also required a desire/creation verb
for nominal design ideas and let generic stone statements escape lexical checking.

Decision: keep the existing schema2 command, receipt, semantic proposal, State and
model interface. SO can verify the same product in raw text and a typed selection;
the raw occurrence proves body ownership without replacing either original source.
Nominal initial ideas reuse the complete nominal grammar, with question punctuation
explicitly excluded. A typed product plus a body-metal phrase uses that phrase's
exact qualified spans; a following stone adjunct stays unresolved and cannot borrow
body ownership. Questions, alternatives, unsupported actions, conflicting values,
LOCK/confirmation and Matrix remain independent checks. No new writable target,
professional fact, default, recommendation acceptance or component allocation is added.

Historical compatibility uses exact proof matching: the reader must reproduce all
retained eligible facts, arbitration, Matrix and resulting State using either the
current source proof or the unchanged conservative pilot proof. It never combines
parts of the proofs or recalculates a new decision into historical bytes. Existing
Parser, receipt/source hashes, schema1 readers and reply-context hashes are unchanged.
An internal authoring-only reply check covers generic stone references and sourced
gem names with uncommitted property claims. The historical reply verifier remains
unchanged. Failed primary interpretation yields an explicitly degraded reply, without
a second model call or a model-success label.

Alternatives: rewriting historical decisions or upgrading schema1 is rejected;
adding a receipt version/migration for this implementation correction is unnecessary;
trusting typed input to erase arbitrary raw spans would bypass source authority.

Consequences: no new public/durable contract, dependency, migration, deployment or
model activation. The lexical/nominal validators remain bounded; arbitrary natural
language and professional prose are not generally qualified by these tests. Local
fakes/SQLite prove backend behavior only. Studio browser evidence, independently
gated PostgreSQL, and approved real-model quality/latency qualification remain open.
See the [delivery evidence and UI handoff](../operations/st01-backend-followthrough-2026-11-29.md).

## ST-01 focused review corrections, 29 November 2026

Context: independent review of PR203 HEAD `9c469fe43a4c60078ea9407186e5dc9b1beff381`
found that a later explicit prohibition or alternative could escape SO's
source-overlap check, origin uncertainty could exempt an unrelated coordinated
placement claim, and product pronouns were incorrectly treated as stone claims.

Decision: current arbitration checks same-target/value prohibitions and competing
positive values across the original Parser evidence, reusing Parser1.3 ownership
boundaries and component anchors. Adjacent material/color qualifiers remain conjunctive: rejecting yellow
gold does not reject white gold; a coordinated white/yellow rejection includes
both. Contradictions clarify without selecting a winner; independent fields remain
eligible. New reply delivery separates coordinated assertions and retains entity
scope across omitted subjects, without letting uncertainty cross assertion boundaries.
Shared-predicate uncertainty lists remain valid natural wording.
The authoring check tracks explicit product/stone references. A product pronoun
can repeat only body-metal/color wording already checked against committed State;
this does not exempt other properties or coordinated assertions. A product named
after a property is not its subject. Unknown or stone references receive no such
exception. Qualified mappings, Parser evidence and Matrix remain authoritative.

Retained receipts are verified against a complete current, pre-correction ST-01,
or original pilot proof; arbitration, eligible facts, Matrix and State must all
match the same proof. Historical reply validation and bytes/hashes stay unchanged.
The pre-correction switches are internal read-verification options, not request fields.

Alternatives rejected: a global negative blocker loses independent facts; treating
all gold mentions alike erases color qualifications; reinterpreting old receipts
breaks immutable history. Consequences: no new public/durable contract, migration,
dependency, Parser artifact or Knowledge release change. The reply checker remains
bounded lexical validation, not general professional-language qualification.

### RU — перевод дополнения ST-01 от 29 ноября 2026

Контекст: независимое review PR203 HEAD `9c469fe43a4c60078ea9407186e5dc9b1beff381`
выявило пропуск запрета или альтернативы за пределами выбранного SO span,
маскировку утверждения о размещении неопределённостью происхождения и ошибочное
отнесение местоимений, обозначающих изделие, к камням.

Решение: текущая арбитрация проверяет запреты того же значения/поля и конкурирующие
положительные значения во всём исходном Parser evidence. Используются границы
ownership и component anchors Parser1.3. Соседние material/color остаются
совместным условием: запрет жёлтого золота не запрещает белое; совместный запрет
белого/жёлтого включает оба. Конфликт требует уточнения без выбора победителя;
независимые поля сохраняют eligibility. Проверка нового ответа разделяет
самостоятельные утверждения и сохраняет entity scope при опущенном подлежащем.
Неопределённость не распространяется на соседнее утверждение; общий предикат
неопределённости для списка свойств остаётся допустимым.

Проверка отслеживает явные ссылки на изделие/камни. Местоимение изделия может
повторить только body-metal/color, уже проверенные по committed State; другие
свойства и соседние утверждения не освобождаются от проверки. Изделие, названное
после свойства, не становится его подлежащим. Ссылки на камни или неизвестное
подлежащее не получают исключения. Qualified mappings, Parser evidence и Matrix
остаются источниками полномочий.

Для сохранённых receipts требуется полное совпадение одного доказательства:
текущего, ST-01 до исправления или исходного pilot. Arbitration, eligible facts,
Matrix и State должны совпасть в рамках того же доказательства. Историческая
проверка reply, bytes/hashes не меняется; переключатели старого proof внутренние,
не поля запроса.

Отклонены глобальный запрет при любом отрицании, потеря color qualifications и
переинтерпретация истории. Новых public/durable contracts, миграций, зависимостей,
Parser artifacts или Knowledge releases нет. Lexical validation ограничена;
она не квалифицирует произвольный профессиональный язык.

## ST-01 private runtime configuration followthrough — 30 November 2026

Implementation proposal under the Owner's backend/infra assignment; not activated.
The 90s per-call default cannot fit the existing 60s API request. Runtime settings
now expose bounded inference/token limits, reject Cloud Run loopback and disable
ambient proxy routing. Semantic transport requests the existing DTO shape as a
JSON grammar; SO validation and historical receipts remain authoritative. No
public/durable contract, provider choice, Google path or schema migration changes.

Preprod has disabled-by-default machine-Qwen environment/Direct-VPC wiring with
capacity and STT-network preservation checks. Actual private connectivity and
serving configuration remain unverified. Alternatives rejected: silently extending
the public timeout, Google substitution, exposing the lab publicly, switching the
STT caller interface, or treating an operator tunnel as a deployed endpoint.
Consequences: slow/unavailable inference remains explicit degraded delivery;
config-only tests cannot qualify model quality or prove the positive story.
See [runtime evidence and unapplied plan](../operations/qwen-private-runtime.md).
