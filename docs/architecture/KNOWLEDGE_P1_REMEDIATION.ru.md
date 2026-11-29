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
