# ADR 0049 — Единственная активная conversational LLM в окружении

Перевод EN MASTER: [0049](0049-environment-conversation-control.md).
2026-11-29. Owner одобрил реализацию, но не shared migration, deployment или activation.

Пустой server-side allowlist immutable principal UUID запрещает Admin GET/POST.
Tenant owner/admin, email и UI не дают platform permission. Существующие authentication,
Parser/SO/Matrix, receipts, hashes, модельные pins и pending-turn guards сохранены.

`LLM_CONTROL_ENABLED=false` по умолчанию. Первый controlled startup создаёт только disabled.
После инициализации DB selection становится единственным authority; новый binary со старой
startup-конфигурацией не обходит его. Исторический delivered replay не зависит от активной
модели. CAS revision — отдельный непрозрачный UUID, а не configuration fingerprint.

Миграция0025 добавляет selection, append-only audit и bounded leases. После обычного merge
исправленной PR193 её parent —0024, parent0024 — merged0023. PR192 зависит от PR193; merge
и deployment остаются запрещены. Ранее merged migrations и общие БД не изменяются.

При переключении новые inference закрыты. Старые leases завершаются; expiry не доказывает
остановку процессов. Controller останавливает старый runtime, проверяет quiescence, затем
загружает approved profile и подтверждает точные pins. Сеть не вызывается под DB lock.
Recovery обрабатывает уже принятые transitions; stale claim не может завершить новый.
Неудачная загрузка с подтверждённой остановкой даёт failed/disabled и требует свежего CAS
для повторной попытки. Неопределённый сбой остаётся fenced. Автоматического fallback нет.

Controller принимает только profile IDs и bounded identity metadata, не shell. Его отдельное
приложение проверяет Google ID token audience и immutable workload subject. API не получает
Compute/SSH admin. Физическая driver-интеграция должна ограничивать stop/start/inspect по
времени и подтверждать единственный serving slot; stale inference identity должна отклоняться.

Для live activation отдельно нужны private TLS/VPC/IAM route, доверенный bounded host driver,
reviewed operator UUIDs и shared migration. Сначала удаляются старые API revisions без нового
fencing; новый код не может задним числом защитить старые binaries. Затем disabled bootstrap
и explicit activation. Эти действия не выполнялись. Нет новой VM, платной capacity, изменения
boot default, production, UI или model-quality qualification.

Точечные тесты проверяют HTTP auth, RU/EN model-double persistence, A→B→A, CAS, drain/restart,
failed load и safe recovery. PostgreSQL — только через неизменённый disposable CI gate;
локальные SKIP не являются PASS. Live connection/switching и качество LLM — NOT VERIFIED.
