# -*- coding: utf-8 -*-
"""rag_search.py — гибридный поиск по RAG-корпусу (3 слоя).

Слои:
  A. Структурный: запрос -> field_code через синонимы/ключевые слова
     (каталог 93 ТЭП) + совпадение в тексте показателя -> точные значения.
  B. Фильтр: --project/--doc сужают векторный поиск.
  C. Векторный: BGE-M3 (1024d) → pgvector cosine top-k (HNSW).

Итоговая выдача — JSON: {"query", "structural_hits", "vector_hits", "context"}.
Запуск:
  python -m etl.rag_search "площадь застройки" 
  python -m etl.rag_search "сколько этажей" --project РНС_HH8851 --k 5
"""

import argparse
import io
import json
import sys

from etl.config import DB, EMBED_API, EMBED_MODEL


# ---------------------------------------------------------------------------
# Слой A: словари синонимов -> field_code (подмножество каталога 93,
# релевантное типовым вопросам инспектора). Точные названия — из каталога.
# ---------------------------------------------------------------------------

SYNONYMS = {
    "build_area": ["площадь застройки", "площадь основания", "footprint"],
    "building_height": ["высота здания", "высота строения", "какая высота"],
    "floors_count": ["этажность", "этажей", "сколько этажей", "этажность здания"],
    "floors_underground_count": ["подземных этажей", "подвальных этажей", "подземный этаж", "сколько подвальных"],
    "total_area": ["общая площадь", "общая площадь здания", "площадь здания"],
    "residential_area": ["жилая площадь", "площадь жилых", "жилые площади",
                         "общая площадь квартир", "площадь квартир",
                         "общая площадь жилых помещений", "площадь жилых помещений"],
    "residential_premises_count": ["количество квартир", "квартир", "квартиров"],
    "apartments_1k": ["однокомнатных", "1-комнатных", "однушек"],
    "apartments_2k": ["двухкомнатных", "2-комнатных"],
    "apartments_3k": ["трёхкомнатных", "3-комнатных", "трёхкомнатных"],
    "apartments_4k": ["четырёхкомнатных", "4-комнатных"],
    "nonresidential_area": ["нежилых помещений", "нежилая площадь", "нежилые помещения"],
    "parking_spaces_count": ["машино-мест", "парковочных", "паркинг", "автостоянка"],
    "construction_volume_total": ["строительный объём", "объём здания", "строительный объем"],
    "land_area_ha": ["площадь участка", "участка", "земельный участок", "площадь земли"],
    "walls_materials": ["материал стен", "стены из", "материалы стен", "из чего построено", "из чего стены"],
    "foundation_materials": ["фундамент", "материал фундамент"],
    "roof_materials": ["кровля", "материал кровли", "покрытие кровли"],
    "floor_materials": ["перекрытия", "материал перекрытий"],
    "cadastral_number": ["кадастровый номер"],
    "object_kind": ["вид объекта", "тип объекта"],
    "object_purpose": ["назначение объекта"],
    "energy_class": ["энергоэффективность", "класс энерго"],
    "specific_heat_consumption": ["тепловая энергия", "удельный расход тепловой"],
    "insulation_materials": ["утепление", "утеплитель", "изоляция стен"],
    "natural_light": ["естественная освещённость", "освещённость", "освещение квартир"],
    "throughput": ["пропускная способность", "пропускная"],
    "length_km": ["протяжённость", "длина линии", "км протяж"],
    "pipe_diameter": ["диаметр труб", "диаметры трубопроводов", "труб d="],
    "pipe_material": ["материал труб"],
    "pipes_count": ["количество трубопроводов"],
    "design_capacity": ["проектная мощность", "мощность"],
    "voltage_level": ["напряжение", "уровень напряжения", "кв лэп"],
    "power_line_type": ["тлэп", "тип лэп", "вл кл"],
    "traffic_intensity": ["интенсивность движения"],
    "estimated_cost_total": ["сметная стоимость", "стоимость", "смета", "стоимость всего"],
    "estimated_cost_smr": ["смета смр", "стоимость смр", "сметная смр"],
    "financing_amount": ["финансирование", "размер финансирования"],
    "financing_source": ["источник финансиров"],
    "construction_duration_months": ["срок строительства", "продолжительность строительства"],
    "seats_count": ["количество мест", "мест для", "посадочных мест"],
    "common_property_area": ["общего имущества"],
    "build_coefficient": ["коэффициент застройки"],
    "avg_apartment_cost": ["стоимость квартиры", "средняя стоимость квартиры"],
    "cost_per_sqm_living": ["стоимость 1 кв", "стоимость метра", "цена за квадрат"],
}

# нормализация запроса
def _norm(s: str) -> str:
    return " ".join(s.lower().replace("—", " ").split())


def _canon_unit(u: str) -> str:
    u = (u or "").replace(" ", "").lower()
    return {"кв.м": "м²", "м2": "м²", "м²": "м²", "куб.м": "м³", "м3": "м³", "м³": "м³"}.get(u, u)



_SYNONYMS_NORM = {}
for code, syns in SYNONYMS.items():
    for s in syns:
        _SYNONYMS_NORM[_norm(s)] = code


def match_field_codes(query: str) -> list:
    """Слой A: что field_code'ы упоминает запрос."""
    q = _norm(query)
    hits = []
    for syn, code in _SYNONYMS_NORM.items():
        if syn in q and code not in [h["field_code"] for h in hits]:
            hits.append({"field_code": code, "synonym": syn})
    # «общая площадь участка» -> только участок, не площадь здания
    if "участ" in q:
        hits = [h for h in hits if h["field_code"] != "total_area"]
    # «площадь квартир» -> площадь, а не количество; residential_area — первым
    if "площад" in q:
        hits = [h for h in hits if not h["field_code"].endswith("_count")]
        if "квартир" in q:
            hits = [h for h in hits if h["field_code"] not in ("residential_area", "total_area", "living_area")]
            hits.insert(0, {"field_code": "residential_area", "synonym": "площадь квартир"})
    return hits


def _oks_kind(cur, project: str):
    """Вид ОКС проекта (Н/П/Л) из projects.attributes; None если проект не задан."""
    if not project:
        return None
    cur.execute(
        "select attributes->>'oks_kind' from projects "
        "where (%s like '%%' || code || '%%') or (%s = 'Прочее' and code='OTHER') limit 1",
        (project, project))
    row = cur.fetchone()
    return row[0] if row and row[0] else None


def structural_search(cur, query: str, project: str = None, oks_kind: str = None) -> list:
    """Слой A: точные значения показателя из rag_chunks(doc_type='tep_field').

    Сначала учитывается вид ОКС: остаются только применимые коды каталога.
    """
    codes = match_field_codes(query)
    if not codes:
        return []
    out = []
    ph = ",".join(["%s"] * len(codes))
    q = f"""
        select c.field_code, c.field_value, c.doc_key, c.project, c.page, c.chunk_text,
               k.field_name as cat_name, k.unit as cat_unit
        from rag_chunks c
        join tec_field_catalog k on k.field_code = c.field_code
        where c.doc_type = 'tep_field' and c.field_code in ({ph})
    """
    params = [c["field_code"] for c in codes]
    if project:
        q += " and c.project like %s"
        params.append(f"%{project}%")
    if oks_kind:
        arr = {"П": ["Н", "П"], "Л": ["Л"]}.get(oks_kind, ["Н"])
        q += " and k.oks_types && %s"
        params.append(arr)
    q += (
        " order by c.field_code,"
        " (c.field_value->>'confidence')::float desc nulls last,"
        " coalesce((c.field_value->>'needs_review')::boolean, true),"
        " c.doc_key, c.page"
    )
    cur.execute(q, params)
    seen, per_code = set(), {}
    import re as _re
    for code, fv, doc_key, proj, page, text, cat_name, cat_unit in cur.fetchall():
        fv = fv or {}
        fname = fv.get("field_name")
        raw = fv.get("raw_name") or (fname if fname and fname != cat_name else None)
        unit = fv.get("unit") or cat_unit
        nr = fv.get("needs_review")
        if raw and "в т.ч" in raw.lower() and len(_re.findall(r"\d+[.,]\d+", raw)) >= 2:
            nr = True
        key = (code, fv.get("value"), _canon_unit(unit))
        if key in seen or per_code.get(code, 0) >= 5:
            continue
        seen.add(key)
        per_code[code] = per_code.get(code, 0) + 1
        out.append({
            "field_code": code,
            "value": fv.get("value"),
            "unit": unit,
            "items": fv.get("items"),
            "needs_review": nr,
            "confidence": fv.get("confidence"),
            "field_name": cat_name or fname,
            "raw_name": raw,
            "project": proj,
            "source": doc_key.split("/")[-1],
            "full_doc_key": doc_key,
            "doc": doc_key,
            "page": page,
            "text": text,
        })
    return out


# ---------------------------------------------------------------------------
# Слои B+C: векторный поиск
# ---------------------------------------------------------------------------

def _embed_query(query: str) -> list:
    import httpx
    resp = httpx.post(EMBED_API, json={"model": EMBED_MODEL, "input": [query]}, timeout=120)
    resp.raise_for_status()
    return resp.json()["data"][0]["embedding"]


def vector_search(cur, query: str, k: int = 5, project: str = None, doc: str = None) -> list:
    vec = _embed_query(query)
    vec_str = "[" + ",".join(f"{v:.8f}" for v in vec) + "]"
    q = """
        select doc_key, doc_type, project, page, field_code, field_value,
               chunk_text, 1 - (embedding <=> %(vec)s) as score
        from rag_chunks
        where embedding is not null
    """
    params = {"vec": vec_str, "k": k}
    if project:
        q += " and project like %(proj)s"
        params["proj"] = f"%{project}%"
    if doc:
        q += " and doc_key like %(doc)s"
        params["doc"] = f"%{doc}%"
    q += " order by embedding <=> %(vec)s limit %(k)s"
    cur.execute(q, params)
    out = []
    for doc_key, dtype, proj, page, code, fv, text, score in cur.fetchall():
        out.append({
            "doc_key": doc_key.split("/")[-1],
            "full_doc_key": doc_key,
            "doc_type": dtype,
            "project": proj,
            "page": page,
            "field_code": code,
            "score": round(float(score), 4),
            "field_value": fv,
            "text": (text or "")[:600],
        })
    return out


def rrf_fuse(structural: list, vector: list, k: int = 60, threshold: float = 0.0) -> list:
    """Reciprocal Rank Fusion: структурные ТЭП + векторные tep_field-хиты.

    score(d) = Σ 1/(k+rank). Точные совпадения слоя A получают вклад дважды
    (A и C), поэтому поднимаются над «похожими по смыслу» векторами.
    """
    scores, meta = {}, {}
    for rank, h in enumerate(structural, 1):
        key = (h.get("field_code"), h.get("project"))
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        meta.setdefault(key, h)
    for rank, h in enumerate((v for v in vector if v.get("doc_type") == "tep_field"), 1):
        key = (h.get("field_code"), h.get("project"))
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        fv = h.get("field_value") or {}
        meta.setdefault(key, {
            "field_code": h.get("field_code"),
            "value": fv.get("value"),
            "unit": fv.get("unit"),
            "items": fv.get("items"),
            "confidence": fv.get("confidence"),
            "needs_review": fv.get("needs_review"),
            "project": h.get("project"),
            "doc": h.get("full_doc_key"),
            "page": h.get("page"),
            "text": h.get("text"),
        })
    fused = []
    for key, sc in sorted(scores.items(), key=lambda kv: -kv[1]):
        if sc < threshold:
            continue
        m = dict(meta[key])
        m["rrf"] = round(sc, 6)
        fused.append(m)
    return fused


def search(query: str, k: int = 5, project: str = None, doc: str = None) -> dict:
    import psycopg2
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    oks_kind = _oks_kind(cur, project)
    structural = structural_search(cur, query, project=project, oks_kind=oks_kind)
    vect = vector_search(cur, query, k=k, project=project, doc=doc)
    # дедупликация: Tep-чанки, уже попавшие в vector — помечаем, не дублируем
    conn.close()
    context = "\n\n".join(
        f"[фрагмент {i}] (score={h['score']}, {h['doc_key']}"
        + (f", стр. {h['page']}" if h.get("page") else "")
        + ")\n" + h["text"]
        for i, h in enumerate(vect, 1)
    )
    return {
        "query": query,
        "oks_kind": oks_kind,
        "structural_hits": structural,
        "vector_hits": vect,
        "hybrid_hits": rrf_fuse(structural, vect),
        "context": context,
    }


def main(argv=None):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--project", default=None)
    ap.add_argument("--doc", default=None)
    args = ap.parse_args(argv)
    res = search(args.query, k=args.k, project=args.project, doc=args.doc)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
