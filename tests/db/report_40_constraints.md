# Проверка ограничений и триггеров (Docker, PG16)

- Контейнер: `pd-pg-test`, БД `pd_int`, PostgreSQL 16 + pgvector.
- Файл проверки: `tests/db/40_constraints.sql` (helper: `tests/db/_helpers_v2.sql`).
- Команда: `docker exec -e PGPASSWORD=postgres pd-pg-test psql -v ON_ERROR_STOP=1 -U postgres -d pd_int -f /work/tests/db/40_constraints.sql`
- Результат: **27 PASS, 0 FAIL, 4 WARN**. Повторный запуск идемпотентен (exit code 0).

## Что подтверждено (PASS)

| Проверка | Факт |
|---|---|
| Автонумерация и цепочка версий | v2.parent = v1 |
| Синхронизация стилобата | section.stage_id = stage |
| Дубль `version_number` | 23505 `uq_document_version` |
| `parent_version_id = id` | 23514 `chk_parent_not_self` |
| Parent из другого документа | 23503 `fk_parent_same_document` |
| Повтор цели с NULL | 23505 `uq_tec_field_target` (NULLS NOT DISTINCT) |
| `confidence = 1.5` | 23514 |
| `extraction_method = 'foo'` | 23514 |
| `end_date < start_date` | 23514 `chk_stage_dates` |
| `stilobate_id = id` | 23514 |
| Второй этап на тот же стилобат | 23505 `uq_stage_stilobate` |
| Выбор варианта через UPDATE | значение применено к каноническому полю |
| Ровно один `is_selected` | partial unique + триггер |
| `confidence < 0.70` | `needs_review = true` |
| Аудит append-only | UPDATE/DELETE → P0001 |
| Каскад удаления проекта | дети удалены, история сохранена |
| `fn_rollback_document_version` | v+1, parent = источник, restored_from = источник, поля и аудит скопированы |

## Дефекты (WARN)

| # | Severity | Дефект | Evidence | Рекомендация |
|---|---|---|---|---|
| 1 | major | `tec_fields.project_id` и `building_id` могут относиться к разным проектам | вставка с `project_id=T40-A`, `building_id` из `T40-B` принята | составной FK `(project_id, building_id)` → `buildings(project_id, id)` + `(project_id, entrance_id)` → `entrances` |
| 2 | major | `document_versions.project_id` и `building_id` могут относиться к разным проектам | вставка версии проекта A со строением проекта B принята | составной FK `(project_id, building_id)` |
| 3 | major | `documents.current_version_id` может указывать на версию другого документа | `update documents set current_version_id = <версия другого документа>` принят | составной FK `(current_version_id, id)` → `document_versions(id, document_id)`; уникальный ключ `uq_version_id_document` уже есть |
| 4 | major | Вариант, вставленный сразу с `is_selected = true`, не применяется к `tec_fields` | каноническое значение осталось `{"value": 1}`, выбранный вариант — `{"value": 20}` | `trg_variant_apply_selected` объявлен только `AFTER UPDATE OF is_selected`; добавить `AFTER INSERT` или требовать выбор через UPDATE |

Дефекты 1–3 не ломают текущий демо-сценарий и изоляцию арендаторов на уровне RLS, но допускают логически противоречивые связи при прямых вставках/миграциях. Дефект 4 противоречит описанию в `ARCHITECTURE.md` («выбранный вариант применяет его к каноническому полю»), если пайплайн вставляет варианты сразу выбранными.
