# Правила разбора и нарезки проектной документации

Задаёт, как файлы ПД превращаются в RAG-чанки и ТЭП (задача 3 дорожной карты).
Все правила ниже — факт, проверено по коду 02.12.2026. Если код и этот файл
расходятся — правится код либо файл, довести до совпадения при ближайшей правке.

## 1. Гранулярность чанка

| Уровень | Правило | Где |
|---|---|---|
| Страница | markdown-страница начинается с `## Страница N` (N = физический номер PyMuPDF, `doc[pno-1]`) | `etl/pdf_etl.py` |
| Мини-страница | < 25 символов без пробелов — не чанк (пропускается) | `etl/rag_build.py:90` |
| Мерж соседних | короткие страницы склеиваются, пока суммарная длина < **1800** симв. без пробелов | `etl/rag_build.py:92` |
| Большая страница | ≥ 1200 симв. без пробелов — сразу одиночный чанк (не ждут мерж) | `etl/rag_build.py:101` |
| Страница-рисунок | > 8000 симв. (docling-таблицы) — обрезка до **4000** + маркер `…[графика: см. VLM-описание]` | `etl/rag_build.py:85-88` |
| Эмбеддинг | в модель — первые **1200** симв. чанка (против 413 на длинных), в БД — полный текст | `etl/rag_build.py:224` |

Итог: типовой чанк = 1 страница (± склейка коротких), 1200–4000 символов.

### 1.1. Раздел ПД страницы

| Правило | Где |
|---|---|
| Раздел берётся из пути/имени файла (`Раздел 5`, `ИОС1.1`, `ТБЭ`); папки 10/11/12/13 → коды 10.1/10/11/12 | `etl/section_classify.py` |
| Если путь не дал код — по заголовку первых 500 символов страницы (`page`) | `etl/section_classify.py` |
| Не определили — `section_code=NULL`, `section_status='unclassified'`; смешанный чанк — `'mixed'` | `etl/rag_build.py` |
| Пометки пишутся в `rag_chunks.section_code/section_status/section_source` и постранично в `page_sections` | `etl/rag_build.py`, `architecture/06_page_sections.sql` |

## 2. Якорь «фрагмент → документ + версия + лист + bbox»

Каждый чанк/ТЭП несёт полный якорь:

| Элемент | PDF | XML |
|---|---|---|
| Документ | `doc_key` — относительный путь от корня (`Documents/<проект>/...pdf`) | как PDF |
| Версия | 1 версия на файл (v1), `document_versions.file_path` = `doc_key` | как PDF |
| Страница | `rag_chunks.page` → `tec_fields.source_page`; PDF-якорь в UI: `#pageN` | нет (текст целиком) |
| Лист | `field_value.sheet` / `field_data.sheet` — regex «Лист N/M», «Л.N», «лист N из M» из штампа (`etl/pdf_tep.py:_sheet_from_text`) | нет |
| Место | `field_value.bbox` → `tec_fields.source_bbox` — PyMuPDF `page.search_for(значение)`, первым вхождением | нет (UI: окно вокруг TEI-блока ±3 записи) |

Правила:
- bbox вычисляется в `etl/pdf_tep.py:attach_bbox` при backfill/перезаливке;
  PDF открывается лениво (один раз на документ). Нет текстового слоя — bbox = null
  (значение пришло из OCR/текста, но место на растре не локализуемо — честно).
- Под-ТЭПы (кадастровые номера): свой bbox в `items[].bbox`.
- Идемпотентность: id чанка `sha1(doc_key#pdft#field_code)` — backfill перезаписывает
  `field_value`/`chunk_text`, embedding не трогает.
- XML: якорь «фрагмент» = окно вокруг TEI-записи показателя (`ui/dashboard_server.py:
  /file?...&search=`), значения вне TEI (кадастр) — окно ±250 символов.

## 3. Что делать с таблицами

| Ситуация | Действие | Фиксация |
|---|---|---|
| Таблицы на страницах с текстовым/векторным слоем | PyMuPDF `find_tables()` → rows + markdown, инлайнится в markdown страницы | `etl/pdf_etl.py` |
| `find_tables` зависает/крэшит (NATIVE_CRASH `0xC0000005`, 4 файла) | subprocess-изоляция + повтор **без таблиц** (`enable_tables=False`), результат `tables_disabled=true` + error в manifest | `etl/pdf_etl.py`, env `PD_PDF_TIMEOUT`, `PD_PDF_TABLES=0` |
| Таблицы на **сканах** | **теряются** (OCR даёт flat-текст; Docling не установлен — Python 3.14, нет torch-wheels) | **Решение зафиксировано**: при переезде на совместимый venv (Py ≤ 3.12) включить Docling для табличных страниц; планlens (`read_document` with_locations) как второй источник bbox-таблиц |
| Таблицы из XML (РНС/ЭПД) | парсятся структурно `etl/xml_etl.py`, каждый показатель = отдельный чанк `tep_field` | `etl/xml_etl.py` |

Известные проблемные PDF (задокументированы): `11_...ОДИ.pdf`, `Обследование
759-ТО.ТЗК`, `ЖС-122-2025-П-ПЗ.2.pdf`, `ЖС-122-2025-П-ТХ В3.pdf` — 0 таблиц
(рэтри notables), текст+картинки получены; `Приказ об утверждении ... стр.7.pdf`
(путь 279 символов, MAX_PATH) — фикс `\??-префикс`.

## 4. Скан (без текстового слоя)

1. `etl/ocr_etl.py` — только `pages[].textless` (есть слой — слой, без OCR).
2. Движок: **RapidOCR onnx (локально, без сети)**: детектор PP-OCRv6_det_small +
   распознаватель **PP-OCRv5 eslav mobile** (обязательно eslav — дефолтный rec не
   читает кириллицу). Рендер 200 dpi.
3. Считывается **только плоский текст** (no tables/схемы). Доля кириллицы < 10% →
   флаг `review` (скорее всего схема/мусор). 0 символов → `empty_render` (схема).
4. Кэш: `data/processed/etl_output/ocr/<doc_id>/page_N.ocr.json` — идемпотентно,
   повторный прогон = CACHED.
5. Уезжает в RAG-чанк страницы префиксом `[стр.N OCR] <текст>`
   (`etl/load_project.py:merge_ocr_into_chunks`) — иначе текст скана не находился бы.
6. ТЭП со скан-страниц: `etl/pdf_tep.py:_page_text` читает OCR-кэш, bbox = null
   (см. §2).

## 5. Изображения / схемы (VLM)

- Кандидаты: встроенные растровые изображения, min(ширина,высота) ≥ 1000 px
  (логотипы/штампы не идут). ~505 из 8435 xref сохранены.
- Модель: `VLM_MODEL_NAME` из config (текущая `hf.co/unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL`),
  API OpenAI-совместимый (`VLM_API_URL`). Даунскейл > 3.68 Mpx → LANCZOS JPEG q88
  (anti-loop + `repeat_penalty=1.2`). Кэш `etl_output/vlm/<doc_id>/*.vlm.json`,
  resumability (кэш с циклом пересчитывается).
- Результат — RU-описание чертежа для поиска (слой C), не замена текста.

## 6. Где хранится извлечённый текст

| Артефакт | Путь |
|---|---|
| markdown по страницам (`## Страница N`), таблицы, метаданные страниц, idempotency key | `data/processed/etl_output/pdf/results/<doc_id>.json` |
| manifest pdf (55+ файлов, `sha1(rel\|size\|mtime)`) | `data/processed/etl_output/pdf/manifest.json` |
| OCR-страницы | `data/processed/etl_output/ocr/<doc_id>/page_N.ocr.json`, `run_summary.json` |
| VLM-описания | `data/processed/etl_output/vlm/<doc_id>/<stem>.vlm.json` |
| Изображения-кандидаты VLM | `data/processed/etl_output/pdf/images/<doc_id>/` |
| **Каноничный текст для поиска** | БД `pdtest.public.rag_chunks` (chunk_text, field_value, embedding 1024d HNSW) |
| Структурные TЭП | `pdtest.public.tec_fields` (+ `source_page/source_bbox`) |

Порядок: `pdf_etl → ocr_etl → vlm_etl → pdf_tep(+backfill) → rag_build → load_schema/load_hierarchy`.
Повторный прогон идемпотентен (кэш по content-key; upsert по id/FK).

## 7. Полное извлечение ТЭП (02.12.2026)

1. **Сначала вид ОКС:** `etl/oks_type.py` (Н/П/Л по названию и заголовкам документов); сохраняется в `projects.oks_type` + `attributes.oks_kind`.
2. **Источник:** `rag_chunks.doc_type='pdf_page'` (текстовый слой + OCR + таблицы после `pdf_etl`), fallback — координаты слов PDF (`pymupdf`).
3. **Реконструкция строк:** markdown-таблицы (`|`), блоки «индекс → наименование → ед. изм. → значение», проза `name — value unit` / `name: value unit`, точечные regex (этажность, машино-места, квартиры).
4. **Маппинг в каталог:** точное название → подмножество токенов (`площадь застройки` ⊂ `площадь застройки подземной части`) → fuzzy 0.86. Не найдено → `custom_<sha1>`, строка каталога создаётся, показатель **не отбрасывается**.
5. **Сохранение:** `rag_chunks` (`section_code`, `field_value.section_code`, `raw_name`) → `tec_fields` (`section_code`, `raw_name`).
6. **Docling:** не требуется для этого корпуса — координатная реконструкция PyMuPDF покрывает текстовый слой и безрамочные таблицы; OCR уже выполнен. Опциональный бэкенд возможен (`extraction_method='docling'`).
