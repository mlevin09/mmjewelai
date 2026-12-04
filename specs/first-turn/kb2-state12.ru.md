# Контракт интеграции ST-01/ST-02 KB2 / State1.2

ПЕРЕВОД EN MASTER · локальный кандидат · 2026-12-03.
[Оригинал](kb2-state12.md). Полномочия и совместимость:
[ADR0054](../../docs/adr/0054-kb2-only-input-and-neutral-stones.ru.md).

## Существующий HTTP-интерфейс

Аутентифицированные маршруты с областью организации сохраняются:

- `GET /v1/sessions/{sid}/prompt-enrichment/first-turn/options`
- `POST /v1/sessions/{sid}/prompt-enrichment/first-turn`: прежний schema2-запрос
  `schema_version`, `turn_id`, `expected_revision_id`, `original_text`, `selections`,
  необязательный `transcript`. Типизированный выбор — только прежний виджет типа изделия.
- `GET /v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0`
- Прежний [GET/POST ST-02 schema1](../clarification-round/v1.0.0.md), без изменений.

Ключи ответа первого хода: `schema_version`, `commit_status`, `delivery_status`,
`evidence`, `input_hash`, `delivered_reply`, `current_revision`, `current_brief`,
`is_current_revision`. Ответ модели имеет `origin:model`; детерминированный резервный
ответ — `origin:fallback`. UI не должен представлять fallback как ответ модели.

Новое версионное доказательство: `evidence.contract_version = jewelai.us01.first-turn/3.0.0`.
Оно содержит исходный запрос/хеш сообщения, результат Parser1.3, типизированное предложение2,
`matrix_version:2.0.0`, `knowledge_binding`, `candidate_outcomes`. Исходы возвращаются
POST и GET, а не остаются только внутренней диагностикой модели. Каждый содержит
`source:{start,end,text}|null`, `proposed_target`, `canonical_target|null`, `group_id|null`,
`group_sources`, JSON-типизированный `normalized_value`, `outcome`, `reason`,
`qualification`, `matrix|null`. `SAVED` означает реальную запись; `KEPT` — сохранение
прежнего принятого State. `UNRESOLVED` / `NO_COMMIT` не показываются как сохранённые.
Наблюдение о покрытии Knowledge отличается от исхода записи Matrix.
`lookup_performed:false` не означает неуспешный поиск KB.

`knowledge_binding` фиксирует `contract_version:jewelai.kb2.input-binding/1.0.0`, ID релиза,
сумму манифеста, версии политик/профилей проверки и lexical SHA-256. Точное 18K —
`{value:18.0,unit:karat}`, не строка и не вычисленная конверсия.

## State и сохранённые детали

После новой принятой записи `current_revision.schema_version = 1.2.0`.
Старые пути неизменны. Нейтральные группы: `design.stone_groups:[{group_id,stones,quantity}]`.
`stones` содержит существующие типизированные поля `StoneV1_1`. Каждый непустой лист
имеет свой State availability/origin/value/source/confirmed/locked. `quantity` имеет
тип `State[StoneQuantity] | null`, значение `{value:int,scope:per_side|per_item|per_pair}`.
Наличие группы не определяет количество или размещение.

ST-02 `saved_details[].value` — точное каноническое JSON-значение, не только строка.
Необязательный `display_value` берётся лишь из управляемых локализованных данных Dictionary.
Для нейтральных групп label пока равен каноническому пути. Координатор может сгруппировать
записи по стабильному ID и `current_revision.design.stone_groups`. Пример из настоящей
локальной фикстуры исходного смешанного запроса:

```json
{"target":"stone_groups.source_ea934633f5f89f28.stones.shape",
 "label":"stone_groups.source_ea934633f5f89f28.stones.shape","value":"oval"}
```

Используйте ID конкретной сессии. Проба металла может иметь
`value:{"value":18.0,"unit":"karat"}`. Неразрешённые оттенок, распределение закрепки,
стиль и требования рендеринга остаются в evidence, а не в saved details. Порядок групп
не означает центральную/боковую роль.

## Продолжение и закрытые исторические контракты

После проверенного доставленного первого хода используйте прежний идемпотентный `admit`
с пустым вводом, если нужно принять одно исходное явно указанное значение кандидата.
GET не пишет и не вызывает модель. Send передаёт текущий question ID либо null для
нового явного контекста. Выбор в списке сам по себе не вызывает сервер. Skip/unknown
закрывают только этот контекст; благодарность/завершение его не открывают. Новый явный
ввод может открыть один релевантный вопрос или сохранить одно допустимое отсутствующее
значение. Старый question ID остаётся устаревшим даже без смены ревизии. Нет автоцепочки
или неявного действия.

После HTTP202 сохраняйте черновик/ID запроса и используйте `retry_delivery` с сохранённым
request ID. GET после перезагрузки показывает pending. Сервер использует проверенный
сохранённый ввод и повторяет только доставку. Идемпотентность проверяется до CAS.

Старые schema1 и first-turn evidence1/2 возвращают HTTP410,
`detail.code:retired_knowledge_contract`, `detail.state_changed:false`.
Покажите недоступность старого workflow; не отправляйте и не перепарсивайте его молча.
Квитанции, сообщения, ответы и State остаются неизменными. Новая запись требует
подходящей сессии и опубликованной KB2; исторический Knowledge bundle не загружается.

ID политик релиза фиксируют идентичность привязки. Для явного пользовательского выбора
Matrix2 возвращает пустой `applicable_policy_ids`: наличие профессиональной политики
в релизе не означает её применение к записи.
