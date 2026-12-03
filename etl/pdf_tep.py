# -*- coding: utf-8 -*-
"""Извлечение ТЭП из текстового слоя PDF (страницы pdf_page).

Дополняет XML-экстракцию: значения, которые есть только в PDF-тексте
(например, «Общая площадь земельного участка – 50 876 кв.м»), становятся
структурными чанками doc_type='tep_field' и находятся слоем A.
"""
import hashlib
import json
import re

from etl import config as etl_config

_NUM = r"(\d[\d\s\u00a0]{0,12}(?:[.,]\d+)?)"
# Единицы строго по типу показателя: площади — м²/га, объёмы — м³, этажи — эт.,
# высоты — только «м» (не м²). Без этого «Площадь застройки … (этажность 1)»
# давала build_area = 1 эт.
_U_AREA = r"(кв\.?\s?м\b|кв\.?\s?метр\w*|м\s?2\b|м²\b|га\b)"
_U_VOL = r"(м\s?3\b|м³\b|куб\.?\s?м\b)"
_U_FLOOR = r"(эт\.?\b|этаж\w*)"
_U_M = r"(м(?!\s?[²3]))"
_CAD = re.compile(r"\b\d{2}:\d{2}:\d{6,7}(?::\d{1,6})?\b")

_NAMES = {
    "land_area_ha": "Площадь земельного участка",
    "total_area": "Общая площадь здания",
    "build_area": "Площадь застройки",
    "construction_volume_total": "Строительный объём",
    "floors_count": "Количество этажей",
    "building_height": "Высота здания",
    "cadastral_number": "Кадастровый номер",
}

_PATTERNS = [
    ("land_area_ha", re.compile(
        r"(?:общая\s+)?площад[ьи]\s+(?:земельного\s+)?участка[^\d\n]{0,30}"
        + _NUM + r"\s*" + _U_AREA, re.I)),
    ("total_area", re.compile(
        r"общая\s+площад[ьи]\s+(?:здания|строения|объекта)[^\d\n]{0,30}"
        + _NUM + r"\s*" + _U_AREA, re.I)),
    ("build_area", re.compile(
        r"площад[ьи]\s+застройки[^\d\n]{0,30}" + _NUM + r"\s*" + _U_AREA, re.I)),
    ("construction_volume_total", re.compile(
        r"строительн\w+\s+об[ъь]?[её]м[^\d\n]{0,30}" + _NUM + r"\s*" + _U_VOL, re.I)),
    ("floors_count", re.compile(
        # единица опциональна: «этажность – 1.» без «эт.» — само число = этажи
        r"(?:количество\s+этажей|этажность)[^\d\n]{0,20}" + _NUM + r"\s*(?:" + _U_FLOOR + r")?", re.I)),
    ("building_height", re.compile(
        r"высот[аы]\s+(?:здания|строения)[^\d\n]{0,20}" + _NUM + r"\s*" + _U_M, re.I)),
]


def _num(s):
    try:
        return float(re.sub(r"[\s\u00a0]", "", s).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _unit(u: str) -> str:
    u = re.sub(r"\s+", "", u or "")
    return (u.replace("м2", "м²").replace("м3", "м³")
             .replace("кв.м", "м²").replace("куб.м", "м³"))


# «Лист 3 / 24», «Л.3», «лист N из 24» — номер листа из штампа страницы
_SHEET = re.compile(
    r"(?:лист|л[.\s]?)\s*(?:(?:№|номер|\sиз\s)?\s*)(\d{1,3})\s*(?=[/из])"
    r"|(?:лист|л[.\s]?)(\d{1,3})(?=\s|\n|[.,]|\Z)", re.I)


def _sheet_from_text(text: str):
    for m in _SHEET.finditer(text or ""):
        n = m.group(1) or m.group(2)
        if n and 0 < int(n) <= 999:
            return str(int(n))
    return None


def extract_teps_from_text(text: str, page=None, bbox=None, sheet=None) -> list:
    """Список ТЭП-кандидатов из одного текста (страницы).

    bbox — [x0, y0, x1, y1] (PDF-координаты) из page.search_for(значение);
    sheet — номер листа из штампа («Лист N / M»).
    Оба идут в field_value как якорь «фрагмент → документ + страница + лист + место».
    У каждого кандидата: match — найденная строка (для search_for) и
    sheet — лист страницы.
    """
    text = re.sub(r"[ \t]{2,}", " ", text or "")
    sheet = _sheet_from_text(text) if sheet is None else sheet
    out = []
    for code, rx in _PATTERNS:
        for m in rx.finditer(text):
            val = _num(m.group(1))
            if val is None or val <= 0:
                continue
            unit = _unit(m.group(2))
            out.append({
                "field_code": code,
                "field_name": _NAMES.get(code, code),
                "value": val,
                "unit": unit,
                "items": None,
                "confidence": 0.85,
                "needs_review": False,
                "page": page,
                "bbox": bbox,
                "sheet": sheet,
                "match": m.group(0).strip(),
            })

    items, seen = [], set()
    for m in _CAD.finditer(text):
        num = m.group(0)
        if num in seen:
            continue
        seen.add(num)
        ctx = text[max(0, m.start() - 90):m.end() + 50].lower()
        if "участ" in ctx:
            label = "Кадастровый номер (земельный участок)"
        elif any(w in ctx for w in ("здани", "сооружени", "объект")):
            label = "Кадастровый номер (объект)"
        else:
            label = "Кадастровый номер"
        items.append({"name": label, "value": num, "unit": "", "page": page,
                      "bbox": None})
    if items:
        out.append({
            "field_code": "cadastral_number",
            "field_name": _NAMES["cadastral_number"],
            "value": None,
            "unit": "",
            "items": items,
            "confidence": 0.90,
            "needs_review": False,
            "page": page,
            "bbox": bbox,
            "sheet": sheet,
            "match": "; ".join(i["value"] for i in items),
        })
    return out


def _page_text(pno: int, md_text: str, result: dict):
    """Текст pno-й страницы: markdown → OCR-кэш.

    OCR-кэш (etl_output/ocr/<doc_id>/page_N.ocr.json) берётся только если
    markdown пуст (скан). doc_id = idempotency key из result.
    """
    if (md_text or "").strip():
        return md_text
    dk = (result or {}).get("idempotency_key")
    if not dk:
        return None
    p = etl_config.ETL_OUTPUT_DIR / "ocr" / dk / f"page_{pno}.ocr.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d.get("text") or None


def _bbox_on_page(doc, pno: int, term: str):
    """PyMuPDF search_for(значение) первого вхождения на странице → bbox."""
    if not (doc and term):
        return None
    try:
        hits = doc[pno - 1].search_for(term)
    except Exception:  # noqa: BLE001
        return None
    if not hits:
        return None
    h = hits[0]
    return [round(h.x0, 1), round(h.y0, 1), round(h.x1, 1), round(h.y1, 1)]


def _pages(md: str) -> dict:
    parts = re.split(r"^## Страница (\d+)\s*$", md or "", flags=re.M)
    pages = {}
    for i in range(1, len(parts) - 1, 2):
        txt = re.sub(r"\n{3,}", "\n\n", parts[i + 1]).strip()
        pages[int(parts[i])] = txt
    return pages


def tep_chunk(rel_path: str, project: str, t: dict) -> dict:
    """ТЭП-кандидат -> rag_chunks-чанк (общий для pdf_result и backfill).

    Якорь в field_value: page, sheet («Лист N/M» штампа), bbox.
    t.page — страница, t.bbox — уже вычисленный bbox (None — нет).
    """
    pno = t.get("page")
    name = (rel_path or "").split("/")[-1]
    if t.get("items"):
        for i in t["items"]:
            i["bbox"] = t.get("bbox")
        val_str = "; ".join(f"{i['name']} = {i['value']}" for i in t["items"])
        payload = {"field_name": t["field_name"], "unit": "",
                   "items": t["items"], "confidence": t["confidence"],
                   "needs_review": t["needs_review"]}
    else:
        val_str = f"{t['value']} {t['unit']}".strip()
        payload = {"field_name": t["field_name"], "unit": t["unit"],
                   "value": t["value"], "confidence": t["confidence"],
                   "needs_review": t["needs_review"]}
    if t.get("bbox"):
        payload["bbox"] = t["bbox"]
    if t.get("sheet"):
        payload["sheet"] = t["sheet"]
    sheet_note = f", лист {t['sheet']}" if t.get("sheet") else ""
    text_chunk = (f"Показатель (ТЭП): {t['field_name']} = {val_str}. "
                  f"Источник: {name}" + (f" (стр. {pno}{sheet_note})" if pno else ""))
    return {
        "id": hashlib.sha1((rel_path + f"#pdft#{t['field_code']}")
                           .encode("utf-8")).hexdigest(),
        "doc_key": rel_path,
        "doc_type": "tep_field",
        "project": project,
        "page": pno,
        "pages": [pno] if pno else [],
        "field_code": t["field_code"],
        "field_value": payload,
        "chunk_text": text_chunk,
    }


def open_pdf_for_anchors(rel_path: str):
    """Открывает PDF из Documents/ только под bbox-якорь (без таблиц/картинок).

    Лень: открывается один раз для всех ТЭП документа; None — нет файла/ошибка.
    Вызывать из-за try/finally close.
    """
    try:
        from etl.pdf_etl import _open_pdf, _pdf_exists
    except ImportError:
        return None
    if not rel_path:
        return None
    abs_pdf = etl_config.PROJECT_ROOT / rel_path
    try:
        if not _pdf_exists(abs_pdf):
            return None
    except Exception:  # noqa: BLE001
        return None
    try:
        return _open_pdf(abs_pdf)
    except Exception:  # noqa: BLE001
        return None


def chunks_from_pdf_result(result: dict, rel_path: str, project: str) -> list:
    """PDF result -> структурные tep_field-чанки (для rag_build + worker).

    Якорь: page — в чанке; sheet и bbox — в field_value (см. tep_chunk).
    Страницы-сканы читаются из OCR-кэша (idempotency key в result).
    """
    md = result.get("markdown", "")
    out = []
    for pno, text in sorted(_pages(md).items()):
        out.extend(extract_teps_from_text(_page_text(pno, text, result) or text, page=pno))
    out = attach_bbox(out, rel_path)
    return [tep_chunk(rel_path, project, t) for t in out]


def attach_bbox(teps: list, rel_path: str) -> list:
    """Подставляет t['bbox'] через PyMuPDF search_for(t['match']).

    PDF открывается лениво; без bbox (нет файла/слоя) — None, не ошибка.
    """
    if not teps or not rel_path:
        return teps
    doc = open_pdf_for_anchors(rel_path)
    try:
        for t in teps:
            if not t.get("page"):
                continue
            bb = _bbox_on_page(doc, t["page"], t.get("match"))
            if not bb and t.get("items"):
                # match кадастра — «num1; num2» (не ищется): bbox по 1-му номеру
                bb = _bbox_on_page(doc, t["page"], t["items"][0]["value"])
            t["bbox"] = bb
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:  # noqa: BLE001
                pass
    return teps
