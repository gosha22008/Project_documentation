# -*- coding: utf-8 -*-
"""Backfill ТЭП-якорей из уже сохранённых pdf_page-чанков (без переизвлечения PDF).

Берёт rag_chunks.doc_type='pdf_page', режет их по страницам (маркеры [стр. N]
в chunk_text), вытаскивает ТЭП (etl.pdf_tep) и привязывает якорь:
  page  — в чанке;
  sheet — «Лист N/M» из штампа (regex по тексту страницы);
  bbox  — PyMuPDF page.search_for(значение) (PDF открывается один раз;
          сканы без текстового слоя не найденные — bbox остаётся None).
Идемпотентность: id чанка не меняется (документ+field_code) — upsert
перезаписывает field_value (лист/bbox) и chunk_text, не трогая embedding.
Запуск:  python -m etl.pdf_tep_backfill [--doc <подстрока>]
"""
import argparse
import json
import re
import sys

import psycopg2

from etl.config import DB
from etl.pdf_tep import attach_bbox, extract_teps_from_text, tep_chunk
from etl.rag_build import _project_from_path

# «[стр. 12] текст…» — маркер 2+ страницы внутри мердж-чанка (pdf_pages_to_chunks)
_PAGE_MARK = re.compile(r"\[стр\.\s*(\d+)\]")


def _page_texts(chunk_text: str, default_page: int) -> list:
    """Чанк -> [(pno, text)]. Маркеры [стр.N] делят текст на страницы;
    текст до 1-го маркера — первая страница чанка (default_page);
    без маркеров — весь чанк одной страницей."""
    t = chunk_text or ""
    marks = list(_PAGE_MARK.finditer(t))
    out = []
    if marks:
        head = t[:marks[0].start()].strip()
        if head and default_page:
            out.append((default_page, head))
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(t)
            seg = t[m.end():end].strip()
            if seg:
                out.append((int(m.group(1)), seg))
    elif t.strip() and default_page:
        out.append((default_page, t.strip()))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", default=None, help="подстрока doc_key")
    args = ap.parse_args(argv)

    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    q = "select doc_key, project, page, chunk_text from rag_chunks where doc_type='pdf_page'"
    params = []
    if args.doc:
        q += " and doc_key like %s"
        params.append(f"%{args.doc}%")
    cur.execute(q, params)
    rows = cur.fetchall()
    conn.close()

    # (doc_key, field_code) -> лучший кандидат (по confidence; кадастр — merge)
    best = {}
    for doc_key, project, page, text in rows:
        for pno, page_text in _page_texts(text, page):
            if not page_text:
                continue
            for t in extract_teps_from_text(page_text, page=pno):
                key = (doc_key, t["field_code"])
                if key not in best:
                    best[key] = dict(t, project=project or _project_from_path(doc_key))
                    continue
                cur_b = best[key]
                if t["field_code"] == "cadastral_number":
                    known = {i["value"] for i in cur_b.get("items") or []}
                    for i in t.get("items") or []:
                        if i["value"] not in known:
                            cur_b["items"].append(dict(i))
                            known.add(i["value"])
                elif (t.get("confidence") or 0) > (cur_b.get("confidence") or 0):
                    best[key] = dict(t, project=cur_b["project"])

    # bbox по документу (PDF один раз на документ)
    by_doc = {}
    for (doc_key, _code), t in best.items():
        by_doc.setdefault(doc_key, []).append(t)
    for doc_key, teps in by_doc.items():
        attach_bbox(teps, doc_key)

    chunks = []
    for (doc_key, _code), t in best.items():
        chunks.append(tep_chunk(doc_key, t["project"], t))

    if not chunks:
        print("pdf_tep_backfill: новых ТЭП не найдено")
        return 0

    # upsert ТОЛЬКО field_value + chunk_text (embedded уже есть, id не меняется)
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    n = 0
    for c in chunks:
        cur.execute("""
            insert into public.rag_chunks
                (id, doc_key, doc_type, project, page, pages, field_code,
                 field_value, chunk_text)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (id) do update set
                project = excluded.project,
                page = excluded.page,
                pages = excluded.pages,
                field_value = excluded.field_value,
                chunk_text = excluded.chunk_text
        """, (c["id"], c["doc_key"], c["doc_type"], c.get("project"),
              c["page"], json.dumps(c.get("pages", [])),
              c.get("field_code"), json.dumps(c["field_value"], ensure_ascii=False),
              c["chunk_text"]))
        n += 1
        if n % 100 == 0:
            conn.commit()
    conn.commit()
    conn.close()
    with_bbox = sum(1 for c in chunks if c["field_value"].get("bbox"))
    with_sheet = sum(1 for c in chunks if c["field_value"].get("sheet"))
    print(f"pdf_tep_backfill: чанков={n}, bbox={with_bbox}, sheet={with_sheet}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
