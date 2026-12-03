# -*- coding: utf-8 -*-
"""load_project.py — загрузка одного конкретного проекта из Documents/ в RAG-систему.

Запуск (из корня проекта, CWD = корень):
    .venv\\Scripts\\python.exe -X utf8 -m etl.load_project IH8568
    .venv\\Scripts\\python.exe -X utf8 -m etl.load_project "РНС_IH8568-12"   # подстрока в имени папки

CLI-режим (как раньше): PDF-чанки + XML → эмбеддинг → pgvector.

Полный пайплайн с live-статусом (используется дашбордом, вкладка «Добавить проект»):
    run_load_project_worker(folder_name, status) — в отдельном потоке, пишете:
    1. PDF        — парсинг (кэш по idempotency-ключу из manifest.json)
    2. OCR        — страницы без текстового слоя (RapidOCR PP-OCRv5 eslav),
                    время каждой страницы — в status["ocr"]["rows"]
    3. VLM        — описание сохранённых картинок-кандидатов (etl.config.VLM_MODEL_NAME),
                    время каждого изображения — в status["vlm"]["rows"]
    4. chunks     — сборка pdf_page + tep_field чанков (OCR-текст примешивается
                    в чанки своих страниц — и не остаётся «вне поиска»)
    5. embed      — BGE-M3 батчами (progress-callback)
    6. postgres   — upsert только новых id

status schema (dashboard_server читает в реальном времени):
    {name, folder, status: running|done|failed, stage: <заголовок>,
     started, total_sec, stages: {key: [done, total]},
     error, ocr: {rows:[{name,sec,chars,err?}], n_done, total},
     vlm: {rows:[{name,sec,chars,ok,loop?,err?}], n_done, total, model},
     chunks_total, chunks_new}
"""
import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from etl import config as etl_config

PROJECT_ROOT = etl_config.PROJECT_ROOT

# ключи этапов в порядке пайплайна (UI строит чеклист по ним)
STAGES = (
    ("pdf", "PDF: извлечение текстового слоя, таблиц, картинок"),
    ("ocr", "OCR: страницы без текстового слоя (RapidOCR PP-OCRv5 eslav)"),
    ("vlm", "VLM: описания чертежей и схем"),
    ("chunks", "Сборка RAG-чанков (PDF + XML + OCR)"),
    ("embed", "Эмбеддинг BGE-M3"),
    ("postgres", "Запись в Postgres (pgvector + HNSW)"),
)


def find_project_dir(sub: str) -> Path:
    """Точное имя папки (регистр не важен) -> сразу; иначе подстрока.

    Без точного совпадения «ПД» ловило все папки РНС_*_ПД_* (имена
    заканчиваются на _ПД_) — «несколько совпадений».
    """
    dirs = [p for p in (PROJECT_ROOT / "Documents").iterdir() if p.is_dir()]
    exact = [p for p in dirs if p.name.lower() == sub.lower()]
    if len(exact) == 1:
        return exact[0]
    cand = [p for p in dirs if sub.lower() in p.name.lower()]
    if not cand:
        raise SystemExit(f"папка проекта {sub!r} не найдена в Documents/ "
                         f"(точная или подстрока). Папок: "
                         + "; ".join(p.name for p in dirs))
    if len(cand) > 1:
        raise SystemExit("несколько совпадений: " + "; ".join(p.name for p in cand))
    return cand[0]


def _rel(source_path: str) -> str:
    """Относительный путь от корня проекта (как в rag_build — стабильные id чанков)."""
    return (source_path or "").replace(str(PROJECT_ROOT) + "\\", "").replace("\\", "/")


# ---------------------------------------------------------------------------
# OCR-текст в чанках: страницы без текстового слоя живут в
# etl_output/ocr/<doc_id>/page_<n>.ocr.json — без примеса их текст
# остался бы за пределами поиска.
# ---------------------------------------------------------------------------

def ocr_text_for_result(doc_id: str) -> dict:
    """{page: text} по OCR-кэшу документа (пусто, если кэша нет)."""
    base = etl_config.ETL_OUTPUT_DIR / "ocr" / doc_id
    out = {}
    if not base.is_dir():
        return out
    for f in sorted(base.glob("page_*.ocr.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — сломанный кэш: страница просто без OCR
            continue
        if d.get("error") or not (d.get("text") or "").strip():
            continue
        m = re.match(r"page_(\d+)\.ocr\.json$", f.name)
        if m:
            out[int(m.group(1))] = d["text"].strip()
    return out


def merge_ocr_into_chunks(chunks: list, docid_map: dict = None) -> list:
    """Примешивает OCR-текст в чанки своих страниц: [стр.N OCR] <текст> + исходный текст.

    OCR-кэш лежит в etl_output/ocr/<doc_id>/, где doc_id — idempotency key
    файла (sha1(size|mtime)[:12]); docid_map: doc_key (rel-путь) -> doc_id.
    Без мапы ключа не найти — функция ничего не меняет.
    """
    docid_map = docid_map or {}
    cache = {}
    for c in chunks:
        if c.get("doc_type") != "pdf_page":
            continue
        doc_id = docid_map.get(c.get("doc_key"))
        if not doc_id:
            continue
        if doc_id not in cache:
            cache[doc_id] = ocr_text_for_result(doc_id)
        om = cache[doc_id]
        if om and c.get("page") in om:
            c["chunk_text"] = f"[стр.{c['page']} OCR] " + om[c["page"]] + "\n\n" + c["chunk_text"]
            c["pages"] = list(dict.fromkeys((c.get("pages") or []) + [c["page"]]))
    return chunks


# ---------------------------------------------------------------------------
# Живой worker: полный пайплайн проекта с записью статуса в переданный dict
# ---------------------------------------------------------------------------

def run_load_project_worker(folder_name: str, status: dict, stages=None) -> dict:
    """Прогон по папке Documents/<folder_name>; status мутируется по ходу.

    stages: набор ключей из STAGES (None — все). CLI-режим запускает без
    OCR/VLM (отдельные шаги etl.ocr_etl / etl.vlm_etl), дашборд — все.
    Запускать из отдельного потока (dashboard делает это сам). Блокирующие
    зависимости (etl.ocr_etl, etl.vlm_etl, etl.rag_build) импортируются здесь —
    модуль остаётся быстро импортируемым.
    """
    stages = set(stages) if stages else {k for k, _ in STAGES}
    import logging
    from etl import ocr_etl, vlm_etl
    from etl import rag_build
    from etl.rag_build import (DB, embed_all, pdf_pages_to_chunks, upsert,
                               xml_to_chunks, _project_from_path)
    from etl.pdf_tep import chunks_from_pdf_result
    from etl.pdf_etl import parse_all_pdfs_in_directory

    logger = logging.getLogger(__name__)
    started = time.time()
    status["total_sec"] = 0.0
    status["stages"] = {k: [0, 0] for k, _ in STAGES}
    lock = threading.Lock()

    def set_stage(key):
        with lock:
            status["stage"] = dict(STAGES)[key]

    def mark(key, done, total=None):
        with lock:
            s = status["stages"][key]
            s[0] = done
            if total is not None:
                s[1] = total
            status["total_sec"] = round(time.time() - started, 1)

    def append_rows(key, row, done, total):
        with lock:
            status[key]["rows"].append(row)
            status[key]["n_done"] = done
            status[key]["total"] = total
            status["total_sec"] = round(time.time() - started, 1)

    try:
        folder = find_project_dir(folder_name)
    except SystemExit as e:
        status.update(status="failed", error=str(e))
        return status
    status["folder"] = folder.name
    status["status"] = "running"
    marker = str(folder) + "\\"
    doc_root = PROJECT_ROOT / "Documents"

    # 1) PDF: парсим ТОЛЬКО папку проекта (весь Documents/ — ×N лишней цены;
    #    кэш по rel|size|mtime в manifest.json общий для всех папок).
    set_stage("pdf")
    pdf_results = [r for r in parse_all_pdfs_in_directory(
        str(folder), enable_tables=etl_config.PDF_ENABLE_TABLES) if r.get("result")]
    proj = [r for r in pdf_results
            if marker in (r.get("file") or r["result"].get("source_path") or "").replace("/", "\\")]
    mark("pdf", len(proj))
    logger.info("PDF проекта: %d файлов", len(proj))

    # doc_key (rel-путь) -> doc_id (idempotency key): для примеса OCR в чанки
    docid_map = {}
    for r in proj:
        res = r["result"]
        sp = r.get("file") or res.get("source_path") or ""
        doc_id = res.get("idempotency_key") or ""
        if doc_id and sp:
            docid_map[_rel(sp)] = doc_id

    # 2) OCR: textless-страницы проекта (кэш пропустить)
    if "ocr" in stages:
        set_stage("ocr")
        ocr_rows = []
        targets = []
        for r in proj:
            res = r["result"]
            sp = r.get("file") or res.get("source_path") or ""
            doc_id = docid_map.get(_rel(sp))
            for p in res.get("pages") or []:
                if not p.get("textless") or not doc_id:
                    continue
                t = {"doc_id": doc_id, "source_path": sp, "page": p["page"]}
                out_file = etl_config.ETL_OUTPUT_DIR / "ocr" / t["doc_id"] / f"page_{t['page']}.ocr.json"
                if ocr_etl._is_valid_cache(out_file):
                    d = json.loads(out_file.read_text(encoding="utf-8"))
                    ocr_rows.append({"name": f"{Path(sp).name[:60]} p{p['page']}",
                                     "sec": d.get("elapsed_sec"), "chars": d.get("chars", 0),
                                     "cached": True})
                    continue
                targets.append(t)
        mark("ocr", len(ocr_rows), len(ocr_rows) + len(targets))
        for i, t in enumerate(targets, 1):
            t0 = time.time()
            row = {"name": f"{Path(t['source_path']).name[:60]} p{t['page']}", "sec": None, "chars": 0}
            try:
                png = ocr_etl.render_pdf_page(Path(t["source_path"]), t["page"])
                ocr = ocr_etl.recognize_png(png)
                ocr_etl._atomic_write_json(
                    etl_config.ETL_OUTPUT_DIR / "ocr" / t["doc_id"] / f"page_{t['page']}.ocr.json",
                    {
                        "doc_id": t["doc_id"], "page": t["page"], "source_path": t["source_path"],
                        "model": "PP-OCRv5-eslav-mobile (RapidOCR onnxruntime)",
                        "dpi": etl_config.OCR_DPI,
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "elapsed_sec": ocr["sec"], "lines": ocr["lines"], "chars": ocr["chars"],
                        "cyr": ocr["cyr"], "cyr_share": ocr["cyr_share"],
                        "text": ocr["text"], "markdown": ocr["markdown"],
                        "review": ocr["cyr_share"] < etl_config.OCR_MIN_CYR_SHARE and ocr["chars"] > 0,
                        "empty_render": ocr["chars"] == 0,
                    })
                row.update(sec=ocr["sec"], chars=ocr["chars"])
                logger.info("OCR %d/%d %s (%.1fs, %d ch)", i, len(targets), row["name"],
                            time.time() - t0, ocr["chars"])
            except Exception as e:  # noqa: BLE001 — страница не роняет прогон
                row["err"] = f"{type(e).__name__}: {e}"
                logger.error("OCR %d/%d %s ERR: %s", i, len(targets), row["name"], e)
            append_rows("ocr", row, len(ocr_rows) + i, len(ocr_rows) + len(targets))

    # VLM: сохранённые картинки-кандидаты проекта (кэш пропустить)
    if "vlm" in stages:
        set_stage("vlm")
        status["vlm"]["model"] = vlm_etl.DEFAULT_MODEL
        vlm_rows = []
        vlm_items = []
        seen = set()
        for r in proj:
            res = r["result"]
            sp = r.get("file") or res.get("source_path") or ""
            doc_id = docid_map.get(_rel(sp))
            if not doc_id:
                continue
            for img in res.get("images") or []:
                if not img.get("saved") or not img.get("path") or img["path"] in seen:
                    continue
                if not Path(img["path"]).exists():
                    continue
                seen.add(img["path"])
                p = Path(img["path"])
                m = re.match(r"page_(\d+)_img(\d+)_x(\d+)$", p.stem)
                vlm_row = {"name": f"{Path(sp).name[:40]} · стр.{img.get('page') or '?'} "
                                    f"{p.stem.split('_x')[0].replace('page_', 'п.')}",
                           "chars": 0, "ok": True}
                out_file = etl_config.ETL_OUTPUT_DIR / "vlm" / doc_id / f"{p.stem}.vlm.json"
                if vlm_etl._is_valid_cache(out_file):
                    d = json.loads(out_file.read_text(encoding="utf-8"))
                    vlm_row.update(sec=d.get("elapsed_sec"),
                                   chars=len((d.get("response") or {}).get("content", "")))
                    vlm_rows.append(vlm_row)
                    continue
                vlm_items.append({"doc_id": doc_id, "path": str(p),
                                  "rel_name": f"{p.parent.name}/{p.name}", "stem": p.stem,
                                  "page": int(m.group(1)) if m else 0,
                                  "img_idx": int(m.group(2)) if m else 0,
                                  "xref": int(m.group(3)) if m else 0,
                                  "bytes": p.stat().st_size, "_row": vlm_row})
        mark("vlm", len(vlm_rows), len(vlm_rows) + len(vlm_items))
        for i, it in enumerate(vlm_items, 1):
            t0 = time.time()
            row = it["_row"]
            try:
                res = vlm_etl.describe_image_vlm(it["path"])
                record = {
                    "image": it["path"], "doc_id": it["doc_id"], "page": it["page"],
                    "img_idx": it["img_idx"], "xref": it["xref"],
                    "model": vlm_etl.DEFAULT_MODEL,
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "elapsed_sec": res.get("elapsed_sec"), "request": res.get("request"),
                }
                if res.get("ok"):
                    record["response"] = {"content": res["content"],
                                          "usage": res.get("usage", {}), "id": res.get("id")}
                    record["repetition"] = res["repetition"]
                    record["image_info"] = {
                        "orig_bytes": res["image_info"]["orig_bytes"],
                        "sent_bytes": res["image_info"]["sent_bytes"],
                        "sent_dims": res["image_info"]["sent_dims"],
                        "downscale": res["image_info"]["downscale"],
                        "mime": res["image_info"]["mime"]}
                    row.update(sec=res["elapsed_sec"], chars=len(res["content"]),
                               loop=res["repetition"]["loop"])
                    logger.info("VLM %d/%d %s (%.1fs)", i, len(vlm_items), row["name"],
                                time.time() - t0)
                else:
                    record["error"] = res.get("error")
                    row.update(ok=False, err=res.get("error"))
                    logger.error("VLM %d/%d %s ERR: %s", i, len(vlm_items), row["name"],
                                 res.get("error"))
            except Exception as e:  # noqa: BLE001 — картинка не роняет прогон
                row.update(ok=False, err=f"{type(e).__name__}: {e}")
            append_rows("vlm", row, len(vlm_rows) + i, len(vlm_rows) + len(vlm_items))
            vlm_etl._atomic_write_json(
                etl_config.ETL_OUTPUT_DIR / "vlm" / it["doc_id"] / f"{it['stem']}.vlm.json", record)

    # 3) Чанки: PDF (с OCR-примесом) + XML (весь Documents/, upsert идемпотентен)
    set_stage("chunks")
    chunks = []
    for r in proj:
        res = r["result"]
        sp = r.get("file") or res.get("source_path") or ""
        rel = _rel(sp)
        chunks.extend(pdf_pages_to_chunks(res, rel))
        chunks.extend(chunks_from_pdf_result(res, rel, _project_from_path(rel)))
    merge_ocr_into_chunks(chunks, docid_map)
    xml_chunks = xml_to_chunks()
    all_chunks = chunks + xml_chunks
    with lock:
        status["chunks_total"] = len(all_chunks)
    mark("chunks", 1, 1)
    logger.info("Чанков: PDF %d + XML %d", len(chunks), len(xml_chunks))

    # 4) Эмбеддинг только новых id
    import psycopg2
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("select id from public.rag_chunks")
    known = {x[0] for x in cur.fetchall()}
    conn.close()
    # Разметка разделов меняется без переэмбеддинга — обновляем и старые чанки.
    rag_build.update_sections([c for c in all_chunks
                               if c["id"] in known and c.get("section_status")])
    new = [c for c in all_chunks if c["id"] not in known]
    with lock:
        status["chunks_new"] = len(new)
    if not new:
        status.update(status="done", stage="Готово — все чанки уже в RAG")
        status["total_sec"] = round(time.time() - started, 1)
        return status

    set_stage("embed")
    mb = max(1, (len(new) + rag_build.BATCH - 1) // rag_build.BATCH)
    mark("embed", 0, mb)

    def _embp(done, total):
        mark("embed", (done + rag_build.BATCH - 1) // rag_build.BATCH, mb)

    failed = embed_all(new, progress=_embp)
    ok = [c for c in new if c.get("embedding") is not None]
    if failed:
        logger.warning("Чанков без вектора: %d (не попадают в RAG, повторят при следующем прогоне)",
                       len(failed))
    mark("embed", len(ok) and max(1, (len(ok) + rag_build.BATCH - 1) // rag_build.BATCH), mb)

    set_stage("postgres")
    mark("postgres", 0, 1)
    n = upsert(ok)
    logger.info("Готово: в pdtest.public.rag_chunks строк %d (new=%d, без вектора %d)",
                n, len(new), len(failed))
    with lock:
        status["rag_total"] = n
        status["chunks_failed"] = len(failed)
    status.update(status="done", stage="Готово")
    status["total_sec"] = round(time.time() - started, 1)
    return status


def main(argv=None) -> int:
    """CLI: PDF-чанки проекта + XML → эмбеддинг → pgvector (как раньше).

    OCR/VLM не запускает — это отдельные шаги: etl.ocr_etl / etl.vlm_etl.
    Полный пайплайн (PDF→OCR→VLM→RAG) теперь — во вкладке 0 дашборда.
    """
    import argparse
    import io
    import logging
    import sys

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

    ap = argparse.ArgumentParser(description="Загрузка одного проекта из Documents/ в RAG")
    ap.add_argument("project", help="код проекта (IH8568) или подстрока в имени папки")
    args = ap.parse_args(argv)

    st = {"name": args.project, "status": "running", "stage": "", "started": time.time(),
          "total_sec": 0.0, "stages": {}, "ocr": {"rows": [], "n_done": 0, "total": 0},
          "vlm": {"rows": [], "n_done": 0, "total": 0, "model": ""}, "error": None}
    run_load_project_worker(args.project, st,
                            stages=("pdf", "chunks", "embed", "postgres"))
    if st.get("status") == "failed":
        print("Ошибка:", st.get("error"))
        return 1
    print(f"Готово за {st.get('total_sec')} с. RAG-чанков: {st.get('chunks_new', 0)} новых "
          f"(всего {st.get('chunks_total', 0)}).")
    print("Дашборд: http://127.0.0.1:8765 (вкладка 2; проект определится сам по кадастру/адресу)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
