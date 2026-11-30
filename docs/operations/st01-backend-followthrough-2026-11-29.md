# ST-01 backend implementation and Studio handoff — 29 November 2026

Developer evidence only. **ST-01 is not DONE or independently accepted.** No push,
PR creation, merge, deployment, paid inference, VM activation or shared database
operation is authorized or performed in this assignment.

## Source and scope

- Requested and actual clean starting HEAD: `cf702764c53b011c5ac4e828b9e5ecb51736dc61`.
- Branch: `coordinator/story-st01-full-dod-20261129`, in the supplied ST01 worktree.
- Live remote read through GitHub on 29 November: `jewelai-v2` at
  `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. The explicit requested baseline was retained.
  Direct `git ls-remote` failed because GitHub DNS is unavailable in the shell.
- [PR185](https://github.com/mlevin09/mmjewelai/pull/185) and
  [PR186](https://github.com/mlevin09/mmjewelai/pull/186) are merged. Their claims were
  treated as historical; actual local code and newly executed tests are the evidence here.
- [PR192](https://github.com/mlevin09/mmjewelai/pull/192) remains Draft/open at
  `c1941e8a4f7bb0084e894b68306e258169a2f20d`; [PR193](https://github.com/mlevin09/mmjewelai/pull/193)
  remains Draft/open at `0639d509881966c8f4fbd6bd56f1702a827cd517`. Neither is a dependency
  imported into this branch. The DevOps worktree was not accessed.
- Read AGENTS, functional-development skill, ARCHITECTURE, repository audit, prompt
  contracts, ADR0046/0047, current live backlog, approved Boundary Contract and relevant
  working-protocol text. The latest Owner assignment supplies the approved LLM-first direction.
- Production changes are confined to `natural_turn.py` and `semantic_proposal.py`.
  Existing backend tests and ADR0047 are extended. No UI, Parser artifact, catalog,
  model configuration, persistence schema/migration or cloud code is changed.

## Behavior and evidence boundaries

The existing primary model sees original text + scoped State/context before the
independent Parser runs. SO verifies source ownership and qualified mappings; Matrix
decides applicability; only backend code commits State. Reply wording is requested
against the committed revision and retained write-once before HTTP delivery.

Changes complete the affected backend journey within those boundaries:

1. Full original text plus an optional matching product selection commits the same
   supported jewelry type/body material/adjacent color as text alone. A raw nominal
   idea also works without requiring “I want” / “Хочу”. A typed product plus “white
   gold with two sapphires” retains body metal and leaves stones unresolved.
2. A widget and raw noun remain separate immutable sources. Qualified exact spans
   establish ownership; an invented semantic span cannot erase an information request.
   Stone gold cannot borrow the body's material ownership.
3. New replies reject uncovered generic stone placement/origin/measurement assertions,
   including pronouns and “mentioned” gemstone names. Invalid wording is replaced
   by an explicitly labelled persisted fallback. A failed primary interpretation
   cannot become apparent model success through a later fluent wording call.
4. Older conservative receipts are still readable byte-for-byte, with complete
   source/Matrix/State proof checks. Old decisions are neither promoted nor rewritten.
   New authoring checks are not retroactively applied to delivered historical prose.

Source parsing, API DTOs, schema1/2 versions, historical hashes, CAS, tenant checks,
locks/confirmation and qualified-release validation remain authoritative. This is
not a new semantic policy for arbitrary language: current nominal/source grammar
and critical reply checks are bounded. Unknown/uncovered input stays evidence.
No test qualifies arbitrary professional advice or guarantees real-model naturalness.

## Concrete before / after (synthetic model, real HTTP + SO + Matrix + local SQLAlchemy)

Both examples also send the optional typed selection `earrings`.

**EN input:** `I want elegant white gold earrings with two sapphires`

Before: `jewelry_type=earrings`, material/color absent. Retained fake-model reply:
“Your earrings are saved. Are the two mentioned sapphires for the pair or for each earring?”

After: `jewelry_type=earrings`, `metal.material=gold`, `metal.color=white`. Retained reply:
“Your white gold earrings are saved. Are the two mentioned sapphires for the pair or for each earring?”

**RU input:** `Хочу элегантные серьги из белого золота с двумя сапфирами`

Before: `jewelry_type=earrings`, material/color absent. Retained fake-model reply:
«Сохранены серьги. Как распределить упомянутые сапфиры: два на пару или на каждую серьгу?»

After: the same three canonical values as EN. Retained reply:
«Сохранены серьги из белого золота. Как распределить упомянутые сапфиры: два на пару или на каждую серьгу?»

In both languages sapphire/count=2 are observations with attachment=null and
quantity_scope=null; center-stone material is absent and side-stone groups are empty.
“Elegant” is retained as source evidence, not silently accepted as a style field.
Boundary whitespace is preserved. Reopen returns the exact original text and reply,
not a newly generated answer. These are fake-model integration examples, not real
Qwen quality evidence or proof of pixels displayed by Studio.

Baseline RED: **3 failed / 4 passed** in 21.93s: RU/EN mixed-path material loss and
the admitted invented assertion “The stones sit along the rim.” Independent origin
controls were already rejected. The expanded nominal-question test then found one
new regression (1 failed / 32 passed), fixed by explicit question-boundary checking.
Intermediate GREEN checkpoints (overlapping, not additive): **26 passed** / 67.17s;
**37 passed** / 52.73s; **153 passed** / 216.25s. A final source-span bound check
then passed **29 source-arbitration tests** / 16.86s. Overlapping runs are not summed
as independent cases.

**Final exact-working-tree run: 156 PASS / 0 FAIL / 0 ERROR / 0 SKIP, 212.93s.**
The three directly affected modules are `test_semantic_proposal.py` (31),
`test_natural_turn.py` (105), and `test_conversation_qwen.py` (20). JUnit:
`/private/tmp/st01-final-targeted.xml`. One existing Starlette/AnyIO deprecation
warning is unrelated to this change. Ruff check, Ruff format check, full diff
whitespace check and changed Markdown local-link checks: PASS.
GitHub CI for this work: **NOT_TESTED** (no push). No Full Regression was run.

## Reproduce locally

Use existing installed test dependencies. Force imports to this checkout: the host's
editable installation points to another repository copy and must not be used as evidence.

```sh
export PYTHONPATH="$(python3 - <<'PY'
from pathlib import Path
paths = sorted(Path('packages').glob('*/src')) + [Path('apps/api/src')]
print(':'.join(str(p.resolve()) for p in paths))
PY
)"
python3 -m pytest -c apps/api/pyproject.toml \
  apps/api/tests/test_semantic_proposal.py \
  apps/api/tests/test_natural_turn.py \
  apps/api/tests/test_conversation_qwen.py -q \
  --junitxml=/private/tmp/st01-targeted.xml
python3 -m ruff check apps/api/src/jewelai_api/{natural_turn,semantic_proposal}.py \
  apps/api/tests/{test_natural_turn,test_semantic_proposal}.py
python3 -m ruff format --check apps/api/src/jewelai_api/{natural_turn,semantic_proposal}.py \
  apps/api/tests/{test_natural_turn,test_semantic_proposal}.py
git diff --check
```

Tests use the existing temporary SQLite fixture, scoped fake authentication and
fake model / `httpx.MockTransport`. No provider/network call is made. Existing
PostgreSQL tests require the independently verified disposable GitHub container
gate in `test_generation_preparations_postgres.py`; local PostgreSQL is **NOT_TESTED**.
Do not set environment variables to bypass that gate. Full regression is not run.

## ChatGPT Studio followthrough (inspection only; no UI edits)

The current UI already calls schema2, passes the untrimmed original text and separate
type selection, and renders `delivered_reply.text` with truthful model/fallback and
pending labels. It does not need a new API shape for these backend changes.

Concrete UI work / verification:

- `EnrichmentWorkspace.refresh` currently waits for `naturalOptions()` after a
  successful saved `naturalTurn()` read, before retaining/rendering the saved turn.
  Decouple historical receipt display from optional composer/options loading so an
  options failure does not hide an already verified durable reply on reopen.
- `NaturalTurnPilot` renders only “Typed selection” for an empty-text dropdown start.
  Display the retained selected type as part of the saved source, using qualified
  terminology and the selection in `evidence.request`, rather than a generic placeholder.
- Add focused **real browser → local backend** RU/EN evidence: text alone, same full
  text plus matching dropdown, dropdown plus metal/stone phrase, reload and reopen.
  Compare displayed original/reply to the exact POST and GET receipt. Include model
  failure, write failure (no delivered reply), source/question ambiguity and tenant
  access denial. Existing React tests mock the client; they are not this E2E evidence.
- Preserve current no-store/scoped access, fallback/pending separation and current vs
  historical revision distinction. No multi-turn clarification or ST-06 full retry
  acceptance is added by this handoff.

No browser/UI E2E ran here. `apps/web/node_modules` is absent in this clean worktree;
UI dependencies were not installed and UI files were not changed. Live identity,
Qwen quality/latency, remote PostgreSQL and deployment are **NOT_TESTED**.

## Six requested DoD outcomes

PASS below means bounded **local developer evidence**, not independent acceptance.

| DoD | Outcome | Evidence / outstanding work |
| --- | --- | --- |
| 1. Raw input, explicit type/material/color; stone scope unresolved | PASS | RU/EN persisted HTTP through actual SO/Matrix; positive and hostile fake outputs; no inferred stone group/origin/dimensions |
| 2. Durable raw input and actually presented reply survive reload | NOT_TESTED end-to-end | Exact API reply/source and hashes survive fresh app instances on disk SQLite; actual browser presentation/reopen remains untested |
| 3. Text-only and optional type/mixed path agree | PASS backend | Full text, nominal text, typed-only, typed body phrase and full-text-plus-dropdown controls; browser parity remains part of DoD6 |
| 4. RU/EN, scoped authentication and tenant | PASS backend | Existing fake identity verifier, scoped HTTP and cross-tenant rejection; live Identity Platform is not verified |
| 5. Existing affected API and immutable history/hashes preserved | PASS targeted | Unchanged DTOs/routes/schema1; full old/current proof checks, byte/hash reopen, rehashed tamper, CAS, LOCK/confirmation controls |
| 6. Positive, negative and browser/UI E2E evidence | NOT_TESTED complete | Unit/HTTP/model-transport evidence passes; browser/UI E2E and independent acceptance remain outstanding |

## Local commit limitation

`git add` failed with `Operation not permitted` creating
`/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/ST01-FULL/index.lock`.
The source directory is writable, but the worktree's shared Git metadata is outside
the permitted write roots. This session cannot request elevated execution. Therefore
**no new commit SHA exists**, and the branch HEAD remains the exact requested baseline.
There is no push or alternate-worktree workaround. All changes remain in ST01-FULL.

After restoring legitimate write access to this worktree's Git metadata, commit locally:

```sh
git add apps/api/src/jewelai_api/natural_turn.py \
  apps/api/src/jewelai_api/semantic_proposal.py \
  apps/api/tests/test_natural_turn.py apps/api/tests/test_semantic_proposal.py \
  docs/adr/0047-us01-dual-interpretation-commit-aware-reply.md \
  docs/operations/st01-backend-followthrough-2026-11-29.md
git commit -m "fix(st01): complete consistent source binding and truthful first replies"
git rev-parse HEAD
```

Do not push or merge before the requested independent review. A portable local patch
is supplied with the handoff; its digest identifies the patch, not a Git commit.

## Delivery disposition

Backend behavior can be reviewed and exercised locally with fakes on this isolated
branch. Complete customer-facing ST-01 is **not fully deliverable from this branch
alone**: ChatGPT's Studio followthrough/browser evidence, independent review and an
explicitly approved configured model/runtime release with quality/latency evidence
are still required. No new public/durable contract or model activation is introduced.
The existing production release/Knowledge/runtime gates remain separate; local
fixtures do not activate or qualify professional Knowledge. Do not mark the live
backlog accepted/DONE from this commit.

## Focused review corrections on PR203 HEAD 9c469fe

This addendum concerns only the two independently reported P1 backend issues.
Starting checkout and live Draft PR203 HEAD were both
`9c469fe43a4c60078ea9407186e5dc9b1beff381`; working tree was clean.
Live PR base was `jewelai-v2` at `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`.
Related PR193 remains open at `8705701aef0dd3b50a6249b7a3ac5bbe81b65502`;
PR192 remains open at `c1941e8a4f7bb0084e894b68306e258169a2f20d` and was not edited.

- `White gold earrings. No gold.` / `Серьги из белого золота. Не золото.`:
  before, gold was accepted; after, material arbitration is CLARIFY with the
  prohibiting Parser candidate IDs retained, and gold is absent from committed State.
  Earrings remain accepted. Raw text, Parser evidence and qualified Knowledge binding
  remain unchanged. No yellow gold vs white gold, different material, stone/prong
  ownership and coordinated negative color lists have separate controls.
- `Their origin is unknown and they sit along the rim.` / RU equivalent:
  before, invented placement survived delivery; after, new delivery returns the
  existing `fallback` / `invalid_reply` and persists that exact truthful fallback.
  Joint unknown origin/placement and separately uncertain properties remain valid.
- Fresh-app HTTP reload returns exact original requests, replies and receipts.
  Tests also reconstruct pre-fix nominal receipts and wrongly admitted historical
  replies, then prove current reads preserve their complete stored bytes/hashes.
  This preserves history; it does not endorse or repair old decisions.

Actual baseline RED: **16 failed, 15 passed**, 136 deselected (30.09s).
First correction run: **2 failed, 29 passed** (26.94s): shared-predicate EN/RU
uncertainty lists were split too aggressively. That regression was fixed.
Next focused run: **35 passed, 0 failed**, 136 deselected (39.95s), including
historical receipt/reply preservation. These overlapping runs are not additive.

Reproduction uses the PYTHONPATH setup above and only the affected modules:

```sh
python3 -m pytest -c apps/api/pyproject.toml \
  apps/api/tests/test_semantic_proposal.py apps/api/tests/test_natural_turn.py \
  -q --tb=short --junitxml=/private/tmp/st01-p1-targeted.xml
```

No UI, PG migration, DevOps, catalog, API DTO or cloud operation changed. All model
calls are fakes; persistence is the existing local disposable SQLite fixture.
PostgreSQL, real-model quality, browser E2E and fresh GitHub CI are NOT TESTED here.
No push, merge, deployment, shared DB access or independent acceptance is performed.

Final focused rechecks after the last source-qualifier and forward-only entity-scope
refinements: **47 arbitration PASS** (25.86s) and **38 reply/lifecycle PASS** (40.65s,
92 deselected), no failures/errors/skips. The reply selection is
`-k 'generic or coordinated or cross_span or pre_correction'`; the arbitration
selection is the complete `test_semantic_proposal.py`. Final JUnit artifacts are
`/private/tmp/st01-p1-arbitration-final.xml` and `/private/tmp/st01-p1-reply-final.xml`.
Ruff check/format, changed Markdown local links and `git diff --check`: PASS.
The existing Starlette/AnyIO deprecation warning is unrelated.

Local commit was attempted through `git add` and blocked with `Operation not permitted`
creating `/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/ST01-FULL/index.lock`.
No staging/commit occurred; HEAD remains `9c469fe43a4c60078ea9407186e5dc9b1beff381`.
The host dispatcher must commit the six scoped modified files before independent
review on the resulting SHA. No sandbox workaround or push was attempted.

Functional DoD for this correction: both reported errors are fixed in local developer
RU/EN arbitration and persisted HTTP/reload evidence; positive color/owner distinctions,
truthful natural replies and exact historical receipts remain covered. This is
implementation evidence, **not independent acceptance or complete ST-01 acceptance**.

Affected-module run completed: **175 passed / 0 failed / 0 errors / 0 skipped**
(258.77s), JUnit `/private/tmp/st01-p1-targeted.xml`. This run started before the last
small qualifier/entity-scope refinements; the final 47 + 38 rechecks above cover
those refinements on final code. Counts overlap and must not be summed. The full
run includes existing stale-CAS, tenant rejection, protected State, atomic failure,
source/delivery tampering and legacy receipt cases. No full repository suite ran.

## Complete targeted reviewer rework, 29 November 2026

The current assignment includes both P1 findings and the P2 product-pronoun
regression from independent review of `9c469fe43a4c60078ea9407186e5dc9b1beff381`.
This session started at that SHA with the six files in the preceding addendum
already modified and uncommitted. Those changes were preserved and extended;
the prior run's evidence above is historical, not a new execution claim.

Read-only GitHub verification: Draft PR203 remains open at the reviewed SHA on
`coordinator/story-st01-full-dod-20261129`, base `jewelai-v2`; live target remains
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. Related Draft PR193 remains at
`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`, PR192 at
`c1941e8a4f7bb0084e894b68306e258169a2f20d`. Unlike the earlier review receipt,
GitHub now reports [Runtime API success](https://github.com/mlevin09/mmjewelai/actions/runs/46297251497)
and [Web success](https://github.com/mlevin09/mmjewelai/actions/runs/46297251514)
for **9c469fe only**. These results do not validate this unpushed rework.
Current Working Protocol, Backlog and Boundary Contract were read; Handoff
last-modified `2026-11-29T16:13:48.217Z` was also read for relevant context.
No live deployed SHA or cloud runtime was inspected in this local-only assignment.

The final behavior addresses all three findings:

- Same-object prohibitions outside the selected source span keep the conflicted
  material unresolved in RU/EN. Independent product facts remain eligible, while
  negative color/material qualifications and component ownership remain distinct.
- An omitted competing Parser value now participates in arbitration. Both
  `White gold earrings; or a ring.` and `Серьги из белого золота; или кольцо.`
  leave product type unresolved with `competing_values`; cross-sentence material
  alternatives have the same protection. Candidate IDs are retained as evidence.
- Coordinated uncertainty cannot excuse an unsupported placement assertion.
  Exact reviewer wording returns the existing persisted `fallback/invalid_reply`;
  source stones retain null attachment and quantity scope, with no invented group.
- `Your white gold earrings are saved. They are made from white gold.` and its
  RU equivalent remain `origin=model`, with exact wording retained. This also
  works when the original input includes unresolved sapphires. Only the actual
  product's State-verified body metal/color receives this allowance. Unknown
  antecedents, stone references, unrelated metal, origin/placement additions and
  a product mentioned after the property do not receive it.
- Current reads reproduce complete historical arbitration/Matrix/State proofs
  and unchanged receipt/reply hashes, including the pre-fix contradictory and
  alternative inputs. Historical mistakes are preserved, not endorsed or repaired.
  New HTTP regressions close SQLite connections before fresh-app readback.

Fresh pre-fix reproduction on the inherited working tree: **10 FAIL**,
177 deselected, 34.88s (`/private/tmp/st01-review-red.xml`). After the initial
correction, **64 PASS**, 123 deselected, 150.45s
(`/private/tmp/st01-review-green.xml`). Additional pronoun controls: **15 PASS**,
138 deselected, 4.00s. These are overlapping checkpoints, not additive totals.
One later module run was explicitly interrupted after a further subject-scope
refinement; it is not claimed as a completed validation run.

Only `natural_turn.py`, `semantic_proposal.py`, their two existing test modules,
ADR0047 and this evidence document changed. No dependencies, public/durable
contracts, Parser artifacts, Knowledge releases or migrations were introduced.
The validators remain bounded lexical/source checks; arbitrary professional prose
and live qualified Knowledge integration are not certified by fake-model tests.
PostgreSQL, browser E2E, real-model quality and new GitHub CI remain NOT TESTED.
No push, PR mutation, merge, deployment, provider call or cloud/shared-DB mutation
was performed. Independent exact-HEAD acceptance remains a separate gate.

This session also attempted normal `git add` for exactly the six scoped files.
The sandbox rejected creation of
`/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/ST01-FULL/index.lock`
with `Operation not permitted`. Staging failed, so no local commit could be
created in this session; no permission workaround was attempted. The final
changes remain in this working tree for an authorized host-side commit, with
HEAD still `9c469fe43a4c60078ea9407186e5dc9b1beff381`.

### RU — перевод текущего targeted rework

Текущее задание включает оба P1 и P2 про местоимения изделия из независимого
review `9c469fe43a4c60078ea9407186e5dc9b1beff381`. В начале этой сессии HEAD
совпадал, но шесть файлов предыдущего дополнения уже были изменены без commit.
Работа сохранена и дополнена; ранее записанные результаты выше — исторические,
а не результаты нового запуска.

Read-only GitHub подтвердил открытый Draft PR203 на указанном HEAD и ветке
`coordinator/story-st01-full-dod-20261129`, base `jewelai-v2`, текущий target
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. Draft PR193:
`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`; Draft PR192:
`c1941e8a4f7bb0084e894b68306e258169a2f20d`. В отличие от старого review receipt,
теперь [Runtime API](https://github.com/mlevin09/mmjewelai/actions/runs/46297251497)
и [Web](https://github.com/mlevin09/mmjewelai/actions/runs/46297251514) имеют SUCCESS,
но только для **9c469fe**, не для этого неопубликованного исправления. Прочитаны
актуальные Working Protocol, Backlog, Boundary Contract и релевантный Handoff
(last-modified `2026-11-29T16:13:48.217Z`). Deployed SHA и cloud runtime в данном
локальном задании не проверялись.

Итоговое поведение:

- Запрет того же материала/объекта вне выбранного span оставляет материал
  unresolved в RU/EN. Независимое изделие остаётся eligible; различия цвета,
  материала и ownership компонентов сохраняются.
- Пропущенное моделью конкурирующее значение Parser участвует в арбитрации.
  `White gold earrings; or a ring.` и `Серьги из белого золота; или кольцо.`
  оставляют product type unresolved с `competing_values`. То же относится к
  альтернативе материала в другом предложении; candidate IDs сохраняются.
- Неопределённость происхождения не разрешает утверждение о размещении.
  Исходные примеры reviewer дают сохранённый `fallback/invalid_reply`; attachment
  и quantity scope камней остаются null, новые группы не появляются.
- `Your white gold earrings are saved. They are made from white gold.` и RU
  эквивалент сохраняются дословно с `origin=model`, в том числе при unresolved
  сапфирах во входе. Исключение касается только проверенных по State body-metal/color
  этого изделия. Неизвестное подлежащее, камни, другой металл, origin/placement и
  изделие, названное после свойства, такого исключения не получают.
- Исторические arbitration/Matrix/State proofs и receipt/reply hashes сохраняются,
  включая старые противоречия и альтернативы. Исторические ошибки не исправляются
  задним числом и не объявляются правильными. Новые HTTP-регрессии закрывают
  соединения SQLite перед чтением из нового приложения.

Новая исходная проверка унаследованного working tree: **10 FAIL**, 177 deselected,
34.88s (`/private/tmp/st01-review-red.xml`). После первой коррекции: **64 PASS**,
123 deselected, 150.45s (`/private/tmp/st01-review-green.xml`). Дополнительные
pronoun controls: **15 PASS**, 138 deselected, 4.00s. Это перекрывающиеся этапы,
числа не суммируются. Следующий module run был явно прерван для уточнения subject
scope и не считается завершённой проверкой.

Изменены только `natural_turn.py`, `semantic_proposal.py`, их два существующих
тестовых модуля, ADR0047 и данный evidence document. Новых dependencies,
public/durable contracts, Parser artifacts, Knowledge releases и миграций нет.
Lexical/source validation ограничена; fake-model tests не квалифицируют
произвольную профессиональную речь или live Knowledge integration. PostgreSQL,
browser E2E, real-model quality и новый GitHub CI — NOT TESTED. Push, изменение
PR, merge, deploy, provider calls и cloud/shared-DB mutations не выполнялись.
Независимая приёмка exact HEAD остаётся отдельным gate.

Обычный `git add` шести файлов был выполнен, но sandbox запретил создание
`/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/ST01-FULL/index.lock`:
`Operation not permitted`. Staging не состоялся, локальный commit создать
невозможно; обход ограничений не применялся. Изменения остаются в рабочем дереве
для разрешённого host-side commit; HEAD по-прежнему
`9c469fe43a4c60078ea9407186e5dc9b1beff381`.

## Final validation of this rework / Итоговая проверка

Final unchanged production/test bytes: **210 PASS / 0 FAIL / 0 ERROR / 0 SKIP**,
550.95s. Complete affected modules: `test_semantic_proposal.py` (55) and
`test_natural_turn.py` (155), including disk reconnection/reload. No cases were
deselected. JUnit: `/private/tmp/st01-review-final.xml`; SHA-256 snapshot:
`/private/tmp/st01-review-tested-files.json`, rechecked after completion.

Using the existing PYTHONPATH setup above:

```sh
python3 -m pytest -c apps/api/pyproject.toml \
  apps/api/tests/test_semantic_proposal.py apps/api/tests/test_natural_turn.py \
  -q --tb=short --junitxml=/private/tmp/st01-review-final.xml
```

Ruff check/format, changed Markdown local links and `git diff --check`: PASS.
One existing Starlette/AnyIO deprecation warning remains. This is local developer
verification of the targeted fixes, not independent acceptance or complete ST-01
acceptance. Git staging/commit remains blocked as recorded above; the six files
are uncommitted. No push, merge, deployment or cloud/shared-DB mutation occurred.

RU: на неизменённых production/test bytes получено **210 PASS / 0 FAIL / 0 ERROR /
0 SKIP**, 550.95s: весь `test_semantic_proposal.py` (55) и `test_natural_turn.py`
(155), включая переподключение к диску/reload, без deselection. Команда, JUnit и
проверенный SHA-256 snapshot указаны выше. Ruff check/format, локальные Markdown
links и `git diff --check` — PASS. Сохранился один прежний Starlette/AnyIO warning.
Это developer verification целевых исправлений, не независимая приёмка и не
завершение ST-01. Staging/commit заблокирован указанными ограничениями sandbox;
шесть файлов не закоммичены. Push, merge, deploy и cloud/shared-DB mutations нет.
