# Исправление CI routing интегрированного ST-01 (RU TRANSLATION)

Статус: локальное исправление routing; **CI BLOCKED / STORY NOT DELIVERED**.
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
