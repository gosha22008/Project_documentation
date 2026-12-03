# -*- coding: utf-8 -*-
"""rag_build.py — сборка минимального RAG-корпуса в Postgres (pdtest).

Делает (идемпотентно):
 1. Чанкует markdown 5 ключевых PDF по страницам (## Страница N),
    сливая короткие страницы (корпус: ПЗ/ИРД, ПОД, РИ, обследование).
 2. Парсит 7 реальных XML (РНС/ЭПД) через etl.xml_etl.parse_xml_file:
    каждое ТЭП-значение (field_code из 93-кодового каталога) — отдельный
    чанк doc_type='tep_field' со структурированным field_value.
 3. Эмбедит все чанки BGE-M3 (1024d, L2=1) батчами по 16.
 4. Upsert-ит в pdtest.public.rag_chunks + HNSW (cosine).

Запуск:  python -m etl.rag_build [--limit N] [--pdf-only|--xml-only]
"""

import argparse
import glob
import hashlib
import io
import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from etl import config as etl_config

PROJECT_ROOT = etl_config.PROJECT_ROOT
from etl.config import DB, EMBED_API, EMBED_MODEL
from etl.pdf_tep import chunks_from_pdf_result
from etl.section_classify import SECTION_NAMES, classify_page
BATCH = 24  # 24×1200 симв. держится под лимитом сервиса (413 на длинных)

# 5 ключевых PDF-документов из реального корпуса
PDF_DOCS = [
    "1-3_77-314-25-П-ИРД.pdf",          # ПЗ ч.3 исходно-разрешительная (ЖК Садовническая)
    "ЖС-122-2025-П-ПЗ.2 .pdf",          # ПЗ ЖК-122
    "7-2_77-314-25-П-ПОД.pdf",          # Проект организации деятельности
    "3-2_77-314-25-П-РИ.pdf",           # Раздел ИХ (инженерные изыскания)
    "Обследование 2024-12-759-ТО.ТЗК 0512 последний.pdf",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. PDF → чанки по страницам
# ---------------------------------------------------------------------------

def _project_from_path(rel_path: str) -> str:
    """Имя проекта = сегмент РНС_... в пути (первый элемент под Documents/)."""
    m = re.search(r"РНС_[^/\\]+", rel_path or "")
    if m:
        return m.group(0)
    return "Прочее"


MAX_PAGE_CHARS = 4000  # жёсткий предел чанка: огромные «таблицы» (документ-рисунок)
                      # docling разворачивает в мегабайты — в RAG они бесполезны


def _page_sections(result: dict, pages: dict, rel_path: str) -> dict:
    """page -> пометка раздела ПД (из pdf_etl.pages[] или по тексту страницы)."""
    meta = {p.get("page"): p for p in (result.get("pages") or [])}
    out = {}
    for pno, txt in pages.items():
        m = meta.get(pno) or {}
        if m.get("section_status"):
            out[pno] = {k: m.get(k) for k in
                        ("section_code", "section_label", "section_status", "section_source")}
        else:
            out[pno] = classify_page(txt, rel_path)
    return out


def _chunk_section(page_sections: dict, pnos: list) -> dict:
    """Одна пометка на чанк: classified / partial / mixed / unclassified."""
    ps = [page_sections[p] for p in pnos]
    codes = {x.get("section_code") for x in ps if x.get("section_code")}
    if len(codes) == 1:
        code = next(iter(codes))
        status = "classified" if all(x.get("section_code") for x in ps) else "partial"
        source = "page" if any(x.get("section_source") == "page" for x in ps) else "document"
        label = SECTION_NAMES.get(code, "")
    elif len(codes) > 1:
        code, status, source, label = None, "mixed", "page", "Смешанные разделы"
    else:
        code, status, source, label = None, "unclassified", "none", "Не определён"
    return {"section_code": code, "section_label": label,
            "section_status": status, "section_source": source}


def pdf_pages_to_chunks(result: dict, rel_path: str) -> list:
    """Markdown result['markdown'] -> чанки по страницам (короткие страницы — слитые)."""
    md = result.get("markdown", "")
    project = _project_from_path(rel_path)
    parts = re.split(r"^## Страница (\d+)\s*$", md, flags=re.M)
    # parts: [преамбула, '1', text1, '2', text2, ...]
    pages = {}
    for i in range(1, len(parts) - 1, 2):
        pno = int(parts[i])
        text = re.sub(r"\n{3,}", "\n\n", parts[i + 1]).strip()
        text = re.sub(r"[ \t]{2,}", " ", text)
        pages[pno] = (len(text.replace("\n", "")) and text) or ""
    if not pages:
        return []

    page_sec = _page_sections(result, pages, rel_path)
    chunks = []
    buf, buf_pages, buf_no = [], [], 0
    for pno in sorted(pages):
        txt = pages[pno]
        if len(re.sub(r"\s", "", txt)) > 8000:
            # страница-рисунок: docling разворачивает в мегабайты табличных пайпов —
            # оставляем только начало (заголовки/подписи), остальное в RAG бессмысленно
            txt = re.sub(r"\n{2,}", " ", txt)[:MAX_PAGE_CHARS] + " …[графика: см. VLM-описание]"
        compact = len(re.sub(r"\s", "", txt))
        if compact < 25:
            continue  # пустые/колонтирные страницы
        if buf and (sum(len(re.sub(r"\s", "", b)) for b in buf) + compact > 1800):
            chunks.append(buf_flush(buf, buf_pages, buf_no))
            buf, buf_pages, buf_no = [], [], 0
        if buf:
            buf.append(f"[стр. {pno}] {txt}")
            buf_pages.append(pno)
        else:
            buf.append(txt)
            buf_pages.append(pno)
            if compact >= 1200:
                chunks.append(buf_flush(buf, buf_pages, buf_no))
                buf, buf_pages, buf_no = [], [], 0
    if buf:
        chunks.append(buf_flush(buf, buf_pages, buf_no))

    out = []
    for no, c in enumerate(chunks):
        rel = rel_path
        sec = _chunk_section(page_sec, c["pages"])
        out.append({
            "id": hashlib.sha1((rel_path + f"#pdf#{no}").encode("utf-8")).hexdigest(),
            "doc_key": rel,
            "doc_type": "pdf_page",
            "project": project,
            "page": c["first_page"],
            "pages": c["pages"],
            "field_code": None,
            "field_value": None,
            "chunk_text": c["text"],
            **sec,
            "page_sections": {str(p): page_sec[p] for p in c["pages"]},
        })
    return out


def buf_flush(buf, buf_pages, buf_no):
    text = "\n\n".join(buf)
    return {
        "first_page": buf_pages[0],
        "pages": buf_pages,
        "text": text,
    }


# ---------------------------------------------------------------------------
# 2. XML → чанки ТЭП (структурные)
# ---------------------------------------------------------------------------

def xml_to_chunks() -> list:
    from etl.xml_etl import parse_xml_file
    base = PROJECT_ROOT / "Documents"
    out = []
    for xf in sorted(base.rglob("*.xml")):
        rel = xf.relative_to(PROJECT_ROOT).as_posix()
        try:
            res = parse_xml_file(str(xf))
        except Exception as e:  # noqa: BLE001
            logger.error("XML %s: %s", xf.name, e)
            continue
        if res.get("error"):
            continue
        obj = res.get("object") or {}
        obj_name = obj.get("name") or ""
        project = _project_from_path(rel)
        for t in res.get("tec", []):
            code = t.get("field_code") or "other_indicators"
            fd = t.get("field_data") or {}
            vals = t.get("values") or []
            name = (vals[0]["name"] if vals else None) or code
            unit = fd.get("unit") or t.get("unit") or ""
            if code == "other_indicators":
                items = fd.get("items") or []
                val_str = "; ".join(
                    f"{i.get('name')} = {i.get('value') if i.get('value') is not None else i.get('raw_value')}"
                    for i in items if i.get("value") is not None or i.get("raw_value")
                )
                value_payload = {"items": [{"name": i.get("name"), "value": i.get("value"),
                                            "raw_value": i.get("raw_value"),
                                            "unit": i.get("unit") or unit} for i in items]}
            else:
                value = fd.get("value")
                value_payload = {"value": value, "unit": unit}
                # Сохраняем всё, что дал парсер: исходные raw-значения,
                # альтернативные трактовки и весь список TEI под этим кодом.
                for k in ("raw_value", "alt_values", "values"):
                    if fd.get(k) is not None:
                        value_payload[k] = fd[k]
                if value is not None:
                    if fd.get("alt_values"):
                        val_str = f"{value} (варианты: {', '.join(map(str, fd['alt_values']))})"
                    else:
                        val_str = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    extras = [
                        f"{v.get('name')} = {v.get('raw_value')}"
                        for v in vals if v.get("value") is None and v.get("raw_value")
                    ]
                    if extras:
                        val_str += " [" + "; ".join(extras) + "]"
                else:
                    val_str = "; ".join(
                        f"{v.get('name')} = {v.get('raw_value')}"
                        for v in vals if v.get("raw_value")
                    )
            if not val_str:
                continue  # показатель без значения — в RAG бесполезен
            text = f"Показатель (ТЭП): {name} = {val_str} {unit}".strip()
            if obj_name:
                text += f". Объект: {obj_name}"
            text += f". Источник: {xf.name}"
            if t.get("needs_review"):
                text += " [требует проверки]"
            out.append({
                "id": hashlib.sha1((rel + f"#tep#{code}#{text}").encode("utf-8")).hexdigest(),
                "doc_key": rel,
                "doc_type": "tep_field",
                "project": project,
                "page": None,
                "pages": [],
                "field_code": code,
                "field_value": {
                    "field_name": name,
                    "unit": unit,
                    **value_payload,
                    "confidence": t.get("confidence"),
                    "needs_review": bool(t.get("needs_review")),
                },
                "chunk_text": text,
            })
        # кадастровые номера — отдельный структурный чанк (важно инспектору)
        if res.get("cadastral_numbers"):
            nums = ", ".join(res["cadastral_numbers"][:10])
            text = (f"Кадастровые номера: {nums}. "
                    f"Объект: {obj_name}. Источник: {xf.name}")
            out.append({
                "id": hashlib.sha1((rel + "#cad").encode("utf-8")).hexdigest(),
                "doc_key": rel,
                "doc_type": "tep_field",
                "project": project,
                "page": None,
                "pages": [],
                "field_code": "cadastral_number",
                "field_value": {"items": [{"name": "Кадастровый номер",
                                           "value": n, "unit": ""}
                                          for n in res["cadastral_numbers"][:10]]},
                "chunk_text": text,
            })
    return out


# ---------------------------------------------------------------------------
# 3. Эмбеддинг
# ---------------------------------------------------------------------------

EMBED_MAX_CHARS = 1200  # в БД полный текст; в модель — обрезка против 413


def _embed_once(texts: list) -> Optional[list]:
    """Один запрос эмбеддинг-сервису. Вернёт список векторов или None (ошибка логируется)."""
    try:
        resp = httpx.post(EMBED_API, json={"model": EMBED_MODEL, "input": texts}, timeout=300)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        if len(data) != len(texts):
            raise RuntimeError(f"вернуто {len(data)} векторов на {len(texts)}")
        return [d["embedding"] for d in data]
    except Exception as e:  # noqa: BLE001
        logger.warning("embed запрос не удался (%d текстов): %s", len(texts), e)
        return None


# Предельное число чанков без вектора: больше — сервис не просто капризничает,
# а недоступен; роняем прогон, чтобы не тратить час на гарантированно пустой результат.
EMBED_MAX_FAILED = 100


def embed_all(chunks: list, progress=None) -> list:
    """Эмбеддинг батчами по 16. progress(done, total) — после каждой закрытой группы.

    Сервис на 10.159.191.20 — общий, отдаёт 413 под нагрузкой (не коррелирует с
    размером пакета: прогонял 162KB — ОК, 99KB — 413, тот же 127KB — то и другое).
    Поэтому: упавший батч дробим пополам до одиночных текстов, ретраи с бэкоффом,
    одиночный без вектора кладём в failed (чанк не роняет прогон). Возвращает
    список чанков без векторов; вызывающий фильтррует их перед upsert.
    """
    total = len(chunks)
    failed: list = []
    done = 0
    # В БД сохраняется полный chunk_text, в модель — обрезанный:
    # контекст BGE-M3 и так ~8k токенов, а длинные страницы давили лимиты сервиса.
    texts_by_idx = [c["chunk_text"][:EMBED_MAX_CHARS] for c in chunks]

    def _finish(lo: int, vecs: list) -> None:
        nonlocal done
        for j, c in enumerate(chunks[lo:lo + len(vecs)]):
            c["embedding"] = vecs[j]
        done = max(done, lo + len(vecs))
        if progress:
            progress(done, total)

    def work(lo: int, hi: int, depth: int = 0) -> None:
        """Закрывает срез chunks[lo..hi): один запрос; при сбое — дробление пополам."""
        if lo >= hi:
            return
        texts = texts_by_idx[lo:hi]
        # Ретраи с растущей паузой: сервис общий, после ошибки ему нужно время.
        vecs = None
        for attempt in range(4):
            vecs = _embed_once(texts)
            if vecs is not None:
                break
            time.sleep(5 * (attempt + 1))
        if vecs is not None:
            _finish(lo, vecs)
            return
        if hi - lo == 1:
            failed.append(chunks[lo])
            logger.error("embed: чанк %s без вектора (%s)",
                         chunks[lo]["id"][:12], (chunks[lo].get("doc_key") or "?")[:60])
            if len(failed) >= EMBED_MAX_FAILED:
                raise RuntimeError(
                    f"эмбеддинг-сервис недоступен: провалено {len(failed)} чанков подряд")
            return
        mid = (lo + hi) // 2
        if depth <= 4:
            logger.warning("embed дроблю группу %d..%d (уровень %d)", lo, hi, depth)
        work(lo, mid, depth + 1)
        work(mid, hi, depth + 1)

    if not total:
        return failed
    t0 = time.time()
    for start in range(0, total, BATCH):
        work(start, min(start + BATCH, total))
    logger.info("embed завершён: %d/%d за %.0fs (без вектора: %d)",
                done, total, time.time() - t0, len(failed))
    return failed


# ---------------------------------------------------------------------------
# 4. Upsert в Postgres
# ---------------------------------------------------------------------------

def upsert(chunks: list) -> int:
    import psycopg2
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("""
        create table if not exists public.rag_chunks (
            id           text primary key,
            doc_key      text not null,
            doc_type     text not null,
            project      text,
            page         int,
            pages        jsonb,
            field_code   text,
            field_value  jsonb,
            chunk_text   text not null,
            embedding    vector(1024),
            created_at   timestamptz not null default now()
        );
        alter table public.rag_chunks add column if not exists section_code text;
        alter table public.rag_chunks add column if not exists section_status text;
        alter table public.rag_chunks add column if not exists section_source text;
        alter table public.rag_chunks add column if not exists page_sections jsonb;
        create index if not exists idx_rag_chunks_hnsw
            on public.rag_chunks using hnsw (embedding vector_cosine_ops);
        create index if not exists idx_rag_chunks_field on public.rag_chunks(field_code);
        create index if not exists idx_rag_chunks_doc on public.rag_chunks(doc_key);
        create index if not exists idx_rag_chunks_section
            on public.rag_chunks(section_code);
        create index if not exists idx_rag_chunks_section_status
            on public.rag_chunks(section_status);
    """)
    def db_text(s):
        # psycopg2 не принимает NUL в строковых литералах, а PDF-текстовый слой
        # иногда содержит \x00 (например, 01-02-00-01-13-ПЗУ.pdf). Стрипаем на
        # границе с БД: эмбеддинг уже посчитан, в RAG NUL не несёт смысла.
        return s.replace("\x00", "") if isinstance(s, str) else s

    # Пересборка XML-ТЭП идемпотентна: id зависит от текста, поэтому старые
    # чанки этих XML удаляем перед вставкой, иначе правки текста плодят дубли.
    xml_keys = sorted({c["doc_key"] for c in chunks
                       if c["doc_type"] == "tep_field" and c["doc_key"].lower().endswith(".xml")})
    if xml_keys:
        cur.execute("delete from public.rag_chunks where doc_type='tep_field' and doc_key = any(%s)",
                    (xml_keys,))

    upserted = 0
    for c in chunks:
        if c.get("embedding") is None:
            raise RuntimeError(f"у чанка {c['id'][:12]} нет вектора")
        if len(c["embedding"]) != 1024:
            raise RuntimeError(f"вектор != 1024d: {len(c['embedding'])}")
        cur.execute("""
            insert into public.rag_chunks
              (id, doc_key, doc_type, project, page, pages, field_code,
               field_value, chunk_text, embedding,
               section_code, section_status, section_source, page_sections)
            values (%(id)s, %(doc_key)s, %(doc_type)s, %(project)s, %(page)s,
                    %(pages)s, %(field_code)s, %(field_value)s, %(chunk_text)s,
                    (%(vec)s)::vector(1024),
                    %(section_code)s, %(section_status)s, %(section_source)s, %(page_sections)s)
            on conflict (id) do update set
              project = excluded.project,
              doc_key = excluded.doc_key,
              field_value = excluded.field_value,
              chunk_text = excluded.chunk_text,
              embedding = excluded.embedding,
              section_code = excluded.section_code,
              section_status = excluded.section_status,
              section_source = excluded.section_source,
              page_sections = excluded.page_sections
        """, {
            "id": c["id"], "doc_key": db_text(c["doc_key"]), "doc_type": c["doc_type"],
            "project": db_text(c.get("project")), "page": c["page"],
            "pages": json.dumps(c.get("pages", []), ensure_ascii=False),
            "field_code": db_text(c.get("field_code")),
            "field_value": (json.dumps(c.get("field_value"), ensure_ascii=False) or "").replace("\x00", "")
                           if c.get("field_value") else None,
            "chunk_text": db_text(c["chunk_text"]),
            "vec": "[" + ",".join(f"{v:.8f}" for v in c["embedding"]) + "]",
            "section_code": c.get("section_code"),
            "section_status": c.get("section_status"),
            "section_source": c.get("section_source"),
            "page_sections": (json.dumps(c.get("page_sections"), ensure_ascii=False)
                              if c.get("page_sections") else None),
        })
        upserted += 1
        # Коммит каждые 64 вставки: один сбой (падение, NUL, сеть) больше не
        # откатывает весь прогон — дособерётся только незакоммиченный хвост.
        if upserted % 64 == 0:
            conn.commit()
    conn.commit()
    cur.execute("select count(*) from public.rag_chunks")
    n = cur.fetchone()[0]
    conn.close()
    return n


def update_sections(chunks: list) -> int:
    """Дописать пометки разделов в уже загруженные чанки (без переэмбеддинга)."""
    import psycopg2
    rows = [(c.get("section_code"), c.get("section_status"), c.get("section_source"),
             json.dumps(c.get("page_sections"), ensure_ascii=False)
             if c.get("page_sections") else None, c["id"])
            for c in chunks if c.get("section_status")]
    if not rows:
        return 0
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("""
        alter table public.rag_chunks add column if not exists section_code text;
        alter table public.rag_chunks add column if not exists section_status text;
        alter table public.rag_chunks add column if not exists section_source text;
        alter table public.rag_chunks add column if not exists page_sections jsonb;
    """)
    cur.executemany("""
        update public.rag_chunks
           set section_code=%s, section_status=%s, section_source=%s, page_sections=%s
         where id=%s
    """, rows)
    conn.commit()
    n = cur.rowcount
    conn.close()
    return n


def main(argv=None):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--pdf-only", action="store_true")
    ap.add_argument("--xml-only", action="store_true")
    args = ap.parse_args(argv)

    chunks = []
    if not args.xml_only:
        for rf in sorted(glob.glob(str(etl_config.ETL_OUTPUT_DIR / "pdf" / "results" / "*.json"))):
            d = json.loads(Path(rf).read_text(encoding="utf-8"))
            if d.get("source_file") not in PDF_DOCS:
                continue
            rel = d.get("source_path", "").replace(str(PROJECT_ROOT) + "\\", "").replace("\\", "/")
            cs = pdf_pages_to_chunks(d.get("result", {}), rel)
            cs += chunks_from_pdf_result(d.get("result", {}), rel, _project_from_path(rel))
            logger.info("PDF %s -> %d чанков", d["source_file"], len(cs))
            chunks.extend(cs)
    if not args.pdf_only:
        cs = xml_to_chunks()
        logger.info("XML (7 файлов) -> %d чанков ТЭП", len(cs))
        chunks.extend(cs)

    if args.limit:
        chunks = chunks[:args.limit]

    logger.info("Всего чанков: %d (pdf_page: %d, tep_field: %d)",
                len(chunks),
                sum(1 for c in chunks if c["doc_type"] == "pdf_page"),
                sum(1 for c in chunks if c["doc_type"] == "tep_field"))
    t0 = time.time()
    embed_all(chunks)
    logger.info("Эмбеддинг: %.1f s", time.time() - t0)
    n = upsert(chunks)
    logger.info("Готово: в pdtest.public.rag_chunks строк %d", n)


if __name__ == "__main__":
    main()
