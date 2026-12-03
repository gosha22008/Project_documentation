# -*- coding: utf-8 -*-
"""tmp_inspector_demo.py — демо RAG «инспектор на объекте».

Вопрос инспектора -> (A) структурный точный поиск по field_code
                    -> (C) гибридный векторный поиск (BGE-M3 + HNSW, фильтр проекта)
                    -> контекст для ответа LLM.

Ответ LLM (текущая модель-ассистент) формируется по найденным значениям вручную —
внешнего LLM-сервиса нет.
"""
import io
import sys

import psycopg2

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from etl.rag_search import DB, match_field_codes, vector_search

QUERY = "Какие ТЭП у ЖК на Садовнической улице, вл. 10?"
PROJECT_FILTER = "HH8851"  # РНС_HH8851 = ЖК «Садовническая» (ул. Садовническая, з/у 10/1)

conn = psycopg2.connect(**DB)
cur = conn.cursor()

print("=" * 78)
print("ВОПРОС ИНСПЕКТОРА:", QUERY)
print("Фильтр проекта (слой B):", PROJECT_FILTER)
print("=" * 78)

# ---- Слой A: структурный точный поиск -------------------------------------
codes = match_field_codes(QUERY)
print("\n[СЛОЙ A] Совпадения по каталогу ТЭП (синонимы):")
if codes:
    for c in codes:
        print("  -", c["field_code"], "<-", c["synonym"])
else:
    print("  (общий вопрос «какие ТЭП» -> берём ВСЕ field_code проекта из слоя A)")

cur.execute(
    """
    select distinct on (field_code) field_code, field_value, chunk_text
    from rag_chunks
    where doc_type = 'tep_field'
      and project like %s
    order by field_code, id
    """,
    [f"%{PROJECT_FILTER}%"],
)
struct = cur.fetchall()
print(f"[СЛОЙ A] Точные значения ТЭП проекта: {len(struct)} полей\n")
for code, fv, text in struct:
    fv = fv or {}
    val = fv.get("value")
    unit = fv.get("unit") or ""
    name = fv.get("field_name") or code
    items = fv.get("items")
    conf = fv.get("confidence")
    review = fv.get("needs_review")
    src = text.split("Источник:")[-1].strip() if "Источник:" in (text or "") else ""
    if val is not None:
        print(f"  {code:<32} {str(name).strip()[:58]:<60} = {val} {unit}")
    elif items:
        pairs = "; ".join(f"{i.get('name','?')}={i.get('value')}" for i in items)
        print(f"  {code:<32} {pairs}")
    else:
        print(f"  {code:<32} {str(name)[:60]} = {fv}")
    flags = []
    if conf is not None:
        flags.append(f"conf={conf}")
    if review:
        flags.append("needs_review")
    if src:
        flags.append(src[:44])
    if flags:
        print(f"  {'':32} [{', '.join(flags)}]")

# ---- Слой C: векторный поиск (гибрид: фильтр проекта + cosine) -------------
print("\n" + "=" * 78)
print("[СЛОЙ C] Векторный поиск (BGE-M3 1024d, pgvector HNSW cosine, top-6)")
print("=" * 78)
conn2 = psycopg2.connect(**DB)
cur2 = conn2.cursor()
vect = vector_search(cur2, QUERY, k=6, project=PROJECT_FILTER)
for i, h in enumerate(vect, 1):
    page = f", стр. {h['page']}" if h.get("page") else ""
    print(f"\n  #{i} score={h['score']}  {h['doc_key']}{page}"
          + (f"  [field: {h['field_code']}]" if h.get("field_code") else ""))
    print("      " + (h["text"] or "").replace("\n", " | ")[:300])
conn2.close()

# ---- Контекст для ответа LLM -----------------------------------------------
print("\n" + "=" * 78)
print("ИТОГО: структурных ТЭП:", len(struct), "| векторных фрагментов:", len(vect))
print("Контекст сформирован -> ответ LLM (модель-ассистент) см. в докладе.")
conn.close()
