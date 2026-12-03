# Размещение компонентов (целевое и текущее)

Документ фиксирует, **где что запускается и хранится**. Сама схема БД — в
`ARCHITECTURE.md` и `01–04_*.sql`; здесь только размещение.

## 1. СУБД

| | Значение |
|---|---|
| Целевая СУБД | PostgreSQL **16** + `pgvector` (совместимо с Supabase PG15+) |
| Схема | `public` (таблицы `projects…tec_field_history`, `rag_chunks`, view `v_tec_fields_current`) |
| Dev сейчас | Docker-контейнер `pd-pg-test` (`pgvector/pg16`), host `localhost:55432`, БД `pdtest` |
| Prod (целевое) | управляемый PostgreSQL 16 / ветка Supabase; те же миграции `01→04` |
| Миграции | `01_schema.sql` → `02_versioning.sql` (демо, опц.) → `03_fixes.sql` → `04_fixes.sql` |
| `rag_chunks` | создаётся ETL (`etl/rag_build.py`), не входит в `01_schema.sql` |

Подключение — только через env (см. `.env.example`), без хардкода в коде:
`PD_DB_HOST`, `PD_DB_PORT`, `PD_DB_NAME`, `PD_DB_USER`, `PD_DB_PASSWORD`.

## 2. Файлы и данные (без S3 — решение совещания)

| Тип | Где лежит | Кто пишет |
|---|---|---|
| **Оригиналы ПД** | файловый сервер, `Documents/<проект>/…` | пользователь / загрузка |
| **Производные PDF** | `data/processed/etl_output/pdf/{results,images}` | `etl/pdf_etl.py` |
| **OCR** | `data/processed/etl_output/ocr/<doc_id>/page_N.ocr.json` | `etl/ocr_etl.py` |
| **VLM-описания** | `data/processed/etl_output/vlm/<doc_id>/` | `etl/vlm_etl.py` |
| **Извлечённые данные** | PostgreSQL: `rag_chunks` + целевая схема | ETL / `load_schema.py` |
| **Кэш/идемпотентность** | `data/processed/etl_output/pdf/manifest.json` (sha1 rel\|size\|mtime) | `pdf_etl` |
| **Временные** | `data/processed/` (можно чистить) | ETL |

В БД файлы не хранятся — только пути (`documents`, `document_versions.file_path`).

## 3. Компоненты выполнения

| Компонент | Где | Порт/запуск |
|---|---|---|
| ETL-пайплайн | тот же хост, что и БД (dev) | `python -m etl.load_project <folder>` |
| Embeddings | сервис BGE-M3 (`PD_EMBED_API`) | HTTP |
| UI-дашборд | `ui/dashboard_server.py` | `http://127.0.0.1:8765` |
| A/B-стенд (опц.) | `stage/bench/server.py` | `:8790` |
| Docling (опц.) | тот же ETL-хост | включается при установленном пакете; на Python 3.14 недоступен |

## 4. Бэкап и эксплуатация

- БД: `pg_dump` ежедневно; хранить 7–30 дней.
- Оригиналы `Documents/` — отдельный бэкап (файловое хранилище).
- `rag_chunks` и целевая схема восстановимы из оригиналов прогоном ETL; оригиналы — нет.
- Секреты — только в env/секрет-хранилище, не в репозитории.

## 5. Текущее состояние

- Работает: Docker `pd-pg-test` + `pdtest` (7044 `rag_chunks`; целевая схема: 4 проекта,
  162 документа/версии, 220 `tec_fields`, 4 строения, 4 этапа).
- Развёртывание на живой Supabase/PG ещё **не выполнялось** (только Docker) — это
  следующий шаг; миграции и env к нему готовы.
