# ETL-Pipeline Design (шаг 2.1)

## 0. Архитектура пайплайна

```
Documents/ ──► step0_scan ──► JSON inventory
                        │
                        ▼
           ┌── XML (.xml) ├──► xml_etl.py ──► extracted_fields jsonb ──┐
           │                                                            │
PDF (.pdf) │                                        ┌── merge.py ──► merged_document.json ──┐
  (.jpg)   │                                        │                                               │
           └── Docling (.md + images) ──► vlm_etl.py  │                                               │
                                                      ▼                                               ▼
                                           chunking.py                                              │
                                              │                                                │
                                              ▼                                                ▼
                                       chunked_chunks.json                                      embedding_etl.py
                                              │                                                │
                                              ▼                                                ▼
                                         qdrant_upsert.py ◄──────────────────────────────────────┘
                                              │
                                              ▼
                                        Qdrant (HNSW) + PostgreSQL (pgvector)
```

### Этапы ETL-пайплайна:
| № | Модуль           | Вход                          | Выход                         | Примечание          |
|---|------------------|-------------------------------|------------------------------|---------------------|
| 0 | scan             | Documents/                    | inventory JSON               | уже сделано         |
| 1 | xml_etl          | .xml файлы                   | extracted_fields jsonb       | **создам сейчас**   |
| 2 | pdf_etl          | .pdf файлы                   | markdown + tables + images   | PyMuPDF (Docling опц.) |
| 3 | vlm_etl          | extracted images              | image descriptions           | SGLang + Qwen2.5-VL|
| 4 | merge            | md + jsonb + descript         | merged_document.json         | слияние источников   |
| 5 | chunking         | merged documents             | chunked_chunks               | по заголовкам/табл.|
| 6 | embedding        | chunks                       | vectors → pgvector/Qdrant   | BGE-M3             |

### pdf_etl — решения (шаг 2.2, 23.11.2026)

- **Движок: PyMuPDF (`pymupdf`)** — Docling в окружении не установлен и не ставится (тяжёлый, не нужен для текст. слоя). Docling оставлен опционным колом `_try_docling()`: включается автоматически при `import docling`.
- **Контракт результата** (совместим с `merge.py`/`pipeline.py`): `source_file, idempotency_key, page_count, has_text_layer, pages_with_text, textless_pages, markdown, tables[{page,row_count,col_count,rows,markdown}], images[{page,index,xref,width,height,fmt,path,saved}], saved_images, pages[{page,chars,tables,images,textless}], processing_mode, engine, status, errors`.
- **Markdown = РAG-исходник для чанкера**: заголовок `# <file>` → постранично H2 `## Страница N` (чанкер `chunking._chunk_markdown_by_headings` режет по H2 → 1 страница ≈ 1 чанк); таблицы инлайнятся `to_markdown()`; страницы без текста помечаются `[страница без текстового слоя ... кандидат на VLM]`.
- **Таблицы**: `page.find_tables()` → `rows` (list[list[str]]) + `to_markdown()`; ячейки нормализуются в str.
- **Изображения**: дедуп по `xref` (одна картинка в PDF может иметь N ссылок); сохраняются на диск только кандидаты VLM с `min(width,height) >= PDF_VLM_MIN_IMAGE_SIDE=1000` в `data/processed/etl_output/pdf/images/<doc_id>/` (в корпусе: ~500 из 8435 уникальных). Логотипы/штампы — только метаданные в jsonb.
- **Windows MAX_PATH (260)**: в Documents/ есть путь 279 символов. Функции `_pdf_exists`/`_pdf_stat`/`_open_pdf` используют `\\?\`-префикс и `fz.open(stream=bytes)` (MuPDF читает fd лениво — передаём байты).
- **Изоляция нативного крэша MuPDF**: отдельные PDF вызывают `0xC0000005` (access violation) внутри `get_text`/`find_tables` — Python-исключение не ловится, падает интерпретатор. Каждый PDF гонится в отдельный subprocess (`etl.pdf_etl._cli_extract_single`); крэш контейнируется, файл получает `status=error`, batch продолжается. Пример: `11_77-314-25-П-ОДИ.pdf` (стр. 3).
- **Кэш/idempotency**: `idempotency_key = sha1(rel_path|size|mtime)[:12]`; `manifest.json` пишется атомарно после каждого файла (прерывание не теряет прогресс); повторный прогон с неизменёнными файлами не переизвлекает.
- **Выходные артефакты**: `data/processed/etl_output/pdf/{manifest.json, results/<doc_id>.json, images/<doc_id>/*, run_report.json}`.

## Требования к модулям:
1. Каждый модуль — отдельный файл в etl/
2. Резиумейбаемость (resumable): проверяет наличие результата перед обработкой
3. Idempotentness через idempotency key
4. Логирование прогресса: "50/200 документов"
5. Type hints во всех функциях
6. docstring в начале файла
7. Конфигурация только из config.py/.env

## Файлы ETL-pipeline:
- etl/config.py — константы пайплайна (не путать с src/config.py!)
- etl/xml_etl.py — парсинг XML → extracted_fields
- etl/pdf_etl.py — Docling + извлечение изображений
- etl/vlm_etl.py — вызов Qwen2.5-VL для описания картинок
- etl/merge.py — слияние Markdown, JSON и дескрипторов
- etl/chunking.py — чанкинг по заголовкам и таблицам
- etl/embedding.py — векторизация через BGE-M3 → SGLang API
- etl/pipeline.py — оркестрация пайплайна (все шаги)
