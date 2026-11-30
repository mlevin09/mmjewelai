# Knowledge P1 — Передача исправлений

Перевод [EN MASTER](KNOWLEDGE_P1_REMEDIATION.md), 2026-11-29.
Исходные targetcf702764, PR1938480d6c, PR192e527e8d сохранены в истории.

KB01: публикация требует атомарный seal; PostgreSQL отклоняет поздние INSERT membership,
изменения и удаление опубликованного состава/provenance. K-ID membership закрепляется
за release; новые global draft mappings не меняют старые фактические ответы.
KB02: package2.0.0 сохраняет complete legacy_map, source audits и оригинальную provenance;
отдельный package_digest не переопределяет старый composition checksum. Replayed ID
сравнивается по всему пакету; ошибки import откатывают savepoint. Старый v1 checksum
читается; новый import без provenance запрещён, нужен re-exportv2 из исходной БД.
KB03: отдельный server-side allowlist существующих principal UUID; tenant роли не дают
доступа. Identity lookup и Knowledge read выполняются read-only без login upsert.
KB04: revert проверяет реальные validation errors до новой публикации; негативы сохраняют
историю и active pointer. KB05: все применимые источники, scope, kind и записанный fragment
проверяются совместно; rounding context не доказывает лишнюю точность. Context не даёт
VERIFIED. KB06: PostgreSQL FTS/GIN, deterministic rank, limit20/max50, без N+1; нет prompt
permission у поиска, REJECTED исключён, у reference есть caveat.

Исходные seed bytes/значения/IDs не менялись:17,682 K-ID,14,658 claims,4,230 terms,62 sources.
Новая квалификация:120 VERIFIED,14,272 REFERENCE ONLY,266 REJECTED;155 demotions.
Pilot68/217/2,53 demotions. Отсутствующий табличный excerpt, пропущенная точка диаграммы
или неполный normative proof не заменяются выдуманными фактами. Старые shared releases
не перепубликовывались; их bytes/hash не меняются. Новая квалификация — только disposable
tests, не ACTIVE release и не профессиональная приёмка.

Локальные SQLite tests доказывают service logic/HTTP, не PostgreSQL triggers. PG SQL,
read-only, фактический corpus search и combined migration проверяются только за прежним
independent disposable gate. Новые негативы late INSERT/revert входят в существующие
lifecycle tests с сохранением всех assertions и без повторного fixture setup. CI cap,
selector/gates и Full authorization не ослабляются; итоговые exact-head результаты отдельно.

Knowledge ADR0048 сохраняется; profiles→0050, diagnostics→0051, Admin0049. PR193 раньше,
PR192 обычным merge включает его;0023→0024→0025. PR200 UI не изменяется. Нужны отдельные
independent acceptance, release qualification, shared migration, private runtime/TLS driver
и live model checks. Deploy, activation, IAM/network, paid inference и production не менялись.

## PR193 — полный аудит релиза и reader: дополнение 2026-11-29

Начальный HEAD: `04fb2edb45feecc294a41ca48d48a53d8ff804ed`. Проверены live refs только на чтение:
PR193 Draft `0639d509881966c8f4fbd6bd56f1702a827cd517`, PR192 Draft
`c1941e8a4f7bb0084e894b68306e258169a2f20d`, `jewelai-v2`
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`; merge base
`cf702764c53b011c5ac4e828b9e5ecb51736dc61`. Текущие Working Protocol, единый Backlog и
Boundary Contract прочитаны по авторитетным ссылкам.

Локальная ветка `fix/pr193-complete-audit-published-reader` находится в независимом clone
`/private/tmp/jewelai-pr193-audit-reader-fix`. Git metadata лежат внутри writable directory;
исходный dispatcher checkout и общие metadata не менялись. У clone нет remote. Задание
строго local-only: никаких PR writes, push, merge, cloud/shared DB или deployment.

- **Seal:** предыдущие проверки опубликованности claims и всех шести видов artifacts,
  точного object/revision identity и release-local evidence сохранены, как и позитивный
  случай повторного использования опубликованных ревизий. Выполнение PostgreSQL локально
  остаётся NOT VERIFIED.
- **Полный исходный аудит:** format2 требует все существующие поля release audit:
  publisher/time, kind, parent, changelog, checksum, manifest, validation/diff reports.
  Проверяются структура reports и counts. Отсутствующий, пустой, malformed или внутренне
  противоречивый audit даёт `payload_conflict` до обращения к session даже с пересчитанным
  digest. Проверки revision audit сохранены. Валидный provenance передаётся неизменным,
  local importer учитывается отдельно. При revert исходный parent и другой diff baseline
  могут отсутствовать в целевой БД. Timestamp spelling, composition checksum и одинаковый
  v1 replay сохраняются.
- **Reader:** прежнее предположение о необходимости решения для REJECTED было ошибочным:
  publication state и qualification status независимы. RLS скрывает drafts и связанные
  metadata, оставляя published REJECTED и прежнее API-поведение. Явные reader/admin policies
  охватывают все 22 KB tables, включая новые draft mappings к published objects и draft
  change log. Admin publication/immutability сохраняются. Исправлена существующая unmerged
  0024 с удалением policies перед downgrade; новых migrations, tables, schema versions,
  dependencies и профессиональных каталогов нет.

Воспроизводимые команды с source paths этого clone приведены в
[EN MASTER](KNOWLEDGE_P1_REMEDIATION.md#pr193-release-audit-and-reader-follow-up--2026-11-29).
Новый negative без publisher/time сначала RED на исходном коде, затем GREEN. SQLite
проверяет import/re-export, replay/tamper rollback, отказ до session и revert import без
родительских релизов. Фактический focused run: **16 PASS / 6 SKIP / 1 FAIL** (75.45s).
FAIL вызван совместным сбором API и Domain tests: HTTP fixture импортировал Domain `conftest`.
Повтор только HTTP case с API config дал **1 PASS** (14.50s); итог покрытых случаев:
**17 PASS / 6 SKIP**, наблюдаемых нерешённых test failures нет. Команды EN разделяют test roots.

Новые guarded assertions используют существующий all-artifact fixture: настоящий `SET ROLE`,
SQL-видимость drafts, запрет reader writes по всем таблицам, редактирование drafts от admin,
эквивалентность published API/export и admin publication. CI selectors/caps не менялись.
Offline SQL, единственный Alembic head, 22 пары policies, seal guards, Ruff и diff checks PASS.
PostgreSQL upgrade/check, triggers, RLS execution и combined PR192 migration остаются
NOT VERIFIED: существующий independent disposable gate пропускает их локально. Full regression
и fresh exact-head GitHub CI не заявляются. До интеграции нужны отдельные независимые
Codex review и coordinator acceptance.

Отдельный read-only Codex reviewer обнаружил дополнительный дефект совместимости в локальном
commit `f10762003a8a5c19962b0838b468281afd1b25b2`: первоначальная entity policy скрывала шесть
entities-предков, нужных portable export (18 exported против 12 directly referenced).
Дополнение сохраняет рекурсивную published ancestor closure через узкий SQL helper с
закреплённой схемой. Несвязанные draft entities остаются скрытыми. Guarded tests явно
проверяют шесть предков и защиту от temporary-table shadowing; права definer описаны в ADR0048.
Этот finding отменяет первоначальное утверждение о полной reader/export совместимости.
Реальное PostgreSQL role execution требует exact-head CI; SQLite predicate probe не доказывает RLS.
Исправленный recursive SELECT helper (для SQLite адаптирован только PostgreSQL text cast)
возвращает все 18 нужных entities, включая шесть предков, и исключает child/parent новой
несвязанной draft term: PASS. Первая попытка probe использовала некорректный synthetic fixture
(`context` как object вместо text); исправление fixture дало этот результат. Повторная
генерация offline SQL, lint/format изменённого Python и diff checks после исправления PASS.
