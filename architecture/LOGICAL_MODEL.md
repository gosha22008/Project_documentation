# Логическая модель и словарь данных (задача 2)

**Дата среза:** 03.12.2026. Источник — живой PostgreSQL (`pd-pg-test`): 11 таблиц + 1 представление в `public`.
**Схемы:** ER-диаграмма — `architecture/er_full_v3.drawio`; поток и размещение — `architecture/deployment_components.drawio`.

## 1. Назначение модели

Одна БД хранит полный путь проектной документации: объект → строение/секция → этап → подъезд → документ → версия → показатели ТЭП → поисковые чанки. Значения ТЭП — `jsonb` (гибко), коды полей — справочник (LLM не выдумывает поля), история — версионная и аудируемая.

## 2. Логическая ER-модель

```mermaid
erDiagram
    projects      ||--o{ buildings        : "содержит"
    projects      ||--o{ stages           : "содержит"
    projects      ||--o{ documents        : "содержит"
    buildings     ||--o{ entrances        : "подъезды"
    buildings     ||--o{ buildings        : "parent/stilobate"
    stages        ||--o{ buildings        : "этап стилобата"
    documents     ||--o{ document_versions : "выпуски"
    document_versions ||--o{ document_versions : "parent (self)"
    document_versions ||--o{ tec_fields   : "снапшот полей"
    tec_field_catalog ||--o{ tec_fields   : "код поля"
    tec_fields    ||--o{ tec_field_variants : "варианты LLM"
    tec_fields    ||--o{ tec_field_history  : "аудит"
    projects      ||--o{ rag_chunks        : "поиск (логич.)"
```

Схема с полями и кардинальностями — `architecture/er_full_v3.drawio` (11 таблиц + view, бейджи PK/FK/UQ, легенда).

## 3. Кластеры и таблицы

| Кластер | Таблицы | Роль |
|---|---|---|
| Иерархия | `projects`, `buildings`, `stages`, `entrances` | физическая структура объекта и этапов |
| Документы | `documents`, `document_versions` | карточка раздела ПД и её выпуски v1…vN |
| ТЭП | `tec_field_catalog`, `tec_fields`, `tec_field_variants`, `tec_field_history` | справочник кодов, значения, варианты, аудит |
| RAG | `rag_chunks` | текст страниц/показателей + вектор для поиска |

## 4. Словарь данных (поля)

Обозначения: PK — первичный ключ, FK — внешний ключ, UQ — уникальное, ↑ — ссылка на эту же таблицу.

### 4.1. `projects` — проект

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| owner_org | text | | организация-владелец (основа RLS) |
| access_level | text | | уровень доступа (private/public) |
| name | text | | наименование объекта |
| code | text | UQ | код проекта (напр. SIRIUS) |
| oks_type | text | | вид ОКС: nonlinear/linear |
| fno_group_code | text | | группа ФНО |
| fno_classification | jsonb | | детальная классификация ФНО |
| lifecycle_phase | text | | фаза ЖЦ: design/expertise/construction |
| location | jsonb | | адрес/координаты |
| attributes | jsonb | | доп. атрибуты (в т.ч. `oks_kind`) |
| created_by | uuid | | автор |
| created_at / updated_at | timestamptz | | метки времени |

### 4.2. `buildings` — строение / секция / стилобат

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| project_id | uuid | FK→projects | проект |
| parent_building_id | uuid | FK↑ | секция в составе здания |
| stilobate_id | uuid | FK↑ | строение на стилобате |
| stage_id | uuid | FK→stages | этап (синхронизируется триггером) |
| kind | text | | building/section/stilobate/linear |
| name | text | | наименование |
| code | text | UQ(project_id,code) | код строения |
| floors_count | int | | этажность |
| height_m | numeric | | высота, м |
| attributes | jsonb | | доп. атрибуты |
| created_at / updated_at | timestamptz | | метки времени |

### 4.3. `stages` — этап строительства

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| project_id | uuid | FK→projects | проект |
| stilobate_id | uuid | FK→buildings, UQ | стилобат ↔ этап (1:1) |
| name | text | | наименование этапа |
| stage_number | int | UQ(project_id,stage_number) | номер этапа |
| status | text | | статус |
| start_date / end_date | date | | сроки |
| attributes | jsonb | | доп. атрибуты |
| created_at / updated_at | timestamptz | | метки времени |

### 4.4. `entrances` — подъезд / помещение

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| building_id | uuid | FK→buildings | строение |
| entrance_number | int | UQ(building_id,entrance_number) | номер подъезда |
| name | text | | наименование |
| floors_count | int | | этажность подъезда |
| apartments_count | int | | квартир |
| lifts_count | int | | лифтов |
| attributes | jsonb | | доп. атрибуты |
| created_at / updated_at | timestamptz | | метки времени |

### 4.5. `documents` — карточка документа (раздел ПД)

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| project_id | uuid | FK→projects | проект |
| building_id | uuid | FK→buildings | строение/секция |
| stage_id | uuid | FK→stages | этап |
| code | text | UQ(project_id,code) | шифр документа |
| title | text | | название |
| doc_type | text | | тип документа |
| section_code | text | | раздел ПД (1–12, 10.1) |
| fno_group_code | text | | группа ФНО |
| current_version_id | uuid | FK→document_versions | актуальная версия (составной FK) |
| attributes | jsonb | | доп. атрибуты |
| created_at / updated_at | timestamptz | | метки времени |

### 4.6. `document_versions` — выпуски документа

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| document_id | uuid | FK→documents | документ |
| project_id / building_id / stage_id | uuid | FK | денормализация целей |
| version_number | int | UQ(document_id,version_number) | номер версии (триггер) |
| version_label | text | | метка v1/v2/v3 (generated) |
| parent_version_id | uuid | FK↑ | предыдущая версия (линейная история) |
| status | text | | draft/on_expertise/approved/superseded/archive |
| lifecycle_phase | text | | фаза ЖЦ |
| change_reason | text | | причина выпуска |
| file_path | text | | путь к оригиналу |
| file_hash / file_size / mime_type | text/bigint/text | | файл |
| source_kind | text | | pdf/xml |
| valid_from / valid_to | timestamptz | | интервал «деятельности» версии |
| created_by / created_at | uuid/timestamptz | | автор/дата |
| approved_at / approved_by | timestamptz/uuid | | утверждение |
| metadata | jsonb | | доп. данные |

### 4.7. `tec_field_catalog` — справочник кодов ТЭП

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| field_code | text | PK | код поля |
| field_name | text | | наименование показателя |
| field_group | text | | группа (basic/…/custom) |
| unit | text | | единица измерения |
| value_type | text | | число/строка/массив/объект |
| fno_groups | text[] | | группы ФНО |
| norm_ref | text | | нормативное обоснование |
| description | text | | пояснение |
| status | text | | О/У/Р/С (обязательный/уточняющий/…) |
| oks_types | text[] | | применимые виды ОКС |
| pd_sections | text[] | | разделы ПД |
| created_at | timestamptz | | дата |

### 4.8. `tec_fields` — значения ТЭП (снапшот на версию)

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| document_version_id | uuid | FK→document_versions | версия (снапшот) |
| project_id / building_id / stage_id / entrance_id | uuid | FK | цель в иерархии |
| field_code | text | FK→catalog | код поля |
| field_group / value_type / unit | text | | денормализация из каталога |
| field_data | jsonb | | значение/массив/объект |
| confidence | numeric | | уверенность извлечения |
| extraction_method | text | | llm/ocr/xml_parser/vlm/pdf_text/docling |
| source_page / source_fragment / source_bbox | int/text/jsonb | | ссылка на источник |
| needs_review / review_status | bool/text | | качество |
| reviewed_by / reviewed_at | uuid/timestamptz | | проверка |
| embedding | vector(1024) | | вектор BGE-M3 (HNSW) |
| extraction_run_id | uuid | | прогон извлечения |
| section_code | text | | раздел ПД |
| raw_name | text | | исходное название (для custom) |
| created_at / updated_at | timestamptz | | метки времени |

UQ: `(document_version_id, field_code, building_id, entrance_id)` NULLS NOT DISTINCT.

### 4.9. `tec_field_variants` — варианты значения от LLM

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | uuid | PK | идентификатор |
| tec_field_id | uuid | FK→tec_fields | поле |
| variant_index | smallint | UQ(tec_field_id,variant_index) | порядок варианта |
| value | jsonb | | значение варианта |
| confidence | numeric | | уверенность |
| extraction_method / model_name / prompt_version | text | | источник и модель |
| source_document_version_id | uuid | FK→document_versions | версия-источник |
| source_page / source_fragment / source_bbox | int/text/jsonb | | якорь |
| is_selected | bool | partial UQ (один) | выбранный вариант |
| created_at | timestamptz | | дата |

### 4.10. `tec_field_history` — журнал аудита (append-only)

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | bigserial | PK | идентификатор |
| tec_field_id | uuid | без FK | поле (журнал переживает удаление) |
| document_version_id | uuid | без FK | версия |
| project_id | uuid | | проект |
| field_code | text | | код |
| operation | text | | insert/update/delete/review/select_variant |
| old_data / new_data | jsonb | | было/стало |
| changed_fields | text[] | | изменённые поля |
| old_confidence / new_confidence | numeric | | уверенность до/после |
| actor_id / actor_type | uuid/text | | кто (user/llm/system) |
| change_source | text | | llm/manual/ocr/xml_parser/vlm/system |
| comment | text | | примечание |
| changed_at | timestamptz | | когда |

### 4.11. `rag_chunks` — поисковые чанки

| Поле | Тип | Ключ | Описание |
|---|---|---|---|
| id | text | PK | sha1-ключ (идемпотентность) |
| doc_key | text | | путь документа от корня |
| doc_type | text | | pdf_page/tep_field/xml_tep |
| project | text | | код проекта |
| page | int | | физическая страница PyMuPDF |
| pages | jsonb | | диапазон при склейке |
| field_code | text | | код ТЭП (для tep-чанков) |
| field_value | jsonb | | значение + sheet + bbox |
| chunk_text | text | | каноничный текст |
| embedding | vector(1024) | | вектор BGE-M3 (HNSW) |
| section_code / section_status / section_source | text | | раздел ПД |
| page_sections | jsonb | | постраничная разметка разделов |
| created_at | timestamptz | | дата |

### 4.12. `v_tec_fields_current` — представление

Поля актуальной версии каждого документа (`documents.current_version_id`), `security_invoker=true`. Используется RAG/UI для «что сейчас», не для записи.

## 5. Целостность и правила (реализованы триггерами)

- Нумерация версий и `parent_version_id` — `trg_document_version_number`; новая версия сразу становится `current_version_id` (`trg_document_version_supersede`).
- `confidence < 0.70` → `needs_review` (`trg_tec_fields_defaults`).
- Любое изменение значения пишется в `tec_field_history` (`trg_tec_fields_audit`, append-only).
- Один выбранный вариант на поле (`trg_variant_select_single` + partial UQ), автоприменение к `tec_fields` (`trg_variant_apply_selected`).
- Согласованность проект↔строение↔этап↔версия — составные FK и `trg_*_*_check` (03/04 fixes).
- Стилобат↔этап — `trg_buildings_sync_stage` / `trg_stage_backfill_buildings`.

## 6. Фактическое наполнение (срез 03.12.2026)

| Объект | Кол-во |
|---|---|
| projects | 4 |
| buildings / stages | 4 / 4 (entrances = 0) |
| documents / document_versions | 162 / 162 |
| tec_field_catalog | 1062 (303 нормативных + 759 custom) |
| tec_fields | 1430 |
| rag_chunks | 8485 |
