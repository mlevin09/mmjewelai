# ADR 0052 — ST-02 isolated clarification candidate

> Historical candidate 3193f4a; superseded by [ADR 0053](../adr/0053-st02-durable-clarification-round.md). The former in-process runtime was removed.
Status: LOCAL CANDIDATE; no production admission, catalog activation, or functional acceptance.
EN MASTER · 2026-12-03

## Context

The Owner authorized ST-02 independently of pending ST-01 repairs, then authorized
missing application data for existing canonical targets and generic field selection.
The latest scope requires the real integrated first-turn write/read flow and forbids
new public/durable protocols, changes to existing schemas, or shared migrations.
The live and deployed baseline is `df4651f7dfc007c82f39b6b910409f1687c38477`.

First-turn **wire schema 2.0.0** is distinct from Product State **1.0.0**. Default
session creation still uses State1. The requested construction targets already
exist in State1.1; no field is added or redefined by this candidate. The existing
explicit local schema upgrade is used *before* first-turn execution in positive
HTTP fixtures. Source receipts are produced by the actual first-turn SO, Matrix,
repository and reader. Injected model proposals are not fabricated committed State.

ADR0047 intentionally excludes multi-turn continuation. The initial receipt is
one row per session; existing native continuation requires enrichment/plan history.
`Repository._require_native_workflow` rejects an initial-conversation session,
including the generic revision writer and the existing schema-upgrade writer.
Changing this meaning or storing a different command in a frozen receipt would
be a durable contract change, even without a new SQL column.

## Decision

Implement an explicitly imported adapter in `apps/api/pilots/st02`, outside the
installed API package. It reads a genuine first-turn receipt using the unchanged
reader. Subsequent pilot revisions/turns are held **only in that instance's memory**.
No production route, catalog loader, repository writer, schema, first-turn file,
or historical decoder is changed. This is a local functional slice, not the
requested durable Studio continuation; that remaining boundary is explicit.

Candidate `jewelai.st02.candidate/1.0.0` supplies applicability, dictionary options,
source references, question identity and relevance terms. The selector iterates
field data generically: applicable + missing + unprotected + independently verified
source relevance. Product type alone and a model's target alone are insufficient.
No target/product/Story-phrase switch exists in the selector. Existing metal-color
and center-shape data are used only as unit controls, including their actual 600/900
priorities. No new relative priority is invented for the disjoint construction
candidates. Ambiguous priority is a gate, not arbitrary selection.

Text and selection share the candidate Dictionary. The independent existing Parser
reads the same typed answer; absence of a construction ParserTarget does not grant
or veto authority. Exact whole-answer dictionary proof and a source-bound untrusted
semantic proposal are required for text. Negation, alternatives, unsupported values,
extra changes and disagreement leave State unchanged. Typed options must belong to
the active candidate question. Only explicit Send can use `revise_design`; it changes
one missing field, preserves all other bytes, and keeps the value unconfirmed.

The existing `ConversationContext`/`UntrustedConversationDraft` interface assigns
natural wording to the injected model after canonical commit. The bounded reply
check rejects recognized unsaved values, false save claims and implicit actions;
failed delivery gets a labelled fallback. This is not general linguistic or real
provider qualification. Skip/Unknown closes the active question locally, appends
no canonical revision and does not choose an unrelated question. No action blocker,
confirmation, design-review handoff, IFP or image action is introduced.

## Alternatives and consequences

- Reusing the initial-turn row for a second command would overwrite its immutable
  meaning and break replay; rejected.
- Removing legacy guards or directly inserting new JSON into frozen plan/answer
  envelopes would bypass the approved history/authority boundary; rejected.
- Treating an in-process revision as a durable Studio save is rejected. The output
  explicitly says `storage=isolated_process_only`.
- Candidate terminology is not an ACTIVE Knowledge release. Screw backs is grounded
  in the reviewed Story; the JA findings glossary supports English screw/friction
  back and bail terminology. RU labels remain candidate translations for review.
  Imported unreviewed v1.6.2 translations supply no write authority.

One integration decision remains: approve an additive ST-02 admission/turn receipt
contract after schema2 first turns, including explicit use of existing State1.1,
atomic scoped source/selection/skip + revision CAS, and commit-aware replayable reply
retention. The old first-turn receipt and native L/F history must remain unchanged.
No candidate code bypasses this decision.

## RU — перевод

Статус: ЛОКАЛЬНЫЙ КАНДИДАТ; без production admission, активации каталога или приёмки.
Owner разрешил данные для существующих полей ST-02 и общий выбор релевантного поля.
Wire schema первого хода 2.0.0 отличается от Product State 1.0.0. Нужные construction
поля уже существуют в State1.1. Положительные локальные тесты используют существующий
явный переход пустой сессии на 1.1 **до** настоящего первого HTTP хода. Реальный SO,
Matrix, repository и reader создают и проверяют receipt; модель заменена тестовым
адаптером, а не поддельной сохранённой State.

Адаптер `apps/api/pilots/st02` не загружается приложением. Он читает настоящий receipt;
следующие ревизии и ходы хранятся **только в памяти экземпляра**. Это локальный срез,
не durable продолжение Studio. Существующие guards, схемы, writers и история сохранены.
Общий selector использует данные applicability, missingness, защиты и source relevance;
нет ветвлений по изделиям/целевым полям или целым фразам Story. Контрольные существующие
правила цвета/формы сохраняют исходные приоритеты 600/900. Новый относительный приоритет
не придуман; неоднозначность требует решения.

Текст и выбор используют один Dictionary; Parser независимо читает тот же текст.
LLM не разрешает запись. Только Send меняет одно отсутствующее поле через существующий
`revise_design`; конфликт, отрицание, альтернативы и неподдерживаемые значения не меняют
State. Skip/Unknown локально закрывают вопрос без новой ревизии и без подмены другим
вопросом. LLM формулирует ответ после локального commit; проверка ограничена, ошибки
дают явно обозначенный fallback. Реальная модель и браузер не квалифицированы.

Оставшееся одно решение: утвердить additive ST-02 admission/turn receipt после schema2,
с существующей State1.1, атомарной scoped записью source/selection/skip и revision CAS,
сохранением ответа и replay. Старые first-turn и L/F записи не переинтерпретируются.
Кандидат терминологии не активирует Knowledge; RU переводы требуют review. Локальное
поле `storage=isolated_process_only` запрещает выдавать этот результат за durable Studio save.
