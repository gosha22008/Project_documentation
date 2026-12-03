# -*- coding: utf-8 -*-
"""pdf_etl.py — Извлечение текстового слоя, таблиц и изображений из PDF ПД.

Движок: PyMuPDF (pymupdf) — основной. Docling — опциональный (при установленном
пакете и pdf_etl.use_docling=True); в текущем окружении не установлен.

Алгоритм обработки PDF:
1. Открытие файла: прямое -> fallback `\\?\\`-префикс (Windows MAX_PATH 260:
   в Documents/ есть путь 279 символов, где обычный open() падает).
2. Послестранично: текстовой слой (get_text), таблицы (find_tables),
   встроенные растровые изображения (get_images full=True, дедуп по xref).
3. Изображения-кандидаты для VLM (min(width,height) >= PDF_VLM_MIN_IMAGE_SIDE)
   сохраняются в data/processed/pdf_etl/images/<result_id>/; остальные — только
   метаданные (логотипы/штампы в VLM не идут).
4. Markdown собирается постранично с заголовком `## Страница N` — чанкер
   (chunking._chunk_markdown_by_headings) режет именно по этим заголовкам.
   Таблицы инлайнятся в markdown страницы (to_markdown).
5. Resumability: idempotency key = sha1(rel_path|size|mtime) в
   data/processed/pdf_etl/manifest.json; при совпадении ключа результат не
   пересчитывается (идемпотентность повторных прогонов).

Контракт результата (совместим с merge.py и pipeline.py):
{
  source_file, relative_path, idempotency_key, page_count,
  has_text_layer, pages_with_text, markdown,
  tables:      [{page, row_count, col_count, rows, markdown}],
  images:      [{page, index, xref, width, height, fmt, path, saved}],
  pages:       [{page, chars, tables, images, textless}],
  processing_mode, engine, status, errors
}

Требования к коду:
- Каждый PDF обрабатывается независимо (ошибка одного файла не роняет партию).
- Логирование прогресса: "Page X of N pages".
- Конфигурация из etl/config.py.
"""

import hashlib
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from etl import config as etl_config
from etl.section_classify import classify_page

logger = logging.getLogger(__name__)

ENGINE_PYMUPDF = "pymupdf"
ENGINE_DOCLING = "docling"

# Кэш доступности Docling (проверяем один раз, не на каждый файл).
_DOCLING_AVAILABLE: Optional[bool] = None


def _docling_available() -> bool:
    """Однократно проверяет наличие пакета docling (import медленный)."""
    global _DOCLING_AVAILABLE
    if _DOCLING_AVAILABLE is None:
        try:
            import docling  # noqa: F401
            _DOCLING_AVAILABLE = True
        except ImportError:
            _DOCLING_AVAILABLE = False
    return _DOCLING_AVAILABLE


def _pdf_output_root() -> Path:
    return etl_config.ETL_OUTPUT_DIR / "pdf"


def _idempotency_key(rel_path: str, size: int, mtime: int) -> str:
    return hashlib.sha1(f"{rel_path}|{size}|{mtime}".encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Открытие PDF: обход ограничения MAX_PATH (260 символов) в Windows
# ---------------------------------------------------------------------------

def _long_path_prefix(abs_path: str) -> Optional[str]:
    """Возвращает \\?\\-версию пути, если длина > 240 (Windows MAX_PATH)."""
    raw_prefix = "\\\\?\\"
    if abs_path and len(abs_path) > 240 and not abs_path.startswith(raw_prefix):
        return raw_prefix + abs_path
    return None


def _pdf_exists(path: Path) -> bool:
    """Существует ли файл (учитывает MAX_PATH через \\?\\-префикс)."""
    if path.exists():
        return True
    lp = _long_path_prefix(os.path.abspath(str(path)))
    return bool(lp) and os.path.exists(lp)


def _pdf_stat(path: Path) -> os.stat_result:
    """stat файла с fallback на \\?\\-префикс (MAX_PATH)."""
    try:
        return path.stat()
    except OSError:
        lp = _long_path_prefix(os.path.abspath(str(path)))
        if lp:
            return os.stat(lp)
        raise


def _open_pdf(path: Path):
    """Открывает PDF; при ошибке на длинном пути — \\?\\-префикс.

    MuPDF бросает собственную pymupdf.FileNotFoundError на длинных путях
    (не builtin), поэтому ловим Exception и гасим его проверкой
    наличия файла через \\?\\: файл существует (по lp) → читаем байты и
    открываем через fz.open(stream=bytes); не существует → пробрасываем
    исходную ошибку. Ошибки битого контента проявятся уже при stream-open.
    """
    import pymupdf as fz

    try:
        return fz.open(str(path))
    except Exception:
        lp = _long_path_prefix(os.path.abspath(str(path)))
        if lp and os.path.exists(lp):
            with open(lp, "rb") as f:
                data = f.read()
            doc = fz.open(stream=data)
            logger.info(f"\\?\\ fallback (путь {len(lp) - 4} симв.): {path.name}")
            return doc
        raise


# ---------------------------------------------------------------------------
# Извлечение постранично
# ---------------------------------------------------------------------------

def _extract_page_tables(page) -> List[dict]:
    """Таблицы страницы: rows (list[list[str]]) + markdown + размеры."""
    tables = []
    try:
        found = page.find_tables()
    except Exception as e:
        logger.debug(f"find_tables: {e}")
        return tables

    for t in (found.tables if found else []):
        try:
            rows = t.extract()
            rows = [[("" if c is None else str(c)).strip() for c in row] for row in rows or []]
            try:
                markdown = t.to_markdown()
            except Exception:
                markdown = ""
            tables.append({
                "row_count": len(rows),
                "col_count": max((len(r) for r in rows), default=0),
                "rows": rows,
                "markdown": markdown.strip(),
            })
        except Exception as e:
            logger.warning(f"table.extract: {e}")
    return tables


def _extract_pdf(path: Path, images_dir: Optional[Path], enable_tables: bool = True) -> dict:
    """Извлекает текст/таблицы/изображения PDF (PyMuPDF). Чистая функция.

    enable_tables=False — не вызывать find_tables (нативный крэш MuPDF 0xC0000005
    на отдельных файлах локализуется именно в детекторе таблиц).
    """
    doc = _open_pdf(path)
    try:
        page_count = doc.page_count

        markdown_parts: List[str] = [
            f"# {path.stem}\n",
            f"<!-- source: {path.name} | pages: {page_count} -->\n",
        ]
        structured_tables: List[dict] = []
        images: List[dict] = []
        pages_meta: List[dict] = []
        seen_xrefs: set = set()
        textless_pages = 0
        pages_with_text = 0

        logger.info(f"PyMuPDF {path.name}: {page_count} стр.")

        for page_num in range(page_count):
            page = doc[page_num]
            page_no = page_num + 1

            logger.info(f"PyMuPDF {path.name}: Page {page_no} of {page_count} pages")

            text = page.get_text("text") or ""
            if len(text.strip()) >= etl_config.PDF_TEXT_PAGE_MIN_CHARS:
                pages_with_text += 1
            else:
                textless_pages += 1

            tables = _extract_page_tables(page) if enable_tables else []

            page_images = []
            for img_idx, img in enumerate(page.get_images(full=True)):
                xref = img[0]
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                meta = {
                    "page": page_no,
                    "index": img_idx,
                    "xref": xref,
                    "saved": False,
                    "path": None,
                }
                try:
                    info = doc.extract_image(xref)
                    meta["width"] = info.get("width", 0)
                    meta["height"] = info.get("height", 0)
                    meta["fmt"] = info.get("ext", "")
                    min_side = min(meta["width"], meta["height"])
                    if (
                        images_dir is not None
                        and min_side >= etl_config.PDF_VLM_MIN_IMAGE_SIDE
                        and info.get("image")
                    ):
                        images_dir.mkdir(parents=True, exist_ok=True)
                        img_path = images_dir / f"page_{page_no}_img{img_idx}_x{xref}.{info.get('ext', 'bin')}"
                        img_path.write_bytes(info["image"])
                        meta["path"] = str(img_path)
                        meta["saved"] = True
                except Exception as e:
                    meta["error"] = str(e)
                page_images.append(meta)
                images.append(meta)

            # Markdown страницы (чанкер режет по H2 `## Страница N`)
            md = [f"## Страница {page_no}"]
            if text.strip():
                md.append(text.strip())
            for tbl in tables:
                if tbl["markdown"]:
                    md.append("")
                    md.append(tbl["markdown"])
            if not text.strip() and not page_images:
                md.append("[страница без текстового слоя и растра — векторная схема; "
                          "кандидат на VLM-дескриптор]")
            markdown_parts.append("\n".join(md) + "\n")

            structured_tables.extend(
                {"page": page_no, **t} for t in tables
            )

            section = classify_page(text, str(path))
            pages_meta.append({
                "page": page_no,
                "chars": len(text.strip()),
                "tables": len(tables),
                "images": len(page_images),
                "textless": len(text.strip()) < etl_config.PDF_TEXT_PAGE_MIN_CHARS,
                "section_code": section["section_code"],
                "section_label": section["section_label"],
                "section_status": section["section_status"],
                "section_source": section["section_source"],
            })

        markdown = "\n".join(markdown_parts).strip()
        has_text_layer = pages_with_text > 0

        return {
            "page_count": page_count,
            "has_text_layer": has_text_layer,
            "pages_with_text": pages_with_text,
            "textless_pages": textless_pages,
            "markdown": markdown,
            "tables": structured_tables,
            "images": images,
            "saved_images": sum(1 for i in images if i.get("saved")),
            "pages": pages_meta,
            "processing_mode": ENGINE_PYMUPDF,
            "engine": ENGINE_PYMUPDF,
            "status": "success",
            "errors": [],
        }
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Публичный API
# ---------------------------------------------------------------------------

def parse_pdf_file(
    pdf_path: str,
    output_dir: Optional[str] = None,
    enable_tables: bool = True,
) -> dict:
    """Парсит один PDF: текст + таблицы + изображения.

    Args:
        pdf_path: путь к .pdf (абсолютный или относительный).
        output_dir: база для кэша результатов/картинок. По умолчанию
            data/processed/etl_output/pdf.
        enable_tables: если False — не вызывать find_tables (обход нативного
            крэша MuPDF; текст и изображения извлекаются как обычно).

    Returns:
        dict-результат (см. докстринг модуля). Статусы:
        success / error (файл прочитан, но извлечение упало).
    Raises:
        FileNotFoundError: файл не существует (в т.ч. за MAX_PATH без \\?\\-fallback).
    """
    path = Path(pdf_path)
    if not _pdf_exists(path):
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    base_dir = Path(output_dir) if output_dir else _pdf_output_root()
    results_dir = base_dir / "results"
    images_base = base_dir / "images"

    st = _pdf_stat(path)
    logger.info(f"Обработка PDF: {path.name} ({st.st_size / 1024:.1f} KB)")

    doc_id = hashlib.sha1(f"{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:12]

    try:
        if _docling_available():
            result = _try_docling(path, images_base / doc_id)
            if result.get("status") == "success":
                result["idempotency_key"] = doc_id
                _store_result(results_dir, doc_id, path, result)
                return result
            logger.warning(f"Docling не справился ({result.get('errors')}), fallback PyMuPDF")

        result = _extract_pdf(path, images_base / doc_id, enable_tables=enable_tables)
        result["source_file"] = path.name
        result["idempotency_key"] = doc_id
        result["tables_disabled"] = not enable_tables
        _store_result(results_dir, doc_id, path, result)
        logger.info(
            f"PyMuPDF {path.name}: {result['page_count']} стр., "
            f"{len(result['tables'])} табл., "
            f"{result['saved_images']} картинок сохранено"
        )
        return result
    except FileNotFoundError:
        raise
    except Exception as e:
        logger.error(f"PDF {path.name}: ошибка извлечения — {e}")
        return {
            "source_file": path.name,
            "idempotency_key": doc_id,
            "page_count": 0,
            "has_text_layer": False,
            "pages_with_text": 0,
            "textless_pages": 0,
            "markdown": "",
            "tables": [],
            "images": [],
            "saved_images": 0,
            "pages": [],
            "processing_mode": ENGINE_PYMUPDF,
            "engine": ENGINE_PYMUPDF if not _docling_available() else ENGINE_DOCLING,
            "status": "error",
            "errors": [f"{type(e).__name__}: {e}"],
        }


def _store_result(results_dir: Path, doc_id: str, path: Path, result: dict) -> None:
    """Сохраняет результат файла (идемпотентная перезапись)."""
    results_dir.mkdir(parents=True, exist_ok=True)
    result_path = results_dir / f"{doc_id}.json"
    out = {
        "source_file": path.name,
        "source_path": str(path),
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "result": result,
    }
    tmp = result_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    tmp.replace(result_path)


def load_pdf_result(doc_id: str, output_dir: Optional[str] = None) -> Optional[dict]:
    """Загружает ранее сохранённый результат по idempotency key (doc_id)."""
    base_dir = Path(output_dir) if output_dir else _pdf_output_root()
    p = base_dir / "results" / f"{doc_id}.json"
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("result")


def _save_manifest(base_dir: Path, manifest_path: Path, manifest: Dict[str, dict]) -> None:
    """Атомарная запись manifest (после каждого файла — прерывание не теряет кэш)."""
    base_dir.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(), "files": manifest},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    tmp.replace(manifest_path)


def parse_all_pdfs_in_directory(
    dir_path: str,
    output_dir: Optional[str] = None,
    use_cache: bool = True,
    enable_tables: bool = True,
) -> List[dict]:
    """Парсит все PDF в директории рекурсивно (каждый файл независимо).

    Args:
        dir_path: корневая директория.
        output_dir: база кэша (по умолчанию data/processed/etl_output/pdf).
        use_cache: повторный прогон при неизменённом файле (rel|size|mtime)
            возвращает сохранённый результат без ре-извлечения.

    Returns:
        Список {"file": <путь>, "result": <dict>} (для упавших файлов
        "result" с status=error, не исключение).
    """
    root = Path(dir_path)
    pdf_files = sorted(root.rglob("*.pdf"))
    base_dir = Path(output_dir) if output_dir else _pdf_output_root()
    manifest_path = base_dir / "manifest.json"

    manifest: Dict[str, dict] = {}
    if use_cache and manifest_path.exists():
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = raw.get("files", {})
        except Exception as e:
            logger.warning(f"manifest повреждён ({e}), пересоздаю")
            manifest = {}

    results: List[dict] = []
    errors = 0
    reused = 0

    for pdf_file in pdf_files:
        try:
            rel = str(pdf_file.relative_to(root)).replace("\\", "/")
            st = _pdf_stat(pdf_file)
        except OSError as e:
            errors += 1
            results.append({"file": str(pdf_file), "error": type(e).__name__, "message": str(e)})
            logger.error(f"✗ PDF {pdf_file.name}: stat — {e}")
            continue

        key = _idempotency_key(rel, st.st_size, int(st.st_mtime))
        try:
            file_id = str(pdf_file.resolve())
        except OSError:
            file_id = str(Path(os.path.abspath(str(pdf_file))))
        entry = manifest.get(file_id)

        if use_cache and entry and entry.get("key") == key:
            cached = load_pdf_result(entry.get("doc_id", ""), str(base_dir))
            if cached is not None:
                cached["source_file"] = pdf_file.name
                results.append({"file": str(pdf_file), "result": cached, "cached": True})
                reused += 1
                logger.info(f"✓ PDF кэш {pdf_file.name}: {cached['page_count']} стр. (idempotency {key[:8]})")
                continue

        sub_doc_id = hashlib.sha1(f"{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:12]
        try:
            # Изоляция: каждый PDF — в отдельный процесс (MuPDF-крэш не роняет партию)
            # flags — строка (subprocess не принимает None); табл. по умолчанию
            result, sub_err = _extract_in_subprocess(
                pdf_file, base_dir, sub_doc_id,
                timeout_sec=etl_config.PDF_SUBPROCESS_TIMEOUT_SEC,
                flags="" if enable_tables else "notables",
            )
        except Exception as e:
            result, sub_err = None, f"{type(e).__name__}: {e}"

        if result is None and sub_err and ("NATIVE_CRASH" in sub_err or "TIMEOUT" in sub_err):
            # Рэтри без find_tables: крэш/зависание локализованы в детекторе
            # таблиц; текстовый слой и изображения извлекаются без проблем.
            logger.warning(
                f"PDF {pdf_file.name}: {sub_err.split(':')[0]} -> "
                f"рэтри с отключёнными таблицами (текст/картинки сохранятся)"
            )
            try:
                result, sub_err2 = _extract_in_subprocess(
                    pdf_file, base_dir, sub_doc_id,
                    timeout_sec=etl_config.PDF_SUBPROCESS_TIMEOUT_SEC,
                    flags="notables",
                )
                if result is None:
                    sub_err = f"{sub_err}; не-таблицный рэтри: {sub_err2}"
                else:
                    result.setdefault("errors", [])
                    result["errors"].append(
                        "find_tables: таблицы НЕ извлечены (timeout/crash), "
                        "текст и изображения получены"
                    )
            except Exception as e:
                sub_err = f"{sub_err}; не-таблицный рэтри: {type(e).__name__}: {e}"

        if result is None:
            errors += 1
            results.append({
                "file": str(pdf_file),
                "result": {
                    "source_file": pdf_file.name,
                    "idempotency_key": sub_doc_id,
                    "page_count": 0,
                    "has_text_layer": False,
                    "pages_with_text": 0,
                    "textless_pages": 0,
                    "markdown": "",
                    "tables": [],
                    "images": [],
                    "saved_images": 0,
                    "pages": [],
                    "processing_mode": ENGINE_PYMUPDF,
                    "engine": ENGINE_PYMUPDF,
                    "status": "error",
                    "errors": [sub_err or "subprocess failed"],
                },
            })
            logger.error(f"✗ PDF {pdf_file.name}: {sub_err}")
            continue
        results.append({"file": str(pdf_file), "result": result})

        if result.get("status") == "success":
            manifest[file_id] = {
                "key": key,
                "doc_id": result.get("idempotency_key", ""),
                "relative_path": rel,
                "processed_at": datetime.now(timezone.utc).isoformat(),
            }
            _save_manifest(base_dir, manifest_path, manifest)
            logger.info(
                f"✓ PDF {pdf_file.name}: OK ({result['page_count']} стр., "
                f"текст {result['pages_with_text']}, без слоя {result['textless_pages']})"
            )
        else:
            errors += 1
            logger.error(f"✗ PDF {pdf_file.name}: ERROR — {result.get('errors')}")

    # Файлы из манифеста, исчезнувшие с диска — чистим.
    # (ранее чистили по «не в текущей папке», но манифест общий на все проекты —
    #  прогон по одной папке убивал записи других: 147 кэшевых файлов потеряли
    #  manifest-пост в 02.12. Проверка — по наличию файла, не по scope скана.)
    for k in [k for k in manifest if not _pdf_exists(Path(k))]:
        del manifest[k]

    _save_manifest(base_dir, manifest_path, manifest)

    logger.info(
        f"Парсинг директории: {len(results)} файлов ({reused} из кэша), {errors} ошибок"
    )
    return results


# ---------------------------------------------------------------------------
# Подпроцесс-изоляция: MuPDF может пасть нативным crash (0xC0000005) на
# отдельных PDF — это несбрасываемая ошибка, убивающая интерпретатор.
# Поэтому parse_all_pdfs_in_directory гонит каждый файл в отдельный процесс.
# ---------------------------------------------------------------------------

def _cli_extract_single(pdf_path: str, output_dir: str, flags: str = "") -> int:
    """CLI-вход (для подпроцесса): извлекает один PDF, результат пишет на диск.

    parse_pdf_file сам сохраняет json в <output_dir>/results/<doc_id>.json;
    на stdout уходит только минимальный статус (результат не по stdout, чтобы
    не сериализовать мегаваты markdown).
    flags: ';' -список, например "notables" — отключить find_tables (рэтри
    после NATIVE_CRASH).
    """
    no_tables = "notables" in flags
    try:
        result = parse_pdf_file(
            pdf_path, output_dir=output_dir, enable_tables=not no_tables
        )
        if result.get("status") == "success":
            if no_tables:
                result.setdefault("errors", []).append(
                    "NATIVE_CRASH(find_tables): таблицы НЕ извлечены (0xC0000005 в "
                    "детекторе таблиц MuPDF), текст и изображения получены"
                )
                # переписать сохранённый результат с предупреждением
                try:
                    base_dir = Path(output_dir) if output_dir else _pdf_output_root()
                    _store_result(base_dir / "results", result["idempotency_key"],
                                  Path(pdf_path), result)
                except Exception:
                    pass
            print(json.dumps({"ok": True, "error": None}, ensure_ascii=False))
        else:
            print(json.dumps(
                {"ok": False, "error": "; ".join(result.get("errors") or ["unknown error"])},
                ensure_ascii=False,
            ))
    except FileNotFoundError as e:
        print(json.dumps({"ok": False, "error": f"FileNotFoundError: {e}"}, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
    return 0


def _extract_in_subprocess(
    pdf_file: Path,
    base_dir: Path,
    doc_id: str,
    timeout_sec: int,
    flags: str = "",
) -> Tuple[Optional[dict], Optional[str]]:
    """Изолированное извлечение одного PDF в subprocess.

    Returns:
        (result_dict | None, error_str | None).
        result_dict — обычный результат parse_pdf_file.
        error_str — при сбое подпроцесса (в т.ч. NATIVE_CRASH по exit code).
    """
    py = sys.executable
    project_root = str(Path(__file__).resolve().parent.parent)
    inner = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from etl import pdf_etl as _m; "
        "sys.exit(_m._cli_extract_single(sys.argv[2], sys.argv[3], sys.argv[4]))"
    )
    cmd = [py, "-X", "utf8", "-c", inner, project_root, str(pdf_file), str(base_dir), flags]
    try:
        proc = subprocess.run(
            cmd,
            cwd=project_root,
            capture_output=True,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired:
        return None, f"TIMEOUT: подпроцесс не завершился за {timeout_sec} с"

    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")

    if proc.returncode == 0:
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if lines:
            try:
                data = json.loads(lines[-1])
            except json.JSONDecodeError:
                return None, f"BAD_OUTPUT: {lines[-1][:300]}"
            if data.get("ok"):
                loaded = load_pdf_result(doc_id, str(base_dir))
                if loaded is None:
                    return None, "BAD_OUTPUT: ok=true, но результат не сохранён на диск"
                loaded["source_file"] = pdf_file.name
                return loaded, None
            return None, data.get("error") or "unknown error"
        return None, "BAD_OUTPUT: пустой stdout"

    # Не-0 exit: сбой (часто NATIVE_CRASH в Windows: -1073741819 = 0xC0000005)
    err_tail = err[-400:].strip()
    return None, f"EXIT_{proc.returncode} ({_crash_name(proc.returncode)}): {err_tail}"


def _crash_name(rc: int) -> str:
    """Человекочитаемое имя ошибки процесса (signed/unsigned Windows-коды)."""
    codes = {
        0xC0000005: "NATIVE_CRASH(ACCESS_VIOLATION)",
        0xC0000374: "NATIVE_CRASH(HEAP_CORRUPTION)",
        0xC0000409: "NATIVE_CRASH(STATUS_STACK_BUFFER_OVERRUN)",
        0xC000013A: "STATUS_CONTROL_C_EXIT",
        0xC0000142: "STATUS_DLL_INIT_FAILED",
        -1073741819: "NATIVE_CRASH(ACCESS_VIOLATION)",
        -1073741404: "NATIVE_CRASH(STATUS_HEAP_CORRUPTION)",
        134: "SIGABRT",
        139: "SIGSEGV",
    }
    if rc in codes:
        return codes[rc]
    # Диапазон Windows-exception-кодов (0xC0000000..0xC000FFFF) как signed int32
    if -0x40000000 <= rc <= -0x3FF00000:
        return f"NATIVE_CRASH(0x{(-rc) & 0xFFFFFFFF:08X})"
    return "PROCESS_ERROR"


# ---------------------------------------------------------------------------
# Docling (опция; не установлен в текущем окружении)
# ---------------------------------------------------------------------------

def _try_docling(path: Path, images_dir: Path) -> dict:
    """Docling-конвертация. При ImportError/ошибке — status != success."""
    try:
        from docling.document_converter import DocumentConverter

        converter = DocumentConverter()
        conversion = converter.convert(str(path))
        doc = conversion.document if hasattr(conversion, "document") else None
        markdown = ""
        if doc is not None and hasattr(doc, "export_to_markdown"):
            markdown = doc.export_to_markdown()
        if not markdown or not markdown.strip():
            return {"status": "error", "errors": ["docling: empty markdown"]}
        return {
            "source_file": path.name,
            "page_count": conversion.input.page_count if hasattr(conversion, "input") else 1,
            "has_text_layer": True,
            "pages_with_text": 1,
            "textless_pages": 0,
            "markdown": markdown,
            "tables": [],
            "images": [],
            "saved_images": 0,
            "pages": [],
            "processing_mode": ENGINE_DOCLING,
            "engine": ENGINE_DOCLING,
            "status": "success",
            "errors": [],
        }
    except ImportError:
        return {"status": "unavailable", "errors": ["docling not installed"]}
    except Exception as e:
        logger.warning(f"Docling: {e}")
        return {"status": "error", "errors": [f"{type(e).__name__}: {e}"]}
