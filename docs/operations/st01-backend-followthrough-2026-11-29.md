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

## Reviewer follow-up: punctuation and assertion scope — 30 November 2026

EN MASTER. This entry supersedes earlier test snapshots **only for this local
reviewer fix**. The earlier 210-pass report predates the reviewed reply changes
and is not evidence for the current bytes. This is developer verification, not
independent acceptance or completion of ST-01.

Clean starting HEAD: `15b32f669d5d2d97a494ae280d59525314a06f66`, on
`coordinator/story-st01-full-dod-20261129`. Live GitHub reads confirmed
`jewelai-v2=5a6eab430fbfe1b0d50d82c6347a0e966eddf86c` and Draft PR203 at
`9de012e2463d83ddf5c996a145272e708dc81b09`; no workflow runs were returned for
the local starting SHA. The common base remains `cf702764c53b011c5ac4e828b9e5ecb51736dc61`.
The base's later changes concern infrastructure costs. Related PR192 remains
Draft at `c1941e8a4f7bb0084e894b68306e258169a2f20d`, PR193 Draft at
`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`; neither was integrated or modified.

The reviewer input is `I want elegant white gold earrings with two sapphires`,
with typed `earrings`, and a model claim
`The stones sit along the rim: their origin is unknown.` The RU equivalent is
`Камни расположены вдоль края: их происхождение неизвестно.`
Before the fix, both HTTP cases retained `origin=model`. After the fix, both
retain `origin=fallback`, `failure_code=invalid_reply` and omit the false claim.
State still contains only the supported earrings/gold/white facts; gemstone
attachment and quantity scope remain unresolved. Exact whitespace/CRLF raw input,
parent revision, retry result and receipt are preserved across app/DB reopen.

Root cause: the existing assertion splitter omitted colons and treated semicolons
as boundaries only when followed by whitespace. New-reply validation now splits
both punctuation boundaries independently of spacing. It retains entity scope
without borrowing uncertainty from another clause. Existing shared-predicate
uncertainty and State-verified product-metal pronouns still pass. The historical
reader is unchanged; tests retain even previously admitted colon replies and
their complete receipts. No architecture, public/durable contract, dependency,
Parser/Matrix/State rule, Knowledge pin, migration or cloud configuration changed.

Validation (existing fake model and per-test temporary SQLite only):

- Baseline RED: **26 failed / 10 passed**, 36 collected, 35.208s. Of these,
  24 unit variants and both RU/EN unsupported HTTP replies failed; valid
  uncertainty and spaced-semicolon controls passed.
- Final focused GREEN: **105 passed / 0 failed / 0 skipped**, 259.241s.
  All selected setup/call/teardown records completed; no diagnostics or incomplete
  cases. Includes RU/EN colon/semicolon, spacing/order, truthful uncertainty,
  verified product pronouns, coordinated/concessive assertions, retry/reload and
  immutable old reply controls. No full regression was run.
- Ruff lint/format and `git diff --check`: PASS. Source/test SHA-256 values were
  checked unchanged after the run: `natural_turn.py`
  `abeb07c2abbc99579e8a07925c742358cc9fe0df51822c62a02f90134f85fd94`;
  `test_natural_turn.py`
  `fd15f34408dfad92aee1e9c7295508c4e809ce6614ee44c2ce6488d9b36c3db2`.

Reproduce using the existing PYTHONPATH setup above, also including the checkout
root for the native CI wrapper (`PYTHONPATH="$PWD:$PYTHONPATH"`):

```sh
python3 tools/ci/api_timings.py --output /tmp/st01-colon-green \
  --timeout-seconds 300 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'punctuated_assertions or colon_reply_truth or generic_stone or generic_uncertainty or coordinated_stone or coordinated_uncertainty or coordinated_unsupported or coordinated_truthful or product_pronoun or assertion_uncertainty_scope or pre_correction_nominal' \
  -p no:cacheprovider
```

Native local receipts: `/tmp/st01-colon-{red,green}/timings.json` and `junit.xml`.
The RED selection was `-k 'punctuated_assertions or colon_reply_truth'` against
unchanged starting production code. PostgreSQL, browser E2E, live authentication,
live model/qualified-Knowledge integration and new exact-head GitHub CI are
**NOT TESTED**. The bounded lexical checker is not general linguistic or
professional qualification. No push, PR update, merge, deployment, provider call,
cloud or shared-database operation was performed.

### RU — перевод итогов исправления

Начальный чистый HEAD `15b32f669d5d2d97a494ae280d59525314a06f66`; актуальные
remote SHA и зависимости приведены в EN MASTER выше. Старые 210 PASS не
подтверждают текущие bytes. Исправлен только найденный reviewer дефект границ
утверждений: двоеточие и точка с запятой отделяют утверждения независимо от
пробелов. Неизвестное происхождение не оправдывает выдуманное размещение.
RU/EN HTTP сохраняет `fallback/invalid_reply`; earrings/gold/white, unresolved
gem scope, исходный текст с CRLF, parent revision, retry/reload и история
сохраняются. Корректная неопределённость и проверенные State местоименные фразы
о металле остаются допустимыми. Исторические ошибочные ответы не переписываются.

RED: **26 FAIL / 10 PASS**, 36 cases, 35.208s. GREEN: **105 PASS / 0 FAIL /
0 SKIP**, 259.241s, все выбранные setup/call/teardown завершены. Ruff/diff checks
и неизменность SHA-256 production/test файлов — PASS; команда и hashes выше.
Только fake model и временные SQLite. PostgreSQL, browser E2E, live auth/model/
qualified Knowledge и новый exact-head CI — NOT TESTED. Нет нового контракта,
миграции, Knowledge pin, push, PR update, merge, deploy или cloud/shared DB
операций. Это developer verification целевого исправления, не независимая
приёмка и не завершение ST-01.

Local commit: **BLOCKED BY FILESYSTEM SANDBOX**. `git add` of the three scoped
files failed with `Operation not permitted` creating
`/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/ST01-FULL/index.lock`.
Nothing was staged or committed; HEAD remains `15b32f669d5d2d97a494ae280d59525314a06f66`.
No permission bypass was attempted. A portable diff is saved locally at
`/tmp/st01-colon-reply-fix.patch` for a host-side commit.

RU: локальный commit **BLOCKED**: sandbox запретил создание указанного
`index.lock`; staging/commit не выполнены, HEAD не изменён. Обхода ограничений
нет; локальный patch для host-side commit: `/tmp/st01-colon-reply-fix.patch`.

### Resumed local verification — 30 November 2026

EN MASTER. This session found the three scoped changes above already uncommitted
at `15b32f669d5d2d97a494ae280d59525314a06f66`. Source/test SHA-256 values still
match the preceding report. Read-only GitHub checks reconfirmed the same live
`jewelai-v2`, PR203 and dependency PR192/193 HEADs. Shell remote access failed DNS;
the connected GitHub reads supplied the live evidence instead.

Fresh RED loaded only `check_new_reply_claims` from the reviewed HEAD into the
test process, without changing checkout files: **26 failed / 10 passed**, 36 cases,
169.862s. Both invalid RU/EN HTTP replies still returned `origin=model`; both valid
uncertainty controls passed. Receipt: `/tmp/st01-colon-recheck-red.xml`.
Fresh GREEN against unchanged working source/test bytes: **72 passed / 0 failed /
0 skipped**, 120.974s, no diagnostics or incomplete cases. It covers all added
punctuation cases, RU/EN HTTP truth/raw-input/reopen, historical receipts,
coordinated uncertainty and verified product-pronoun controls. Ruff lint/format,
local evidence links, unchanged source/test hashes and `git diff --check`: PASS.
The earlier 105-case receipt remains separate; no full suite was repeated.

With the checkout-root/package PYTHONPATH setup above:

```sh
python3 tools/ci/api_timings.py --output /tmp/st01-colon-recheck-green \
  --timeout-seconds 900 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'punctuated_assertions or colon_reply_truth or pre_correction_nominal or product_pronoun_requires or coordinated_stone_assertions or coordinated_truthful_uncertainty' \
  -p no:cacheprovider
```

RU TRANSLATION. При возобновлении три целевых изменения уже были в рабочем дереве;
HEAD и SHA-256 исходника/тестов не изменились. GitHub повторно подтвердил указанные
remote HEAD; shell-доступ к remote не прошёл DNS. Свежий RED с функцией из reviewed
HEAD, загруженной только в память тестового процесса: **26 FAIL / 10 PASS**, 36
случаев, 169.862s. Неверные RU/EN HTTP ответы сохранили `origin=model`, корректная
неопределённость прошла. Свежий GREEN: **72 PASS / 0 FAIL / 0 SKIP**, 120.974s,
без незавершённых случаев и diagnostics. Проверены пунктуация, HTTP/reopen, raw
input, исторические receipts, неопределённость и местоименные ссылки на изделие.
Ruff, links, hashes и diff — PASS. Прежний 105-case отчёт сохранён отдельно.
Только fake model и временные SQLite; full suite и внешние release gates не запускались.

Local commit retry: **BLOCKED**. Staging the same three scoped files again failed
to create the Git worktree `index.lock` above (`Operation not permitted`). HEAD
remains `15b32f669d5d2d97a494ae280d59525314a06f66`; nothing was staged or committed.
Updated portable diff: `/tmp/st01-colon-reply-fix-revalidated.patch`.
No push, merge, deployment, provider call or cloud/shared-DB mutation occurred.

RU: повторный local commit **BLOCKED** тем же запретом создания `index.lock`;
HEAD не изменён, staging/commit нет. Обновлённый patch указан выше. Push, merge,
deploy, provider calls и изменения cloud/shared DB не выполнялись.

### Property-specific uncertainty correction — 30 November 2026

EN MASTER. Scope: the independent P1 finding at reviewed PR203 HEAD
`75853d0db3d6804c14050952c489a577b18f0c22`, on the existing
`coordinator/story-st01-full-dod-20261129` branch. The starting worktree was clean.
Read-only GitHub checks verified live `jewelai-v2` at
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`; the branch retains its original
`cf702764c53b011c5ac4e828b9e5ecb51736dc61` fork point. PR203 remains Draft/open.
Dependency HEADs: PR192 `c1941e8a4f7bb0084e894b68306e258169a2f20d`, PR193
`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`; neither was integrated in this fix.
The current Working Protocol v2.0, live Backlog, Boundary and Live Handoff were
read. Shell remote DNS failed; connected GitHub supplied live verification.
[Runtime API](https://github.com/mlevin09/mmjewelai/actions/runs/46395806734) and
[Web](https://github.com/mlevin09/mmjewelai/actions/runs/46395806624) passed on the
reviewed starting HEAD, not on this new local correction.

The only production edit is the existing authoring-only `check_new_reply_claims`
in [natural_turn.py](../../apps/api/src/jewelai_api/natural_turn.py). It recognizes
bounded uncertainty/property-noun phrases, including shared property lists, and
checks the remaining property assertions independently. An attributive modifier
such as `unknown origin` or `неизвестного происхождения` cannot exempt placement,
shape, size or other checked claims. A fresh pronoun separates an independent
clause even when Russian omits a copula. Truthful uncertainty and verified product
composition remain valid. Historical reply verification, source/receipt/context
hashes, Parser/Matrix/State, model calls and contracts are unchanged. This is an
implementation correction within ADR0047, with no architectural change.

RED: baseline validator accepted both reported counterexamples in a direct AST
execution. The baseline already imported by the focused pytest process also
persisted both generic RU/EN replies with `origin=model`. Initial reproduction:
**20 FAIL / 12 PASS**, 32 cases, 248.005s, no incomplete cases or diagnostics.
Fourteen unit failures were escaped assertions, two were truthful attributive
property lists rejected by the prior clause splitter, and two HTTP failures were
the reported escaped assertions. The remaining two failures were named-source
positive fixtures lacking the existing Parser's `mentioned`/`упомянутые` cue;
those fixtures were corrected without changing the historical Parser checker.
Receipt: `/tmp/st01-property-red/{timings.json,junit.xml}`.

Focused GREEN result is recorded below. Tests use the existing fake conversation
model and per-test file-backed SQLite. New HTTP variants assert fallback versus
model text, exact raw Message/request, approved white-gold earring State, unresolved
sapphire attachment/quantity, unchanged parent revision, idempotent POST, GET,
reopen without a model, identical retained receipt and exactly two model calls.
Historical variants retain the earlier unsafe reply byte-for-byte under the
unchanged reader. No full regression, PostgreSQL, Studio browser, live qualified
Knowledge integration or real-model quality/latency test was run. These remain
separate gates; developer verification is not independent acceptance or Story DONE.

Reproduce with the checkout-root/package PYTHONPATH setup above:

```sh
python3 tools/ci/api_timings.py --output /tmp/st01-property-green \
  --timeout-seconds 900 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'uncertainty_qualifies_only or generic_stone or generic_uncertainty or coordinated_stone_assertions or coordinated_truthful_uncertainty or product_pronoun_requires or punctuated_assertions or colon_reply_truth or (pre_correction_nominal and attributive) or failed_primary_interpretation' \
  -p no:cacheprovider
```

RU TRANSLATION. Исправляется только независимый P1 на указанном HEAD PR203.
Рабочее дерево изначально чистое; live target, PR и зависимости проверены через
GitHub, действующие документы прочитаны. Исходный CI PASS не является CI нового
локального изменения. Неопределённость относится к ограниченной фразе свойства,
а не ко всему предложению: неизвестное происхождение больше не оправдывает
выдуманное расположение, форму или размер. Списки неопределённых свойств,
корректные местоименные ссылки на металл изделия и RU без связки сохраняются.
Меняется только authoring-check; исторические reader/bytes/hashes,
Parser/Matrix/State и контракты не меняются. Новых архитектурных решений нет.

RED: оба примера воспроизведены через AST и HTTP с `origin=model`.
Первый прогон: **20 FAIL / 12 PASS**, 32 случая, 248.005s, без incomplete/diagnostics.
Это 14 пропущенных утверждений, 2 ошибочно отклонённых списка неопределённости,
2 неверных HTTP ответа и 2 положительные named-source фикстуры без необходимого
`mentioned`/`упомянутые`. Последние исправлены в тестах; Parser-check не изменён.
GREEN и его точное число приведены ниже. Проверяются raw input, сохранённый ответ,
State, неразрешённые attachment/quantity сапфиров, idempotency, reload и неизменность
старых receipts. Только fake model/SQLite; Full Regression, PostgreSQL, browser,
live Knowledge и real-model quality/latency не запускались. Это developer evidence,
не независимая приёмка и не завершение Story.

Final GREEN: **118 PASS / 0 FAIL / 0 SKIP**, 152.117s, zero incomplete cases and
diagnostics (`/tmp/st01-property-green/{timings.json,junit.xml}`). Ruff lint/format,
new local evidence links and `git diff --check`: PASS. Tested source SHA-256:
`3be2cf177ecbedc9b9ab7d1421d215b47b6e071d1d314cf67e641eb58d576376`;
test SHA-256: `eddcb9689b897b306d50b6214bc7e6682f0f1b05e7e2213be39332ee369bbf33`.
No new exact-head GitHub CI was requested because this task prohibits pushing.

Original-worktree staging failed: its Git metadata resides outside the writable
sandbox, and creating `repo/.git/worktrees/ST01-FULL/index.lock` returned
`Operation not permitted`. The safe local delivery checkout is
`/private/tmp/st01-property-local-commit-75853d0`, cloned locally at the same exact
parent with independent Git metadata. Only these three scoped files are copied
there for the local commit; the original worktree retains their edits and its
branch stays at `75853d0db3d6804c14050952c489a577b18f0c22`. No protected Git
metadata is changed. No push, merge, deployment, provider call or cloud/shared-DB
mutation occurred. Independent exact-commit review remains pending.

RU: итоговый GREEN — **118 PASS / 0 FAIL / 0 SKIP**, 152.117s, без incomplete и
diagnostics. Ruff, новые локальные ссылки и diff — PASS; SHA-256 исходника/тестов
приведены выше. Новый GitHub CI не запускался: push запрещён текущим заданием.
Staging исходного worktree запрещён sandbox из-за внешнего `index.lock`.
Для local commit используется отдельный разрешённый checkout в `/private/tmp`
на том же parent, с собственными Git metadata и только тремя целевыми файлами.
Исходная ветка остаётся на `75853d0`, изменения файлов сохранены. Защищённые
metadata не меняются. Push/merge/deploy, provider calls и изменения cloud/shared DB
не выполнялись; независимая проверка итогового commit ещё требуется.

## Adjacent-question reviewer correction — 30 November 2026

Scope: only the independent finding on clean PR203 HEAD
`3008061fdb89b5c02f692987aef456cb39914b88`: a question without intervening
whitespace could shield an unsupported placement assertion. Existing branch
`coordinator/story-st01-full-dod-20261129` is retained. Read-only GitHub checks
confirmed that PR203 remains Draft at that HEAD, targeting `jewelai-v2` at
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. Related Draft PR192 remains at
`c1941e8a4f7bb0084e894b68306e258169a2f20d`, PR193 at
`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`; neither is imported or changed.
Current working protocol, single backlog and approved Boundary were retrieved;
AGENTS, development skill, architecture/audit, prompt contracts and ADR0046/0047
were read. No cloud writes or shared-database access occurred.

The [delivery-only validator](../../apps/api/src/jewelai_api/natural_turn.py)
now bounds question scope at sentence punctuation regardless of whitespace.
Dots between digits remain inside their sentence, preserving decimal questions.
This corrects the existing assertion boundary under ADR0047; it introduces no
architectural decision, public/durable contract, artifact version or dependency.
Parser/Matrix/State arbitration, eligible Knowledge pins and historical readers
are unchanged. No new gemstone fact or scope is inferred.

Before: `They sit along the rim.Is their origin unknown?` and
`Они расположены вдоль края.Их происхождение неизвестно?` passed the validator
and were delivered through HTTP with `origin=model`. After: both produce a retained
`origin=fallback`, `failure_code=invalid_reply`. Genuine adjacent questions and
truthful uncertainty remain eligible for unchanged model delivery.

[Focused regressions](../../apps/api/tests/test_natural_turn.py) cover RU/EN/mixed
placement, origin and size assertions; period/exclamation boundaries; both sentence
orders; absent/space/tab/newline separation; truthful and decimal questions.
Six real persisted HTTP/SQLite cases cover invalid, truthful and simulated historical
replies in RU/EN. They verify exact raw Message/request, approved white-gold earring
State, unresolved stone attachment/quantity, unchanged parent revision, idempotent
POST/GET, reopen and retry without a model, identical retained receipts/hashes and
exactly one interpretation plus one reply call. Historical cases disable only the
new-reply check during initial delivery to reproduce the old writer; all later reads
use the unchanged current verifier and preserve the old response byte-for-byte.

RED on the unchanged baseline implementation: **18 FAIL / 58 PASS / 0 SKIP**,
76 cases, 283.581s. Sixteen no-whitespace validator bypasses and both invalid HTTP
cases failed; all truthful/historical controls passed. GREEN after the fix:
**179 PASS / 0 FAIL / 0 SKIP**, 90.263s. Both runs have zero diagnostics and zero
incomplete cases. Receipts: `/private/tmp/st01-adjacent-question-{red,green}/`
(`timings.json`, `junit.xml`, `collection.json`, `summary.md`).

Reproduce with the existing checkout/package PYTHONPATH setup above, including
the checkout root, and `PYTHONDONTWRITEBYTECODE=1`:

```sh
python3 tools/ci/api_timings.py --output /private/tmp/st01-adjacent-question-green \
  --timeout-seconds 900 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'adjacent_question or adjacent_truthful or uncertainty_qualifies_only or generic_stone or generic_uncertainty or coordinated_stone_assertions or coordinated_truthful_uncertainty or product_pronoun_requires or punctuated_assertions' \
  -p no:cacheprovider
```

The RED selection was `adjacent_question or adjacent_truthful`, with timeout 600.
Ruff lint/format, new local links and `git diff --check`: PASS. Tested SHA-256:
source `c17e9bdb4434a495b20618e45c8632067bad08c8151e29396dc6669c9c9287ab`;
tests `6ed8e8e6080acee524e204f6d3d955af4ed52d7d2fd3b36d57629ed473e3ea20`.

Local delivery checkout: `/private/tmp/st01-adjacent-question-local-3008061`,
cloned locally at the exact reviewed parent with independent Git metadata.
The original worktree's Git metadata is outside the writable sandbox; its branch
remains at `3008061fdb89b5c02f692987aef456cb39914b88` and retains the same three
file edits. Only validator, focused tests and this appended evidence are committed
in the delivery checkout. No history is rewritten. No push, PR update, merge,
deployment, provider call, catalog activation or cloud/shared-DB mutation.
New exact-head GitHub CI, independent acceptance, full regression, PostgreSQL,
browser E2E, live Knowledge integration and real-model quality/latency: NOT TESTED.
This is developer verification of the bounded fix, not Story completion.

RU: исправлен только обход проверки через соседний вопрос без пробела. Новые
RU/EN утверждения о расположении камней отклоняются; вопросы с дробными числами,
подтверждённые поля изделия и неразрешённая область сапфиров сохранены. Исторические
ответы/receipts/hashes не переписываются. RED: 18 FAIL / 58 PASS; GREEN: 179 PASS,
без FAIL/SKIP/incomplete/diagnostics. Commit только в локальном разрешённом clone;
push/merge/deploy и изменения cloud/shared DB не выполнялись. Независимая приёмка
точного итогового commit и Story DoD остаются отдельными открытыми gates.

## Parenthetical-question reviewer correction — 30 November 2026

Scope: only the independent P1 reported on local HEAD
`a8e4e3dc5574e71f960cdd413b36280cf5817780`. The initial working tree was clean on
`coordinator/story-st01-full-dod-20261129`; its merge base with live `jewelai-v2`
was `cf702764c53b011c5ac4e828b9e5ecb51736dc61`. Read-only GitHub verification found
live target `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c` and Draft PR203 still at
`3008061fdb89b5c02f692987aef456cb39914b88`, on this same branch. Related Draft
PR192 (`c1941e8a4f7bb0084e894b68306e258169a2f20d`) and PR193
(`8705701aef0dd3b50a6249b7a3ac5bbe81b65502`) were inspected read-only and remain
separate work. Current protocol, backlog, Boundary and Live Handoff were retrieved;
no tracker or remote artifact was updated. No Knowledge consumer/catalog migration
is part of this reviewer fix.

Expected outcome: the exact EN reply containing `They sit along the rim (is their
origin unknown?)` followed by the sapphire-count question, and its RU equivalent,
must deliver `origin=fallback`, `failure_code=invalid_reply`. The committed white-gold
earrings remain unchanged; sapphire attachment and quantity scope remain unresolved.
The invalid wording must not be newly retained as a successful model reply.

The [delivery-only guard](../../apps/api/src/jewelai_api/natural_turn.py) separates
balanced parentheses/brackets from their enclosing text before evaluating questions.
Offset-preserving spaces retain subject/predicate continuity across an aside.
Each nested scope inherits entity context, never an enclosing question/uncertainty;
asides consumed by whitespace after punctuation are also checked. A later question
cannot cross a parenthetical question boundary to qualify an earlier unsupported
property. Unbalanced delimiters fail closed. Verified product-metal complements and
uncertain-property masks preserve offsets. Historical reply verification is unchanged.
This is a correction under ADR0047, with no new architecture, public/durable contract,
Parser version, dependency, migration or Knowledge qualification/activation.

[Focused tests](../../apps/api/tests/test_natural_turn.py) cover RU/EN/mixed wording,
leading/trailing/infix and nested questions, assertions inside questions, malformed
scopes, genuine questions, decimal questions, uncertainty and product/stone ownership.
The existing persisted HTTP/SQLite history test now also exercises parentheticals:
invalid, truthful and simulated historical delivery in RU/EN. It checks exact raw
Message/request, committed State and unresolved stone evidence, immutable parent
revision and receipt/hashes, idempotent POST/GET, dispose/reopen and replay without
any model configured. The historical control disables the new authoring guard only
for the old-writer simulation, then verifies retained bytes with the normal reader.
Existing temporary fixtures and fake models are reused; these are not live Knowledge
or real-model acceptance evidence.

Initial RED: **13 FAIL / 17 PASS / 0 SKIP**, 30 cases, 300.794s; no diagnostics or
incomplete cases. Both exact-language persisted HTTP negatives failed because the
unsupported text was delivered as model output. This run loaded the original
implementation before edits; additional boundary controls were added for final validation.
Receipt directory: `/private/tmp/st01-parenthetical-red/`.

Intermediate separation-only run: **216 PASS / 2 FAIL / 0 SKIP**, 218 cases,
489.908s; no diagnostics or incomplete cases. The two failures isolated the later
quantity question after the closing parenthesis. The final guard also prevents that
question from qualifying the preceding assertion. This intermediate result is not
claimed as GREEN (`/private/tmp/st01-parenthetical-green/`).

Reproduce final targeted validation using the checkout/package PYTHONPATH recipe
above, including the checkout root, with `PYTHONDONTWRITEBYTECODE=1`:

```sh
python3 tools/ci/api_timings.py --output /private/tmp/st01-parenthetical-final \
  --timeout-seconds 1200 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'parenthetical or adjacent_question or adjacent_truthful or uncertainty_qualifies_only or generic_stone or generic_uncertainty or coordinated_stone_assertions or coordinated_truthful_uncertainty or product_pronoun_requires or punctuated_assertions' \
  -p no:cacheprovider
```

Final GREEN: **224 PASS / 0 FAIL / 0 SKIP**, 359.188s, zero diagnostics
and zero incomplete cases. Receipts in `/private/tmp/st01-parenthetical-final/`:
`timings.json`, `junit.xml`, `collection.json`, `summary.md`. These selected cases
cover the changed guard and its direct persistence/history consumers; no Full
Regression or unrelated API inventory was run. Ruff lint/format, local Markdown
links and `git diff --check`: PASS.

Tested SHA-256: source `c13c9df749debd4265e834caa5ee7184c4311e5a556872a2a12487d895fdbfa0`;
tests `76837dc04c01e47773f0b900b0276560ee56ece5293e06d0de859c0cbf30d1b6`. The committed source/test bytes match this run.

Local delivery clone: `/private/tmp/st01-parenthetical-local-a8e4e3d`, with independent
Git metadata and exact parent `a8e4e3dc5574e71f960cdd413b36280cf5817780`.
The original worktree's Git metadata is outside the writable sandbox; its existing
branch/HEAD and three scoped edits are preserved. Only the guard, targeted tests
and this appended evidence are committed in the delivery clone; no history rewrite.
No push, PR update, merge, deployment, provider call, catalog activation or
cloud/shared-DB mutation. Exact-head hosted CI, independent acceptance, browser
E2E, PostgreSQL, live qualified Knowledge integration and real-model quality/latency
remain NOT TESTED in this task. This is developer verification of the reviewer fix,
not ST-01 Story completion or independent functional acceptance.

RU: исправлен обход проверки через вопрос в скобках, включая последующий вопрос
о количестве сапфиров. Новые RU/EN утверждения о расположении отклоняются с
`invalid_reply`; исходный текст, сохранённые поля изделия, неразрешённая область
камней и исторические ответы сохраняются. Итог: 224 PASS, без FAIL/SKIP/incomplete.
Commit только локальный; push/merge/deploy и изменения cloud/shared DB отсутствуют.

## ST-01 allocation questions — targeted reviewer correction, 30 November 2026

Reviewed parent: `38e4ef2f00c3cc3dc5458d6f58d6a3a3deb85937` on
`coordinator/story-st01-full-dod-20261129`. The finishing session found the three
scoped implementation/test/evidence files already modified and preserved that work.
The live GitHub `jewelai-v2` baseline
was verified as `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`; its delta from the
branch's `cf702764c53b011c5ac4e828b9e5ecb51736dc61` ancestor is infrastructure-only.
Draft PR203 remains at `3008061fdb89b5c02f692987aef456cb39914b88`, not this local
change. Dependencies PR192 (`c1941e8`) and PR193 (`8705701`) remain open drafts.
The working protocol, live backlog and approved Boundary Contract were read.
The Owner's narrower instruction here authorizes only local reviewer fixes/tests
and a local commit; no shared document, PR, catalog or runtime was changed.

### Invariant, counterexample and correction

An unresolved stone count is source evidence, never an accepted EACH/PAIR/TOTAL
allocation. A question or uncertainty qualifier must govern the assertion it
qualifies; a question about origin cannot qualify an allocation assertion.

The original complete HTTP flow accepted both reviewer examples, including
`Two sapphires per earring (is their origin unknown?).` and
`Два сапфира на каждую серьгу (их происхождение неизвестно?).`, followed by the
honest pair/each clarification. Both bracketed, nested `2` variants also escaped.
The unchanged parent implementation previously produced **4 FAIL / 8 PASS / 0 SKIP** in the
new HTTP tests (639.64s; `/private/tmp/st01-allocation-red.xml`). All four failures
were `origin=model` where `fallback` was required; truthful and historical controls
passed. That process had imported the parent implementation before implementation
edits; later editor changes did not reload its Python modules.

The finishing session inspected that retained JUnit result, then freshly
reran the new complete-validator tests against unchanged parent production code
in the local clone: **2 FAIL / 0 SKIP**, 12.63s. Both failed on the exact first
reviewer example because the false allocation was accepted. Fresh evidence:
`/private/tmp/st01-allocation-parent-recheck.xml`.

The strategy changes question-scope evaluation itself. New delivery uses one
offset-preserving assertion projection for Parser facts, bare numbers and allocation
tokens. It isolates nested parentheses/brackets in both directions and separates
independent sentences/clauses. Shared allocation alternatives remain questions.
PAIR receives the same new-delivery protection as EACH/TOTAL. Existing save-claim
checking still sees the original sentence, so `(saved)` cannot disappear behind
the projection. This is not an expansion of the generic property vocabulary.

Self-review also reproduced a comma variant through complete `checked_reply`
in both languages: `Two sapphires per earring, is their origin unknown?` and its
RU equivalent passed the parentheses-only intermediate correction. That intermediate
was rejected (**2 FAIL**, `/private/tmp/st01-allocation-clause-red.xml`); independent
clause isolation addresses the same underlying allocation-authority defect.

All stricter checks are restricted to `new_delivery=True`. The historical reply
validator, Parser1.3 governance, public/durable contracts, source hashes, semantic
arbitration, Matrix, Knowledge pins and State writers remain unchanged. This is an
implementation correction under ADR0047, not a new architecture or release policy.

### Functional verification

The new HTTP tests use the real FastAPI routes, Parser/Dictionary, eligible local
fixture Knowledge binding, Matrix and file-backed SQLite repository. Authentication
and the two model phases are existing protocol fakes; no provider call or live
Knowledge qualification is implied. There are 12 new HTTP cases: RU/EN × reported
or nested numeric form × invalid, truthful or historical reply. Two additional
complete-validator tests exercise 42 RU/EN scenarios, including source mentions,
PAIR/TOTAL, mixed-language asides, punctuation, coordination and truthful questions.

| Criterion | Observable evidence |
| --- | --- |
| Reject invented scope | HTTP201 retains the valid product commit and delivers explicit fallback with `failure_code=invalid_reply`; the false allocation is absent. |
| Positive natural HTTP flow | HTTP201 delivers the exact injected honest wording with `origin=model`, no failure code, and `delivery_status=delivered`; meaning precedes reply, with no legacy understanding call. |
| Source/State truth | Exact whitespace/CRLF input survives as the raw Message and request. Earrings, gold and white are committed; no stone material/group is created. Sapphire and count 2 remain observations with null attachment and quantity scope. |
| Durable replay | Identical POST returns HTTP200 without another model call. GET and app recreation after engine disposal reproduce the complete response, receipt/hashes, raw bytes and unchanged parent revision. |
| Preserve history | Receipts written using the unchanged legacy reply validator remain readable and byte/hash-identical under the current reader, including the formerly accepted allocation wording. |

Final focused result: **89 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 incomplete**,
278.774s, process exit 0. The 12 new persisted HTTP cases and both complete-validator
tests passed. Existing parenthetical property, product ownership and scoped save
regressions also passed. JUnit and timing evidence are in
`/private/tmp/st01-allocation-final-current/{junit.xml,timings.json,summary.md}`.
Ruff check, Ruff format check and `git diff --check`: **PASS**.

Frozen source/test SHA-256 for that run:
`natural_turn.py` — `38d8173458f5b125977e5a9b19cc19df7ae79856a801136ce256ce0c7fdb97be`;
`test_natural_turn.py` — `1da863ab045c01665a4f192092e737315ea489e35a2eee0655cc4ffb0942a2da`.

Reproduce with the checkout-local `PYTHONPATH` recipe above (include the checkout
root) and `PYTHONDONTWRITEBYTECODE=1`:

```sh
python3 tools/ci/api_timings.py --output /private/tmp/st01-allocation-final-current \
  --timeout-seconds 1800 -- -c apps/api/pyproject.toml \
  apps/api/tests/test_natural_turn.py \
  -k 'quantity_question_scope or parenthetical or product_pronoun_requires or p1a_scoped_and_negative' \
  -p no:cacheprovider
python3 -m ruff check apps/api/src/jewelai_api/natural_turn.py apps/api/tests/test_natural_turn.py
python3 -m ruff format --check apps/api/src/jewelai_api/natural_turn.py apps/api/tests/test_natural_turn.py
git diff --check
```

PostgreSQL is **NOT TESTED**, not qualified by SQLite or by a skipped test. Its
existing independent disposable-container gate was not bypassed or invoked.
Hosted exact-head CI, live model, live qualified Knowledge integration, browser
E2E and independent acceptance remain **NOT TESTED**. No Full Regression, push,
merge, deployment, migration or cloud/shared-DB mutation was performed. The final
local commit is delivered in `/private/tmp/st01-allocation-local-38e4ef2` with parent
`38e4ef2`; the original worktree contains the same three file edits because its
Git metadata is outside the writable sandbox. This evidence does not mark ST-01
accepted or complete.
