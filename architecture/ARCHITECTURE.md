# Архитектура хранения ПД в Supabase (мультимодальная RAG-система)

## Резюме понимания

Проектируем слой хранения Supabase/PostgreSQL для ПД: иерархия «проект → строение/секция → этап → подъезд» с учётом стилобата, версионность документов и полей ТЭП на всём жизненном цикле (проектирование → экспертиза → стройка → ввод), значения ТЭП — только `jsonb` с поддержкой нескольких вариантов LLM, `confidence`, `needs_review` и аудита правок. ETL/ФНО не перепроектируются: справочник полей и коды групп взяты из `done_work.md` (разделы 3–5).

## Комплект файлов

| Файл | Что внутри |
|---|---|
| `architecture/01_schema.sql` | 10 таблиц, 1 view, 40 индексов (btree/GIN/HNSW/partial/unique), 15 триггеров, RLS, seed справочника ТЭП |
| `architecture/02_versioning.sql` | демо v1→v2→v3, функция diff `fn_diff_document_versions`, lineage, автономная ре-экстракция |
| `architecture/03_fixes.sql` | целостность (триггеры project-совпадения, apply варианта на INSERT) |
| `architecture/04_fixes.sql` | составной FK `current_version_id`, триггеры целей, view `v_tec_fields_current` по `current_version_id` |
| `architecture/er_model.drawio` | ER-диаграмма, 2 листа (потоки данных) |
| `architecture/er_full.drawio` | полная ER: все 10 таблиц + view, все поля (бейджи PK/FK/UQ), все связи с кардинальностью |
| `architecture/generate_er.py` | генератор/валидатор drawio (er_model) |
| `architecture/generate_er_full.py` | генератор/валидатор er_full (HTML-таблицы, авто-валидация рёбер) |
| `architecture/er_full_v3.drawio` | **актуальная ER v3**: 11 таблиц + view (вкл. `rag_chunks`), все ключевые поля, кластеры, легенда |
| `architecture/generate_er_v3.py` | генератор ER v3 |
| `architecture/deployment_components.drawio` | **размещение компонентов + поток данных** (задача 1), 2 листа |
| `architecture/generate_deployment.py` | генератор диаграммы размещения |
| `architecture/LOGICAL_MODEL.md` | логическая модель + словарь данных (поле за полем) |
| `architecture/ОТЧЁТ_ДЛЯ_РУКОВОДСТВА.md` | отчёт по дорожной карте для руководства |
| `architecture/ARCHITECTURE.md` | этот документ |

---

## 1. ER-схема

### 1.1. Таблицы

| Таблица | Назначение | Ключевые поля | PK / FK | Индексы |
|---|---|---|---|---|
| `projects` | проект, верхний уровень; классификация ФНО и фаза ЖЦ | `owner_org`, `code`, `name`, `oks_type`, `fno_group_code`, `fno_classification jsonb`, `lifecycle_phase`, `location jsonb`, `attributes jsonb` | PK `id`; UQ `code` | `owner_org`; GIN `location`, `attributes` |
| `buildings` | ОКС, строение, секция, линейный объект; стилобат — строка с `kind='stilobate'` | `project_id`, `parent_building_id`, `stilobate_id`, `stage_id`, `kind`, `name`, `code`, `floors_count`, `height_m`, `attributes jsonb` | PK `id`; FK `project_id`, self-FK `parent_building_id`, self-FK `stilobate_id`, FK `stage_id` | btree по всем FK; GIN `attributes`; UQ `(project_id, code)` |
| `stages` | этап строительства; `stilobate_id` связывает строения в один этап | `project_id`, `stilobate_id`, `stage_number`, `name`, `status`, `start_date`, `end_date`, `attributes jsonb` | PK `id`; FK `project_id`, `stilobate_id` | btree FK; UQ `(project_id, stage_number)`; partial UQ `stilobate_id` (1 стилобат = 1 этап) |
| `entrances` | подъезды/помещения; лифты по подъездам | `building_id`, `entrance_number`, `floors_count`, `apartments_count`, `lifts_count`, `attributes jsonb` | PK `id`; FK `building_id` | btree `building_id`; UQ `(building_id, entrance_number)` |
| `documents` | карточка документа (шифр/раздел), группирует версии | `project_id`, `building_id`, `stage_id`, `code`, `title`, `doc_type`, `section_code`, `fno_group_code`, `current_version_id` | PK `id`; FK `project_id`, `building_id`, `stage_id`, `current_version_id`; UQ `(project_id, code)` | btree FK; `(project_id, doc_type)`; GIN `attributes` |
| `document_versions` | выпуски ПД: v1, v2, v3… (каждая новая версия автоматически становится актуальной) | `document_id`, `project_id`, `building_id`, `stage_id`, `version_number`, `version_label`, `parent_version_id`, `status`, `lifecycle_phase`, `change_reason`, `file_path`, `file_hash`, `mime_type`, `valid_from`, `valid_to`, `metadata jsonb` | PK `id`; FK `document_id`, `project_id`, `building_id`, `stage_id`; self-FK `parent_version_id`; composite FK `(parent_version_id, document_id)`; UQ `(document_id, version_number)`; UQ `(id, document_id)` | btree `document_id`, `parent_version_id`, `(project_id, created_at desc)`; partial `document_id where status='approved'`; GIN `metadata` |
| `tec_field_catalog` | справочник кодов полей ТЭП (не нормализация значений) | `field_code`, `field_name`, `field_group`, `unit`, `value_type`, `fno_groups text[]`, `norm_ref` | PK `field_code` | PK |
| `tec_fields` | значения ТЭП в разрезе версии и уровня иерархии | `document_version_id`, `project_id`, `building_id`, `stage_id`, `entrance_id`, `field_code`, `field_data jsonb`, `confidence`, `extraction_method`, `source_page`, `needs_review`, `review_status`, `embedding vector(1024)` | PK `id`; FK на версию, проект, строение, этап, подъезд, каталог | btree FK; GIN `field_data jsonb_path_ops`; UQ NULLS NOT DISTINCT `(document_version_id, field_code, building_id, entrance_id)`; partial `needs_review`; `(field_code, confidence desc)`; HNSW `embedding` |
| `tec_field_variants` | 2–3 варианта значения от LLM на одно поле | `tec_field_id`, `variant_index`, `value jsonb`, `confidence`, `extraction_method`, `model_name`, `source_page`, `source_fragment`, `is_selected` | PK `id`; FK `tec_field_id`, `source_document_version_id` | btree `tec_field_id`; partial UQ `tec_field_id where is_selected`; GIN `value`; UQ `(tec_field_id, variant_index)` |
| `tec_field_history` | append-only аудит правок | `tec_field_id`, `document_version_id`, `project_id`, `field_code`, `operation`, `old_data`, `new_data`, `changed_fields`, `old/new_confidence`, `actor_id`, `actor_type`, `change_source`, `changed_at` | PK `id` (bigserial); `tec_field_id` без FK — журнал переживает удаление поля | `(tec_field_id, changed_at desc)`, `document_version_id`, `changed_at desc`, partial `actor_id` |
| `v_tec_fields_current` (view) | поля актуальной версии (`documents.current_version_id`) каждого документа для RAG | `field_code`, `field_name`, `field_data`, `confidence`, `needs_review`, цели иерархии | — | `security_invoker = true` (не обходит RLS) |

### 1.2. Связи

| От (таблица.поле) | К (таблица.поле) | Тип связи | Кард. | Назначение |
|---|---|---|---|---|
| `buildings.project_id` | `projects.id` | FK, on delete cascade | 1:N | строения в проекте |
| `buildings.parent_building_id` | `buildings.id` | self-FK, set null | 1:N | секция/часть в составе здания |
| `buildings.stilobate_id` | `buildings.id` | self-FK, set null | 1:N | строение на стилобате (строка `kind='stilobate'`) |
| `buildings.stage_id` | `stages.id` | FK, set null | N:1 | этап строения (проставляется триггером по стилобату) |
| `stages.project_id` | `projects.id` | FK, cascade | 1:N | этапы проекта |
| `stages.stilobate_id` | `buildings.id` | FK, set null + partial UQ (одному стилобату — один этап) | 1:1 (nullable) | стилобат связывает строения в единый этап |
| `entrances.building_id` | `buildings.id` | FK, cascade | 1:N | подъезды/помещения строения |
| `documents.project_id` | `projects.id` | FK, cascade | 1:N | документы проекта (шифр/раздел ПД) |
| `documents.building_id` | `buildings.id` | FK, set null | N:1 | секция/строение, к которому относится документ |
| `documents.stage_id` | `stages.id` | FK, set null | N:1 | этап документа |
| `document_versions.document_id` | `documents.id` | FK, cascade | 1:N | выпуски одного документа (v1, v2, …) |
| `document_versions.project_id` | `projects.id` | FK, cascade | 1:N | денормализация для RAG-фильтров и RLS |
| `document_versions.building_id` | `buildings.id` | FK, set null | N:1 | цель версии (строение/секция/линейный объект) |
| `document_versions.stage_id` | `stages.id` | FK, set null | N:1 | цель версии (этап) |
| `document_versions.parent_version_id` | `document_versions.id` | self-FK + composite FK `(parent_version_id, document_id)`, on delete restrict | 1:N | цепочка версий (линейная история; отката нет) |
| `documents.current_version_id` | `document_versions.id` | composite FK `(current_version_id, id)` | 1:1 (nullable) | актуальная версия; проставляется триггером при создании версии |
| `tec_fields.document_version_id` | `document_versions.id` | FK, cascade | 1:N | значения полей в разрезе версии (снапшот) |
| `tec_fields.project_id` | `projects.id` | FK, cascade | 1:N | денормализация (проверяется триггером = проект версии) |
| `tec_fields.building_id` | `buildings.id` | FK, cascade | N:1 | уровень иерархии значения (строение/секция/стилобат) |
| `tec_fields.stage_id` | `stages.id` | FK, set null | N:1 | уровень иерархии значения (этап) |
| `tec_fields.entrance_id` | `entrances.id` | FK, set null | N:1 | уровень иерархии значения (подъезд/помещение) |
| `tec_fields.field_code` | `tec_field_catalog.field_code` | FK | N:1 | код из справочника; LLM не выдумывает поля |
| `tec_field_variants.tec_field_id` | `tec_fields.id` | FK, cascade | 1:N | варианты значения одного поля от LLM |
| `tec_field_variants.source_document_version_id` | `document_versions.id` | FK, set null | N:1 | версия, откуда взят вариант |
| `tec_field_history.tec_field_id` | `tec_fields.id` | **без FK** (намеренно) | N:1 | журнал переживает удаление поля (id остаётся в `old_data`) |
| `tec_field_history.document_version_id` | `document_versions.id` | **без FK** (намеренно) | N:1 | журнал переживает удаление версии |
| `v_tec_fields_current` | `documents.current_version_id` | view (join), `security_invoker` | — | чтение: поля актуальной версии для RAG; запись — в `tec_fields` |

Полная диаграмма со всеми полями — `architecture/er_full.drawio`.

### 1.3. Индексы: логика

- **btree по всем FK** — фильтры «документы объекта», «поля версии», «версии проекта».
- **GIN по всем «гибким» jsonb** — `tec_fields.field_data` (поиск по вложенным ключам/массивам), `tec_field_variants.value`, `metadata`, `location`, `attributes`.
- **UQ `(document_id, version_number)`** — одна версия = один номер в документе.
- **UQ `NULLS NOT DISTINCT`** на цели поля — одно значение поля на версию+строение+подъезд, при этом NULL-цели не плодят дубли (PG15).
- **HNSW** по `embedding` — гибридный поиск: btree-фильтры + вектор (done_work.md §2: векторизуем извлечённые поля, не страницы).

---

## 2. SQL-миграции

### 2.1. Состав `01_schema.sql`

- `create extension vector` (pgvector).
- 10 таблиц с `CHECK`, `UNIQUE`, `REFERENCES`, composite FK, generated column `version_label`.
- 40 индексов: btree по FK, GIN по jsonb, unique/partial/HNSW.
- 15 базовых триггеров + 2 (`03_fixes.sql`) + 4 (`04_fixes.sql`) = 21 (см. таблицу ниже).
- RLS по `owner_org` / `access_level` + helper `fn_project_allowed`.
- Seed `tec_field_catalog`: 93 поля строго из `done_work.md` §4.1–4.7 (с `norm_ref`).
- View `v_tec_fields_current` (поля версии `documents.current_version_id`; прямой join по FK, `04_fixes.sql`, дефект 9 REPORT.md).

### 2.2. Триггеры

| Триггер | Событие | Что делает |
|---|---|---|
| `trg_*_updated` (6 шт.) | BEFORE UPDATE | `updated_at = now()` |
| `trg_document_version_number` | BEFORE INSERT `document_versions` | advisory lock; `version_number = max+1`; если `parent_version_id` пуст — подставляет последнюю версию |
| `trg_document_version_supersede` | AFTER INSERT `document_versions` | каждая новая версия сразу становится актуальной: `documents.current_version_id` = новая; прошлые `approved` → `superseded` + `valid_to`. Отката нет |
| `trg_buildings_sync_stage` | BEFORE INSERT/UPDATE OF `stilobate_id` | `stage_id` = этап, закреплённый за стилобатом |
| `trg_stage_backfill_buildings` | AFTER INSERT/UPDATE OF `stilobate_id` | если этап создан позже — проставляет `stage_id` строениям стилобата |
| `trg_tec_fields_defaults` | BEFORE INSERT/UPDATE | `field_group/unit/value_type` из каталога; цели из версии документа; `confidence < 0.70` → `needs_review` |
| `trg_tec_fields_audit` | AFTER INSERT/UPDATE/DELETE | пишет `tec_field_history` (кто/что/источник), `embedding` исключён из снапшота |
| `trg_variant_select_single` | BEFORE INSERT/UPDATE OF `is_selected` | снимает `is_selected` с других вариантов |
| `trg_variant_apply_selected` | AFTER UPDATE OF `is_selected` | выбранный вариант применяет к `tec_fields.field_data` (в автономном режиме выбирает пайплайн по max confidence) |
| `trg_history_append_only` | BEFORE UPDATE/DELETE `tec_field_history` | запрещает менять журнал |
| `trg_tec_fields_project_check` (03_fixes) | BEFORE INSERT/UPDATE `tec_fields` | `project_id` поля = проект версии документа (деф. 2) |
| `trg_variant_apply_selected` (03_fixes, переопределён) | AFTER INSERT/UPDATE OF `is_selected` | выбранный вариант применяет к `tec_fields` и на INSERT (деф. 5) — замена базового триггера того же имени |
| `trg_variant_owner_check` (03_fixes) | BEFORE INSERT/UPDATE `tec_field_variants` | контроль версии-источника варианта (деф. из REPORT.md § 9) |
| `trg_document_versions_target_check` (04_fixes) | BEFORE INSERT/UPDATE `document_versions` | `project_id/building_id/stage_id` версии = проект документа (деф. 3) |
| `trg_documents_target_check` (04_fixes) | BEFORE INSERT/UPDATE `documents` | `building_id/stage_id` документа = его проект (деф. 3) |
| `trg_tec_fields_target_check` (04_fixes) | BEFORE INSERT/UPDATE `tec_fields` | `building_id/stage_id/entrance_id` поля = проект версии (деф. 2, остаток) |
| `trg_variants_source_version_check` (04_fixes) | BEFORE INSERT/UPDATE OF `source_document_version_id` | источник варианта — версия того же документа |

Итого активных триггеров: **21** = 15 базовых + `trg_tec_fields_project_check` + `trg_variant_owner_check` (03_fixes) + 4 (04_fixes); `trg_variant_apply_selected` заменён версией из 03_fixes (одно имя, поэтому +0 к счётчику). Составной FK `fk_documents_current_version_composite (current_version_id, id) → document_versions(id, document_id)` (04_fixes) закрывает деф. 4 REPORT.md: `current_version_id` версии другого документа недоступен. Индекс `uq_version_id_document` переиспользуется, новых индексов нет — итого индексов в `public`: **58**.

### 2.3. Применение

```text
Supabase Dashboard → SQL Editor:
1) выполнить architecture/01_schema.sql
2) выполнить architecture/02_versioning.sql (демо — проект SIRIUS, один раз)
3) выполнить architecture/03_fixes.sql (целостность версий/вариантов, деф. 2/5/6 REPORT.md)
4) выполнить architecture/04_fixes.sql (сост. FK current_version_id, триггеры целей, view LATERAL — деф. 2/3/4/9 REPORT.md)
```

Требования: PostgreSQL 15+ (`NULLS NOT DISTINCT`, `security_invoker`), расширение `vector`, схема `auth` (Supabase). В обычном PostgreSQL до запуска создать заглушку `auth.jwt()`.

---

## 3. Обоснование решений

| Решение | Почему так | Источник |
|---|---|---|
| **`jsonb` для ТЭП, без нормализации** | Поля бывают массивами (`[17,17,25]`), объектами (`{"подъезд_1":2}`) и меняются от объекта к объекту; добавление поля не требует миграции. | CONTEXT.md п.6.2 |
| **`tec_field_catalog` как справочник кодов** | Значения остаются в `jsonb`, но список полей зафиксирован перечнем ТЭП, чтобы LLM не выдумывала новые поля; `norm_ref` хранит обоснование. | done_work.md §4, инвариант «не выдумывай поля» |
| **`parent_version_id` + снапшоты, а не только `valid_from/valid_to`** | Цепочка версий выражает происхождение (линейная история: v4.parent=v3). Отката нет — новая версия просто добавляется и становится актуальной, история не переписывается. `valid_from/valid_to` оставлены для запросов «на дату». | CONTEXT.md п.6.3/6.4 |
| **Полный снапшот полей на каждую версию** | Ответ «что было в v1» не требует проигрывания дельт; объём при ~90 полях и десятках версий — единицы МБ. Дельты хранятся отдельно в аудите. | CONTEXT.md п.6.3 |
| **Стилобат — `stilobate_id` в `buildings`, без отдельной таблицы** | Стилобат — такой же пространственный ОКС (площадь, этажность, объём), его атрибуты нужны в ТЭП; отдельная таблица дублировала бы поля и усложняла связи. Этап ссылается на ту же строку, триггеры обеспечивают «один стилобат = один этап». | CONTEXT.md п.6.1 |
| **Варианты LLM — отдельная таблица `tec_field_variants`, а не jsonb-массив** | На каждый вариант нужны свои `confidence`, модель, страница, фрагмент и флаг выбора; отдельные строки индексируются, аудируются и позволяют ровно один `is_selected` (partial unique). Массив в `field_data` смешал бы «значение-массив» (`[17,17,25]`) и «варианты значения». | CONTEXT.md §5, п.6.2 |
| **`documents` + `document_versions`** | Требование `UNIQUE(document_id, version_number)` предполагает карточку документа; она же хранит шифр/раздел и `current_version_id`, а версии остаются неизменяемыми выпусками. | CONTEXT.md п.6.4 |
| **Денормализация `project_id/building_id/stage_id` в версиях и полях** | RAG-фильтры «объект X за 2026 год» и RLS не должны джойнить всю цепочку; целостность поддерживается триггерами и FK. | CONTEXT.md §2, п.6.4 |
| **`embedding` в `tec_fields` + HNSW** | Векторизуем извлечённые поля, а не страницы; гибридный поиск — btree-фильтры + вектор. | done_work.md §2 |
| **RLS по `owner_org`** | Доступ к проекту и всем дочерним сущностям наследуется от `projects`; публичные проекты читаются всеми. | done_work.md §2 |

---

## 4. Примеры JSON `tec_fields.field_data`

Значения демонстрационные; структура и коды полей — из `done_work.md` §4. Реальные UUID опущены, вместо них — имена для читаемости.

### 4.1. ЖК «Сириус», 3 секции на стилобате

```json
{
  "project": {"code": "SIRIUS", "name": "ЖК «Сириус»", "oks_type": "nonlinear", "fno_group_code": "01.02"},
  "stages": [{"name": "Этап 1", "stilobate": "Стилобат, 3 эт."}],
  "buildings": [
    {"name": "Стилобат", "kind": "stilobate", "floors_count": 3},
    {"name": "Секция 1", "kind": "section", "stilobate": "Стилобат", "floors_count": 17},
    {"name": "Секция 2", "kind": "section", "stilobate": "Стилобат", "floors_count": 17},
    {"name": "Секция 3", "kind": "section", "stilobate": "Стилобат", "floors_count": 25}
  ],
  "tec_fields": [
    {"document_version": "SIRIUS-АР v3", "target": "Стилобат", "field_code": "sections_count",
     "field_data": {"value": 3, "unit": "шт."}, "confidence": 0.96, "extraction_method": "xml_parser", "needs_review": false},

    {"document_version": "SIRIUS-АР v3", "target": "Этап 1", "field_code": "floors_count",
     "field_data": {"values": [17, 17, 25], "unit": "эт.",
                    "by_section": {"Секция 1": 17, "Секция 2": 17, "Секция 3": 25},
                    "underground": 2},
     "confidence": 0.87, "extraction_method": "llm", "needs_review": false},

    {"document_version": "SIRIUS-АР v3", "target": "Секция 1", "field_code": "total_area",
     "field_data": {"value": 41250.80, "unit": "м²"}, "confidence": 0.93, "extraction_method": "llm", "needs_review": false},

    {"document_version": "SIRIUS-АР v3", "target": "Секция 1", "field_code": "residential_area_without_balcony",
     "field_data": {"value": 41080.40, "unit": "м²"}, "confidence": 0.91, "extraction_method": "llm", "needs_review": false},

    {"document_version": "SIRIUS-АР v3", "target": "Секция 1", "field_code": "residential_area_with_balcony",
     "field_data": {"value": 41800.00, "unit": "м²"}, "confidence": 0.88, "extraction_method": "llm", "needs_review": false},

    {"document_version": "SIRIUS-АР v3", "target": "Этап 1", "field_code": "ito_systems",
     "field_data": {"lifts_by_entrance": {"подъезд_1": 2, "подъезд_2": 2, "подъезд_3": 3},
                    "lifts_by_type": {"пассажирский": 6, "грузовой": 1},
                    "escalators": 0, "disabled_lifts": 1},
     "confidence": 0.84, "extraction_method": "llm", "needs_review": true, "review_status": "pending"}
  ]
}
```

### 4.2. Автодорога М-7, участок 5

```json
{
  "project": {"code": "M7-U5", "name": "М-7 «Волга», участок 5", "oks_type": "linear", "fno_group_code": "04.01"},
  "buildings": [{"name": "Участок 5", "kind": "linear"}],
  "tec_fields": [
    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "length_km",
     "field_data": {"value": 12.4, "unit": "км"}, "confidence": 0.97, "extraction_method": "xml_parser"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "section_length_m",
     "field_data": {"value": 12400, "unit": "м"}, "confidence": 0.97, "extraction_method": "xml_parser"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "category_class",
     "field_data": {"value": "I-Б"}, "confidence": 0.92, "extraction_method": "llm"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "design_capacity",
     "field_data": {"lanes": 6, "capacity_veh_per_day": 60000, "unit": "авт./сут"},
     "confidence": 0.89, "extraction_method": "llm"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "throughput",
     "field_data": {"value": 60000, "unit": "авт./сут"}, "confidence": 0.86, "extraction_method": "llm"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "traffic_intensity",
     "field_data": {"value": 48000, "unit": "авт./сут", "year": 2026}, "confidence": 0.81, "extraction_method": "llm"},

    {"document_version": "M7-U5-ППО v2", "target": "Участок 5", "field_code": "other_indicators",
     "field_data": {"road_pavement": "асфальтобетон, ЩМА-20", "lanes_total": 6, "note": "тип покрытия — в «Иные показатели» (ПП 87)"},
     "confidence": 0.78, "extraction_method": "llm", "needs_review": true}
  ]
}
```

> «Полосность» и «тип покрытия» не являются отдельными полями перечня `done_work.md` §4.4 — они хранятся внутри `design_capacity` и «Иные показатели» (`other_indicators`), чтобы не выдумывать новые поля.

### 4.3. Завод по производству фильтров

```json
{
  "project": {"code": "FILTER-PLANT", "name": "Завод по производству фильтров", "oks_type": "nonlinear", "fno_group_code": "11.05"},
  "buildings": [
    {"name": "Главный корпус", "kind": "building"},
    {"name": "Склад готовой продукции", "kind": "building"}
  ],
  "tec_fields": [
    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "enterprise_capacity",
     "field_data": {"value": 12.0, "unit": "млн фильтров/год"}, "confidence": 0.94, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "annual_output_natural",
     "field_data": {"value": 12000000, "unit": "шт./год"}, "confidence": 0.93, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "annual_output_value",
     "field_data": {"value": 4800000000, "unit": "руб./год", "vat": "без НДС"}, "confidence": 0.88, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "specific_electricity_consumption",
     "field_data": {"value": 185, "unit": "кВт·ч/тыс. шт."}, "confidence": 0.82, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "specific_water_consumption",
     "field_data": {"value": 2.1, "unit": "м³/тыс. шт."}, "confidence": 0.80, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "land_area_ha",
     "field_data": {"value": 6.2, "unit": "га"}, "confidence": 0.95, "extraction_method": "xml_parser"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "build_coefficient",
     "field_data": {"value": 0.42, "unit": "доли"}, "confidence": 0.90, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "employees_count",
     "field_data": {"value": 420, "unit": "чел.", "by_shift": {"1": 260, "2": 160}}, "confidence": 0.91, "extraction_method": "llm"},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "profitability",
     "field_data": {"value": 18.0, "unit": "%"}, "confidence": 0.74, "extraction_method": "llm", "needs_review": true},

    {"document_version": "FILTER-ПЗ v1", "target": "Главный корпус", "field_code": "payback_period",
     "field_data": {"value": 6.5, "unit": "лет"}, "confidence": 0.76, "extraction_method": "llm"}
  ]
}
```

### 4.4. Варианты одного поля от LLM (`tec_field_variants`)

```json
{
  "tec_field": {"field_code": "total_area", "selected_field_data": {"value": 41250.80, "unit": "м²"},
                "confidence": 0.78, "needs_review": false},
  "variants": [
    {"variant_index": 1, "value": {"value": 41250.80, "unit": "м²"}, "confidence": 0.78,
     "model_name": "qwen2.5vl:32b", "source_page": 12, "source_fragment": "Общая площадь здания 41 250,8 м²",
     "is_selected": true},
    {"variant_index": 2, "value": {"value": 41800.00, "unit": "м²"}, "confidence": 0.61,
     "model_name": "qwen2.5vl:32b", "source_page": 13, "source_fragment": "с учётом балконов 41 800,0 м²",
     "is_selected": false},
    {"variant_index": 3, "value": {"value": 40500.00, "unit": "м²"}, "confidence": 0.42,
     "model_name": "qwen2.5:14b-instruct-q4_K_M", "source_page": 12, "source_fragment": "площадь 40 500 м²",
     "is_selected": false}
  ]
}
```

---

## 5. Версионность

### 5.1. Создание v1 → v2 → v3

`version_number` и `parent_version_id` не передаются — их ставит триггер:

```sql
insert into document_versions
  (document_id, project_id, building_id, stage_id, status, lifecycle_phase,
   change_reason, file_path, source_kind)
values
  (:doc, :project, :building, :stage, 'draft', 'design',
   'Первичная ПД', 'storage://sirius/AR/v1.pdf', 'pdf')
returning id;   -- v1, parent = null
```

Полный воспроизводимый пример (стилобат, 3 секции, 3 версии, поля, утверждение v2/v3) — в `02_versioning.sql`, блок 1. Проверка: `version_label` = `v1/v2/v3`, `parent_version_id` выстроен в цепочку, `documents.current_version_id` = v3, v2 = `superseded`.

### 5.2. Diff между версиями

Diff считается **on-the-fly** как параметризованный запрос между снапшотами двух версий — отдельная таблица не нужна. Функция `fn_diff_document_versions` в `02_versioning.sql` (блок 3):

- **Ключ сравнения**: `(field_code, building_id, stage_id, entrance_id)` — те же границы, что у unique-индекса `uq_tec_field_target` (NULL-цели соединяются через `is not distinct`).
- **Статусы**: `added` (только в новой версии), `removed` (только в старей), `changed` (разное `field_data`), `same` (нет изменений).
- **Результат**: пары значений (`from_value`/`to_value` jsonb), `confidence` обеих версий, `field_name` из каталога.

```sql
select field_code, field_name, from_value, to_value, diff_status
  from fn_diff_document_versions('SIRIUS-АР', 1, 3)
 where diff_status <> 'same';
```

Прямолинейный SQL-эквивалент (без функции, с psql-переменными версий) — тот же FULL JOIN по ключу; в `02_versioning.sql` сохранён демо-запрос v1→v3. Где используется: мониторинг изменений между выпусками ПД, UI «что изменилось с прошлой версии», отчётность по экспертизе.

### 5.3. Актуальная версия (отката нет)

Механизм — триггер `trg_document_version_supersede` (AFTER INSERT на `document_versions`):

1. Любая новая версия (любого `status`) автоматически становится актуальной: `documents.current_version_id = new.id`.
2. Прежние версии со `status='approved'` получают `status='superseded'` и `valid_to = new.valid_from` (закрытый интервал «деятельности»).
3. История не переписывается и не откатывается: все версии хранятся, `parent_version_id` формирует линейную цепочку v1→v2→… .

Следствия:

- «Актуальные поля» — это view `v_tec_fields_current` (join по `current_version_id`, один индексный lookup).
- Возврат к старому значению = обычный выпуск **новой** версии со старым файлом/состоянием (черновик, экспертиза, утверждение) — без специальных функций и метки `restored_from`.
- `status` версии — метаданные жизненного цикла документа (`draft/on_expertise/approved/archive/superseded`), они не управляют актуальностью.

### 5.4. Снапшот vs только изменения

- **Снапшот каждой версии** (`tec_fields` на `document_version_id`) — выбран: детерминированный ответ «что было в версии», устойчивость к пропущенным дельтам.
- **Дельты** хранятся в `tec_field_history` (`old_data`, `new_data`, `changed_fields`) — для аудита и разбора правок.
- **Diff** между версиями — на лету (раздел 5.2); материализуется только для UI при необходимости.
- `valid_from/valid_to` — дополнение для запросов «на дату», не замена lineage.

---

## 6. Нестабильность LLM-экстракции

### 6.1. Несколько вариантов поля

- Варианты — **отдельные строки** `tec_field_variants` (не jsonb-массив): у каждого свой `confidence`, модель, страница, фрагмент, `is_selected`.
- В `tec_fields.field_data` — выбранное (каноническое) значение; `confidence` — уверенность выбранного.
- Ровно один выбранный вариант гарантирует partial unique index `uq_variant_selected` + триггер `trg_variant_select_single`.
- **Выбор автоматический (система автономна, оператора нет)**: пайплайн проставляет `is_selected = true` у варианта с `max(confidence)`; триггер `trg_variant_apply_selected` применяет его к `tec_fields` (`field_data`, `confidence`, `extraction_method`), событие пишется в `tec_field_history`. Значение `change_source='manual'` в enum оставлено для редкого ручного повторного выбора (аудит), типовых сценариев оператора не существует.

### 6.2. `needs_review` — маркер качества, не очередь человека

Правило по умолчанию: `confidence < 0.70` и `review_status='pending'` → `needs_review = true` (триггер `trg_tec_fields_defaults`).

Операторской очереди нет: флаг использует **машинный** контур качества:
1. Мониторинг/метрики: доля `needs_review` по проекту и по полям — сигнал качества моделей и промптов (индекс `idx_tec_fields_needs_review`, `idx_tec_fields_review_queue`).
2. Повторная экстракция: пайплайн перезапускает извлечение с другими методиками (LLM/VLM/OCR) или на уточнённом фрагменте; результат — новые варианты + новый INSERT/UPDATE поля; выбор идёт по max confidence (п. 6.1).
3. `review_status` (`pending/accepted/rejected/edited`) ведётся системой: `edited` проставляет `trg_variant_apply_selected`; `accepted` — при повторной экстракции с подтверждённым совпадением источников.
4. Все изменения автоматически попадают в `tec_field_history` (кто, когда, что, источник).

### 6.3. Аудит правок

`tec_field_history` (append-only): `operation` (`insert/update/delete/review/select_variant`), `old_data/new_data`, `changed_fields`, `actor_id`, `actor_type` (`user/llm/system/import`), `change_source` (`llm/manual/ocr/xml_parser/vlm/import/system`), `changed_at`, `comment`.

Пример журнала:

```json
[
  {"operation": "insert", "change_source": "llm", "actor_type": "llm",
   "field_code": "total_area", "old_data": null,
   "new_data": {"field_data": {"value": 41250.8, "unit": "м²"}, "confidence": 0.72},
   "changed_at": "2026-11-16T10:00:00Z"},

  {"operation": "update", "change_source": "llm", "actor_type": "llm",
   "field_code": "total_area",
   "old_data": {"field_data": {"value": 41250.8}, "confidence": 0.72},
   "new_data": {"field_data": {"value": 41380.1}, "confidence": 0.95},
   "changed_fields": ["field_data", "confidence", "source_page"],
   "comment": "Ре-экстракция: уточнение по листам 12-13"},

  {"operation": "select_variant", "change_source": "system", "actor_type": "system",
   "field_code": "ito_systems",
   "new_data": {"lifts": 3, "lifts_by_type": {"пассажирский": 2, "грузовой": 1}},
   "comment": "Автовыбор варианта max(confidence)=0.84 по итогам повторной экстракции"}
]
```

---

## 7. Сценарий RAG: инспектор на объекте

Целевой сценарий: инспектор на стройке спрашивает «ЖК Сириус, 4-й этаж, крыло 5 (Секция 5): **должна ли здесь быть дверь?**». Система находит ответ по всей ПД проекта и отвечает **со ссылкой на источник** (документ, версия, лист/строка).

Ниже — целевой пайплайн чтения **сверх** готового ETL/классификации ФНО (те не перепроектируются). Новые таблицы не нужны — всё закрывается существующей схемой.

### 7.1. Шаги

```text
вопрос (голос/текст)
   │
   ▼
[1] LLM-структурирование (Qwen2.5-7B, structured output)
   │   → {"project_code": "SIRIUS", "building_code": "S5",
   │      "floor": 4, "subject": "door", "question_type": "presence"}
   │   «крыло 5» маппится на buildings.code/kind по каталогу проекта (S5)
   ▼
[2] Детерминированная отсечка (btree/GIN, без вектора)
   │   projects(code) → buildings(code/kind=section/stilobate) →
   │   documents(project_id, building_id, section_code, current_version_id)
   │   tec_fields по (document_version_id, building_id) +
   │   GIN по attributes jsonb: 'door' → коды полей каталога
   │   (it/итоговые системы, other_indicators, ПМ)
   ▼
[3] Гибридный поиск (только для кандидатов из [2])
   │   HNSW по tec_fields.embedding (BGE-M3, done_work.md §2):
   │   embedding(query) =>> embedding LIMIT k ORDER BY rank
   │   + чанки чертежей (PDF/DWG) в Qdrant:
   │   метаданные якоря = {document_code, version_number,
   │   section_code, building_code, floor (attributes.floor/bbox)}
   ▼
[4] Генерация ответа (QLL/LLM)
       «Да, по АР v3 (SIRIUS-АР, лист 14), в т. 4 секции 5 предусмотрено
        межквартирное ограждение Д-4 (материал — дерево, по КР v3).
        Источник: storage://sirius/AR/v3.pdf, p.14, bbox [..].»
```

### 7.2. Где что берётся из схемы

| Штрих вопроса | Механизм | Таблицы/индексы |
|---|---|---|
| «ЖК Сириус» | `code`/`name` проекта | `projects.code` (UQ), `idx_projects_*` |
| «крыло 5» / «секция 5» | `code`/`kind='section'` + `stilobate_id` | `buildings` UQ `(project_id, code)`, `idx_buildings_stilobate` |
| «4-й этаж» | `entrances.floors_count`, `attributes.floor`/`attributes.bbox` у полей и чанков | `entrances`, GIN `idx_buildings_attributes_gin`, GIN `field_data` |
| «должна ли быть» (присутствие) | коды полей каталога (итоговые системы/ограждения) + `field_data @>` | `tec_field_catalog`, `idx_tec_fields_data_gin`, `idx_tec_fields_code` |
| «весь проект» | все документы проекта через `current_version_id` (актуальные версии) | `documents`, `v_tec_fields_current` |
| точность ответа | версия + страница + bbox у поля | `tec_fields.source_page/source_fragment/source_bbox` |
| уверенность | `confidence`, `needs_review`, варианты у поля | `tec_field_variants` |

### 7.3. Гарантии ответа

1. **Актуальность** — отсечка идёт только по `current_version_id` (трёхзначная автоактуализация, §5.3); устаревшие версии в ответ не попадают (по запросу — через `fn_diff_document_versions`).
2. **Приводимость** — у каждого кандидата в ответе есть `document_code` + `version_number` + `source_page`/`source_bbox`; генерация отвечает только по найденным кандидатам (запрет «доверия» модели).
3. **Качество** — кандидаты с `needs_review=true` и низкой `confidence` помечаются в ответе («значение не подтверждено, variants: …»); при отсутствии поля — честное «в ПД не найдено», а не выдумывание.

---

## 8. Draw.io

- Файл: `architecture/er_model.drawio` (20.6 КБ, XML валиден, 2 листа).
- Лист 1 «Иерархия + версии»: `projects`, `buildings` (+стилобат), `stages`, `entrances`, `documents`, `document_versions`; связи 1:N, self-FK, стилобат → этап, цепочка версий.
- Лист 2 «Поля ТЭП + аудит»: `tec_field_catalog`, `tec_fields`, `tec_field_variants`, `tec_field_history`, контекст `document_versions`/`buildings`/`entrances`; блок «Почему так».
- Файл: `architecture/er_full.drawio` — **полная схема**: все 10 таблиц + view, все поля (бейджи PK/FK/UQ), все связи с кардинальностью, автопетли (parent/stilobate/parent_version), легенда.
- Файл: `architecture/er_full_v3.drawio` — **актуальная ER v3** по живому PostgreSQL: 11 таблиц + view (вкл. `rag_chunks`), кластеры, легенда; генератор `generate_er_v3.py`.
- Файл: `architecture/deployment_components.drawio` — размещение компонентов и поток данных (2 листа); генератор `generate_deployment.py`.
- Открыть: https://app.diagrams.net (File → Open) или расширение Draw.io Integration в VS Code.
- Пересборка: `py architecture/generate_er.py`; `py architecture/generate_er_full.py` (скрипты сами валидируют XML, уникальность id и ссылочность рёбер).

---

## 9. Проверка и ограничения

- SQL-синтаксис проверен парсером PostgreSQL (`pglast 8.8` / libpg_query): `01_schema.sql` — 130 инструкций, `02_versioning.sql` — 6; тела всех 12 PL/pgSQL-функций разобраны `parse_plpgsql` без ошибок.
- Живой прогон на PostgreSQL не выполнялся (Docker-демон в среде недоступен); перед продом применить на Supabase-ветке и проверить: создание версий, авто-`current_version_id`, срабатывание аудита, RLS под `authenticated`, HNSW-индекс.
- Особенности Supabase: `auth.jwt()` существует только там; `nulls not distinct` и `security_invoker` требуют PG15+; расширение `vector` включено.
- Демо-блок `02_versioning.sql` создаёт проект `SIRIUS` — при повторном запуске удалите его или поменяйте `code`.

---

## 10. Обновление 02.12.2026 — полное извлечение ТЭП

- **Миграция:** `architecture/05_tep_sections.sql` (идемпотентна).
- **Новые поля:**
  - `documents.section_code` — раздел ПД (1–12, 10.1).
  - `tec_fields.section_code`, `tec_fields.raw_name` — раздел и исходное название (для custom-кодов).
  - `rag_chunks.section_code` — группировка в стенде.
  - `tec_field_catalog.status` (О/У/Р/С), `oks_types text[]`, `pd_sections text[]`.
  - `tec_field_catalog.field_group` расширен значением `custom`.
  - `tec_fields.extraction_method` расширен `pdf_text` и `docling`.
- **Каталог:** 303 нормативных кода (93 старых + 210 новых) + custom-коды, извлечённые из ПД без потери.
- **Извлечение:** `etl/tep_extract.py` — текст + таблицы (координатная реконструкция), все 165 PDF; `etl/load_catalog.py` — синхронизация каталога; `etl/load_schema.py` — загрузка с `section_code/raw_name`.
- **Проверка:** `etl/verify_teps.py` → `agent/reports/tep_verification.md` (3/3 OK: каталог, версии, разделы).
- **ER v2:** `architecture/er_full_v2.drawio` (генератор `architecture/generate_er_v2.py`).
