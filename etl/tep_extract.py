# -*- coding: utf-8 -*-
"""Полное извлечение ТЭП из уже разобранного текста (rag_chunks pdf_page).

Источник — текстовый слой + OCR + таблицы, собранные pdf_etl. Разбор строк:
  * markdown-таблицы (`| ... |`) и колонки по 2+ пробелам;
  * значения и единицы; неизвестные показатели -> custom-коды (не выбрасываются);
  * раздел ПД из пути документа.
Для PDF без pdf_page-чанков — fallback по координатам слов (pymupdf).

Запуск:
  python -m etl.tep_extract
  python -m etl.tep_extract --project HH8851 --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections import defaultdict
from difflib import get_close_matches
from pathlib import Path

import psycopg2
from psycopg2.extras import Json

from etl.config import DB, PROJECT_ROOT
from etl.rag_search import SYNONYMS
from etl.tep_audit import EXTRA_SYNONYMS, GENERIC_TOKENS

DOCS = PROJECT_ROOT / "Documents"
SECTION_MAP = {"10": "10.1", "11": "10", "12": "11", "13": "12"}
SECTION_NAMES = {
    "1": "1. Пояснительная записка", "2": "2. ПЗУ", "3": "3. АР / ТКР ЛО",
    "4": "4. КР", "5": "5. ИО", "6": "6. ТР", "7": "7. ПОС", "8": "8. ООС",
    "9": "9. ПБ", "10": "10. ОДИ", "10.1": "10.1. Безопасная эксплуатация",
    "11": "11. Смета", "12": "12. Иная документация",
    "expertise": "Заключение экспертизы", "other": "Прочее",
}
UNIT_RE = re.compile(
    r"(м²|м2|кв\.?\s?м|м³|м3|куб\.?\s?м|га|мм|см|км|м/с|кВт[·*]?ч|кВт|кВ[·*]?А|кВ|"
    r"МПа|Гкал/ч|Гкал|л/с|м³/сут|м3/сут|т/год|т/сут|т|кг|шт\.?|эт\.?|чел\.?|руб\.?|"
    r"%|доли|дн\.?|мес\.?|лет|мин|дБА|чел\.-дн\.)", re.I)
NUM_RE = re.compile(r"-?\d[\d\s\u00a0]*(?:[.,]\d+)?")
HEADERS = {"наименование", "показатель", "ед. изм.", "ед.изм", "№ п/п", "значение", "примечание", "единица измерения"}
# Идентификаторы с фиксированным форматом: числовой парсер строки принимает
# номер страницы/строки, поэтому берём значение только по шаблону.
_ID_RX = {
    "cadastral_number": re.compile(r"\b\d{2}:\d{2}:\d{6,7}(?::\d{1,6})?\b"),
    "cadastral_engineer_snils": re.compile(r"\b\d{3}-\d{3}-\d{3}[ -]\d{2}\b"),
}
CTX = ("технико-экономическ", "тэп", "показател", "характеристик", "наименование", "ед. изм", "№ п/п")


def norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", s).split())


def infer_section(rel: str) -> str:
    m = re.search(r"Раздел (\d+(?:\.\d+)?)", rel.replace("\\", "/"))
    if m:
        n = m.group(1).split(".")[0]
        return SECTION_MAP.get(n, n)
    if "Заключение экспертизы" in rel:
        return "expertise"
    low = rel.lower()
    for pat, sec in (("пзу", "2"), ("п3у", "2"), ("иос", "5"), ("пос", "7"), ("оос", "8"),
                     ("оди", "10"), ("тбэ", "10.1"), ("смет", "11"), ("гочс", "12"),
                     ("-пз", "1"), ("пз.", "1"), ("-ар", "3"), ("-кр", "4"), ("-тх", "6"), ("-пб", "9")):
        if pat in low:
            return sec
    return "other"


def unit_of(s: str) -> str:
    m = UNIT_RE.search(s or "")
    return re.sub(r"\s+", "", m.group(1)) if m else ""


def _cells_words(group):
    group = sorted(group)
    cells, cur, last_x1 = [], [], None
    for x0, x1, w in group:
        if last_x1 is not None and x0 - last_x1 > 12:
            cells.append(" ".join(cur)); cur = []
        cur.append(w); last_x1 = x1
    if cur:
        cells.append(" ".join(cur))
    return [c.strip() for c in cells if c.strip()]


def _row_from_cells(cells):
    if not cells:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)*\.?", cells[0]):
        cells = cells[1:]
    if not cells:
        return None
    units = [c for c in cells if UNIT_RE.fullmatch(c.strip())]
    nums = [(i, c) for i, c in enumerate(cells) if NUM_RE.search(c) and not UNIT_RE.search(c)]
    if not nums:
        return None
    vi, vraw = nums[-1]
    unit = units[-1] if units else unit_of(vraw)
    name = " ".join(c for i, c in enumerate(cells) if i != vi and c not in units).strip(" ,;:.-")
    if not name:
        return None
    val = NUM_RE.search(vraw)
    return {"name": name, "value_raw": vraw.strip(), "value": val.group(0).strip() if val else vraw.strip(),
            "unit": unit}


def _num_line(s: str) -> bool:
    return bool(re.fullmatch(r"[-+]?\d[\d\s\u00a0]*(?:[.,]\d+)?\*?", s.strip()))


HEADER_LINES = {"№", "п/п", "№ п/п", "наименование", "ед. изм.", "ед.изм", "единица измерения",
                "значение", "показатель", "в границах гпзу", "примечание"}
_PROSE = [
    re.compile(r"^(.{3,140}?)\s*[–—-]\s*([-+]?\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:" + UNIT_RE.pattern + r")?\s*[;.]?$", re.I),
    re.compile(r"^(.{3,140}?)\s*:\s*([-+]?\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:" + UNIT_RE.pattern + r")?\s*[;.]?$", re.I),
]


def line_rows(text: str):
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or len(line) > 180:
            continue
        for rx in _PROSE:
            m = rx.match(line)
            if not m:
                continue
            name = m.group(1).strip(" ,;:.-")
            unit = (m.group(3) or "").strip()
            if _is_te(name):
                out.append({"name": name, "value_raw": m.group(2), "value": m.group(2).strip(), "unit": unit})
            break
    return out


_TARGETS = [
    (re.compile(r"(\d+)\s*[- ]?этажн", re.I), "floors_count", "Этажность", "эт."),
    (re.compile(r"(\d+)\s*подземн\w*\s*этаж", re.I), "floors_underground_count", "Количество подземных этажей", "эт."),
    (re.compile(r"(\d+)\s*машино-?мест", re.I), "parking_spaces_count", "Количество машино-мест", "шт."),
    (re.compile(r"(\d+)\s*квартир", re.I), "residential_premises_count", "Количество квартир", "шт."),
]


def target_rows(text: str):
    out = []
    for rx, code, name, unit in _TARGETS:
        for m in rx.finditer(text or ""):
            out.append({"name": name, "code": code, "value_raw": m.group(1), "value": m.group(1), "unit": unit})
    return out


def rows_from_text(text: str):
    rows = []
    for block in re.split(r"\n\s*\n", text or ""):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        if any("|" in l for l in lines):
            for l in lines:
                cells = [c.strip() for c in l.strip("|").split("|") if c.strip()]
                r = _row_from_cells(cells)
                if r:
                    rows.append(r)
            continue
        # блок без пустых строк: режем по строкам-индексам (1, 1.1, 2, ...)
        segs, cur = [], []
        for l in lines:
            if re.fullmatch(r"\d+(?:\.\d+)*\.?", l):
                if cur:
                    segs.append(cur)
                cur = [l]
            else:
                cur.append(l)
        if cur:
            segs.append(cur)
        for seg in segs:
            if re.fullmatch(r"\d+(?:\.\d+)*\.?", seg[0]):
                seg = seg[1:]
            if not seg:
                continue
            vi = next((i for i in range(len(seg) - 1, -1, -1) if _num_line(seg[i])), None)
            if vi is None:
                continue
            unit = next((seg[i].strip() for i in range(len(seg) - 1, -1, -1)
                         if i != vi and UNIT_RE.fullmatch(seg[i].strip())), "")
            name = " ".join(l for i, l in enumerate(seg)
                            if i != vi and l != unit and l.lower() not in HEADER_LINES).strip(" ,;:.-")
            if not name:
                continue
            rows.append({"name": name, "value_raw": seg[vi].strip(), "value": seg[vi].strip().rstrip("*"), "unit": unit})
    return rows


def _is_te(name: str) -> bool:
    n = name.strip().lower()
    if len(n) < 3 or len(n) > 200 or not re.search(r"[а-я]", n):
        return False
    return n not in HEADERS and not n.startswith(
        ("итого", "всего", "примечание", "содержание", "введение", "приложение", "перечень", "общие сведения"))


class Matcher:
    def __init__(self, cur):
        cur.execute("select field_code, field_name, unit from tec_field_catalog")
        self.by_name, self.codes = {}, {}
        self.phrases = []

        def add_phrase(phrase, code):
            toks = frozenset(norm(phrase).split())
            if len(toks) >= 2 and not all(t in GENERIC_TOKENS for t in toks):
                self.phrases.append((toks, code))

        for code, name, unit in cur.fetchall():
            self.by_name.setdefault(norm(name), code)
            self.codes[code] = {"name": name, "unit": unit}
            add_phrase(name, code)
        for code, syns in list(SYNONYMS.items()) + list(EXTRA_SYNONYMS.items()):
            if code not in self.codes:
                continue
            for s in syns:
                self.by_name.setdefault(norm(s), code)
                add_phrase(s, code)
        self.names = list(self.by_name)
        seen, uniq = set(), []
        for toks, code in sorted(self.phrases, key=lambda p: len(p[0]), reverse=True):
            if (toks, code) not in seen:
                seen.add((toks, code)); uniq.append((toks, code))
        self.phrases = uniq
        self.unknown = {}

    def match(self, name: str):
        n = norm(name)
        if n in self.by_name:
            return self.by_name[n], False
        toks = frozenset(n.split())
        for phrase, code in self.phrases:
            if phrase <= toks:
                return code, False
        if len(n) >= 8:
            hit = get_close_matches(n, self.names, n=1, cutoff=0.86)
            if hit:
                return self.by_name[hit[0]], False
        code = "custom_" + hashlib.sha1(n.encode("utf-8")).hexdigest()[:10]
        self.unknown[code] = name[:300]
        return code, True


def _project_code(key: str) -> str:
    if key == "Прочее":
        return "OTHER"
    m = re.match(r"РНС_([A-Za-z0-9]+)-", key)
    return m.group(1) if m else "OTHER"


def _accept(r, known, context):
    if known:
        if r["unit"]:
            return True
        return bool(re.search(r"количеств|этаж|класс|категор|вид|тип|назначен|номер", r["name"].lower()))
    return bool(r["unit"]) and context


def _rows_for_page(text, matcher, section=None):
    context = any(k in (text or "").lower() for k in CTX)
    out, seen = [], set()
    for r in rows_from_text(text) + line_rows(text):
        if not _is_te(r["name"]) or len(r["name"].split()) > 16:
            continue
        code, custom = matcher.match(r["name"])
        id_rx = _ID_RX.get(code)
        if id_rx:
            # Строковый парсер мог разрезать «77:01:0002022» на имя и значение —
            # поэтому ищем идентификатор и в исходном тексте страницы.
            m = next((x for x in (id_rx.search(r["name"] or ""),
                                  id_rx.search(r.get("value_raw") or ""),
                                  id_rx.search(text or "")) if x), None)
            if not m:
                continue
            value = m.group(0)
            key = (code, value, "")
            if key in seen:
                continue
            seen.add(key)
            out.append({"field_code": code, "custom": False,
                        "field_name": matcher.codes.get(code, {}).get("name") or r["name"],
                        "raw_name": r["name"], "value": value, "raw_value": value, "unit": "",
                        "confidence": 0.9})
            continue
        if not _accept(r, not custom, context):
            continue
        unit = r["unit"] or (matcher.codes.get(code, {}).get("unit") or "")
        try:
            num = float(re.sub(r"[\s\u00a0]", "", r["value"]).replace(",", "."))
        except (TypeError, ValueError):
            num = None
        key = (code, num, unit)
        if key in seen:
            continue
        seen.add(key)
        out.append({"field_code": code, "custom": custom,
                    "field_name": matcher.codes.get(code, {}).get("name") or r["name"],
                    "raw_name": r["name"], "value": num, "raw_value": r["value"], "unit": unit,
                    "confidence": 0.9 if not custom else 0.6})
    # точечные показатели из прозы (этажность, машиноместа, квартиры)
    for r in target_rows(text):
        try:
            num = float(r["value"])
        except (TypeError, ValueError):
            continue
        key = (r["code"], num, r["unit"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"field_code": r["code"], "custom": False,
                    "field_name": matcher.codes.get(r["code"], {}).get("name") or r["name"],
                    "raw_name": r["name"], "value": num, "raw_value": r["value"], "unit": r["unit"],
                    "confidence": 0.75})
    return out


def _pdf_fallback(path: Path, matcher, section=None):
    import pymupdf
    out = []
    try:
        doc = pymupdf.open(str(path))
    except Exception:  # noqa: BLE001
        return out
    try:
        for pno, page in enumerate(doc, 1):
            words = page.get_text("words")
            groups, cur, cy = [], [], None
            for x0, y0, x1, y1, txt, *_ in words:
                if cy is None or abs(y0 - cy) <= 4:
                    cur.append((x0, x1, txt)); cy = y0 if cy is None else cy
                else:
                    groups.append(cur); cur = [(x0, x1, txt)]; cy = y0
            if cur:
                groups.append(cur)
            text = "\n".join(" | ".join(_cells_words(g)) for g in groups)
            for r in _rows_for_page(text, matcher, section):
                r["page"] = pno
                out.append(r)
    finally:
        doc.close()
    return out


def write_db(conn, cur, doc_key, project, section, rows):
    for r in rows:
        if r["custom"]:
            cur.execute(
                "insert into tec_field_catalog (field_code, field_name, field_group, unit, value_type, norm_ref, status) "
                "values (%s,%s,'custom',%s,'scalar','extracted','Р') on conflict (field_code) do nothing",
                (r["field_code"], r["raw_name"], r["unit"] or None))
    cur.execute("delete from rag_chunks where doc_key=%s and doc_type='tep_field'", (doc_key,))
    seen = set()
    for r in rows:
        key = (r["field_code"], r["value"], r["unit"], section)
        if key in seen:
            continue
        seen.add(key)
        cid = hashlib.sha1(f"{doc_key}#v3#{section}#{r['field_code']}#{r['value']}#{r.get('page')}".encode()).hexdigest()
        fv = {"field_name": r["field_name"], "raw_name": r["raw_name"], "value": r["value"],
              "raw_value": r["raw_value"], "unit": r["unit"], "section_code": section,
              "confidence": r["confidence"], "needs_review": r["custom"], "source": "pdf_text",
              "page": r.get("page")}
        chunk = (f"Показатель (ТЭП) [{SECTION_NAMES.get(section, section)}]: {r['raw_name']} = "
                 f"{r['raw_value']} {r['unit']}".strip() + f". Источник: {Path(doc_key).name} (стр. {r.get('page')})")
        cur.execute(
            "insert into rag_chunks (id, doc_key, doc_type, project, page, pages, field_code, field_value, chunk_text, section_code) "
            "values (%s,%s,'tep_field',%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
            "field_value=excluded.field_value, chunk_text=excluded.chunk_text, section_code=excluded.section_code",
            (cid, doc_key, project, r.get("page"), Json([r.get("page")]), r["field_code"], Json(fv), chunk, section))


def main(project_filter=None, dry=False) -> int:
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    matcher = Matcher(cur)
    pages = defaultdict(list)
    cur.execute("select doc_key, project, page, chunk_text from rag_chunks "
                "where doc_type='pdf_page' order by doc_key, page")
    for doc_key, project, page, text in cur.fetchall():
        pages[doc_key].append((page, text))
    totals, docs = defaultdict(int), 0
    for path in sorted(DOCS.rglob("*.pdf")):
        doc_key = "Documents/" + str(path.relative_to(DOCS)).replace("\\", "/")
        top = path.relative_to(DOCS).parts[0]
        project = "Прочее" if top == "ПД" else top
        pcode = _project_code(project)
        if project_filter and pcode.lower() != project_filter.lower():
            continue
        section = infer_section(doc_key)
        rows = []
        for page, text in pages.get(doc_key, []):
            for r in _rows_for_page(text, matcher, section):
                r["page"] = page
                rows.append(r)
        rows += _pdf_fallback(path, matcher, section)  # текстовый слой: координатная сетка
        totals[(pcode, section)] += len(rows)
        totals[(pcode, "ALL")] += len(rows)
        docs += 1
        if not dry and rows:
            write_db(conn, cur, doc_key, project, section, rows)
            conn.commit()
        print(f"{pcode:7} {section:9} {len(rows):4}  {path.name[:60]}")
    conn.commit()
    print("\nDOCS:", docs, "TOTALS:", {p: totals[(p, 'ALL')] for p in sorted({k[0] for k in totals})})
    conn.close()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.exit(main(a.project, a.dry_run))
