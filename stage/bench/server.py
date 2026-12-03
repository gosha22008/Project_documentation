# -*- coding: utf-8 -*-
"""stage/bench/server.py — стенд A/B: текущий пайплайн vs planlens.

Один общий парсер ТЭП над двумя feeds (разница только во входных данных:
classic = get_text() без координат + find_tables; planlens = read_document
with_locations — строки с bbox). Запуск: .venv\\Scripts\\python.exe -X utf8
stage/bench/server.py [порт] → http://127.0.0.1:8790
"""
import json
import re
import sys
import threading
import time
import queue
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
OUT = Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)
IMG = OUT / "img"
IMG.mkdir(exist_ok=True)

DOCS = {
    "pz": {
        "name": "Таблица ТЭП, лист 4 (1-2_77-314-25-П-ПЗ-11-13.pdf)",
        "path": ROOT / "эталонные файлы" / "таблица" / "1-2_77-314-25-П-ПЗ-11-13.pdf",
        "pages": "all",
    },
    "pzu": {
        "name": "ТЭП земельного участка (ИНР-03-2024-И-ПЗУ-15.pdf)",
        "path": ROOT / "эталонные файлы" / "таблица" / "ИНР-03-2024-И-ПЗУ-15.pdf",
        "pages": "all",
    },
    "schema": {
        "name": "Схема: таблица остановок + ситуационный план (2_77-314-25-П-ПЗУ.pdf)",
        "path": ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
                / "Раздел 2 _Схема планировочной организации земельного участка_" / "2_77-314-25-П-ПЗУ.pdf",
        "pages": [14, 15],
    },
}

EVS = queue.Queue()   # один поток событий (стенд однопользовательский)


def ev(src, stage, **kw):
    kw.update({"src": src, "stage": stage, "t": time.time()})
    EVS.put(kw)


# ---------------- общий парсер ТЭП ----------------
# SHORTCUT: regex-парсер под корпуса этого бенча (ПЗ/ПЗУ/схема РФ);
# на другом корпусе (кВт·ч, мм, °C, дроби) расширить UNIT.
UNIT = (r"(?:тыс\.?\s?кв\.?\s?м\s*/\s?Га|Гкал/час|м3/сут|кв\.?\s?м|"
        r"куб\.?\s?м|м2|м3|кВт|кВ|га|м/м|шт\.?|этажей?|м\.)")
NUM = r"(\d[\d\s]*(?:[.,]\d+)?)"
VAL = re.compile(NUM + r"\s*(" + UNIT + r")")
DIM = re.compile(r"(\d+(?:[.,]\d+)?)\s*[xх]\s*(\d+(?:[.,]\d+)?)\s+(?:метра|мета)")
ULINE = re.compile(r"^(" + UNIT + r")$")
NLINE = re.compile(r"^\+?" + NUM + r"\s*(?:\(.*\))?[*.]?$")


def _f(s):
    return float(s.replace(" ", "").replace(",", "."))


def tep_parse(lines):
    """lines: [(page, text, bbox|None)] -> ТЭПы. ОДИН парсер для ОБОИХ пайплайнов
    (честность бенча: разница только во входных данных — bbox есть/нет).
    Три приёма: (1) «значение+ед.» в строке; (2) табличная сетка — «ед.» и
    «значение» отдельными строками, значения из FIFO-очереди единиц;
    (3) таблица с единицей в заголовке — значение берётся с последним
    найденным в строке-верхом unit.
    """
    out, ctx, q, seen = [], [], [], set()

    def add(page, valstr, unit, name, bbox, line):
        try:
            v = _f(valstr)
        except ValueError:
            return
        if v > 1e9:
            return  # не ТЭП: длинный номер
        key = (page, round(v, 3), (name[-40:] or unit).lower())
        if key in seen:
            return
        seen.add(key)
        out.append({"name": name[-120:], "value": valstr.strip(), "val": v,
                    "unit": unit.strip(), "page": page, "line": line[:160],
                    "bbox": bbox})

    def name_of():
        return re.sub(r"\s+", " ", " ".join(ctx[-2:])).strip()

    for page, text, bbox in lines:
        t = text.strip()
        if not t:
            continue
        line = t
        nm = name_of()
        for m in DIM.finditer(t):
            add(page, m.group(1), f"м (×{m.group(2)})", nm or t, bbox, line)
        for m in VAL.finditer(t):
            add(page, m.group(1), m.group(2), nm or t, bbox, line)
        if ULINE.match(t) and not re.search(r"\d", t):
            q.append((t, nm))
            continue
        if NLINE.match(t):
            num = NLINE.match(t).group(1)
            if q:
                unit, un = q.pop(0)        # FIFO: значения в порядке единиц
                add(page, num, unit, un or t, bbox, line)
            else:                          # единица в заголовке/контекстной строке
                for back in ctx[-4:]:
                    um = re.search(UNIT, back)
                    if um:
                        add(page, num, um.group(0), (nm + " " + back[-30:]).strip(), bbox, line)
                        break
            continue
        ctx.append(t)
        if len(ctx) > 4:
            ctx.pop(0)
    return out


def match_gt(teps, gt):
    """precision/recall по (value, page). GT — список {name,value,unit,page}."""
    matched = set()
    hits = 0
    for g in gt:
        for i, t in enumerate(teps):
            if i in matched:
                continue
            if t["page"] == g["page"] and abs(t["val"] - float(g["value"])) < 0.011:
                matched.add(i)
                hits += 1
                t["gt"] = True
                break
    for i, t in enumerate(teps):
        t.setdefault("gt", False)
    precision = hits / len(teps) if teps else 0
    recall = hits / len(gt) if gt else 0
    return hits, precision, recall


# ---------------- пайплайн A: текущий ----------------
def run_classic(doc_key):
    import pymupdf
    doc = DOCS[doc_key]
    t0 = time.time()
    ev("A", "open", doc=doc_key, msg="fitz.open")
    d = pymupdf.open(str(doc["path"]))
    pages = range(d.page_count) if doc["pages"] == "all" else doc["pages"]
    ev("A", "opened", doc=doc_key, n_pages=len(list(pages)), sec=round(time.time() - t0, 2))
    lines, n_tables = [], 0
    for p in pages:
        pg = d[p]
        t1 = time.time()
        tables = pg.find_tables().tables          # как в pdf_etl._extract_page_tables
        n_tables += len(tables)
        t2 = time.time()
        txt = pg.get_text("text") or ""           # без координат — как в pdf_etl
        t3 = time.time()
        ev("A", "page", doc=doc_key, page=p, chars=len(txt.strip()),
           tables=len(tables), find_tables=round(t2 - t1, 3),
           get_text=round(t3 - t2, 3))
        for ln in txt.splitlines():
            if ln.strip():
                lines.append((p, ln.strip(), None))
    d.close()
    tepp = tep_parse(lines)
    gt = [g for g in GT if g["doc"] == doc_key]
    hits, prec, rec = match_gt(tepp, gt)
    ev("A", "result", doc=doc_key, n_lines=len(lines), n_tables=n_tables,
       n_tep=len(tepp), gt_hits=hits, precision=round(prec, 3), recall=round(rec, 3),
       sec=round(time.time() - t0, 2), tepp=tepp)
    return tepp


# ---------------- пайплайн B: planlens ----------------
LOC = re.compile(r"^\[p(\d+)\.t(\d+) @ ([\d.,, ]+?)(?: r\d+)?\] (.*)$")


def run_planlens(doc_key):
    from planlens.tools import ReviewToolkit
    doc = DOCS[doc_key]
    t0 = time.time()
    kit = ReviewToolkit(max_chars=400000, drawing_tools=True)
    ev("B", "open", doc=doc_key, msg="ReviewToolkit")
    od = kit.call("open_document", {"source": str(doc["path"])})
    handle = od["handle"]
    ev("B", "opened", doc=doc_key, n_pages=od.get("n_pages"),
       by_kind=od.get("pages_by_kind"), sec=round(time.time() - t0, 2))
    pages = (range(od["n_pages"]) if doc["pages"] == "all" else doc["pages"])
    t_map = time.time()
    pm = kit.call("document_page_map", {"handle": handle})
    ev("B", "page_map", doc=doc_key, sec=round(time.time() - t_map, 2),
       rows=pm["rows"])
    lines = []
    for p in pages:
        t1 = time.time()
        rd = kit.call("read_document", {"handle": handle, "pages": p,
                                        "with_locations": True,
                                        "include_markups": False})
        for ln in rd["text"].splitlines():
            m = LOC.match(ln)
            if m:
                pg = int(m.group(1))
                bb = [float(x) for x in m.group(3).split(",")]
                lines.append((pg, m.group(4), bb))
        ev("B", "page", doc=doc_key, page=p,
           n_lines=len([l for l in lines if l[0] == p]),
           sec=round(time.time() - t1, 2))
    extra = {}
    if doc_key == "schema":
        t1 = time.time()
        try:
            dg = kit.call("drawing_geometry", {"handle": handle, "page": 15})
            extra["drawing_geometry_p15"] = dg.get("counts")
        except Exception as e:
            extra["drawing_geometry_p15"] = f"ERR {e}"
        ev("B", "drawing_geometry", doc=doc_key, **extra,
           sec=round(time.time() - t1, 2))
    t1 = time.time()
    fq = kit.call("find_quantities", {"handle": handle})
    ev("B", "find_quantities", doc=doc_key, n_mentions=fq.get("n_mentions"),
       quantities=fq.get("quantities", [])[:10], sec=round(time.time() - t1, 2))
    kit.close()
    tepp = tep_parse(lines)
    gt = [g for g in GT if g["doc"] == doc_key]
    hits, prec, rec = match_gt(tepp, gt)
    ev("B", "result", doc=doc_key, n_lines=len(lines), n_boxes=len(lines),
       n_tep=len(tepp), gt_hits=hits, precision=round(prec, 3), recall=round(rec, 3),
       sec=round(time.time() - t0, 2), tepp=tepp, extra=extra)
    return tepp


# ---------------- GT (моё «глазами»; пользователь перепроверяет) ----------------
GT_PATH = Path(__file__).parent / "gt.json"


def load_gt():
    return json.loads(GT_PATH.read_text(encoding="utf-8"))


GT = load_gt()

# ---------------- http ----------------
DPI = 96


def render_page(doc_key, page):
    import pymupdf
    fn = IMG / f"{doc_key}_{page}.png"
    if not fn.exists():
        d = pymupdf.open(str(DOCS[doc_key]["path"]))
        d[page].get_pixmap(dpi=DPI).save(str(fn))
        d.close()
    return str(fn.relative_to(OUT.parent)).replace("\\", "/")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            b = (Path(__file__).parent / "bench.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/gt.json":
            self._json(GT)
        elif u.path == "/docs":
            import pymupdf
            out = {}
            for k, v in DOCS.items():
                n = v["path"] and pymupdf.open(str(v["path"])).page_count
                out[k] = {"name": v["name"],
                          "pages": list(range(n)) if v["pages"] == "all" else list(v["pages"]),
                          "filename": v["path"].name}
            self._json(out)
        elif u.path.startswith("/img/"):
            m = re.match(r"/img/(\w+)_(\d+)\.png", u.path)
            render_page(m.group(1), int(m.group(2)))
            p = IMG / m.group(0)[5:]
            b = p.read_bytes() if p.exists() else b""
            self.send_response(200 if b else 404)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            while True:
                item = EVS.get()
                try:
                    self.wfile.write(f"data: {json.dumps(item, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except Exception:
                    break
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if urlparse(self.path).path == "/gt.json":
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            GT_PATH.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
            GT.clear()
            GT.extend(load_gt())
            self._json({"ok": True, "n": len(GT)})
            return
        if urlparse(self.path).path != "/run":
            self._json({"error": "not found"}, 404)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        doc_key, src = body["doc"], body["src"]
        if doc_key not in DOCS or src not in ("A", "B"):
            self._json({"error": "bad doc/src"}, 400)
            return
        fn = run_classic if src == "A" else run_planlens

        def w():
            ev(src, "start", doc=doc_key, msg=DOCS[doc_key]["name"])
            try:
                fn(doc_key)
            except Exception as e:
                ev(src, "error", doc=doc_key, msg=f"{type(e).__name__}: {e}")
            ev(src, "stop", doc=doc_key)

        threading.Thread(target=w, daemon=True).start()
        self._json({"ok": True})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    print(f"bench: http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
