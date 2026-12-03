# Итоговый отчёт проверки архитектуры БД (Docker)

Дата: 16.11.2026. Образы: `pgvector/pgvector:pg16` (основной) и `pgvector/pgvector:pg15` (проверка совместимости). Контейнеры: `pd-pg-test`, `pd-pg15-test`.

## 1. Что проверено

| Блок | Файл | Результат |
|---|---|---|
| Применение схемы, объекты, seed | `10_smoke.sql` | 12 PASS |
| Версионность v1→v3, diff, откат, аудит | `20_versioning_assert.sql` | 19 PASS |
| Ограничения и триггеры (негативные тесты) | `40_constraints.sql` | 27 PASS, 4 WARN |
| RLS и доступ (org-a/org-b/anon/service_role) | `50_rls.sql` | 31 PASS, 1 WARN |
| Соответствие ARCHITECTURE.md и каталога | `61_catalog_claims.sql` | 16 PASS, 1 WARN |
| Нагрузка 100 версий × 93 поля, планы | `71_scale.sql` | 8 PASS |
| Конкурентная нумерация версий (10 параллельных вставок) | `90_concurrency.sh` | PASS: v1…v10, 0 дублей, 9 связей parent |
| Идемпотентность `01_schema.sql` | повторный запуск | PASS на чистой БД и на БД с демо |
| Совместимость PostgreSQL 15 | полный bootstrap + smoke + versioning | 31 PASS |
| JSON-примеры из ARCHITECTURE.md | 3 блока, 23 уникальных кода | все коды есть в каталоге |
| ER drawio | XML-парсинг | 2 листа, 10 сущностей; есть расхождения в подписях |

Итого по интеграционному прогону `run_full.ps1` на чистой БД: **82 PASS, 0 FAIL, 6 WARN**. С учётом smoke/versioning — **113 PASS, 0 FAIL, 6 WARN**.

## 2. Найденные дефекты

| # | Severity | Дефект | Статус |
|---|---|---|---|
| 1 | critical | `02_versioning.sql` вставлял `ito_systems` со значением `v_entrance` в `building_id`; FK падал, демо версий не выполнялось | **исправлено**: добавлен `entrance_id`, `building_id = секция` |
| 2 | major | `tec_fields.project_id` и `building_id` могут быть из разных проектов | открыт: нужен составной FK `(project_id, building_id)` |
| 3 | major | `document_versions.project_id` и `building_id` могут быть из разных проектов | открыт: нужен составной FK |
| 4 | major | `documents.current_version_id` может указывать на версию другого документа | открыт: нужен FK `(current_version_id, document_id)` (ключ `uq_version_id_document` уже есть) |
| 5 | major | Вариант, вставленный с `is_selected=true`, не применяется к `tec_fields` | открыт: `trg_variant_apply_selected` только `AFTER UPDATE OF is_selected`; нужен `AFTER INSERT` |
| 6 | minor | `anon` имеет EXECUTE на `fn_rollback_document_version` через default privileges | открыт: добавить `revoke ... from anon`; фактический вызов блокируется проверкой проекта |
| 7 | minor | В ARCHITECTURE.md заявлено 95 полей, фактически 93 | открыт: исправить 95 → 93 |
| 8 | minor | ER-диаграмма: `tec_field_history.tec_field_id` помечен `[FK]`, хотя FK нет; статус `expertise` вместо `on_expertise` | открыт: синхронизировать подписи |
| 9 | minor (perf) | `v_tec_fields_current` на 100 версиях — 22.5 ms: соединяет все версии и только потом `DISTINCT ON` | открыт: переписать через `current_version_id`/`LATERAL` |

Подтверждено положительно: каскады, append-only аудит, NULLS NOT DISTINCT, автонумерация под конкуренцией, HNSW/GIN/btree-индексы, RLS-изоляция и `security_invoker`, откат как новая версия.

## 3. Нагрузка

- 100 версий × 93 поля = 9300 `tec_fields`, 9300 строк аудита; 4 секции, 8 подъездов; 1000 векторов.
- `tec_fields`: 11 MB (индексы 3456 kB); `tec_field_history`: 10 MB.
- Выборка последней версии: 0.07 ms (`idx_tec_fields_version`).
- HNSW: 0.15 ms (`idx_tec_fields_embedding`).
- GIN по `jsonb`: 0.34 ms на интеграционной БД; на минимальном объёме планировщик выбирал Seq Scan (не дефект).
- View по документу с 100 версиями: 22.5 ms — главный кандидат на оптимизацию.

## 4. Использование субагентов

- **qwen2.5:72b** (ограничения): дважды вернул отчёт без артефактов/с несуществующими колонками; после проверки работа переписана оркестратором.
- **qwen3.6:35b** (документация, нагрузка): SQL содержал синтаксические ошибки и обращение к несуществующим таблицам; в нагрузочной БД были отключены триггеры (`tgenabled='D'`). Артефакты архивированы в `tests/db/broken_agent_artifacts/`, проверки выполнены на чистых БД.
- Все результаты в отчётах подтверждены фактическим выводом psql; отчёты субагентов без артефактов не принимались.

## 5. Файлы

| Файл | Назначение |
|---|---|
| `run_all.ps1` | поднять контейнер, применить схему, smoke + versioning |
| `run_full.ps1` | воспроизводимый прогон 40/50/61/71 на чистой `pd_final` |
| `00_stub_supabase.sql` | заглушки Supabase (`auth.jwt`, роли, default privileges) |
| `10_smoke.sql`, `20_versioning_assert.sql` | базовые проверки |
| `40_constraints.sql`, `50_rls.sql`, `61_catalog_claims.sql`, `71_scale.sql` | профильные проверки |
| `report_40_constraints.md`, `report_50_rls.md`, `report_60_catalog.md`, `report_70_scale.md` | детальные отчёты |
| `90_concurrency.sh` | конкурентная нумерация версий |
| `logs/` | логи последнего прогона `run_full.ps1` |

Воспроизведение:

```powershell
powershell -File tests/db/run_all.ps1 -Recreate
powershell -File tests/db/run_full.ps1
```
