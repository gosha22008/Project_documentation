# -*- coding: utf-8 -*-
"""storage_audit.py — сводка хранилища: объёмы по категориям + «сироты».

Категории (см. architecture/STORAGE_RULES.md):
  original  — Documents/ (оригиналы)
  derived   — data/processed/etl_output/ (производные ETL)
  scratch   — tmp_*, __pycache__, .pytest_cache, graphify-out
  db        — pdtest.public.rag_chunks / tec_fields (извлечённые данные)

Проверки (не блокирующие, печатают расхождения):
  1. pdf-manifest: doc_id из manifest без файла results/<doc_id>.json и наоборот.
  2. rag_chunks: doc_key без файла-оригинала на диске (сирота).
  3. etl_output/ocr|vlm: каталог <doc_id> без doc_id из pdf manifest.
  4. Documents/: файлы без хотя бы одной записи в rag_chunks (не в чанках).

Запуск:  python -m etl.storage_audit
"""
import json
import sys
from collections import Counter
from pathlib import Path

from etl.config import DB, PROJECT_ROOT, ETL_OUTPUT_DIR


def _size(p: Path) -> int:
    if p.is_dir():
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return p.stat().st_size if p.exists() else 0


def _count(p: Path) -> int:
    if p.is_dir():
        return sum(1 for f in p.rglob("*") if f.is_file())
    return 1 if p.exists() else 0


def _human(n: int) -> str:
    for u in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or u == "ГБ":
            return f"{n:.0f} {u}" if u == "Б" else f"{n:.1f} {u}"
        n /= 1024.0
    return f"{n} ГБ"


def main() -> int:
    doc = PROJECT_ROOT / "Documents"
    der = ETL_OUTPUT_DIR
    pdf_results = der / "pdf" / "results"
    m_path = der / "pdf" / "manifest.json"

    manifest = {}
    if m_path.exists():
        try:
            m = json.loads(m_path.read_text(encoding="utf-8"))
            # структура: {"updated_at": ..., "files": {doc_id: {...}}}
            manifest = m.get("files") or m
            if not isinstance(manifest, dict):
                manifest = {}
        except ValueError:
            print("WARNING: manifest.json не читается")

    # категории
    scratch = _size(PROJECT_ROOT / "graphify-out")
    for p in PROJECT_ROOT.glob("tmp_*"):
        scratch += _size(p)
    for p in PROJECT_ROOT.rglob("__pycache__"):
        scratch += _size(p)
    for p in PROJECT_ROOT.rglob(".pytest_cache"):
        scratch += _size(p)

    print("== Объёмы по категориям ==")
    for label, p, kind in (
        ("original  Documents/", doc, "orig"),
        ("derived   data/processed/", der, "der"),
        ("scratch   tmp/graphify-out/__pycache__", None, "scr"),
    ):
        if p is None:
            print(f"  {scratch / 1048576:8.1f} МБ  {label}")
        else:
            print(f"  {_size(p) / 1048576:8.1f} МБ  ({_count(p)} файлов)  {label}")

    # БД
    import psycopg2

    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute(
        "select count(*), coalesce(sum(length(chunk_text)),0) from public.rag_chunks")
    n_chunks, n_chars = cur.fetchone()
    cur.execute("select count(*) from public.tec_fields")
    n_tf = cur.fetchone()[0]
    cur.execute("select distinct doc_key from public.rag_chunks")
    db_docs = {r[0] for r in cur.fetchall()}
    cur.execute("select count(*) from public.documents")
    n_docs = cur.fetchone()[0]
    conn.close()
    print(f"  db        {n_chars / 1048576:8.1f} МБ  текста в BLOB; "
          f"rag_chunks={n_chunks} (документов {len(db_docs)}), "
          f"tec_fields={n_tf}, documents={n_docs}")

    problems = []

    # 1. manifest <-> results (manifest: files = {abs_path: {key, doc_id, relative_path, ...}})
    res_ids = {p.stem for p in pdf_results.glob("*.json")} if pdf_results.exists() else set()
    man_dids = {v.get("doc_id") for v in manifest.values() if isinstance(v, dict) and v.get("doc_id")}
    for i in sorted(man_dids - res_ids):
        problems.append(f"manifest: doc_id {i[:12]} — записан, но файла results/{i}.json нет")
    orphans_res = res_ids - man_dids
    if orphans_res:
        problems.append(f"results: {len(orphans_res)} файлов без doc_id из manifest "
                        "(кэш от другого дерева или устаревшие)")

    # 2. rag_chunks doc_key без оригинала
    orphans = []
    for dk in sorted(db_docs):
        if not (PROJECT_ROOT / dk).exists() and not _lp_exists(dk):
            orphans.append(dk)
    if orphans:
        problems.append(f"rag_chunks: {len(orphans)} doc_key без файла на диске, напр. "
                        + "; ".join(o.split('/')[-1][:40] for o in orphans[:3]))

    # 3. ocr/vlm каталоги без doc_id из manifest
    for sub in ("ocr", "vlm"):
        base = der / sub
        if not base.exists():
            continue
        for d in sorted(base.iterdir()):
            if not d.is_dir():
                continue
            if d.name not in man_dids and d.name not in res_ids:
                problems.append(f"{sub}/{d.name}/ — каталог кэша без doc_id из pdf manifest")

    # 4. PDF из manifest без записи в БД (canonical doc_key = rel от PROJECT_ROOT)
    man_dockeys = set()
    for abs_path in manifest.keys():
        try:
            man_dockeys.add(Path(abs_path).resolve().relative_to(PROJECT_ROOT.resolve()).as_posix())
        except (ValueError, OSError):
            continue
    pdf_not = [x for x in (man_dockeys - db_docs) if x.lower().endswith(".pdf")]
    if pdf_not:
        problems.append(f"Документы: {len(pdf_not)} PDF из manifest без чанков в БД, напр. "
                        + "; ".join(x.split('/')[-1][:40] for x in pdf_not[:3]))

    print("\n== Сироты / расхождения ==")
    if not problems:
        print("  нет ✓")
    for p in problems:
        print(f"  ! {p}")
    # exit 1 только на «критичных» расхождениях: чанки в БД без файла на диске
    return 1 if any("без файла на диске" in p for p in problems) else 0


def _lp_exists(rel) -> bool:
    from etl.pdf_etl import _long_path_prefix

    p = PROJECT_ROOT / rel
    if p.exists():
        return True
    lp = _long_path_prefix(str(p))
    return bool(lp) and __import__("os").path.exists(lp)


if __name__ == "__main__":
    sys.exit(main())
