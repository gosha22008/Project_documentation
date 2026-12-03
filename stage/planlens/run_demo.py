"""planlens stand — прогон реального проекта ПД через инструменты planlens.

Каждый вызов инструмента сохраняется в out/<doc>_<tool>.json, рендеры в out/images/.
Итог сводится в out/report.md. Все вызовы оборачены в try/except — один сбой не роняет
весь прогон. Идемпотентен в рамках одного процесса (handle не переиспользуется между
процессами, поэтому скрипт запускается целиком).
"""
import json
import time
import traceback
from pathlib import Path

ROOT = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация")
PROJ = ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
OUT = ROOT / "stage" / "planlens" / "out"
IMG = OUT / "images"
OUT.mkdir(parents=True, exist_ok=True)
IMG.mkdir(parents=True, exist_ok=True)

from planlens.tools import ReviewToolkit

kit = ReviewToolkit(max_chars=120000, output_dir=str(OUT),
                    sheet_tools=True, drawing_tools=True,
                    author="planlens-stand")

DOCS = {
    "rird":     ("Раздел 1 _Пояснительная записка_", "1-3_77-314-25-П-ИРД.pdf",
                 "Раздел 1. Пояснительная записка, ч.3 ИРД (506 стр.)"),
    "arch":     ("Раздел 3 _Объемно-планировочные и архитектурные решения_", "3-1_77-314-25-П-АР.pdf",
                 "Раздел 3. АР — комплект архитектурных листов"),
    "geotech":  ("Нераспознанные документы по заявлению РНС", "20_Отчёт_РПСО_2026-07-01.pdf",
                 "Отчёт РПСО (инженерно-геологические изыскания)"),
    "site":     ("Нераспознанные документы по заявлению РНС",
                 "02_ГПЗУ_РФ-77-4-52-3-76-2026-05750-0.pdf",
                 "ГПЗУ — градостроительный план земельного участка"),
}
DOC_PATH = {k: PROJ / v[0] / v[1] for k, v in DOCS.items()}

# журнал для отчёта
LOG = []   # (doc, tool, n_chars, ok, error, dt)
H = {}     # handle


def save(key, payload):
    p = OUT / f"{key}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(json.dumps(payload, ensure_ascii=False))


def call(doc, tool, args):
    key = f"{doc}_{tool}"
    t0 = time.time()
    try:
        r = kit.call(tool, args)
        # если в результат вложен error — фиксировать
        if isinstance(r, dict) and "error" in r and "hint" in r:
            save(key, r)
            LOG.append((doc, tool, -1, False, str(r.get("error"))[:200], time.time() - t0))
            print(f"\n##### {doc}/{tool} -> ERROR: {str(r.get('error'))[:160]}")
            return r
        n = save(key, r)
        LOG.append((doc, tool, n, True, "", time.time() - t0))
        print(f"\n##### {doc}/{tool} -> ok [{n} chars, {time.time()-t0:.1f}s]")
        return r
    except Exception as e:
        tb = traceback.format_exc(limit=2)
        save(key, {"exception": type(e).__name__, "msg": str(e)[:300], "tb": tb})
        LOG.append((doc, tool, -1, False, f"{type(e).__name__}: {str(e)[:150]}", time.time() - t0))
        print(f"\n##### {doc}/{tool} -> EXCEPTION {type(e).__name__}: {str(e)[:150]}")
        return None


def preview(key, head=900):
    p = OUT / f"{key}.json"
    if not p.exists():
        return ""
    txt = p.read_text(encoding="utf-8")
    return txt[:head]


# ---- 1. inventory ----------------------------------------------------------
t0 = time.time()
files = []
for p in sorted(PROJ.rglob("*")):
    if p.is_file():
        files.append({"rel": p.relative_to(PROJ).as_posix(),
                      "ext": p.suffix.lower(), "kb": p.stat().st_size // 1024})
from collections import Counter
exts = dict(Counter(f["ext"] for f in files))
save("inventory", {"project": PROJ.name, "total": len(files), "by_ext": exts, "files": files})
LOG.append(("_", "inventory", len(files), True, "", time.time() - t0))
print(f"inventory: {len(files)} files by ext {exts}")

# ---- 2. open each doc ------------------------------------------------------
for k in DOCS:
    r = call(k, "open_document", {"source": str(DOC_PATH[k])})
    if isinstance(r, dict) and r.get("handle"):
        H[k] = r["handle"]
        print("   handle", H[k], f"pages={r.get('n_pages')}")

# ---- 3. core tools per doc -------------------------------------------------
# page map + structure for all
for k in DOCS:
    if k not in H:
        continue
    call(k, "document_page_map", {"handle": H[k], "with_evidence": False})
    call(k, "document_structure", {"handle": H[k]})

# rird: quantities, search, read, roles, thumbnails, annotate
if "rird" in H:
    call("rird", "find_quantities", {"handle": H["rird"], "pages": "0-59", "offset": 0})
    call("rird", "search_document", {"handle": H["rird"], "pattern": "этаж", "max_hits": 40})
    call("rird", "search_document", {"handle": H["rird"], "pattern": "общая площ", "fuzzy": True, "max_hits": 20})
    call("rird", "read_document", {"handle": H["rird"], "pages": "12-14"})
    call("rird", "document_roles", {"handle": H["rird"], "ledger": True})
    call("rird", "render_page_thumbnails", {"handle": H["rird"], "pages": "0-23", "columns": 5})
    # annotate demo: write two review marks onto a copy (bbox от find_quantities p13)
    call("rird", "annotate_document", {
        "handle": H["rird"],
        "output_path": str(IMG / "rird_marked.pdf"),
        "markups": [
            {"kind": "note", "page": 13, "comment": "PROBE: угол 25° / 30° — сверить с ограничениями ПЗУ",
             "bbox": [254, 447, 380, 459]},
            {"kind": "box", "page": 13, "label": "PROBE: таблица углов",
             "comment": "PROBE: таблица ориентировочных углов — проверить полноту",
             "bbox": [200, 400, 600, 800]},
        ],
        "author": "planlens-stand",
    })
    # после отметок прочитать записи об аннотациях
    call("rird", "document_markups", {"handle": H["rird"], "pages": "13"})

# arch: sheet tools + drawing geometry + render title block
if "arch" in H:
    call("arch", "sheet_index", {"handle": H["arch"]})
    call("arch", "check_cross_references", {"handle": H["arch"]})
    call("arch", "check_schedule_marks", {"handle": H["arch"]})
    call("arch", "drawing_geometry", {"handle": H["arch"], "page": 13})
    call("arch", "drawing_geometry", {"handle": H["arch"], "page": 14})
    call("arch", "render_page", {"handle": H["arch"], "page": 13, "dpi": 110})
    call("arch", "render_page_thumbnails", {"handle": H["arch"], "columns": 4})

# geotech: roles, quantities, search, log_grid probe, render plan
if "geotech" in H:
    call("geotech", "document_roles", {"handle": H["geotech"], "ledger": True})
    call("geotech", "find_quantities", {"handle": H["geotech"]})
    call("geotech", "search_document", {"handle": H["geotech"], "pattern": "скваж", "fuzzy": True, "max_hits": 20})
    call("geotech", "document_structure", {"handle": H["geotech"]})
    call("geotech", "render_page", {"handle": H["geotech"], "page": 37, "dpi": 110})
    # probe boring log on a couple of pages (may be no-op if none)
    call("geotech", "log_grid", {"handle": H["geotech"], "pages": "10-12"})

# site: drawing geometry, plan symbols, quantities, search, render
if "site" in H:
    call("site", "drawing_geometry", {"handle": H["site"], "page": 0})
    call("site", "drawing_geometry", {"handle": H["site"], "page": 1})
    call("site", "plan_symbols", {"handle": H["site"], "page": 0})
    call("site", "find_quantities", {"handle": H["site"]})
    call("site", "search_document", {"handle": H["site"], "pattern": "земельн", "max_hits": 10})
    call("site", "render_page", {"handle": H["site"], "page": 0, "dpi": 110})

kit.close()

# ---- 4. summary ------------------------------------------------------------
summary = {"project": PROJ.name, "docs": {k: {"file": DOC_PATH[k].name, "handle": H.get(k)} for k in DOCS},
           "calls": [{"doc": d, "tool": tl, "chars": c, "ok": o, "err": e, "sec": round(s, 1)} for d, tl, c, o, e, s in LOG]}
(OUT / "_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
print("\n=== SUMMARY ===")
for d, tl, c, o, e, s in LOG:
    flag = "OK " if o else "ERR"
    print(f"{flag} {d}/{tl}  {c:>8} chars  {s:>6.1f}s  {e[:80]}")
print("\ndone ->", OUT)
