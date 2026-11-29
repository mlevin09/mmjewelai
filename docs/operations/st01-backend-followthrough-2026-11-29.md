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
