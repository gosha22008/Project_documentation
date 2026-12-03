# -*- coding: utf-8 -*-
"""ui/dashboard_server.py — визуализация результатов работы системы PД→RAG.

Чистый stdlib (http.server) + psycopg2 — без новых pip-зависимостей, офлайн (без CDN).

Запуск:
    .venv\\Scripts\\python.exe -m ui.dashboard_server          # http://127.0.0.1:8765
    .venv\\Scripts\\python.exe -m ui.dashboard_server --port 9000

Вкладки:
    1. Обзор      — статус пайплайна (PDF/OCR/VLM/RAG/БД) + «Как пользоваться».
    2. ТЭП        — структурный (A) + векторный (C) поиск, авто-определение проекта
                    по кадастровому номеру / коду / ключевым словам, режим «Все ТЭП».
    3. Каталог ТЭП — каталог полей ТЭП с поиском.
    4. RAG-корпус — состав rag_chunks по проектам/документам.
"""
import argparse
import io
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


import psycopg2

from etl.rag_search import DB, search as rag_search


def _q(cur, sql, params=None):
    cur.execute(sql, params or [])
    return cur.fetchall()


def _project_code(pj):
    """Код проекта из имени папки РНС_<CODE>-...; устойчиво к именам без '_'."""
    parts = (pj or "").split("_")
    return parts[1].split("-")[0] if len(parts) > 1 else ""


def _canon_unit(u):
    u = (u or "").replace(" ", "").lower()
    return {"кв.м": "м²", "м2": "м²", "м²": "м²", "куб.м": "м³", "м3": "м³", "м³": "м³"}.get(u, u)


def _unit(u):
    """«—»/«-» в каталоге — заглушка «единицы нет», а не единица для показа."""
    u = (u or "").strip()
    return "" if u in ("—", "–", "-") else u


def _file_bytes(rel_key):
    """Файл ROOT/rel_key в байтах; None, если его нет.

    Защита: realpath обязан остаться под ROOT (без выхода через "..").
    Пути в корпусе ≤ 232 символов — длинными не становятся.
    """
    if not rel_key:
        return None
    cand = os.path.realpath(os.path.join(ROOT, rel_key.replace("/", os.sep)))
    root_real = os.path.realpath(ROOT)
    if not (cand == root_real or cand.startswith(root_real + os.sep)):
        return None
    if not os.path.isfile(cand):
        return None
    with open(cand, "rb") as f:
        return f.read()


# ---------------------------------------------------------------------------
# Добавление проекта: multipart-загрузка папки -> Documents/ + полный
# пайплайн (PDF -> OCR -> VLM -> чанки -> эмбеддинг -> pgvector) в потоке.
# Статус пишется в _UPLOAD["status"] (мутабельный dict), UI поллит его.
# ---------------------------------------------------------------------------
_UPLOAD = {"status": None, "lock": threading.Lock(), "thread": None}


def _upload_running():
    t = _UPLOAD["thread"]
    return bool(t is not None and t.is_alive())


def _new_upload_status(folder: str):
    return {
        "status": "running", "stage": "Загрузка файлов…", "name": folder,
        "folder": "", "started": time.time(), "total_sec": 0.0,
        "stages": {}, "ocr": {"rows": [], "n_done": 0, "total": 0},
        "vlm": {"rows": [], "n_done": 0, "total": 0, "model": ""},
        "error": None,
    }


def _upload_worker(name: str, stages=None):
    from etl import load_project
    st = _UPLOAD["status"]
    try:
        load_project.run_load_project_worker(name, st, stages=stages)
    except Exception as e:  # noqa: BLE001 — поток не молчит: ошибка видна в UI
        st.update(status="failed", error=f"{type(e).__name__}: {e}",
                  total_sec=round(time.time() - st["started"], 1))


def _default_vlm_model() -> str:
    """VLM-модель по умолчанию (для подписи вкладки). etl.config импортируем лениво."""
    try:
        from etl import config as etl_config
        return os.environ.get("VLM_MODEL_NAME") or etl_config.VLM_MODEL_NAME
    except Exception:  # noqa: BLE001
        return "—"


def _sanitize_folder_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "", name or "").strip(" .")
    return name or "Проект"


def _upload_start(name: str, stages=None) -> None:
    """Стартует поток пайплайна (после сохранения файлов или репроцессинга)."""
    st = _new_upload_status(_sanitize_folder_name(name))
    with _UPLOAD["lock"]:
        _UPLOAD["status"] = st
        _UPLOAD["thread"] = threading.Thread(
            target=_upload_worker, args=(name, stages), daemon=True)
        _UPLOAD["thread"].start()


def _lit_window(esc, text, lit, needle):
    """Окно ±250 символов вокруг литерального вхождения (для значений вне TEI)."""
    if lit < 0 or not needle:
        return "<div class='w'>" + esc(text[:400]) + "<br>…(в TEI и тексте не найдено, начало файла)…" + "</div>"
    a = max(0, lit - 250)
    return ("<div class='w'>" + esc(text[a:lit]) + "<mark>" + esc(needle) +
            "</mark>" + esc(text[lit + len(needle):lit + len(needle) + 250]) + "</div>")


def _xml_snippet_html(rel_key, text, search, value=None, ctx_blocks=3):
    """HTML-окно вокруг показателя в XML (TEI-блок с подсветкой).

    XML-заключения РНС — один файл ~18 МБ, ТЕИ идут подряд:
    `<TEI><Name>…</Name><Measure>…</Measure><Value>…</Value></TEI>`.
    Ищем поисковую строку (название показателя), находим её ТЕI-блок и
    показываем его + ctx_blocks соседей; искомый блок подсвечен. Если
    строки нет — берём первый ТЕI-блок (чтобы не показать пустое окно).
    """
    import html as _h
    name = os.path.basename(rel_key)
    blocks = [(m.start(), m.end()) for m in re.finditer(r"<TEI\b.*?</TEI\s*>", text, flags=re.S)]
    if not blocks:
        return ("<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
                "<title>Источник: " + _h.escape(name) + "</title></head>"
                "<body>В файле не найдено ни одного TEI-блока. "
                "<a href='/file?path=" + _h.escape(rel_key, quote=True) + "'>Открыть весь файл</a>.</body></html>")

    # Ищем НЕ по first-вхождению в файл (первое попадание часто в прозе),
    # а по <Name> конкретного TEI-блока (в XML двойное экранирование,
    # поэтому Name сравниваем после html.unescape); фолбэк — подстрока
    # где-нибудь в блоке, затем — текстовое окно по литеральному вхождению.
    def _norm(w):
        return " ".join((_h.unescape(w or "")).lower().split())

    def _numkey(x):
        s = re.sub(r"[^\d.,-]", "", str(x)).replace(",", ".")
        try:
            return format(float(s), ".6f").rstrip("0").rstrip(".")
        except ValueError:
            return re.sub(r"\D", "", str(x))

    s_norm = _norm(search)
    v_norm = _numkey(value) if value is not None else ""
    hi, found, lit = 0, False, -1
    if s_norm:
        # имя TEI: точное/вложенное совпадение (каталог может отличаться словами)
        for i, (a, b) in enumerate(blocks):
            nm = re.search(r"<Name>(.*?)</Name>", text[a:b], flags=re.S)
            if nm:
                nn = _norm(nm.group(1))
                if s_norm in nn or (nn and nn in s_norm):
                    hi, found = i, True
                    break
        if not found:
            for i, (a, b) in enumerate(blocks):
                if s_norm in _norm(text[a:b]):
                    hi, found = i, True
                    break
        if not found and v_norm:
            # последний шанс для XML: TEI-блок с тем же числовым значением
            for i, (a, b) in enumerate(blocks):
                vv = re.search(r"<Value>(.*?)</Value>", text[a:b], flags=re.S)
                if vv and _numkey(_h.unescape(vv.group(1))) == v_norm:
                    hi, found = i, True
                    break
        if not found:
            lit = text.find(search or "")
            if lit < 0 and value is not None:
                lit = text.find(str(value))
    idx_found = found
    if not found:
        body = _lit_window(_h.escape, text, lit,
                           (search or (str(value) if value is not None else "")).strip())
        return ("<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
                "<title>Источник: " + _h.escape(name) + "</title>"
                "<style>"
                "body{background:#0d1117;color:#dbe2ea;font:13px/1.5 Consolas,monospace;margin:0;padding:18px}"
                "h2{font-size:13px;color:#8b96a5;font-family:'Segoe UI',sans-serif;text-transform:uppercase;"
                "letter-spacing:.6px;margin:0 0 12px}.src{color:#8b96a5;font-size:12px;margin-bottom:14px;"
                "font-family:'Segoe UI',sans-serif}.w{white-space:pre-wrap;word-break:break-word;padding:8px 10px;"
                "border:1px solid #2d3646;border-radius:8px}mark{background:#4da3ff;color:#04121f;padding:0 3px;"
                "border-radius:3px}a{color:#4da3ff;text-decoration:none}</style></head><body>"
                "<h2>Источник показателя (фрагмент XML)</h2>"
                "<div class='src'><a href='/file?path=" + _h.escape(rel_key, quote=True)
                + "'>открыть весь файл XML</a> · " + _h.escape(name) + "</div>"
                + body
                + "<div class='src' style='margin-top:14px'>показатель в TEI не найден — окно по тексту файла"
                + (" и его окрестностям" if lit >= 0 else " (строка не найдена, начало файла)")
                + "</div></body></html>")
    lo = max(0, hi - ctx_blocks)
    ro = min(len(blocks), hi + ctx_blocks + 1)
    body = []
    for i in range(lo, ro):
        seg = _h.escape(text[blocks[i][0]:blocks[i][1]])
        cls = "b hi" if i == hi else "b"
        if i == hi:
            seg = "<mark>" + seg + "</mark>"
        body.append(f'<div class="{cls}">{seg}</div>')
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        "<title>Источник: " + _h.escape(name) + "</title>"
        "<style>body{background:#0d1117;color:#dbe2ea;font:13px/1.5 Consolas,monospace;"
        "margin:0;padding:18px}h2{font-size:13px;color:#8b96a5;font-family:'Segoe UI',sans-serif;"
        "text-transform:uppercase;letter-spacing:.6px;margin:0 0 12px}"
        ".src{color:#8b96a5;font-size:12px;margin-bottom:14px;font-family:'Segoe UI',sans-serif}"
        ".b{white-space:pre-wrap;word-break:break-word;padding:8px 10px;margin:6px 0;"
        "border:1px solid #2d3646;border-radius:8px}"
        ".b.hi{border-color:#4da3ff;background:rgba(77,163,255,.07)}"
        "mark{background:#4da3ff;color:#04121f;padding:0 3px;border-radius:3px}"
        "a{color:#4da3ff;text-decoration:none}</style></head><body>"
        "<h2>Источник показателя (фрагмент XML)</h2>"
        "<div class='src'><a href='/file?path=" + _h.escape(rel_key, quote=True)
        + "'>открыть весь файл XML</a> · " + _h.escape(name) + "</div>"
        + "\n".join(body)
        + "<div class='src' style='margin-top:14px'>показаны " + str(ro - lo)
        + " TEI-записей (из " + str(len(blocks)) + ") · подсветка — искомый показатель"
        + (" (поисковая строка не найдена в Name/TEI — показаны первые записи)" if not idx_found else "")
        + "</div></body></html>"
    )


def _parse_multipart(ct: str, body: bytes):
    """Мини-парсер multipart/form-data (stdlib его не даёт).

    Returns: (folder_name, [(rel_path, bytes), ...]) — файлы без верхнего
    сегмента имени папки (он и есть имя папки, берётся из первых путей).
    """
    import urllib.parse as _up
    m = re.search(r'boundary="?([^";]+)"?', ct or "")
    if not m:
        return "", []
    delims = b"--" + m.group(1).encode("latin-1", "replace")
    if body.count(delims) < 2:
        return "", []  # тело не из этого multipart-проброса (boundary не найден)
    files = []
    for part in body.split(delims):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        if b"filename" not in head:
            continue
        fm = re.search(rb'filename\*?="?([^";]+)"?', head)
        if not fm:
            continue
        fn = fm.group(1).decode("utf-8", "replace")
        if fn.startswith("utf-8''"):
            fn = _up.unquote(fn[7:])
        else:
            fn = _up.unquote(fn)
        segs = [s for s in fn.replace("\\", "/").split("/") if s and s not in (".", "..")]
        if not segs:
            continue
        files.append((segs, data))
    if not files:
        return "", []
    # Имя папки: сегмент, одинаковый во ВСЕХ первых позициях (webkitdirectory
    # кладёт в начало выбранный корень). Файлов < 2 — папки нет, дефолтное имя.
    folder = files[0][0][0] if len(files) > 1 and len({s[0][0] for s in files}) == 1 else None
    rels = [("/".join(s[1:]), d) for s, d in files] if folder else \
        [("/".join(s), d) for s, d in files]
    return folder or "Проект " + datetime.now().strftime("%Y-%m-%d_%H-%M"), rels


def _connect():
    return psycopg2.connect(**DB)


def _item_str(i):
    u = _unit(i.get("unit"))
    v = i.get("value")
    base = f"{i.get('name','')}={v}"
    return base + f" {u}" if u else base


def api_status():
    out = {"time": datetime.now().isoformat(timespec="seconds"), "db": {}, "pipeline": {}}
    conn = _connect()
    cur = conn.cursor()
    tables = ["projects", "buildings", "stages", "entrances", "documents",
              "document_versions", "tec_field_catalog", "tec_fields",
              "tec_field_variants", "tec_field_history", "rag_chunks"]
    for t in tables:
        cur.execute(f"select count(*) from {t}")
        out["db"][t] = cur.fetchone()[0]
    cur.execute("select count(*) from rag_chunks where embedding is null")
    out["db"]["rag_chunks_no_embedding"] = cur.fetchone()[0]
    cur.execute("""select indexname from pg_indexes where tablename='rag_chunks'
                   and indexdef ilike '%hnsw%'""")
    out["db"]["rag_hnsw_index"] = bool(cur.fetchone())
    cur.execute("""select project, count(*) from rag_chunks where doc_type='tep_field'
                   group by 1 order by 2 desc""")
    out["db"]["tep_by_project"] = {"%s" % p: c for p, c in cur.fetchall()}
    conn.close()
    # PDF
    try:
        manifest = json.load(open(os.path.join(ROOT, "data/processed/etl_output/pdf/manifest.json"),
                                  encoding="utf-8"))["files"]
    except Exception:
        manifest = {}
    pdf_stats = {"docs": len(manifest), "pages": 0, "textless_pages": 0, "per_project": {}}
    res_dir = os.path.join(ROOT, "data/processed/etl_output/pdf/results")
    if os.path.isdir(res_dir):
        for fn in os.listdir(res_dir):
            if not fn.endswith(".json"):
                continue
            try:
                rec = json.load(open(os.path.join(res_dir, fn), encoding="utf-8"))
                res = rec.get("result", {})
            except Exception:
                continue
            sp = rec.get("source_path") or res.get("source_path") or res.get("source_file", "")
            segs = sp.replace("\\", "/").split("/")
            folder = ""
            for i, s in enumerate(segs):
                if s == "Documents" and i + 1 < len(segs):
                    folder = segs[i + 1]
                    break
            proj = _project_code(folder) if folder.startswith("РНС_") else "Прочее"
            pages = res.get("pages") or []
            pdf_stats["pages"] += len(pages)
            pdf_stats["textless_pages"] += sum(1 for p in pages if p.get("textless"))
            pdf_stats["per_project"].setdefault(proj, {"docs": 0, "pages": 0, "textless": 0})
            pdf_stats["per_project"][proj]["docs"] += 1
            pdf_stats["per_project"][proj]["pages"] += len(pages)
            pdf_stats["per_project"][proj]["textless"] += sum(1 for p in pages if p.get("textless"))
    out["pipeline"]["pdf"] = pdf_stats
    # VLM-кандидаты
    img_dir = os.path.join(ROOT, "data/processed/etl_output/pdf/images")
    vlm_candidates = 0
    if os.path.isdir(img_dir):
        for d in os.listdir(img_dir):
            p = os.path.join(img_dir, d)
            if os.path.isdir(p):
                vlm_candidates += len([f for f in os.listdir(p) if f.lower().endswith((".png", ".jpg", ".jpeg", ".jpx"))])
    out["pipeline"]["vlm_candidates"] = vlm_candidates
    # run_summary
    def _summary(*paths):
        for rel in paths:
            p = os.path.join(ROOT, rel)
            if os.path.exists(p):
                try:
                    return json.load(open(p, encoding="utf-8")), rel
                except Exception:
                    pass
        return None, None
    s, src = _summary("data/processed/etl_output/ocr/run_summary.json",
                      "data/processed/ocr_smoke/run_summary.json")
    if s:
        out["pipeline"]["ocr"] = {k: s.get(k) for k in ("engine", "dpi", "ts", "total", "done", "cached", "errors", "empty_pages")}
        out["pipeline"]["ocr"]["source"] = src
    s, src = _summary("data/processed/vlm_smoke13/run_summary.json",
                      "data/processed/vlm_demo/run_summary.json")
    if s:
        out["pipeline"]["vlm"] = {k: s.get(k) for k in ("model", "ts", "total", "done", "cached", "errors", "repetition_loops")}
        out["pipeline"]["vlm"]["source"] = src
    # RAG-корпус
    conn = _connect()
    cur = conn.cursor()
    cur.execute("select doc_type, count(*) from rag_chunks group by 1")
    out["pipeline"]["rag_by_type"] = {k: v for k, v in cur.fetchall()}
    cur.execute("select count(*) from rag_chunks")
    out["pipeline"]["rag_total"] = cur.fetchone()[0]
    conn.close()
    out["time_s"] = round(time.time() % 10000, 1)
    return out


def _fmt_value(fv):
    """Компактное текстовое представление field_value для UI."""
    if not fv:
        return None
    val = fv.get("value")
    items = fv.get("items")
    vals = fv.get("values")
    if val is not None:
        u = _unit(fv.get("unit"))
        alt = fv.get("alt_values")
        s = f"{val} {u}".strip()
        if alt:
            s += f"  (варианты: {alt})"
        if vals:
            extras = [f"{v.get('name')} = {v.get('raw_value')}"
                      for v in vals if v.get("value") is None and v.get("raw_value")]
            if extras:
                s += "  [" + "; ".join(extras) + "]"
        return s
    if items:
        return "; ".join(_item_str(i) for i in items)
    if vals:
        names = [f"{v.get('name')} = {v.get('raw_value') or v.get('value')}"
                 for v in vals if v.get("raw_value") is not None or v.get("value") is not None]
        if names:
            return "; ".join(names)
    if fv.get("raw_value") is not None:
        return str(fv.get("raw_value"))
    return json.dumps(fv, ensure_ascii=False)[:200]


# ---------------------------------------------------------------------------
# Определение (дизамбигуация) проекта по вопросу инспектора.
# Идентификаторы берутся ИЗ БД, хардкода адресов/кадастров нет:
#   1. кадастровый номер в вопросе -> unique (ЕГРН: один номер = один объект)
#   2. короткое имя/код проекта (HH8851, 56В, Садовническая...) -> substring
#   3. описание объекта из XML («Объект: ...») -> совпадение ключевых слов
# Возврат: {"status": "ok"|"ambiguous"|"none", "candidates":[...], "reason": "..."}
# ---------------------------------------------------------------------------

def _proj_name(project_id: str) -> str:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "select chunk_text from rag_chunks where doc_type='tep_field' "
            "and project=%s and chunk_text like %s limit 1",
            (project_id, "%Объект: %"),
        )
        row = cur.fetchone()
        if row and "Объект: " in (row[0] or ""):
            import re as _re
            d = row[0].split("Объект: ", 1)[1]
            d = _re.split(r"\.?\s*Источник:", d)[0].strip().rstrip(".").strip()
            return d[:120]
    finally:
        conn.close()
    return project_id


def _project_cards() -> list:
    """Карточки всех проектов rag_chunks: код, имя, кадастры, n_TEP."""
    conn = _connect()
    cur = conn.cursor()
    cur.execute("select distinct project from rag_chunks order by 1")
    projs = [r[0] for r in cur.fetchall()]
    import re as _re
    cards = []
    for pj in projs:
        code = _project_code(pj)
        cur.execute(
            "select chunk_text from rag_chunks where doc_type='tep_field' "
            "and project=%s and chunk_text like %s limit 1",
            (pj, "%по адресу: %"),
        )
        row = cur.fetchone()
        desc = ""
        if row and "Объект: " in (row[0] or ""):
            d = row[0].split("Объект: ", 1)[1]
            desc = _re.split(r"\.?\s*Источник:", d)[0].strip().rstrip(".").strip()
        if not desc:
            cur.execute(
                "select chunk_text from rag_chunks where doc_type='tep_field' "
                "and project=%s and chunk_text like %s limit 1",
                (pj, "%Объект: %"),
            )
            row = cur.fetchone()
            if row and "Объект: " in (row[0] or ""):
                d = row[0].split("Объект: ", 1)[1]
                desc = _re.split(r"\.?\s*Источник:", d)[0].strip().rstrip(".").strip()
        cur.execute(
            "select field_value from rag_chunks where doc_type='tep_field' "
            "and project=%s and field_code='cadastral_number' limit 1", (pj,),
        )
        row = cur.fetchone()
        cadastrals = []
        if row and row[0] and row[0].get("items"):
            cadastrals = [str(i.get("value", "")) for i in row[0]["items"] if i.get("value")]
        cur.execute(
            "select count(*) from (select distinct field_code from rag_chunks "
            "where doc_type='tep_field' and project=%s) t", (pj,),
        )
        n_fields = cur.fetchone()[0]
        cur.execute(
            "select distinct doc_key from rag_chunks where project=%s", (pj,),
        )
        doc_tokens = set()
        for (dk,) in cur.fetchall():
            for t in _re.split(r"[^0-9a-zа-яё]+", (dk or "").lower()):
                if len(t) >= 3 and t not in ("xml", "pdf", "signature", "формате"):
                    doc_tokens.add(t)
        cards.append({
            "project": pj,
            "code": code,
            "name": desc or pj,
            "cadastrals": cadastrals,
            "tep_fields": n_fields,
            "_tokens": doc_tokens,
        })
    conn.close()
    return cards


def _norm_rus(s: str):
    """Список слов: нижний регистр, ё->е, без пунктуации."""
    s = (s or "").lower().replace("ё", "е").replace("—", " ").replace("-", " ")
    return [w for w in "".join(c if (c.isalnum() or c.isspace()) else " " for c in s).split()]

_STOP = {"какие", "какой", "какая", "какое", "как", "узнать", "скажи", "расскажи",
         "подскажи", "напиши", "дай", "есть", "был", "была", "в", "на", "во", "из", "по", "для",
         # общие слова: не должны «притягивать» объект по адресу/показателю
         "адрес", "адресу", "адреса", "строительная", "строительный", "строительного",
         "строительства", "здание", "здания", "объект", "объекта", "площадь", "площади",
         "участок", "участка", "кадастровый", "кадастровым", "номер", "номером",
         "раздел", "документация", "экспертизы", "пояснительная", "записка"}


def _cad_digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _extract_cadastrals(text: str) -> list:
    """Кадастровые номера РФ в вопросе (участок — 3 части, ОКС — 4)."""
    return re.findall(r"\b\d{2}:\d{2}:\d{6,7}(?::\d{1,6})?\b", text or "")


def resolve_project(query: str) -> dict:
    """Дисамбигуация проекта по тексту вопроса."""
    cards = _project_cards()
    if not cards:
        return {"status": "none", "candidates": [], "reason": "проектов нет"}
    q = (query or "").lower()

    # 1) кадастровый номер в вопросе — уникальный идентификатор (ЕГРН).
    # Парсим по ':' (прежний compact-regex резал номер неверно) и сравниваем
    # только цифры. Если кадастр в вопросе есть, но не найден — НЕ откатываемся
    # к ключевым словам (иначе молча выбирается чужой объект).
    cads = _extract_cadastrals(query)
    if cads:
        want = {_cad_digits(c) for c in cads}
        hits = [c for c in cards
                if any(_cad_digits(x) in want for x in c["cadastrals"])]
        if len(hits) == 1:
            return {"status": "ok", "candidates": hits,
                    "reason": "кадастровый номер " + cads[0] + " -> один объект"}
        if len(hits) > 1:
            return {"status": "ambiguous", "candidates": hits,
                    "reason": "кадастр " + cads[0] + " встречается в нескольких проектах"}
        return {"status": "none", "candidates": [],
                "reason": "кадастровый номер " + cads[0] + " не найден среди проектов"}

    # 2) код проекта (HH8851 и т.п.) прямо в вопросе
    code_hits = [c for c in cards if c["code"] and c["code"].lower() in q]
    if len(code_hits) == 1:
        return {"status": "ok", "candidates": code_hits,
                "reason": "код " + code_hits[0]["code"] + " указан в вопросе"}
    if len(code_hits) > 1:
        return {"status": "ambiguous", "candidates": code_hits,
                "reason": "в вопросе коды нескольких проектов"}

    # 3) ключевые слова: описатель объекта + имена документов проекта
    def _stem(w):
        return w[:6] if len(w) > 6 else w

    q = q.replace("жк", "жилой комплекс ")
    qw = set(_stem(w) for w in _norm_rus(q) if len(w) >= 4 and w not in _STOP)
    qw_small = set(w for w in _norm_rus(q) if len(w) >= 2)

    def score(card):
        words = set(_stem(w) for w in _norm_rus(card["name"])
                    if len(w) >= 4 and w not in _STOP)
        words |= {_stem(t) for t in card.get("_tokens", set())}
        hit = (qw & words)
        small_hit = {w for w in qw_small
                     if 2 <= len(w) <= 3 and w in card.get("_tokens", set())}
        return len(hit) + len(small_hit)

    scored = [(c, score(c)) for c in cards]
    best = max((sc for _, sc in scored), default=0)
    if best >= 2:
        hits = [c for c, sc in scored if sc == best]
        if len(hits) == 1:
            return {"status": "ok", "candidates": hits,
                    "reason": "ключевые слова -> только: " + hits[0]["name"][:60]}
        return {"status": "ambiguous", "candidates": hits,
                "reason": "ключевые слова совпали с %d проектами" % len(hits)}
    return {"status": "none", "candidates": [],
            "reason": "объект не определён однозначно (укажите кадастровый номер, адресу или код проекта)"}


_SECTION_NAMES = {
    "1": "1. Пояснительная записка", "2": "2. ПЗУ", "3": "3. АР / ТКР ЛО",
    "4": "4. КР", "5": "5. ИО", "6": "6. ТР", "7": "7. ПОС", "8": "8. ООС",
    "9": "9. ПБ", "10": "10. ОДИ", "10.1": "10.1. Безопасная эксплуатация",
    "11": "11. Смета", "12": "12. Иная документация", "expertise": "Заключение экспертизы",
    "other": "Прочее / вне разделов",
}
_SECTION_ORDER = {str(i): i for i in range(1, 13)}
_SECTION_ORDER["10.1"] = 10.5


def _tep_sort_key(r):
    """Раздел ПД → обязательные (О) → остальные → название."""
    return (_SECTION_ORDER.get(r.get("section"), 99),
            0 if r.get("status") == "О" else 1,
            (r.get("name") or "").lower())


def _oks_kind_for(conn, project):
    code = _project_code(project) or ("OTHER" if project == "Прочее" else "")
    cur = conn.cursor()
    cur.execute("select attributes->>'oks_kind' from projects where code=%s", (code,))
    row = cur.fetchone()
    return (row[0] if row and row[0] else "Н")


def _mandatory_coverage(cur, project, kind):
    arr = {"П": ["Н", "П"], "Л": ["Л"]}.get(kind, ["Н"])
    cur.execute("select count(distinct field_code) from tec_field_catalog "
                "where status='О' and oks_types && %s", (arr,))
    total_global = cur.fetchone()[0]
    cur.execute("select unnest(pd_sections) s, count(distinct field_code) from tec_field_catalog "
                "where status='О' and oks_types && %s group by 1", (arr,))
    total = {s: n for s, n in cur.fetchall()}
    cur.execute("select count(distinct c.field_code) "
                "from rag_chunks c join tec_field_catalog cat on cat.field_code=c.field_code "
                "where c.doc_type='tep_field' and c.project=%s and cat.status='О' and cat.oks_types && %s",
                (project, arr))
    found_global = cur.fetchone()[0]
    cur.execute("select unnest(cat.pd_sections) s, count(distinct c.field_code) "
                "from rag_chunks c join tec_field_catalog cat on cat.field_code=c.field_code "
                "where c.doc_type='tep_field' and c.project=%s and cat.status='О' and cat.oks_types && %s "
                "group by 1", (project, arr))
    found = {s: n for s, n in cur.fetchall()}
    return total, found, total_global, found_global


def api_tep(project=None, all_fields=True, query=None):
    # Если проект не выбран вручную, но есть вопрос — определяем объект по нему
    # (кадастр/код/адрес). Уверенно распознан -> только этот проект в выдаче.
    resolution = None
    if query:
        resolution = resolve_project(query)
        if not project and resolution["status"] == "ok":
            project = resolution["candidates"][0]["project"]
    conn = _connect()
    cur = conn.cursor()
    cur.execute("select field_code, field_name, unit, status from tec_field_catalog")
    cat_map = {c: (n, u, s) for c, n, u, s in cur.fetchall()}
    q = """
        select c.field_code,
               cat.field_name as cat_name, cat.field_group, cat.unit as cat_unit,
               c.field_value, c.project, c.doc_key, c.page, c.chunk_text,
               coalesce(c.section_code, c.field_value->>'section_code') as section_code,
               cat.status,
               pg.ps->>'section_code' as page_section,
               pg.ps->>'section_status' as page_status
        from rag_chunks c
        left join tec_field_catalog cat on cat.field_code = c.field_code
        left join lateral (
            select p.page_sections -> c.page::text as ps
            from rag_chunks p
            where p.doc_type = 'pdf_page' and p.doc_key = c.doc_key
              and c.page is not null
              and (p.page = c.page or p.pages @> jsonb_build_array(c.page))
            order by (p.page = c.page) desc
            limit 1
        ) pg on true
        where c.doc_type = 'tep_field'
    """
    params = []
    if project:
        q += " and c.project like %s"
        params.append(f"%{project}%")
    # Лучшее значение: выше confidence, затем не-needs_review, затем с числом.
    q += (" order by c.field_code, c.project,"
          " (c.field_value->>'confidence')::float desc nulls last,"
          " coalesce((c.field_value->>'needs_review')::boolean, true),"
          " (c.field_value->>'value') is null, c.doc_key, c.id")
    cur.execute(q, params)
    rows, seen = [], set()
    for (code, cname, group, cunit, fv, proj, doc_key, page, ctext,
         section, status, page_section, page_status) in cur.fetchall():
        fv = fv or {}
        base_name = cname or fv.get("field_name") or code
        base_unit = _unit(fv.get("unit")) or _unit(cunit)
        conf = fv.get("confidence")
        nr = fv.get("needs_review") or False
        src = (doc_key or "").split("/")[-1]
        doc_section = section or "other"
        # Раздел показываем по странице-источнику, если она размечена;
        # иначе — раздел документа. Страница без раздела — отдельная пометка.
        section = page_section or doc_section
        unclassified_page = page_status == "unclassified"
        # Несколько значений (values/items) — каждое отдельной строкой с именем и источником.
        subs = fv.get("values") or fv.get("items")
        if subs:
            for v in subs:
                val = v.get("value")
                raw = v.get("raw_value")
                unit = _unit(v.get("unit")) if v.get("unit") is not None else base_unit
                display = val if val is not None else raw
                sub_name = v.get("name") or base_name
                sub_code = ("residential_area" if code == "total_area" and "квартир" in sub_name.lower()
                            else code)
                cat_name, cat_unit, cat_status = cat_map.get(sub_code, (None, None, None))
                unit = unit or _unit(cat_unit)
                row = {
                    "field_code": sub_code, "name": cat_name or sub_name,
                    "field_name": cat_name or sub_name,
                    "raw_name": sub_name, "group": group,
                    "section": section, "section_name": _SECTION_NAMES.get(section, section),
                    "doc_section": doc_section, "page_section": page_section,
                    "page_status": page_status, "unclassified_page": unclassified_page,
                    "status": cat_status or status, "custom": sub_code.startswith("custom_"),
                    "unit": unit,
                    "value": (f"{display} {unit or ''}".strip() if display is not None else None),
                    "json_value": {"value": val, "unit": unit, "raw_value": raw,
                                   "confidence": conf, "needs_review": nr},
                    "confidence": conf, "needs_review": nr, "project": proj, "source": src,
                    "doc": doc_key or "", "page": page,
                    "text": (f"Показатель (ТЭП): {sub_name} = "
                             f"{display if display is not None else ''} {unit or ''}".strip()),
                }
                key = (proj, sub_code, val if val is not None else raw, _canon_unit(unit))
                if key not in seen:
                    seen.add(key); rows.append(row)
        else:
            display_name = cname or fv.get("field_name") or code
            fname = fv.get("field_name")
            raw = fv.get("raw_name") or (fname if fname and fname != display_name else None)
            if raw and "в т.ч" in raw.lower() and len(re.findall(r"\d+[.,]\d+", raw)) >= 2:
                nr = True
            row = {
                "field_code": code, "name": display_name,
                "field_name": display_name, "raw_name": raw or display_name, "group": group,
                "section": section, "section_name": _SECTION_NAMES.get(section, section),
                "doc_section": doc_section, "page_section": page_section,
                "page_status": page_status, "unclassified_page": unclassified_page,
                "status": status, "custom": code.startswith("custom_"),
                "unit": base_unit, "value": _fmt_value(fv), "json_value": fv,
                "confidence": conf, "needs_review": nr, "project": proj, "source": src,
                "doc": doc_key or "", "page": page, "text": ctext or "",
            }
            key = (proj, code, fv.get("value") if fv.get("value") is not None else fv.get("raw_value"),
                   _canon_unit(base_unit))
            if key not in seen:
                seen.add(key); rows.append(row)
    rows.sort(key=_tep_sort_key)
    grouped = {}
    for r in rows:
        code = _project_code(r.get("project") or "?") or ("OTHER" if r.get("project") == "Прочее" else "?")
        grp = grouped.setdefault(code, {"project": r.get("project") or "?", "fields": []})
        grp["fields"].append(r)
    grouping, top_sections = [], None
    for code, g in sorted(grouped.items()):
        kind = _oks_kind_for(conn, g["project"])
        total, found, mandatory_total, mandatory_found = _mandatory_coverage(cur, g["project"], kind)
        sec_map = {}
        for r in g["fields"]:
            sec_map.setdefault(r["section"], []).append(r)
        sections = []
        for s in sorted(sec_map, key=lambda x: _SECTION_ORDER.get(x, 99)):
            # Внутри раздела: сначала обязательные (О), затем все остальные.
            fields = sorted(sec_map[s], key=lambda r: (
                0 if r.get("status") == "О" else 1,
                (r.get("name") or "").lower()))
            sections.append({
                "section": s, "name": _SECTION_NAMES.get(s, s),
                "count": len(fields), "fields": fields,
                "mandatory_count": sum(1 for f in fields if f.get("status") == "О"),
                "other_count": sum(1 for f in fields if f.get("status") != "О"),
                "mandatory_total": total.get(s, 0),
                "mandatory_found": found.get(s, 0),
            })
        entry = {"project": g["project"], "code": code, "name": _proj_name(g["project"]),
                 "oks_kind": kind, "fields": g["fields"], "sections": sections,
                 "mandatory_total": mandatory_total, "mandatory_found": mandatory_found}
        grouping.append(entry)
        if len(grouped) == 1:
            top_sections = sections
    conn.close()
    if resolution is None and not project:
        resolution = resolve_project(query or "")
    return {"project": project, "count": len(rows), "fields": rows,
            "grouping": grouping, "sections": top_sections, "resolution": resolution}


def _all_tep_rows(project_id: str) -> list:
    """Все показатели ТЭП проекта в форме structural_hits (для общего вопроса)."""
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "select distinct on (c.field_code, c.project) c.field_code, c.field_value, c.doc_key, c.page, c.chunk_text "
            "from rag_chunks c "
            "where c.doc_type='tep_field' and c.project=%s "
            "order by c.field_code, c.project,"
            " (c.field_value->>'confidence')::float desc nulls last,"
            " coalesce((c.field_value->>'needs_review')::boolean, true),"
            " (c.field_value->>'value') is null, c.doc_key, c.id",
            (project_id,),
        )
        out = []
        for code, fv, doc_key, page, text in cur.fetchall():
            fv = fv or {}
            out.append({
                "field_code": code,
                "value": fv.get("value"),
                "unit": fv.get("unit"),
                "items": fv.get("items"),
                "values": fv.get("values"),
                "alt_values": fv.get("alt_values"),
                "raw_value": fv.get("raw_value"),
                "needs_review": fv.get("needs_review"),
                "confidence": fv.get("confidence"),
                "project": project_id,
                "doc_key": doc_key,
                "doc": doc_key or "",
                "page": page,
                "source": (doc_key or "").split("/")[-1],
                "text": text,
                "field_name": fv.get("field_name"),
            })
    finally:
        conn.close()
    return out


def api_search(query, project=None, k=5):
    resolution = None
    if not project:
        resolution = resolve_project(query)
        if resolution["status"] == "ok":
            project = resolution["candidates"][0]["project"]
    res = rag_search(query, k=k, project=project)
    # составные значения (items-only) — компактный текст
    for h in res.get("structural_hits", []):
        if h.get("value") is None and h.get("items"):
            h["value"] = "; ".join(
                f"{i.get('name','')} = {i.get('value')}" for i in h["items"]
            )
            h.setdefault("confidence", None)
    # Общий вопрос («какие ТЭП») — синонимы не дали совпадений, но проект известен:
    # вернуть ВСЕ показатели проекта вместо пустого слоя A.
    if not res.get("structural_hits") and project:
        res["structural_hits"] = _all_tep_rows(project)
        for h in res["structural_hits"]:
            if h.get("value") is None and h.get("items"):
                h["value"] = "; ".join(
                    f"{i.get('name','')} = {i.get('value')}" for i in h["items"]
                )
        res["structural_all"] = True
    res["project_used"] = project
    res["resolution"] = resolution
    return res


def api_catalog(q=""):
    conn = _connect()
    cur = conn.cursor()
    c = """select field_code, field_name, field_group, unit, value_type from tec_field_catalog"""
    if q:
        like = f"%{q}%"
        cur.execute(c + " where field_code like %s or field_name ilike %s or field_group ilike %s",
                    [like, like, like])
    else:
        cur.execute(c)
    rows = [{"field_code": a, "name": b, "group": g, "unit": u, "type": t}
            for a, b, g, u, t in cur.fetchall() or []]
    cur.execute("select count(*) from tec_field_catalog")
    total = cur.fetchone()[0]
    conn.close()
    rows.sort(key=lambda r: (r["group"] or "", r["name"]))
    return {"count": len(rows), "total": total, "fields": rows}


def api_rag_corpus():
    conn = _connect()
    cur = conn.cursor()
    cur.execute("""select project, doc_key, doc_type, count(*) from rag_chunks
                   group by 1,2,3 order by 1,4 desc""")
    rows = cur.fetchall()
    conn.close()
    out = {"documents": [], "by_type": {}}
    for proj, doc_key, dtype, cnt in rows:
        out["documents"].append({
            "project": proj, "doc": doc_key.split("/")[-1] if "/" in (doc_key or "") else (doc_key or "?"),
            "type": dtype, "count": cnt,
        })
    tmap = {}
    for d in out["documents"]:
        tmap[d["type"]] = tmap.get(d["type"], 0) + d["count"]
    out["by_type"] = tmap
    return out


def doc_key_short(s):
    return s or ""


HTML = r"""
<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PД→RAG — контроль результатов</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--panel2:#1c2330;--line:#2d3646;--tx:#dbe2ea;
--mut:#8b96a5;--acc:#4da3ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--chip:#223044}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 "Segoe UI",system-ui,sans-serif}
header{display:flex;align-items:baseline;gap:14px;padding:14px 20px;border-bottom:1px solid var(--line);background:var(--panel)}
header h1{font-size:17px;margin:0;font-weight:600}
header .sub{color:var(--mut);font-size:12px}
nav{display:flex;gap:6px;padding:10px 20px 0}
nav button{background:transparent;border:1px solid var(--line);color:var(--mut);padding:7px 14px;
border-radius:8px 8px 0 0;cursor:pointer;font-size:13px;border-bottom:none}
nav button.on{background:var(--panel);color:var(--tx);border-color:var(--acc)}
main{padding:18px 20px 60px;max-width:1500px}
section.tab{display:none}
section.tab.on{display:block}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px;margin-bottom:18px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.card .n{font-size:26px;font-weight:700;letter-spacing:.5px}
.card .l{color:var(--mut);font-size:12px;margin-top:3px}
.card .s{color:var(--mut);font-size:11px;margin-top:6px}
.card.ok .n{color:var(--ok)} .card.warn .n{color:var(--warn)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:980px){.grid2{grid-template-columns:1fr}}
.panelbox{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:14px}
.panelbox h3{margin:0 0 10px;font-size:13px;text-transform:uppercase;letter-spacing:.8px;color:var(--mut)}
table{width:100%;border-collapse:collapse;font-size:13px}
th{color:var(--mut);text-align:left;font-weight:600;font-size:11px;text-transform:uppercase;
letter-spacing:.5px;padding:6px 8px;border-bottom:1px solid var(--line)}
td{padding:6px 8px;border-bottom:1px solid #232b38;vertical-align:top;word-break:break-word}
tr:hover td{background:#1a2230}
.num{text-align:right;font-variant-numeric:tabular-nums}
.badge{display:inline-block;padding:1px 8px;border-radius:9px;font-size:11px;font-weight:600}
.b-ok{background:#12351c;color:var(--ok)} .b-warn{background:#3a2c10;color:var(--warn)}
.b-bad{background:#3d1717;color:var(--bad)} .b-info{background:var(--chip);color:var(--acc)}
.mut{color:var(--mut)} .small{font-size:12px}
input,select{background:var(--panel2);border:1px solid var(--line);color:var(--tx);
padding:8px 10px;border-radius:8px;font-size:13px}
input:focus,select:focus{outline:1px solid var(--acc)}
button.act{background:var(--acc);border:none;color:#04121f;font-weight:700;padding:8px 16px;
border-radius:8px;cursor:pointer;font-size:13px}
button.act:hover{filter:brightness(1.1)}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.score{font-variant-numeric:tabular-nums;color:var(--acc);font-weight:600}
.ctx{white-space:pre-wrap;background:var(--panel2);border:1px solid var(--line);border-radius:8px;
padding:12px;font:12px/1.5 Consolas,monospace;max-height:320px;overflow:auto}
.src{color:var(--mut);font-size:11px}
.empty{color:var(--mut);padding:18px;text-align:center}
code{background:var(--panel2);padding:1px 5px;border-radius:4px;font-size:12px}
a.lnk{color:var(--acc);text-decoration:none;border-bottom:1px dotted #2d5b86}
a.lnk:hover{border-bottom-style:solid;filter:brightness(1.15)}
a.lnk code{background:transparent;border-bottom:none}
.spinner{color:var(--mut);padding:12px}
.drop{border:2px dashed var(--line);border-radius:12px;padding:44px 20px;text-align:center;
cursor:pointer;transition:.15s;position:relative}
.drop:hover{border-color:var(--acc)}
.drop.on{border-color:var(--acc);background:rgba(77,163,255,.06)}
.drop-in{font-size:15px;font-weight:600}
.drop .hint{margin-top:10px}
.drop input[type=file]{display:none}
.stg{display:flex;gap:8px;align-items:flex-start;padding:5px 0}
.stg .ico{width:18px;flex:none;text-align:center}
.stg .bar{height:6px;background:var(--panel2);border-radius:3px;flex:1;margin-top:5px;overflow:hidden}
.stg .bar i{display:block;height:100%;background:var(--acc);border-radius:3px;transition:width .4s}
.stg.cur .bar i{background:var(--warn)}
.stg.err .bar i{background:var(--bad)}
.tcol{font-variant-numeric:tabular-nums;color:var(--acc);font-weight:700;font-size:20px}
</style></head><body>
<header>
  <h1>PД → RAG — контроль результатов</h1>
  <span class="sub">инспекция систем обработки проектной документации · <span id="clock"></span></span>
</header>
<nav>
  <button class="on" data-t="t-add" onclick="tab('t-add',this)">0 · Добавить проект</button>
  <button data-t="t-overview" onclick="tab('t-overview',this)">1 · Обзор</button>
  <button data-t="t-tep" onclick="tab('t-tep',this)">2 · ТЭП / поиск</button>
  <button data-t="t-catalog" onclick="tab('t-catalog',this)">3 · Каталог ТЭП</button>
  <button data-t="t-rag" onclick="tab('t-rag',this)">4 · RAG-корпус</button>
</nav>
<main>
<section id="t-add" class="tab on">
  <div class="panelbox">
    <h3>Добавить проект: перетащите папку проекта (PDF + подписанные XML) в окно</h3>
    <div id="drop" class="drop"><div class="drop-in">Папка проекта сюда.<br>
      <span class="mut small">Файлы уйдут в <code>Documents/&lt;имя папки&gt;</code>, затем запустится полный пайплайн:
      PDF → OCR страниц без текста → VLM-описания чертежей → чанки → эмбеддинг BGE-M3 → Postgres (pgvector).</span></div>
      <span class="mut small" id="upl-model"></span></div>
  </div>
  <div id="upl-info" class="panelbox" style="display:none"><h3>Обработка</h3><div id="upl-body"></div></div>
</section>
<section id="t-overview" class="tab"><div class="spinner" id="ov-load">Загрузка…</div><div id="ov"></div></section>
<section id="t-tep" class="tab">
  <div class="panelbox">
    <h3>Вопрос инспектора</h3>
    <div class="row">
      <input id="q" size="52" placeholder="Напр.: сколько этажей? / площадь застройки / кадастровые номера"
             onkeydown="if(event.key==='Enter')doSearch()">
        <select id="proj">
          <option value="">Все проекты</option>
          <option value="HH8851">РНС_HH8851 · ЖК «Садовническая»</option>
          <option value="IH4970">РНС_IH4970 · очистные 56В</option>
          <option value="IH8568">РНС_IH8568 · завод пластмассы</option>
          <option value="Прочее">Прочее (объект 77:02:0007002)</option>
        </select>
      <select id="k"><option>3</option><option selected>5</option><option>8</option><option>10</option></select>
      <button class="act" onclick="doSearch()">Поиск A+C</button>
      <button class="act" style="background:var(--panel2);color:var(--tx);border:1px solid var(--line)" onclick="doBrowse()">Все ТЭП проекта</button>
    </div>
    <div class="small mut" id="search-info"></div>
  </div>
  <div class="panelbox"><h3>Слой A — структурный (точные значения по field_code)</h3><div id="sr-struct"></div></div>
  <div class="panelbox"><h3>Слой C — векторный (BGE-M3 + HNSW cosine)</h3><div id="sr-vector"></div></div>
  <div class="panelbox"><h3>Контекст для LLM (ответ формируется по нему)</h3>
    <div class="row small"><button class="act" style="padding:4px 10px;background:var(--panel2);color:var(--tx);border:1px solid var(--line)" onclick="copyCtx()">Копировать</button><span class="mut" id="cpy"></span></div>
    <div class="ctx" id="sr-ctx">(пусто — выполните поиск)</div></div>
</section>
<section id="t-catalog" class="tab">
  <div class="panelbox">
    <h3>Каталог полей ТЭП — ПП РФ 87 / Минстроя 446-пр, 117-пр, 341-пр, 928-пр</h3>
    <div class="row"><input id="catq" size="40" placeholder="фильтр: название, код, группа…"
      oninput="setTimeout(loadCatalog,250)"><span class="mut small" id="catn"></span></div>
  </div>
  <div class="panelbox"><div id="cat-wrap"></div></div>
</section>
<section id="t-rag" class="tab"><div class="spinner" id="rag-load">Загрузка…</div><div id="rag"></div></section>
</main>
<script>
function tab(id,btn){
  document.querySelectorAll('section.tab').forEach(s=>s.classList.remove('on'));
  document.querySelectorAll('nav button').forEach(b=>b.classList.remove('on'));
  document.getElementById(id).classList.add('on'); btn.classList.add('on');
  if(id==='t-add')initAdd();
  if(id==='t-overview')loadOverview(); if(id==='t-rag')loadRag(); if(id==='t-catalog')loadCatalog();
}
const esc=s=>(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmtN=v=>v==null?'—':(typeof v==='number'&&v%1!==0?v.toFixed(2):v);
async function get(u){const r=await fetch(u);return r.json()}
// Ссылка на исходный файл через дашборд: браузер блокирует file:// из http-страницы,
// поэтому файл отдаёт сам сервер (GET /file?path=...).
//   PDF -> встроенный просмотрщик браузера; #page=N — PDF-якорь (Chrome/Edge сами
//          скроллят к странице N по location.hash, серверу fragment не виден);
//   XML -> открывается как текст-исходник (Ctrl+F в браузере находит показатель).
function fileUrl(doc,page,search,val){if(!doc)return null;
  let u='/file?path='+encodeURIComponent(doc);
  if(search)u+='&search='+encodeURIComponent(search);
  if(val!=null&&val!=='')u+='&val='+encodeURIComponent(val);
  if(page)u+='#page='+String(page).replace(/^page/,'');
  return u}

function loadOverview(){
  const el=document.getElementById('ov');el.innerHTML='';
  get('/api/status').then(d=>{
    document.getElementById('ov-load').style.display='none';
    const pdf=d.pipeline.pdf||{}, prj=pdf.per_project||{};
    const card=(n,l,s,cls='')=>`<div class="card ${cls}"><div class="n">${n}</div><div class="l">${l}</div>${s?`<div class="s">${s}</div>`:''}</div>`;
    let h='<div class="cards">';
    h+=card(formatN(pdf.docs??0),'PDF-документов',pdfPerStr(prj));
    h+=card(formatN(pdf.pages??0),'страниц обработано');
    h+=card(formatN(pdf.textless_pages??0),'страниц без текста (цель OCR)','RapidOCR eslav', (pdf.textless_pages>0)?'warn':'');
    h+=card(formatN(d.pipeline.vlm_candidates??0),'VLM-кандидатов (картинок)','qwen2.5vl:32b');
    h+=card(formatN(d.pipeline.rag_total??0),'RAG-чанков в pgvector','HNSW cosine · '+
      (d.pipeline.rag_by_type?Object.entries(d.pipeline.rag_by_type).map(([k,v])=>k+'='+v).join(' · '):''));
    h+=card(formatN(d.db.tec_field_catalog??0),'полей в каталоге ТЭП','включая извлечённые custom','ok');
    h+='</div>';
    // пайплайн-карточки
    const ocr=d.pipeline.ocr||{}, vlm=d.pipeline.vlm||{};
    h+=`<div class="grid2"><div class="panelbox"><h3>PDF → markdown (этап 1)</h3>
      <table><tr><th>проект</th><th class="num">PDF</th><th class="num">страниц</th><th class="num">текстес</th></tr>
      ${Object.entries(prj).map(([p,v])=>`<tr><td><b>${esc(p)}</b></td><td class="num">${v.docs}</td><td class="num">${v.pages}</td><td class="num">${v.textless}</td></tr>`).join('')}
      </table></div>
      <div class="panelbox"><h3>OCR-fallback (RapidOCR PP-OCRv5 eslav)</h3>
      ${ocr.total!=null?`<div class="small">Цель: ${formatN(ocr.total)} страниц · сделано/кэш: <b>${formatN((ocr.done||0)+(ocr.cached||0))}</b> · ошибок: <b>${ocr.errors||0}</b> · dpi=${esc(ocr.dpi??'?')}<br><span class="src">${esc(ocr.source||'')} · ${esc((ocr.ts||'').slice(0,19))}</span></div>`
      :'<div class="small mut">сводка ещё не собрана (полный прогон в плане)</div>'}
      <div class="small" style="margin-top:8px"><span class="badge b-info">цель — все ${formatN(pdf.textless_pages??0)} страниц без текста</span></div></div></div>`;
    h+=`<div class="grid2"><div class="panelbox"><h3>VLM — описания чертежей (qwen2.5vl:32b)</h3>
      ${vlm.total!=null?`<div class="small">Смоук: <b>${formatN((vlm.done||0)+(vlm.cached||0))}</b> из ${formatN(vlm.total)} · циклов повторений: <b>${vlm.repetition_loops||0}</b> · ошибок: <b>${vlm.errors||0}</b><br>
      <span class="src">${esc(vlm.model||'')} · ${esc((vlm.ts||'').slice(0,19))}</span></div>`
      :'<div class="small mut">сводка ещё не собрана (полный прогон 505 картинок в плане)</div>'}</div>
      <div class="panelbox"><h3>БД pdtest (PostgreSQL 16 + pgvector)</h3>
      <table><tr><th>таблица</th><th class="num">строк</th></tr>
      ${Object.entries(d.db).filter(([k])=>!k.startsWith('rag_')).map(([k,v])=>`<tr><td><code>${esc(k)}</code></td><td class="num">${formatN(v)}</td></tr>`).join('')}
      </table>
      <div class="small" style="margin-top:8px">индекс HNSW <code>idx_rag_chunks_hnsw</code>: ${d.db.rag_hnsw_index?'<span class="badge b-ok">активен</span>':'<span class="badge b-bad">нет</span>'}
      · без эмбеддинга: <b>${d.db.rag_chunks_no_embedding??'—'}</b></div></div></div>`;
    h+=`<div class="panelbox"><h3>Как пользоваться</h3><div class="small">
<b>Вкладка 1 «Обзор»</b> — статус пайплайна: сколько PDF/страниц обработано, целей OCR/VLM, размер RAG-корпуса, таблицы БД, HNSW.<br>
<b>Вкладка 2 «ТЭП / поиск»</b> — введите вопрос инспектора («сколько этажей», «площадь застройки», «кадастровый номер»),
выберите проект → «Поиск A+C». Слой A даёт точные значения полей ТЭП, слой C — векторные фрагменты PDF.
Внизу — контекст, который получает LLM (кнопка «Копировать»). Кнопка «Все ТЭП проекта» выгружает все показатели проекта.<br>
<b>Вкладка 3 «Каталог ТЭП»</b> — справочник всех полей ТЭП (нормативные + custom) с поиском.<br>
<b>Вкладка 4 «RAG-корпус»</b> — из каких проектов/документов состоит поисковый корпус.<br>
<span class="mut"><b>PД</b> = проектная документация (сканы PDF + XML-заключения с ТЭП).
<b>RAG</b> (Retrieval-Augmented Generation) = по вопросу делается поиск по этим документам,
найденные значения/фрагменты становятся контекстом для ответа LLM.
<b>«Контроль результатов»</b> — этот дашборд: где система уже отработала, что нашла, что помечено на проверку.</span>
</div></div>`;
    el.innerHTML=h;
  }).catch(e=>{document.getElementById('ov-load').style.display='none';
    el.innerHTML=`<div class="empty">Ошибка загрузки: ${esc(e)}.<br>Нажмите <b>F5</b>, чтобы обновить страницу.<br><span class="mut">Если сервер не запущен: powershell -File C:\\Users\\public\\ragdash.ps1</span></div>`});
}
function pdfPerStr(prj){return Object.entries(prj).map(([p,v])=>p+': '+(v.pages??0)).join(' · ')}
function formatN(v){return v==null?'?':v}

function doSearch(){
  const q=document.getElementById('q').value.trim(); if(!q){alert('Введите вопрос');return}
  const proj=document.getElementById('proj').value, k=document.getElementById('k').value;
  document.getElementById('search-info').innerHTML='<span class="spinner">Поиск… (эмбеддинг запроса ~1–3 с)</span>';
  document.getElementById('sr-struct').innerHTML=''; document.getElementById('sr-vector').innerHTML='';
  fetch('/api/search', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({query:q, project:proj||null, k:parseInt(k)})}).then(r=>r.json()).then(d=>{
    window._lastStructAll=(d.structural_all && d.structural_hits)?d.structural_hits.length:null;
    if(proj) window._lastStructAll=null;
    window._lastProject=d.project_used||'';
    renderResolutionBanner(d.resolution, d.project_used, proj);
    renderStruct(d.structural_hits); renderVector(d.vector_hits);
    document.getElementById('sr-ctx').textContent=d.context||'(no context)';
  }).catch(e=>{document.getElementById('search-info').textContent='Ошибка: '+e});
}
function renderResolutionBanner(res, used, chosen){
  const el=document.getElementById('search-info');
  if(chosen){el.innerHTML='<span class="mut small">Показываем только проект: <b>'+esc(chosen)+'</b> (выбран вручную)</span>';return}
  if(!res){el.textContent='';return}
  if(res.status==='ok'){
    const c=res.candidates[0];
    const allFlag= (typeof window._lastStructAll!=='undefined' && window._lastStructAll)?' <span class="badge b-info">все '+ (window._lastStructAll||0)+' ТЭП</span>':'';
    el.innerHTML='<span class="badge b-ok">объект распознан: '+esc(c.name.slice(0,80))+'</span>'
      +(allFlag||'')+' <span class="mut small">по: '+esc(res.reason)+'</span>';
  }else if(res.status==='ambiguous'){
    el.innerHTML='<span class="badge b-warn">объект не определился однозначно</span> <span class="mut small">'+esc(res.reason)+' — результаты сгруппированы по проектам, выберите проект вручную: '+
      res.candidates.map(c=>esc(c.code)+' ('+c.tep_fields+' ТЭП, кад. '+(c.cadastrals.join(', ')||'—')+')').join(' · ')+'</span>';
  }else{
    el.innerHTML='<span class="badge b-info">объект не указан</span> <span class="mut small">'+esc(res.reason)+
      ' — показаны все проекты. Уточните адресом, кадастровым номером или кодом проекта.</span>';
  }
}
function itemSrcLink(r,it){
  const d=srcDoc(r); if(!d)return '';
  const name=String(d).split('/').pop();
  const isXml=/\.xml$/i.test(name);
  const page=it.page||r.page||null;
  const u=isXml?fileUrl(d,null,srcSearchTerm(r),(it.value!=null?it.value:''))
               :fileUrl(d,page,null,null);
  if(!u)return '';
  const fv=r.json_value||{};
  const sh=it.sheet||fv.sheet, bb=it.bbox||fv.bbox;
  let label=isXml?'фрагмент':('стр. '+(page||'?'));
  if(sh)label+=' · лист '+sh;
  let title=esc(d);
  if(bb&&bb.length===4)title+=' · bbox ['+bb.join(', ')+']';
  return `<a class="lnk src" href="${u}" target="_blank" title="${title}">${esc(label)}</a>`;
}
function subRowsHtml(items,r){
  if(!items||!items.length)return '';
  let prev=null, n=0;
  return items.map(it=>{
    const nm=it.name||'';
    if(nm===prev) return '';   // смысловой дубль (то же имя) — строку не показываем
    prev=nm; n++;
    return `<tr class="sub"><td class="mut">└ под-ТЭП ${n}</td>
      <td><b>${esc(nm)}</b>: ${esc(it.value!=null?it.value:it.raw_value)}${it.unit?` <span class="mut small">${esc(it.unit)}</span>`:''}</td>
      <td></td><td></td><td class="src">${itemSrcLink(r,it)}</td></tr>`;
  }).join('');
}
function ctxTepLine(f){
  const items=f.items||((f.json_value||{}).items)||null;
  const head=`- ${f.name} (${f.field_code})`+(f.confidence!=null?` [conf ${f.confidence}]`:'')
    +(f.needs_review?' [ПРОВЕРИТЬ]':'')+` [раздел: ${f.section||'other'}]`
    +(f.unclassified_page?' [страница без раздела]':'')
    +` [проект: ${projCode(f.project)}] [источник: ${f.source||''}]`;
  if(items&&items.length)
    return head+':\n'+items.map(i=>`    • ${i.name||''} = ${i.value??''}${i.unit?' '+i.unit:''}`).join('\n');
  return head+` = ${f.value??''}`;
}
let _secSeq=0;
function tepRowHtml(f){
  const iv=(f.json_value||{}).items||(f.json_value||{}).values;
  const st=f.status||'';
  const stb=st==='О'?'<span class="badge b-ok">О</span>':st==='У'?'<span class="badge b-info">У</span>':st?'<span class="badge">'+esc(st)+'</span>':'';
  const rn=(f.raw_name&&f.raw_name!==f.name)?`<div class="small mut">вариант: ${esc(f.raw_name)}</div>`:'';
  const uncl=f.unclassified_page?'<span class="badge b-warn" title="Страница-источник не отнесена к разделу ПД">страница без раздела</span>':'';
  const sec=f.section_name?`<div class="small mut">раздел: ${esc(f.section_name)}</div>`:'';
  const needUnit=f.unit&&!String(f.value||'').includes(f.unit);
  return `<tr><td><code>${esc(f.field_code)}</code> ${stb}${f.custom?'<span class="badge b-warn">custom</span>':''}${f.needs_review?'<span class="badge b-warn">review</span>':''}${uncl}<div class="small">${esc(f.name)}</div>${rn}${sec}</td>
    <td><b>${esc(f.value)}</b>${(!iv&&needUnit)?` <span class="mut small">${esc(f.unit)}</span>`:''}</td>
    <td class="src">${srcLink(f)}</td></tr>`;
}
function toggleOthers(id,btn){
  const el=document.getElementById(id);
  const open=el.style.display==='none';
  el.style.display=open?'':'none';
  btn.textContent=(open?'скрыть':'показать')+' остальные ('+(btn.dataset.n||'')+')';
}
function renderProjectSections(g){
  const secs=(g.sections||[]).map(s=>{
    const cov=s.mandatory_total?`${s.mandatory_found}/${s.mandatory_total}`:'—';
    const done=s.mandatory_total>0 && s.mandatory_found>=s.mandatory_total;
    const fields=s.fields||[];
    const mand=fields.filter(f=>f.status==='О');
    const others=fields.filter(f=>f.status!=='О');
    const head='<tr><th>показатель / код / статус</th><th>значение</th><th>источник</th></tr>';
    const mrows=mand.length?`<table>${head}${mand.map(tepRowHtml).join('')}</table>`
      :'<div class="small mut" style="margin:4px 0">обязательных ТЭПов в разделе не найдено</div>';
    let otherBlock='';
    if(others.length){
      const id='sec-'+g.code+'-'+(++_secSeq);
      otherBlock=`<div class="row" style="margin:8px 0 4px">
        <button class="act" type="button" data-n="${others.length}" onclick="toggleOthers('${id}',this)">показать остальные (${others.length})</button></div>
        <div id="${id}" style="display:none"><table>${head}${others.map(tepRowHtml).join('')}</table></div>`;
    }
    return `<div class="panelbox" style="margin:8px 0">
      <h3>${esc(s.name)} <span class="mut small">— ${s.count} показ.; обязательных ${cov}</span>
      ${s.mandatory_total?(done?'<span class="badge b-ok">все обязательные найдены</span>':'<span class="badge b-warn">не все обязательные</span>'):''}</h3>
      ${mrows}${otherBlock}</div>`;
  }).join('');
  return `<div class="row" style="margin:10px 0 4px"><span class="badge b-info">проект ${esc(g.code)}</span>
    <span class="small">${esc(g.name)}</span>
    <span class="badge b-ok">вид ОКС: ${esc(g.oks_kind||'?')}</span>
    <span class="mut small">обязательных: ${g.mandatory_found}/${g.mandatory_total}</span>
    <span class="mut small">${g.fields.length} показ.</span></div>`+secs;
}
function renderStruct(rows){
  const el=document.getElementById('sr-struct');
  if(!rows||!rows.length){el.innerHTML='<div class="empty">Точных совпадений по слою A нет — значение, вероятно, только в PDF-тексте (см. слой C).</div>';return}
  const groups={};
  rows.forEach(r=>{const c=projCode(r.project);(groups[c]=groups[c]||[]).push(r)});
  el.innerHTML=Object.entries(groups).map(([code,rs])=>
    `<div class="row" style="margin:8px 0 4px"><span class="badge b-info">проект ${esc(code)}</span><span class="mut small">${rs.length} показ.</span></div>
     <table><tr><th>field_code</th><th>значение</th><th class="num">conf</th><th>флаг</th><th>источник</th></tr>`+
    rs.map(r=>{const items=r.items||((r.json_value||{}).items)||((r.json_value||{}).values)||null;
      const rn=(r.raw_name&&r.raw_name!==r.field_name)?`<div class="small mut">вариант: ${esc(r.raw_name)}</div>`:'';
      return `<tr><td><code>${esc(r.field_code)}</code>${rn}${(items&&items.length)?` <span class="badge b-info">${items.length} под-ТЭП</span>`:''}</td>
     <td>${(items&&items.length)?'<span class="mut">↓</span>':`<b>${fmtVal(r.value)}</b>`}${(!items&&r.unit)?` <span class="mut small">${esc(r.unit)}</span>`:''}</td>
     <td class="num">${fmtN(r.conf!=null?r.conf:(r.confidence!=null?r.confidence:null))}</td>
     <td>${r.needs_review?'<span class="badge b-warn">needs_review</span>':'<span class="badge b-ok">ок</span>'}</td>
     <td class="src">${srcLink(r)}</td></tr>`
     + subRowsHtml(items,r)}).join('')+'</table>').join('');
}
// Путь к файлу-источнику (полный doc_key) для ссылки /file
function srcDoc(r){return r.doc||r.full_doc_key||(r.doc_key&&String(r.doc_key).includes('/')?r.doc_key:null)}
// Искать в XML имя показателя -> сервер покажет окно вокруг его TEI-блока
function srcSearchTerm(r){
  if(r.text&&r.text.indexOf('Показатель (ТЭП): ')===0)
    return r.text.split('. Объект:')[0].replace('Показатель (ТЭП): ','').replace(/ = .*$/,'').slice(0,60);
  return r.name||r.field_code||'';
}
function srcValue(r){
  const jv=r.json_value||{};
  if(jv.value!=null)return jv.value;
  if(r.value!=null&&typeof r.value!=='object')return r.value;
  return '';
}
function srcLink(r){
  const d=srcDoc(r);
  const name=d?d.split('/').pop():(r.source||'');
  if(!name)return '';
  const isXml=/\.xml$/i.test(name);
  const u=fileUrl(d,(isXml?null:(r.page||null)),(isXml?srcSearchTerm(r):''),(isXml?srcValue(r):null));
  const fv=r.json_value||{};
  const bb=fv.bbox;
  let title=esc(d||'');
  if(fv.sheet)title+=' · лист '+fv.sheet;
  if(bb&&bb.length===4)title+=' · bbox ['+bb.join(', ')+']';
  return u?`<a class="lnk src" href="${u}" target="_blank" title="${title}">${esc(name)}</a>`:esc(name);
}
let browseRows=[];
function doBrowse(){
  const sel=document.getElementById('proj').value;
  const q=document.getElementById('q').value.trim();
  const proj=sel||window._lastProject||'';
  const qs=[];
  if(proj) qs.push('project='+encodeURIComponent(proj));
  if(q) qs.push('query='+encodeURIComponent(q));
  document.getElementById('sr-struct').innerHTML='<div class="spinner">Загрузка…</div>';
  get('/api/tep'+(qs.length?'?'+qs.join('&'):'')).then(d=>{
    browseRows=d.fields||[];
    const res=d.resolution;
    if(res&&res.status==='ok'){
      document.getElementById('search-info').innerHTML='<span class="badge b-ok">объект распознан: '+esc((res.candidates[0].name||'').slice(0,80))+'</span> <span class="mut small">по: '+esc(res.reason)+'</span>';
    }else if(res&&res.status==='ambiguous'){
      document.getElementById('search-info').innerHTML='<span class="badge b-warn">объект не определён однозначно</span> <span class="mut small">'+esc(res.reason)+'</span>';
    }else{
      document.getElementById('search-info').innerHTML='';
    }
    const groups=d.grouping||[];
    if(groups.length){
      document.getElementById('sr-struct').innerHTML=groups.map(renderProjectSections).join('');
    }else{
      renderStruct(d.fields||[]);
    }
    const projCount=groups.length||1;
    document.getElementById('sr-vector').innerHTML='<div class="small mut">Режим «Все ТЭП» — структурный слой A, '+d.count+' показ. по '+projCount+' проекте(ам); сгруппировано по разделам ПД, полные дубли скрыты.</div>';
    document.getElementById('sr-ctx').textContent=['Показатели ТЭП:','',...(d.fields||[]).map(ctxTepLine)].join('\n');
  }).catch(e=>document.getElementById('sr-struct').innerHTML='<div class="empty">'+esc(e)+'</div>');
}
function projCode(p){const a=String(p||'').split('_');return a.length>1?(a[1].split('-')[0]||p):(p||'?')}
function parseVal(fv){if(!fv)return null; if(fv.value!=null)return fv.value; if(fv.items)return null; return null}
function fmtVal(v){return v==null?'(составное — items)':String(v)}
function renderVector(rows){
  const el=document.getElementById('sr-vector');
  if(!rows||!rows.length){el.innerHTML='<div class="empty">Векторных совпадений нет.</div>';return}
  el.innerHTML='<table><tr><th class="num">#</th><th>score</th><th>документ</th><th>стр</th><th>фрагмент</th></tr>'+
    rows.map((r,i)=>{
      const docName=r.doc_key?String(r.doc_key).split('/').pop():'';
      const docUrl=fileUrl(r.full_doc_key);           // документ -> весь файл
      const fragUrl=fileUrl(r.full_doc_key, r.page);  // фрагмент -> конкретная страница
      return `<tr><td class="num">${i+1}</td><td class="score">${r.score}</td>
     <td>${docUrl?`<a class="lnk" href="${docUrl}" target="_blank" title="${esc(r.full_doc_key||'')}"><code>${esc(docName)}</code></a>`:esc(docName)}${r.field_code?` <span class="badge b-info">${esc(r.field_code)}</span>`:''}</td>
     <td>${r.page??'—'}</td>
     <td class="small">${fragUrl?`<a class="lnk" href="${fragUrl}" target="_blank" title="Открыть стр ${esc(String(r.page))} в PDF">${esc((r.text||'').slice(0,260))}</a>`:esc((r.text||'').slice(0,260))}</td></tr>`;
    }).join('')+'</table>';
}
function copyCtx(){navigator.clipboard.writeText(document.getElementById('sr-ctx').textContent)
  .then(()=>{document.getElementById('cpy').textContent='скопировано ✓'});
  setTimeout(()=>document.getElementById('cpy').textContent='',1500)}

function loadCatalog(){
  get('/api/catalog?q='+encodeURIComponent(document.getElementById('catq').value.trim())).then(d=>{
    document.getElementById('catn').textContent=d.count+' из '+(d.total||d.count);
    document.getElementById('cat-wrap').innerHTML='<table><tr><th>код</th><th>наименование</th><th>группа</th><th>ед. изм.</th></tr>'+
     d.fields.map(f=>`<tr><td><code>${esc(f.field_code)}</code></td><td>${esc(f.name)}</td><td class="mut">${esc(f.group||'')}</td><td>${esc(f.unit||'')}</td></tr>`).join('')+'</table>';
  });
}
function loadRag(){
  const el=document.getElementById('rag');el.innerHTML='';
  get('/api/rag').then(d=>{
    document.getElementById('rag-load').style.display='none';
    const bt=d.by_type||{}, rows=d.documents||[];
    let h='<div class="cards">'+Object.entries(bt).map(([t,c])=>
      `<div class="card"><div class="n">${c}</div><div class="l">чанков: ${t}</div></div>`).join('')+'</div>';
    h+='<div class="panelbox"><h3>Чанки по проектам и документам</h3><table><tr><th>проект</th><th>документ</th><th>тип</th><th class="num">чанков</th></tr>'+
      rows.map(r=>`<tr><td class="mut small">${esc((r.project||'').slice(0,40))}</td><td>${esc(r.doc)}</td>
        <td><span class="badge b-info">${esc(r.type)}</span></td><td class="num">${r.count}</td></tr>`).join('')+'</table></div>';
    el.innerHTML=h;
  }).catch(e=>{document.getElementById('rag-load').style.display='none';
    el.innerHTML='<div class="empty">Ошибка загрузки: '+esc(e)+' — нажмите F5</div>';
  });
}
// ---------- Вкладка 0: добавление проекта (drop папки -> автопайплайн) ----------
let uplPoll=null, uplTick=null;
const STAGE_T=[['pdf','PDF: извлечение текстового слоя, таблиц, картинок'],
 ['ocr','OCR: страницы без текстового слоя (RapidOCR PP-OCRv5 eslav)'],
 ['vlm','VLM: описания чертежей и схем'],
 ['chunks','Сборка RAG-чанков (PDF + XML + OCR)'],
 ['embed','Эмбеддинг BGE-M3'],
 ['postgres','Запись в Postgres (pgvector + HNSW)']];
function fmtSec(s){s=Math.max(0,Math.round(s));const m=Math.floor(s/60);
 return m? m+' мин '+(s-60*m)+' с' : s+' с'}
function initAdd(){
  const d=document.getElementById('drop');
  if(d.dataset.init)return; d.dataset.init='1';
  const inp=document.createElement('input');
  inp.type='file'; inp.multiple=true;
  inp.setAttribute('webkitdirectory',''); inp.setAttribute('directory','');
  d.appendChild(inp);
  inp.addEventListener('change',()=>{ if(inp.files.length)sendFiles(inp.files); inp.value=''; });
  d.addEventListener('click',e=>{ if(e.target!==inp)inp.click(); });
  ['dragenter','dragover'].forEach(ev=>d.addEventListener(ev,e=>{e.preventDefault();e.stopPropagation();d.classList.add('on')}));
  ['dragleave','dragend'].forEach(ev=>d.addEventListener(ev,e=>{e.preventDefault();d.classList.remove('on')}));
  d.addEventListener('drop',e=>{e.preventDefault();e.stopPropagation();d.classList.remove('on');
    if(e.dataTransfer&&e.dataTransfer.files.length)sendFiles(e.dataTransfer.files);
    else alert('Перетащите файлы (или выберите папку кликом)');});
  get('/api/upload/status').then(s=>{
    if(s.vlm_model){document.getElementById('upl-model').textContent='VLM-модель: '+s.vlm_model;
      window._vlmModel=s.vlm_model;}
    if(s.status)renderStatus(s);
  }).catch(()=>{});
}
async function sendFiles(files){
  if(window._upl&&window._upl.status==='running'){alert('Идёт обработка другого проекта — дождитесь окончания');return}
  const fd=new FormData();
  for(const f of files)fd.append('file', f, (f.webkitRelativePath||f.name).split('\\').join('/'));
  const el=document.getElementById('upl-info'); el.style.display='block';
  document.getElementById('upl-body').innerHTML='<div class="spinner">Загрузка файлов на сервер…</div>';
  try{
    const r=await fetch('/api/upload',{method:'POST',body:fd});
    const d=await r.json();
    if(!r.ok)throw new Error(d.error||('HTTP '+r.status));
  }catch(e){
    document.getElementById('upl-body').innerHTML=
      '<div class="empty"><span class="badge b-bad">ошибка загрузки</span> '+esc(e)+'</div>';
    return;}
  startPoll();
}
function startPoll(){
  stopPoll();
  uplPoll=setInterval(()=>get('/api/upload/status').then(renderStatus).catch(()=>{}),1500);
  uplTick=setInterval(()=>{
    const st=window._upl;
    const el=document.getElementById('upl-time');
    if(st&&el&&st.status==='running')el.textContent=fmtSec(Date.now()/1000-st.started);
  },1000);
  get('/api/upload/status').then(renderStatus).catch(()=>{});
}
function stopPoll(){if(uplPoll){clearInterval(uplPoll);uplPoll=null}
 if(uplTick){clearInterval(uplTick);uplTick=null}}
function rowsBlock(title, rows, model){
  if(!rows||!rows.length)return '';
  const tot=(rows.reduce((a,r)=>a+(r.sec||0),0));
  let h=`<details style="margin-top:6px"><summary class="small"><b>${title}</b> · ${rows.length} · суммарно ${fmtSec(tot||(rows.length*0))}${model?' · '+esc(model):''}</summary><div style="max-height:220px;overflow:auto">
  <table><tr><th>элемент</th><th class="num">время</th><th class="num">симв.</th><th>статус</th></tr>`;
  h+=rows.map(r=>`<tr><td class="small">${esc(r.name||'')}</td>
    <td class="num">${r.sec!=null?fmtSec(r.sec):'—'}</td><td class="num">${r.chars??0}</td>
    <td>${r.err?`<span class="badge b-bad" title="${esc(r.err)}">ошибка</span>`
      :r.loop?'<span class="badge b-warn">повторы</span>'
      :r.cached?'<span class="badge b-info">кэш</span>'
      :'<span class="badge b-ok">ок</span>'}</td></tr>`).join('');
  return h+'</table></div></details>';
}
function renderStatus(s){
  const body=document.getElementById('upl-body');
  const st=s.status;
  if(!st){document.getElementById('upl-info').style.display='none';
    stopPoll();
    body.innerHTML='<div class="small mut">Загрузка не начиналась. Перетащите папку проекта в окно выше.</div>';
    return;}
  document.getElementById('upl-info').style.display='block';
  window._upl=st;
  const running=st.status==='running';
  const failed=st.status==='failed';
  const bcls=failed?'b-bad':(running?'b-warn':'b-ok');
  const btxt=failed?'сбой':(running?'обрабатывается':'готово');
  const curIdx=STAGE_T.findIndex(x=>st.stage===x[1]);
  const failIdx=failed?(curIdx>=0?curIdx:STAGE_T.length-1):99;
  let h=`<div class="row" style="align-items:baseline">
    <div class="tcol" id="upl-time">${running?fmtSec(Date.now()/1000-st.started):fmtSec(st.total_sec||0)}</div>
    <div><span class="badge ${bcls}">${btxt}</span> ${running? '<span class="spinner">·</span> ':''}
    <b>${esc(st.name||'')}</b>${st.folder&&st.folder!==(st.name||'')?' · <span class="mut small">'+esc(st.folder)+'</span>':''}
    <span class="mut small" style="margin-left:10px">этап: ${esc(st.stage||'')}</span></div></div>`;
  h+='<table><tr><th style="width:16px"></th><th>этап</th><th style="width:34%"></th><th class="num">прогресс</th></tr>';
  STAGE_T.forEach(([k,label],i)=>{
    const pr=(st.stages&&st.stages[k])||[0,0];
    const w=pr[1]>0?Math.min(100,Math.round(pr[0]/pr[1]*100)):(st.status==='done'?100:0);
    let ico='·', cls=failed&&i===failIdx?'err':(running&&i===curIdx?'cur':''), icode=ico;
    if(st.status==='done') ico='✓';
    else if(failed){ico=i<failIdx?'✓':'✗';}
    else if(i<curIdx) ico='✓';
    else if(i===curIdx) ico='⟳';
    h+=`<tr><td class="${cls==='cur'?'':''}">${ico}</td>
      <td class="small ${running&&i===curIdx?'':''}">${label}</td>
      <td><div class="bar" style="height:6px;background:var(--panel2);border-radius:3px;overflow:hidden">
        <i style="width:${w}%;display:block;height:100%;background:${failed&&i===failIdx?'var(--bad)':(running&&i===curIdx?'var(--warn)':'var(--acc)')}"></i></div></td>
      <td class="num small">${pr[1]>0?pr[0]+' / '+pr[1]:'—'}</td></tr>`;
  });
  h+'</table>';
  h+=rowsBlock('OCR по страницам', st.ocr&&st.ocr.rows, null);
  h+=rowsBlock('VLM по изображениям', st.vlm&&st.vlm.rows, (st.vlm&&st.vlm.model)||window._vlmModel);
  if(failed)h+=`<div class="empty" style="padding:10px"><span class="badge b-bad">ошибка</span> <span class="small">${esc(st.error||'')}</span></div>`;
  if(st.status==='done')h+=`<div class="row" style="margin-top:10px">
    <button class="act" onclick="stopPoll();tab('t-overview',document.querySelector('[data-t=t-overview]'));">Обзор</button>
    <button class="act" style="background:var(--panel2);color:var(--tx);border:1px solid var(--line)" onclick="stopPoll();document.getElementById('upl-info').style.display='none'">Закрыть</button>
    <span class="mut small">Новый проект появится во вкладке «ТЭП / поиск» (определится по кадастру/адресу)</span></div>`;
  body.innerHTML=h;
  if(!running)stopPoll();
}
document.getElementById('clock').textContent=new Date().toLocaleString('ru-RU');
initAdd();
loadOverview();
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        try:
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str))
        except Exception as e:
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))

    def do_GET(self):
        p = self.path.split("?")[0]
        try:
            if p in ("/", "/index.html"):
                self._send(200, HTML, "text/html; charset=utf-8")
            elif p == "/api/projects":
                self._json({"projects": _project_cards()})
            elif p == "/api/status":
                self._json(api_status())
            elif p == "/api/tep":
                qs = self.path.split("?", 1)[1] if "?" in self.path else ""
                proj = re.search(r"project=([^&]+)", qs)
                qm = re.search(r"query=([^&]+)", qs)
                import urllib.parse
                self._json(api_tep(
                    urllib.parse.unquote(proj.group(1)) if proj else None,
                    query=urllib.parse.unquote(qm.group(1)) if qm else None))
            elif p == "/api/catalog":
                qs = self.path.split("?", 1)[1] if "?" in self.path else ""
                m = re.search(r"q=([^&]*)", qs)
                q = m.group(1) if m else ""
                import urllib.parse
                self._json(api_catalog(urllib.parse.unquote(q)))
            elif p == "/api/rag":
                self._json(api_rag_corpus())
            elif p == "/api/upload/status":
                with _UPLOAD["lock"]:
                    st = _UPLOAD["status"]
                self._json({"running": _upload_running(), "status": st,
                            "vlm_model": _default_vlm_model()})
            elif p == "/file":
                import urllib.parse
                qpart = self.path.split("?", 1)[1] if "?" in self.path else ""
                m = re.search(r"path=([^&]+)", qpart)
                rel = urllib.parse.unquote(m.group(1)) if m else ""
                if not rel or ".." in rel.replace("\\", "/"):
                    self._send(400, json.dumps({"error": "bad path"}))
                    return
                data = _file_bytes(rel)
                if data is None:
                    self._send(404, json.dumps({"error": "file not found"}), "text/plain; charset=utf-8")
                    return
                name = os.path.basename(rel)
                lower = name.lower()
                sm = re.search(r"search=([^&]+)", qpart)
                search = urllib.parse.unquote(sm.group(1)) if sm else ""
                vm = re.search(r"val=([^&]+)", qpart)
                val = urllib.parse.unquote(vm.group(1)) if vm else None
                # XML + search/val: не отдаём файл целиком (18 МБ, одна строка 6,6 МВ),
                # а окно вокруг конкретного показателя (TEI-блок) с подсветкой.
                if lower.endswith(".xml") and (search or val):
                    html = _xml_snippet_html(rel, data.decode("utf-8", "replace"), search, value=val)
                    body = html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                ctype = ("application/pdf" if lower.endswith(".pdf")
                         else "text/plain; charset=utf-8" if lower.endswith(".xml")
                         else "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", "inline; filename*=UTF-8''" +
                                 urllib.parse.quote(name))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            else:
                self._send(404, json.dumps({"error": "not found"}))
        except Exception as e:
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))

    def _handle_upload(self):
        """multipart/form-data (FormData из UI): папка проекта -> Documents/ + пайплайн."""
        try:
            if _upload_running():
                self._send(409, json.dumps({"error": "уже идёт обработка проекта"}, ensure_ascii=False))
                return
            ln = int(self.headers.get("Content-Length", 0))
            if ln <= 0 or ln > 12 * 1024 ** 3:
                self._send(400, json.dumps({"error": "пустое тело или > 12 ГБ"}))
                return
            body = self.rfile.read(ln)
            folder, files = _parse_multipart(self.headers.get("Content-Type", ""), body)
            if not files:
                self._send(400, json.dumps({"error": "в загрузке нет файлов (папки)"}))
                return
            folder = _sanitize_folder_name(folder)  # один канонический путь: и диск, и worker
            # защита: realpath под ROOT без выхода через ".." (как в _file_bytes)
            target = os.path.realpath(os.path.join(ROOT, "Documents",
                                                   _sanitize_folder_name(folder)))
            if not target.startswith(os.path.realpath(ROOT) + os.sep):
                self._send(400, json.dumps({"error": "плохое имя папки"}))
                return
            os.makedirs(target, exist_ok=True)
            n = 0
            for rel, data in files:
                fp = os.path.realpath(os.path.join(target, *rel.split("/")))
                if not fp.startswith(target + os.sep):
                    continue
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, "wb") as f:
                    f.write(data)
                n += 1
            _upload_start(folder)
            self._json({"ok": True, "files": n, "folder": folder})
        except Exception as e:  # noqa: BLE001
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))

    def do_POST(self):
        if self.path.split("?")[0] == "/api/upload":
            self._handle_upload()
            return
        if self.path.split("?")[0] == "/api/reprocess":
            try:
                ln = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(ln) or b"{}")
                folder = (body.get("folder") or "").strip()
                if not folder:
                    self._json({"error": "folder required"}, 400)
                    return
                if not os.path.isdir(os.path.join(ROOT, "Documents", folder)):
                    self._json({"error": "folder not found"}, 404)
                    return
                if _upload_running():
                    self._json({"error": "already running"}, 409)
                    return
                stages = ["pdf", "ocr", "vlm", "chunks", "embed", "postgres"]
                if body.get("skip_ocr"):
                    stages.remove("ocr")
                if body.get("skip_vlm"):
                    stages.remove("vlm")
                _upload_start(folder, stages=tuple(stages))
                self._json({"ok": True, "folder": folder,
                            "skip_ocr": bool(body.get("skip_ocr")),
                            "skip_vlm": bool(body.get("skip_vlm"))})
            except Exception as e:
                self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"},
                                           ensure_ascii=False))
            return
        if self.path.split("?")[0] != "/api/search":
            self._send(404, json.dumps({"error": "not found"}))
            return
        try:
            ln = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(ln) or b"{}")
            q = (body.get("query") or "").strip()
            if not q:
                self._send(400, json.dumps({"error": "query required"}, ensure_ascii=False))
                return
            self._json(api_search(q, project=body.get("project") or None, k=int(body.get("k") or 5)))
        except Exception as e:
            self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))


class _SingleInstanceServer(ThreadingHTTPServer):
    # allow_reuse_address=False: на Windows SO_REUSEADDR позволяет ВТОРОМУ
    # инстансу тихо занять тот же порт (подключения разлетаются между старым
    # и новым — «фикс не применяется»). Better: второй запуск падает с
    # понятным сообщением.
    allow_reuse_address = False


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    try:
        srv = _SingleInstanceServer((args.bind, args.port), Handler)
    except OSError as e:
        print(f"Порт {args.port} уже занят — дашборд уже запущен "
              f"(http://{args.bind}:{args.port})."
              f" Остановите старый экземпляр или используйте --port {args.port + 1}.",
              flush=True)
        raise SystemExit(1)
    print(f"Dashboard: http://{args.bind}:{args.port}  (Ctrl+C — stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
