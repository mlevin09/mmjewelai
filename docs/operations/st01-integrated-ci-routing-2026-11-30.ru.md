# Исправление CI routing интегрированного ST-01 (RU TRANSLATION)

Статус: локальное исправление исполняемого routing; **HOSTED CI NOT RUN / STORY NOT DELIVERED**.
Последний раздел описывает escalated repair; прежние разделы сохраняют историю evidence.
Независимое review и hosted CI окончательного HEAD ещё не выполнены. Push, merge,
deployment, операции общей БД и вызовы модели в это исправление не входят.
[EN MASTER](st01-integrated-ci-routing-2026-11-30.md).

## Точный исходный код и наблюдавшийся сбой

До изменений прочитаны Working Protocol v2.0, Architecture v0.5/D3, утверждённые
решения Boundary v1.1, US-01, текущие Backlog/Handoff и ADR0045/0047/0048/0049.
Текущая целевая ветка GitHub: `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`.
Исходный PR206/branch `coordinator/st01-integrated-20261130`:
`e67cc0b7324e6c1289fd284026d04f8966d3e122`; рабочее дерево было чистым.
Фактический merge base PR: `cf702764c53b011c5ac4e828b9e5ecb51736dc61`.
Git ancestry независимо подтверждает включение проверенных HEAD зависимостей:
PR203 `9f780476b336a43802e619c1124c9ee15ba8dac1`,
PR205 `f099890bd533f034f8301bb91517be0258323571`,
PR193 `8705701aef0dd3b50a6249b7a3ac5bbe81b65502`,
PR192 `c1941e8a4f7bb0084e894b68306e258169a2f20d`,
PR200 `cf355aaf0894e1ba564cb7670344b34b3ac29406`.
Эти PR остаются draft/unmerged и не означают принятой поставки.

[Runtime run46472513678](https://github.com/mlevin09/mmjewelai/actions/runs/46472513678),
job `142037887748`: прочитаны полный log и все шаги. Lint, независимая проверка
disposable PostgreSQL и проверки миграций успешны. Runner остановился с
`automatic_pr_risk_budget_exceeded` через13.135s: API697 + Auth19 + Domain320 +
CI174 = **1210 собранных случаев, ни одного выполненного тела теста**.
Это блокировка бюджета до исполнения, а не падение product assertion, timeout
теста или ошибка модели.
[Исходный artifact](https://github.com/mlevin09/mmjewelai/actions/runs/46472513678/artifacts/15404107242)
указан для воспроизводимости; его содержимое в этой работе не скачивалось.
Полный декодированный log сохранён локально:
`/private/tmp/st01-integrated-ci-46472513678/runtime-full.log`, SHA256
`2c6faac8eec6a9b80ccca78e9d6151749562bc59a6cbb6c533d289fb76b55424`.

## Минимальное подтверждённое исправление

Точный pinned diff app/settings добавляет KB2 HTTP, Qwen profiles, single-active
LLM control и STT telemetry. Каталоги/выбор ролей, выбор вопросов и алгоритмы
правил не меняются. Унаследованный owner `roles` ошибочно добавлял пять полных
domain modules (217 случаев). Только для этих двух точных source pairs owner
заменён на `role_composition`: сохранены полные current-role HTTP/catalog/
restart/CAS и PostgreSQL modules. Прямые изменения role/question/rule по-прежнему
выбирают прежние полные owners. Source-pair hashes, selector, runner, cap800,
workflows, release gate, PostgreSQL gate и product code не менялись.

Регрессия сравнивает полный selection неизменяемого failing HEAD до/после:
исключаются ровно пять указанных targets, все остальные сохраняются. Второй
тест изменяет ограничение role setting и подтверждает блокировку exact-source
guard. Фактический RED: **1 failed, 1 passed**; GREEN: **2 passed**.
Полный непосредственно затронутый CI-tooling suite: **176 passed за203.91s**,
без skips/failures. Ruff lint/format и diff checks успешны. Это результат tooling,
а не доказательство исполнения приложения или PostgreSQL.
Исходная полная выбранная collection локально воспроизведена без исполнения:
те же697/19/320/174. В первой попытке отсутствовал `workers/generation/src` в
PYTHONPATH; после добавления пути текущего checkout collection успешна. Эта
локальная ошибка обвязки не была причиной сбоя CI.

Команды проверки tooling:

```sh
python3 -m pytest -c apps/api/pyproject.toml tools/ci/tests -q -p no:cacheprovider
python3 -m ruff check tools/ci/tests/test_declaration_ownership.py
python3 -m ruff format --check tools/ci/tests/test_declaration_ownership.py
git diff --check
```

## Оставшийся gate и фактическая готовность

Остаются **993 прежних случая**, плюс две новые регрессии. Неизменённый cap800
по-прежнему обязан блокировать integrated selection. Исправление не объявляет
hosted CI зелёным и не разрешает удалять оставшееся contract coverage. Следующий
шаг координатора: независимый coverage review либо отдельно разрешённая Owner
exact-SHA Full qualification через существующий workflow. Full Regression не
запускалась ни удалённо, ни локально.

Реальный RU/EN Qwen/Studio US-01: **NOT DELIVERED**. Предоставленное evidence
интеграции сообщает74.68s semantic latency Qwen3-1.7B и ошибку sapphire→emerald;
в этой работе inference не повторялся, качество модели не квалифицировалось.
Private API VPC→loopback-only Qwen, интеграция утверждённого controller/physical
driver, KB2 positive journey и authenticated Studio/reload остаются отдельными
непроверенными gates. Текущий deployed SHA независимо не проверялся.
Public ingress, IAM/VPC, общая БД, миграции, catalog activation, удаление
исторических API и Google-text substitution не вводились. Source/history/CAS/
tenant, unresolved sapphire scope/origin и A-B-A/platform-admin authority сохранены.

Окончательный локальный commit и фактический результат tooling указываются в
handoff; commit этого отчёта определяет его кодовую версию. Локальный targeted
PASS не означает exact-head hosted CI PASS или независимую функциональную приёмку.

Git index исходного worktree находится вне writable sandbox: `git add` запрещён
для `repo/.git/worktrees/ST01-INTEGRATED/index.lock`. Запрошенный commit сохраняется
в отдельном writable checkout `/private/tmp/st01-integrated-ci-local-20261130`,
branch `fix/st01-integrated-ci-routing`, без изменения исходных Git metadata или
remote. В исходном worktree остаются те же scoped edits для review. Эскалация
разрешений не предпринималась.

## Продолжение по независимому review на `1e5cf033` (RU TRANSLATION)

Этот раздел заменяет прежний статус исправления, сохраняя исторические evidence.
Исходный локальный HEAD: `1e5cf033655d479b6b4efdafe57d9a97cba45e3a`, чистое дерево.
Свежие чтения GitHub подтверждают target `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`,
PR206 на `e67cc0b7324e6c1289fd284026d04f8966d3e122` и пять HEAD зависимостей,
указанных выше: все Draft/unmerged и входят в ancestry локального HEAD.
GitHub commit lookup для `1e5cf033`: **422: No commit found**; список workflow
пуст. Hosted результаты не подтверждают локальный кандидат или это исправление.
Текущее задание требует только локальный commit, без push и live изменений.

До изменений прочитаны текущие canonical Working Protocol v2.0 с дополнением
30 ноября, Architecture v0.5/D3, утверждённые решения Boundary v1.1, US-01 v0.2,
единые Backlog/Live Handoff, issue204 и ADR0035/0045/0047/0048/0049.
Некоторые названия Drive содержат старые версии; решения проверены в содержимом.
Фактические deployed SHA и live migration/model status не проверены.

### Полная диагностика hosted CI и минимальное исправление

Полный Runtime job log получен заново, а не выведен из summary. Его SHA256
совпадает с указанным выше; новая локальная копия:
`/private/tmp/st01-review-runtime-full.log`. Disposable-PG upgrade и Alembic
check прошли на **remote** source; тела выбранных тестов не выполнялись.

Ранее не был отражён второй сбой:
[Infrastructure run46472513600](https://github.com/mlevin09/mmjewelai/actions/runs/46472513600),
Terraform job `142037882462`, проверял PR merge commit
`c2de33dd4037b6929d9ea2387b135fd77e8bb545`. `terraform fmt -check -recursive
infra/terraform` упал на `preprod/services.tf`; последующие validate/invariant
steps пропущены. Containers job прошёл. Полный Terraform log:
`/private/tmp/st01-review-infrastructure-full.log`, SHA256
`49fadad427bd2c5f2644ccba57b71e8ed57f6b921abeb0b8dbd616f136bd4700`.

Воспроизведено той же Terraform **1.16.4**: scoped fmt check **RED, exit3**.
Единственное изменение исполняемого файла — пробелы formatter в трёх строках
`infra/terraform/preprod/services.tf`. Recursive fmt check **GREEN, exit0**;
`python3 infra/terraform/check_invariants.py` **PASS, exit0**. Значения конфигурации,
приоритет controller/profile и настройки Google image-worker не изменились.
Provider initialization, plan/apply, сеть, БД и модель не вызывались.

### Независимый вывод по покрытию: блокировка сохраняется

Отдельный read-only reviewer заново получил selection на `1e5cf033`: 38 targets,
нет unmapped impacts, PostgreSQL и Full obligations сохранены. Native collection:
**API697 + Auth19 + Domain103 + CI176 = 995**, тела тестов не выполнялись.
SHA256 selection:
`0fc4371524db9605136cf0195cd1f467b7e834ae45755f1e0690bd41ef898fa3`.
Воспроизведение: `tools/ci/pr_selection.py --base 5a6eab430fbfe1b0d50d82c6347a0e966eddf86c
--head 1e5cf033655d479b6b4efdafe57d9a97cba45e3a --output <local-file>`, затем
native `pytest --collect-only` для каждой полной selected group с checkout
package/API/worker source paths. Collection не является успешным тестовым прогоном.

Обоснованное metadata-only сокращение ниже800 не установлено. Изменения CI-tool
безусловно выбирают полный tooling suite; сужение требует изменения selector и
его проверки. Legacy intent helpers используются изменённым semantic arbiter;
lock/revision checks защищают изменённый authority path. Только прямо изменённые
или новые product tests дают444 случая — этого недостаточно для полного покрытия.
Дополнительное покрытие не удалено. Cap, runner, selector и assertions сохранены.
Нужен reviewed executable selection либо отдельно разрешённая exact-SHA Full
qualification; Full run в этой работе не разрешён и не выполнялся.

Точечные существующие routing-positive, source-drift-negative и budget-boundary
тесты: **3 passed за19.24s** (`test_integrated_composition_keeps_runtime_contracts_without_unchanged_role_algorithms`,
`test_composition_registration_does_not_cover_future_role_setting_changes`,
`test_automatic_risk_budget_rejects_oversized_selection_before_execution`). Они
подтверждают только свои tooling boundaries. Для пробелов formatter новый тест не нужен.

### KB2 delivery: точные оставшиеся ограничения контракта и содержимого

Отдельный read-only reviewer независимо подтвердил delivery gap. Новые turns
используют artifact Knowledge в `natural_turn.execute`, `matrix_transition`,
`knowledge_binding` receipt, `_evaluate_record` и `deliver_pending`.
`KnowledgeReleaseBinding` принимает только artifact identities1.0/1.1, runtime
configuration отклоняет2.0. Reader заново вычисляет Parser, полный arbitration,
Matrix, State и reply context; замена grounding без сохранённого KB2 evidence
нарушит full replay или молча переинтерпретирует историю.

[Issue204](https://github.com/mlevin09/mmjewelai/issues/204) явно допускает
ограниченную демонстрацию чтения published release и откладывает durable binding.
Это не разрешение представлять transient KB2 reads плюс1.x commit как завершённую
KB2 persistence. Формальные retrieval-вызовы и новый durable contract не добавлены.
Точное необходимое решение — additive US-01 KB2 receipt/binding reader variant,
сохраняющий release ID, checksum/manifest, policies и retrieved term/claim/evidence
revisions, с неизменными историческими readers и явным источником Matrix policies.
Возможно, достаточно существующего JSON storage; новая SQL migration не предполагается.
ADR0048 относит binding к phaseC и запрещает компиляцию KB2 в1.1 artifacts.

Проверены релевантные tracked seeds, а не live qualification: pilot13 curated terms;
corpus13 curated плюс4217 unreviewed. Curated sapphire — singular `sapphire` /
`сапфир`; exact normalized lookup сам не сопоставляет `sapphires` / `сапфирами`.
В этих seeds нет curated earrings/white-gold term или `dictionary_domain_id` links.
Dictionary содержит gold/white, но в соответствующих категориях только ring/pendant
и diamond/emerald IDs. Текущее принятие earrings зависит от1.x mappings. При отсутствии
qualified mapping значение остаётся unresolved; catalog rewrite, выдуманных mappings,
scope, origin или qualification не вводилось. Новый catalog audit не проводился.

### Итоговая граница

Независимый integrated verdict: **CHANGES REQUIRED**. Подтверждённое исправление
форматирования не закрывает995/800 Runtime gate или KB2 delivery. Статус остаётся
**CI BLOCKED / US-01 NOT DELIVERED**, не CI_PASS. Реальные Qwen74.68s и false emerald
остаются предоставленным прежним evidence, а не заново воспроизведённым результатом.
Реальные RU/EN semantics и reply, утверждённый single-active A-B-A controller/driver,
private cross-VPC route, qualified live Knowledge и authenticated Studio reload не приняты.
Public ingress, direct-lab bypass, Google text substitution, удаление исторических
API, shared DB/migration, activation, push, merge или deployment не выполнялись.

Локальный repair commit хранится в отдельном writable checkout, поскольку Git
metadata исходного worktree находятся вне разрешённых writable roots. Точные
checkout/branch/SHA и final diff review указаны в handoff задания.
## Escalated repair от `b91160753d` — исполняемый ownership (RU)

Текущий статус: **HOSTED CI NOT RUN / STORY NOT DELIVERED**. Этот раздел обновляет
статус; предыдущие разделы сохраняют историю доказательств.

Повторно проверены live target/PR206 и пять dependency heads, все Draft и ancestors
чистого starting SHA. Прочитаны текущие Working Protocol v2.0 с дополнением30ноября,
Architecture v0.5/D3, утверждённые решения Boundary v1.1, US-01 v0.2, Backlog/Handoff
и issue204. Git metadata исходного worktree доступны только для чтения; локальный
commit создаётся в writable clone `/private/tmp/st01-escalated-fix-20261130`, branch
`fix/st01-escalated-routing`. Remote mutations не разрешены.

Инвариант: все изменённые native tests со всеми параметрами и затронутые
integration/authority contracts исполняются; неизвестный ownership блокируется;
automatic selection остаётся в пределах800. Одного подсчёта недостаточно для
удаления coverage. Свежая collection на `b91160753d`: **API697 +Auth19 +Domain103
+CI176 =995**; неизменная budget function отклонила её до test bodies. Полные hosted
Runtime/Terraform logs повторно получены, SHA256 совпадают с указанными выше.
Они относятся только к прежнему remote source.

Counterexample: ownership-only CI/config и caller integration добавляли неизменённые
partition/timing/v1 tooling и90 unit tests canonical primitives. Эти unit tests не
обнаруживают обход правил в изменённых callers; persisted HTTP lock/CAS/rollback/
restart checks обнаруживают. Сохранены **все697 API cases,19 Auth и13 KB-domain**.
Прямые изменения canonical algorithms по-прежнему выбирают complete Domain suite.

`pr_impact.py` выбирает явного v2 tooling owner только для своего модуля или
committed v2 JSON changes исключительно внутри `ownership`. Shared config, другие
tools, runner, timing, workflows и неизвестные paths сохраняют full tooling.
Изменённые CI test functions включают все параметры; helper/import changes и
deletions блокируются. V2 owner включает полные declaration/runtime-routing
modules и все существующие execution-failure/800-case-boundary tests. Cap, timeout,
assertions, runner, workflows, PostgreSQL gate и product files не изменены.

Новые regressions до исправления: **RED5 failed/4 passed**. Первый полный declaration
run: **33 passed**. Независимый read-only reviewer не нашёл blocking issue и
проверил9 adversarial routing probes. Итоговая collection и tooling execution на
committed SHA указаны в handoff; ожидаемая selection790, включая61 tooling case,
не означает790 выполненных tests. Решение и conservative fallback записаны в ADR0045.

На неизменном product code `b91160753d` прошли11 persisted HTTP cases: RU/EN compact
Qwen-wire adapter через SO/Matrix/commit/reload, full/optional-type input retention,
platform-admin selection, stale activation, history/restart. Используются реальные
FastAPI/persistence code, **SQLite, test token verifier,1.x Knowledge fixtures и
контролируемые model/HTTP responses**. Это не actual Qwen, KB2 enrichment или
authenticated browser acceptance. Выбраны все параметры следующих native functions:

```text
apps/api/tests/test_natural_turn.py::test_compact_qwen_wire_uses_real_so_commit_and_retained_reply
apps/api/tests/test_natural_turn.py::test_st01_full_idea_and_optional_type_have_identical_committed_facts
apps/api/tests/test_llm_admin_control.py::test_admin_auth_http_configured_restart_and_existing_turn_history
```

Неизменный disposable-PostgreSQL gate отклонил локальное окружение до connection/DDL:
`B2 PostgreSQL target is not independently verified disposable storage`.
PostgreSQL tests **NOT EXECUTED**; SQLite и прежний hosted migration success их не
квалифицируют. Для полного selected execution нужно независимо проверенное окружение.

KB2 receipt variant не придуман. Issue204 разрешает bounded published-release query
demo, откладывая durable binding; это не превращает1.x commit/replay в KB2.
Точное Owner decision: additive session/turn binding и reader с release ID,
checksum/manifest, policy revision, retrieved term/claim/evidence revisions и
источником authority для Matrix;1.x readers/hashes сохраняются. Отсутствующие
qualified mappings остаются unresolved.

Для реального US-01 остаются reviewed private API/controller/driver route, eligible
KB2 release/binding и actual RU/EN Qwen + Studio reload. Прежний результат74.68s и
sapphire→emerald не PASS; direct lab bypass не использовался. Public ingress,
IAM/VPC, shared DB, migration, activation, deployment, push и merge не выполнялись.
Final-head hosted CI **NOT RUN**; будущий CI_PASS остаётся **NOT DELIVERED**, пока
реальный journey не принят.

## Исправление reviewer setup после `f384d92a`

Перевод последнего раздела EN MASTER. Он обновляет local verification, но не закрывает
US-01. Начальный SHA `f384d92af09c3ecdf03e9ba2bcc80b2395e896c4`, дерево чистое.
Повторные live connector reads: `jewelai-v2` — `5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`,
Draft PR206 — `e67cc0b7324e6c1289fd284026d04f8966d3e122`. PR203/205/193/192/200
сохраняют указанные выше heads, Draft/unmerged. Git DNS недоступен в sandbox;
live evidence получено GitHub connector. Для локального starting SHA PR workflow runs
отсутствуют. Текущее задание запрещает push и cloud/shared changes, поэтому hosted CI
на final local HEAD в нём не получить.

Прочитаны canonical Protocol2.0, Architecture0.5/D3, одобренные решения Boundary1.1,
US-01, Backlog/Handoff, issue204 и фактические merged/local исходники. Deployed SHA,
live migrations и real Qwen/Studio — NOT VERIFIED.

### Инвариант и контрпример до выбора исправления

Для утверждения о HTTP verification должны выполниться fixtures и assertions на
reviewed source. В предоставленном reviewer log один PASS и три **setup errors**:
Python не смог создать временный файл ни в одной candidate directory. SQLite fixture
и product assertion не исполнились. Изменение SO/Knowledge/runner/cap/assertions не
исправляет execution environment.

Минимальная коррекция — [документированная команда review](../../tools/ci/README.md#local-review-with-read-only-source):
уже разрешённый writable scratch с проверкой create/write/read/delete, `TMPDIR`,
запрет bytecode/cache writes и точные source paths API/packages/worker. Команда требует
чистое дерево и неизменный HEAD до/после выполнения, останавливается при ошибке `mktemp`
или пустом пути. Она не предоставляет sandbox-права; полностью read-only sandbox
по-прежнему BLOCKED. Исходники приложения не изменяются. Product/tests/runner/ownership/
cap/contracts для этой коррекции не менялись.

До: предоставленные reviewer **1 passed / 3 setup errors**, не новый product RED.
После: те же четыре native cases **4 passed за57.78s**, exit0; RU/EN HTTP и A→B→A
assertions реально выполнены. Это исправление harness, не product RED/GREEN.

### Свежие ограниченные доказательства

- Оба полных hosted failure logs получены заново; SHA256 совпадают с указанными выше:
  Runtime142355 bytes, Terraform12388 bytes. Runtime collected1210, bodies0;
  Terraform fmt упал до validate. Старый migration PASS не квалифицирует local PG tests.
- Native collection на `f384d92a`: API697 + Auth19 + Domain13 + CI61 = **790**.
  Все39 targets имеют ownership; прежняя функция cap800 принимает число. PostgreSQL и
  отдельная Full obligation сохранены. Collection не означает790 прошедших тестов.
- Recursive Terraform fmt и существующие safety invariants PASS; plan/apply не было.
- Отдельный platform-admin HTTP test: **1 passed за20.04s**. Synthetic receipt сохраняет
  disabled→A, stale activation409, A→B после drain, EN наA и RU наB, прежний replay после
  смены модели и restart. Tenant roles без platform principal grant получают403,
  unauthenticated —401.
- PostgreSQL safety gate отклоняет среду до connection/DDL:
  `B2 PostgreSQL target is not independently verified disposable storage`.
  PostgreSQL assertions **NOT EXECUTED**. Первый отдельный probe не имел package imports;
  после точных checkout source paths получен реальный safety refusal. Import error —
  дефект локальной команды, не результат БД.

Фактический synthetic HTTP input→output:

| Ввод | Committed State и ответ |
|---|---|
| `I want elegant white gold earrings with two sapphires` | `earrings`, `gold`, `white`, explicit/unconfirmed; ответ уточняет два упомянутых сапфира на пару или на каждую серьгу. |
| `Хочу элегантные серьги из белого золота с двумя сапфирами` | Те же три accepted values; RU ответ уточняет распределение упомянутых сапфиров. |

В обоих случаях ACCEPT×3, CLARIFY×2. Stone group, origin, shape и quantity distribution
не записаны. Хеши исходного текста:
`abff4e89fe0fd2bce7d132381c535bb032710652e9cb7a29873ada73c36c655b` (EN),
`a8ea525bc997434cdaa9f86c9a3d36e5b20f76efd9d5ea11c83e65108d879201` (RU).
SHA256 admin receipt:
`fbd1f4c2fddc408c30d9b7fcf11ff8c65be5ac565c653fd076fae68445fc41c1`.
`origin=model` в DTO описывает injected fixture output: SQLite/test auth/Knowledge1.1/
model+driver doubles, не real inference. Compact-wire test вызывает реальный Qwen adapter
с controlled HTTP responses, проверяет zero Google text calls, exact source/reply,
duplicate POST и restarted GET без новой inference.

Отдельный read-only reviewer независимо выполнил **12 passed за88.09s**, без skips/setup
errors, на том же product SHA: compact-wire RU/EN, A→B→A, Admin HTTP/restart,
source/CAS/tenant rejection, LOCK, rollback/delivery honesty, четыре rehashed tamper cases
и failed-primary fallback. Два дополнительных независимых RU/EN HTTP probes подали
`emerald` с точным sapphire source и ложный emerald-saved reply: записались только
earrings/gold/white, stone/count остались CLARIFY, delivery — `fallback / invalid_reply`.
Duplicate POST, GET и new-app replay совпали, Google text calls0. Это fail-closed proof
на специально неверном model output, не улучшенное качество Qwen. SHA256 независимого
synthetic receipt: `3bda0e0a0c1ed31ead5987521275bfeae24d13bc4330abd24ed173f2deeaa703`.

### Оставшиеся product gates и точное решение

Reviewer прав относительно KB2: `natural_turn.execute`, `_evaluate_record`,
`deliver_pending` связывают и читают artifact1.x; `KnowledgeContractVersion` допускает
только1.0/1.1. KB2 HTTP API не является источником turn commit/replay. Формальный
посторонний retrieval ради заявления об интеграции не добавлен. Решения3–6 ADR0048
оставляют version dispatch/binding/Rules integration отдельно одобряемой phaseC;
issue204 откладывает durable binding, разрешая лишь ограниченное read demo.

Нужно конкретно одобрить additive versioned session/turn binding и reader с KB2 release ID,
sealed manifest/checksum, policy revision, exact retrieved term/claim/evidence revisions
и источником Matrix policy. Старый1.x decoder/proof/hash path сохраняется для истории;
новые KB2 turns не переходят скрыто на1.x и не выдумывают mappings. Возможно использовать
существующий JSON storage; необходимость SQL migration не предполагается. Это decision
package, не implemented/approved schema. Development skill требует: “For undefined
semantics, stop the affected work and present the smallest concrete Owner decision;
do not invent it.” [Точный skill](../../.agents/skills/jewelai-functional-development/SKILL.md).

Для real delivery также нужен reviewed private API/controller/inference route и bounded
host driver по ADR0049, затем actual RU/EN Qwen и authenticated Studio reload. Прежние
74.68s/sapphire→emerald остаются FAIL; direct lab bypass не использовался. Нет Google text
replacement, удаления historical API, model activation, shared migration, network/IAM,
deployment/push/merge. Статус: **LOCAL HARNESS VERIFIED / HOSTED CI NOT RUN /
US-01 NOT DELIVERED**.
