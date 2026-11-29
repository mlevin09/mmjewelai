# US-01 — Передача реализации Admin control

Интеграция 2026-11-29: исправленная PR193 включена обычным merge; цепочка0023→0024→0025.
Прежние receipts ниже относятся к e527e8d, не к новой combined-HEAD квалификации.
ADR runtime profiles теперь0050.

EN MASTER: [implementation handoff](US01_ADMIN_CONTROL_IMPLEMENTATION.md).
2026-11-29 · Issue191 · тот же DraftPR192. FrontendPR200 не изменён.
База cf702764c53b011c5ac4e828b9e5ecb51736dc61; прежний published HEAD7a6de96.

Реализованы одобренные platform UUID allowlist, shared selection/audit/leases,
CAS/fencing, A→B→A и disabled, recovery, отдельный profile-only controller и совместимые
GET/POST. Никаких tenant-admin elevation, новых Parser/State authority или обхода validators.
Внутренний controller app проверяет отдельный Google ID token и workload subject.
Новое состояние вводится code-only0025, parent0023; DraftPR193 отдельно содержит0024.

Локальная функциональная проверка: 8 текущих control-тестов PASS11.88с; два финальных
registry/HTTP guard-теста PASS1.68с; 52 близких регрессии PASS108.26с. Полный API и Full
Regression не запускались. Ранний единственный FAIL был диагностирован: optional sampling
hook на test double; после исправления узкий повтор PASS. Полный ledger в EN MASTER.
Два PostgreSQL теста локально SKIP: Docker отсутствует; container safety gate не обходился.
Collection-only:792 обязательных cases, blocked=[], cap800 без изменения. Это не PASS тестов.
Ruff/format/diff-check и offline Alembic SQL PASS; реальный DDL требует hosted PG gate.

Реальный HTTP с local model double проверил EN→A,202 switching→background completion→B,
RU→B, точные model IDs, white-gold State и побайтно одинаковые ответы A после переключения
и нового app instance. Это НЕ доказательство live Qwen или качества модели.

Control выключен по умолчанию. Реальные operator UUIDs не выдуманы. Не выполнялись shared
миграции, deployment, activation, IAM/VPC/TLS/firewall изменения, запуск VM, inference,
production или UI changes. Для live отдельно нужны reviewed private route/identity,
bounded host driver и stale-profile rejection физическим inference slot; старые API binaries
надо drain до activation. Контракты approved и не требуют повторного согласования реализации.
Независимая functional acceptance, merge и deployment остаются отдельными gates.
