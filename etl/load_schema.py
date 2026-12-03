# -*- coding: utf-8 -*-
"""load_schema.py — идемпотентный backfill целевой схемы из RAG-корпуса.

Источник — `rag_chunks` (то, что уже распарсил ETL). Заполняет:
projects -> documents -> document_versions -> tec_fields (project-level).
Запуск:  python -m etl.load_schema
"""
import hashlib
import re
import sys

import psycopg2
from psycopg2.extras import Json

from etl.config import DB


def _project_code(pj: str) -> str:
    parts = (pj or "").split("_")
    return parts[1].split("-")[0] if len(parts) > 1 else "OTHER"


def _project_name(pj: str, text) -> str:
    if text and "Объект: " in text:
        d = text.split("Объект: ", 1)[1]
        d = re.split(r"\.?\s*Источник:", d)[0].strip().rstrip(".").strip()
        if d:
            return d[:256]
    return (pj or "Проект")[:256]


def _rel_doc(doc_key: str) -> str:
    parts = (doc_key or "").replace("\\", "/").split("/")
    return "/".join(parts[2:]) if len(parts) > 2 else (parts[-1] if parts else "")


def _doc_type(doc_key: str) -> str:
    s = (doc_key or "").lower()
    if "заключение" in s or "signature" in s or "экспертиз" in s:
        return "expertise_conclusion"
    if s.endswith((".jpg", ".jpeg", ".png")):
        return "drawing"
    if s.endswith(".xml"):
        return "cadastral_xml"
    return "pd_section"


def _source_kind(doc_key: str) -> str:
    s = (doc_key or "").lower()
    for ext, kind in ((".xml", "xml"), (".pdf", "pdf"), (".jpg", "jpg"), (".jpeg", "jpg")):
        if s.endswith(ext):
            return kind
    return "other"


def _method(doc_key: str) -> str:
    return {"xml": "xml_parser", "pdf": "pdf_text", "jpg": "vlm"}.get(_source_kind(doc_key), "import")


def _conf(fv) -> float:
    try:
        c = float((fv or {}).get("confidence"))
    except (TypeError, ValueError):
        c = 0.5
    return max(0.0, min(1.0, c))


def _bbox(fv) -> list:
    """bbox из field_value: топовый или первый с bbox в items."""
    if not isinstance(fv, dict):
        return None
    b = fv.get("bbox")
    if not b:
        for i in fv.get("items") or []:
            if isinstance(i, dict) and i.get("bbox"):
                b = i["bbox"]
                break
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return [round(float(v), 1) for v in b]
        except (TypeError, ValueError):
            return None
    return None


def main() -> int:
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    stats = {"projects": 0, "documents": 0, "versions": 0, "tec_fields": 0}

    projects = {}
    cur.execute("select distinct project from rag_chunks order by 1")
    for (pj,) in cur.fetchall():
        cur.execute(
            "select chunk_text from rag_chunks where doc_type='tep_field' "
            "and project=%s and chunk_text like %s limit 1", (pj, "%Объект: %"))
        row = cur.fetchone()
        name = _project_name(pj, row[0] if row else None)
        cur.execute("""
            insert into public.projects (owner_org, name, code, oks_type, lifecycle_phase, access_level)
            values ('imported', %s, %s, 'unknown', 'design', 'internal')
            on conflict (code) do update set name = excluded.name, updated_at = now()
            returning id
        """, (name, _project_code(pj)))
        projects[pj] = cur.fetchone()[0]
        stats["projects"] += 1

    # документы + по одной версии (v1) на документ
    doc_versions = {}
    cur.execute("select distinct project, doc_key from rag_chunks order by 1,2")
    for pj, doc_key in cur.fetchall():
        pid = projects.get(pj)
        if not pid or not doc_key:
            continue
        code = _rel_doc(doc_key)
        cur.execute("""
            insert into public.documents (project_id, code, title, doc_type)
            values (%s, %s, %s, %s)
            on conflict (project_id, code) do update
              set title = excluded.title, doc_type = excluded.doc_type, updated_at = now()
            returning id
        """, (pid, code, code.split("/")[-1][:500], _doc_type(doc_key)))
        did = cur.fetchone()[0]
        stats["documents"] += 1
        cur.execute("select id from public.document_versions where document_id=%s "
                    "order by version_number desc limit 1", (did,))
        vrow = cur.fetchone()
        if vrow:
            dv_id = vrow[0]
        else:
            cur.execute("""
                insert into public.document_versions
                    (document_id, project_id, status, lifecycle_phase, file_path,
                     file_hash, source_kind, change_reason)
                values (%s, %s, 'approved', 'design', %s, %s, %s, 'backfill rag_chunks')
                returning id
            """, (did, pid, doc_key, hashlib.sha1(doc_key.encode("utf-8")).hexdigest(),
                  _source_kind(doc_key)))
            dv_id = cur.fetchone()[0]
            stats["versions"] += 1
        doc_versions[(pj, doc_key)] = dv_id

    # ТЭП: одна строка на (документ, field_code), лучшее значение
    cur.execute("""
        select distinct on (project, doc_key, field_code)
               project, doc_key, field_code, field_value, chunk_text, page,
               field_value->>'section_code', field_value->>'raw_name'
        from rag_chunks
        where doc_type='tep_field'
        order by project, doc_key, field_code,
                 (field_value->>'confidence')::float desc nulls last,
                 coalesce((field_value->>'needs_review')::boolean, true),
                 (field_value->>'value') is null
    """)
    for pj, doc_key, code, fv, text, page, section, raw_name in cur.fetchall():
        pid = projects.get(pj)
        dv_id = doc_versions.get((pj, doc_key))
        if not pid or not dv_id or not fv:
            continue
        cur.execute("""
            insert into public.tec_fields
                (document_version_id, project_id, field_code, field_data, confidence,
                 extraction_method, source_page, source_fragment, source_bbox,
                 needs_review, review_status, section_code, raw_name)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)
            on conflict (document_version_id, field_code, building_id, entrance_id)
            do update set
                field_data = excluded.field_data,
                confidence = excluded.confidence,
                extraction_method = excluded.extraction_method,
                source_page = excluded.source_page,
                source_fragment = excluded.source_fragment,
                source_bbox = excluded.source_bbox,
                needs_review = excluded.needs_review,
                section_code = excluded.section_code,
                raw_name = excluded.raw_name,
                updated_at = now()
        """, (dv_id, pid, code, Json(fv), _conf(fv), _method(doc_key),
              page if (page and page > 0) else None,
              (text or "")[:2000],
              Json(_bbox(fv)) if _bbox(fv) else None,
              bool((fv or {}).get("needs_review")), section, raw_name))
        stats["tec_fields"] += 1

    conn.commit()
    cur.execute("select count(*) from public.tec_fields")
    total = cur.fetchone()[0]
    cur.execute("select count(*) from public.v_tec_fields_current")
    current = cur.fetchone()[0]
    conn.close()
    print(f"load_schema: {stats}; tec_fields total={total}, v_current={current}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
