# Правила хранения оригиналов, производных, извлечённых и временных файлов

Задаёт, где лежит что, как дедуплицируется, что чистится и как бэкапится
(задача 4 дорожной карты). Проверено по коду 02.12.2026, расхождения исправлять.

## 1. Типы артефактов

| Тип | Что | Где | Владелец |
|---|---|---|---|
| **Оригинал** | исходные файлы ПД (PDF/XML/картины) из папок заказчика | `Documents/<проект>/` | пользователь; ETL читает только (never write) |
| **Производные** | результаты ETL: pdf results + manifest, OCR-кэш, VLM-кэш, VLM-картинки | `data/processed/etl_output/{pdf,ocr,vlm}/` | ETL (пересоздаётся) |
| **Извлечённые** | данные, которыми живёт поиск: `rag_chunks` (8485), `tec_fields` (1430), целевая схема | **БД** `pdtest` (Docker `pd-pg-test`, localhost:55432) | ETL (upsert), UI читает |
| **Временные** | scratch: `tmp_*.py`, `tmp_*/`, `stage/bench/out/`, `graphify-out/`, `__pycache__`, `.pytest_cache` | рабочие папки | кто создал; удаляется |
| **Станд/демо** | A/B-стенд планlens, демо VLM/HNSW, отчёты | `stage/bench/`, `stage/planlens/`, `data/processed/{vlm_demo,embed_demo,pgvector_demo}` | фиксированные артефакты (не чистить без надобности) |

**S3 отклонён** (решение): оригиналы и производные — локальный FS (файловый сервер);
в БД хранится только `file_path`, путь = `doc_key`. Тот же layout-договор сохраняется
при переносе на prod-сервер.

## 2. Идентификаторы и идемпотентность

| Артефакт | Ключ | Правило |
|---|---|---|
| PDF-результат | `doc_id = sha1(rel_path\|size\|mtime)` | `manifest.json` (атомарно, после каждого файла): совпал ключ → берём из кэша (не перечитываем PDF) |
| OCR-страница | `<doc_id>/page_N.ocr.json` | есть валидный файл (и `text` и `empty_render` — допустимые) → CACHED, не пересчитываем |
| VLM-картинка | `<doc_id>/<stem>.vlm.json` | есть и `repetition_loop != true` → CACHED (циклический кэш пересчитывается) |
| RAG-чанк | `sha1(doc_key#pdf#N)` (страница), `sha1(doc_key#pdft#field_code)` (ТЭП), `sha1(rel#tep#code#text)` (XML-ТЭП) | upsert `on conflict (id) do update`; backfill ТЭП пишет field_value/chunk_text, **не трогает embedding** |
| Документ/версия в схеме | `documents(project_id, code)`, версия v1 на файл | upsert; файл не менялся — версия не создаётся |
| tec_field | `tec_fields(document_version_id, field_code, building_id, entrance_id)` | upsert, `source_page/source_bbox` перезаписываются |

**Запрет:** ETL не пишет в `Documents/`. Дашборд-загрузчик (`/api/upload`) копирует
папку в `Documents/`, всё остальное — только кэши/БД. Очистка `data/processed`
безопасна (всё пересотавится); БД — единственный источник правды для поиска.

## 3. Retention / очистка

| Категория | Правило |
|---|---|
| `data/processed` (производные) | **можно удалить полностью** — идемпотентный ETL пересотает (OCR-прогон ~1.5 ч — единственная дорогая операция, для ускорения можно сохранить кэш) |
| `Documents/` | не чистить; новые версии документов — новым файлом (дедуп по rel_path), старые версии остаются для истории |
| tmp/scratch | удалять после шага (`tmp_*.py` в корне) |
| `graphify-out/` | перестраиваемый артефакт; можно удалять |
| БД | не чистить «руками»; очистка — только через `delete from rag_chunks where project=...` + повторный `rag_build` |

## 4. Бэкап

| Что | Как | Когда |
|---|---|---|
| БД `pdtest` | `pg_dump -Fc` (или plain SQL): `docker exec -i pd-pg-test pg_dump -U pd -d pdtest -f /tmp/pdtest.dump` → выгрузить из контейнера | перед изменениями схемы, еженедельно в prod-режиме |
| Оригиналы `Documents/` | копия папки на отдельный диск/файловый сервер (сейчас — не бэкапится, **риск**) | после каждой новой загрузки проекта |
| Производные | не бэкапятся (восстанавливаются из оригиналов) | — |

Восстановление `pdtest`: bootstrap `tests/db/run_all.ps1 -Recreate` +
`etl/rag_build.py` + `etl/load_schema.py` + `etl/load_hierarchy.py` +
`etl/pdf_tep_backfill.py` (в этом порядке).

## 5. Аудит

`python -m etl.storage_audit` — отчёт: объём/число файлов по категориям
(Documents/ vs data/processed/), «сироты» — файлы в кэше без записи в
`manifest.json`/БД и записи в `rag_chunks` без документа на диске, расхождение
`manifest ↔ результаты`. Не блокирующая проверка, печатает расхождения.
Скрипт: `etl/storage_audit.py`.
