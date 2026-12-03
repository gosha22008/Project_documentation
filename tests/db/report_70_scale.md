# Нагрузочная проверка и планы запросов (Docker, PG16)

- Контейнер: `pd-pg-test`, БД `pd_scale2` (изолированная) и `pd_final` (интеграционная), PostgreSQL 16 + pgvector.
- Файл проверки: `tests/db/71_scale.sql`; форсированный GIN-план: `tests/db/72_gin_plan.sql`.
- Команды:
  - `docker exec -e PGPASSWORD=postgres pd-pg-test psql -v ON_ERROR_STOP=1 -U postgres -d pd_scale2 -f /work/tests/db/71_scale.sql`
  - `docker exec -e PGPASSWORD=postgres pd-pg-test psql -v ON_ERROR_STOP=1 -U postgres -d pd_final -f /work/tests/db/71_scale.sql`
- Результат: изолированная БД — **7 PASS, 0 FAIL, 1 WARN**; интеграционная — **8 PASS, 0 FAIL, 0 WARN**. Обе с exit code 0.

> Примечание: первая БД `pd_scale`, подготовленная субагентом, была непригодна — у неё были отключены триггеры (`tgenabled='D'`), из-за чего не работала автонумерация версий. Проверка повторена на чистой `pd_scale2`.

## Объём

| Параметр | Значение |
|---|---|
| Версий документа | 100 |
| Полей ТЭП (T71) | 9300 (100 × 93) |
| Секций / подъездов | 4 / 8 |
| Векторов (embedding 1024) | 1000 |
| Строк аудита (всего с демо) | 9317 |
| `tec_fields` всего / индексы | 11 MB / 3456 kB |
| `tec_field_history` | 10 MB |

## Замеры

| Операция | Факт |
|---|---|
| Генерация 9300 полей (100 версий) | 832 ms |
| Простановка 1000 embedding | 33 ms |
| Выборка полей последней версии | 0.070 ms, `Bitmap Index Scan on idx_tec_fields_version` |
| Поиск `field_data @> '{"value":50}'` (pd_scale2) | 1.417 ms, `Seq Scan` (93 из 9317 строк) |
| Тот же запрос с `enable_seqscan=off` (pd_scale2) | 0.126 ms, `Bitmap Index Scan on idx_tec_fields_data_gin` |
| Поиск `field_data @> '{"value":50}'` (pd_final) | 0.342 ms, `Bitmap Index Scan on idx_tec_fields_data_gin` |
| HNSW `order by embedding <=> ... limit 10` | 0.147 ms, `Index Scan using idx_tec_fields_embedding` |
| `v_tec_fields_current` по документу | 22.284 ms, bitmap по версиям + PK каталога, без Seq Scan по `tec_fields` |

## Выводы

1. **Индексы рабочие**: btree по FK, GIN по `jsonb` и HNSW по вектору используются; GIN не выбран планировщиком только из-за малого объёма (9.3k строк), при форсировании даёт ускорение в ~11 раз.
2. **Узкое место — view `v_tec_fields_current`**: 22 ms на 100 версий, потому что view соединяет все версии документа и только потом делает `DISTINCT ON`. При 1000 версий ожидаемо ~200+ ms. Рекомендация: переписать view через `LATERAL`/`current_version_id` или материализовать.
3. **Аудит**: 9300 вставок дают 9300 строк истории; триггер аудита не является узким местом (генерация вместе с триггерами — 832 ms).
4. **Единственный WARN** был только в изолированной `pd_scale2`: при минимальном объёме планировщик выбрал `Seq Scan`. В интеграционной `pd_final` тот же запрос пошёл через GIN (0.342 ms), поэтому WARN не является дефектом схемы.
