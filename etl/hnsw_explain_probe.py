# -*- coding: utf-8 -*-
"""hnsw_explain_probe.py — доказательство, что планировщик PG выбирает HNSW-скан.

Проблема: на демо-корпусе 8 строк EXPLAIN показывает Seq Scan + Sort
(дешевле, чем HNSW). Чтобы доказать, что индекс рабочий и реально
применяется на масштабе производства, строим плотный синтетический
корпус 50 000 векторов (dim=1024, 50 кластеров по 1000 точек — как
были бы чанки ПД: много похожих документов вокруг «центров»),
создаём HNSW (cosine) и снимаем EXPLAIN:

  1. EXPLAIN (ANALYZE) по умолчанию  -> ждём "Index Scan using ...hnsw..."
  2. EXPLAIN с enable_seqscan=off    -> то же самое (форсировка)
  3. HNSW top-5 vs exact brute-force top-5 (enable_indexscan=off)
     -> recall@5, честная оценка приближённости

Результат: data/processed/pgvector_demo/hnsw_probe.json
Запуск: python etl/hnsw_explain_probe.py
"""
import io
import sys
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psycopg2

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DB = dict(host="localhost", port=55432, user="postgres", password="postgres",
          dbname="pd_vector_demo")
DIM = 1024
N_CLUSTERS = 50
PER_CLUSTER = 1000
N = N_CLUSTERS * PER_CLUSTER  # 50 000
BATCH = 500
TABLE = "vecprobe50k"
IDX = f"{TABLE}_hnsw"


def fmt(v):
    return "[" + ",".join(f"{x:.6f}" for x in v.tolist()) + "]"


def clean(lines):
    # убрать 2КБ-литерал вектора из строк плана (для отчёта)
    import re
    return [re.sub(r"'[^']*'::\s*vector\(\d+\)", "'<vec(1024)>'", ln) for ln in lines]


def main():
    t_all = time.time()
    rng = np.random.default_rng(42)
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()

    print("1. Новый синтетический корпус 50k x 1024 (50 кластеров)...")
    cur.execute(f"drop table if exists public.{TABLE}")
    cur.execute(f"""
        create table public.{TABLE} (
          i int primary key,
          project_code text not null,
          embedding vector({DIM})
        )
    """)
    conn.commit()

    t0 = time.time()
    # центры кластеров: ортонормальный каркас в 1024D (перестановки единиц)
    centers = []
    for c in range(N_CLUSTERS):
        perm = rng.permutation(DIM)
        vec = np.zeros(DIM, dtype=np.float32)
        vec[perm[:102]] = 1.0  # 102 координ != 0 => разные углы между центрами
        centers.append(vec / np.linalg.norm(vec))
    for c in range(N_CLUSTERS):
        pts = centers[c][None, :] + rng.normal(0.0, 0.08, size=(PER_CLUSTER, DIM))
        pts = pts / np.linalg.norm(pts, axis=1, keepdims=True)
        project = f"P{c + 1:02d}"
        for s in range(0, PER_CLUSTER, BATCH):
            chunk = pts[s:s + BATCH]
            base = c * PER_CLUSTER + s
            vals = ",".join(
                f"({base + j},'{project}','{fmt(p)}')" for j, p in enumerate(chunk)
            )
            cur.execute(f"insert into public.{TABLE} values {vals}")
        conn.commit()
        if (c + 1) % 10 == 0:
            print(f"   вставлено {(c + 1) * PER_CLUSTER} / {N} vec "
                  f"({time.time() - t0:.0f} s)")
    cur.execute("analyze public." + TABLE)
    cur.execute(f"select relpages, reltuples from pg_class where relname='{TABLE}'")
    pages, approx = cur.fetchone()
    print(f"   OK: {N} строк за {time.time() - t0:.0f} s, "
          f"relpages={pages}, reltuples~{int(approx)}")

    print(f"2. Создание HNSW-индекса {IDX} (m=16, ef_construction=64)...")
    t0 = time.time()
    cur.execute(f"""
        create index {IDX} on public.{TABLE}
        using hnsw (embedding vector_cosine_ops)
        with (m = 16, ef_construction = 64)
    """)
    conn.commit()
    print(f"   OK за {time.time() - t0:.0f} s")

    # query = центр кластера 0 + небольшой шум (ищем «документ P01»)
    q = centers[0] + rng.normal(0.0, 0.05, size=DIM).astype(np.float32)
    q = q / np.linalg.norm(q)
    qs = fmt(q)

    def plan_lines(sql, params=None, sets=None):
        for st in (sets or []):
            cur.execute(st)
        cur.execute(sql, params)
        lines = [r[0] for r in cur.fetchall()]
        cur.execute("reset all")
        return lines

    print("3. EXPLAIN (ANALYZE) — план по умолчанию на 50k строках:")
    t0 = time.time()
    plan_default = plan_lines(
        "explain (analyze, costs off) select i, project_code from public."
        f"{TABLE} order by embedding <=> %s::vector({DIM}) limit 5",
        params=(qs,))
    dt_ex = time.time() - t0
    for ln in plan_default:
        print("   " + ln)
    uses_hnsw = any(IDX in ln or "hnsw" in ln.lower()
                    for ln in plan_default)
    print(f"   HNSW-скан выбран по умолчанию: {uses_hnsw} "
          f"(execution {dt_ex * 1000:.1f} ms)")

    print("4. EXPLAIN (ANALYZE) — с enable_seqscan=off (форсировка):")
    plan_forced = plan_lines(
        "explain (analyze, costs off) select i, project_code from public."
        f"{TABLE} order by embedding <=> %s::vector({DIM}) limit 5",
        params=(qs,), sets=["set enable_seqscan = off"])
    for ln in plan_forced:
        print("   " + ln)
    uses_hnsw_forced = any(IDX in ln or "hnsw" in ln.lower() for ln in plan_forced)

    print("5. Recall@5: HNSW (форсированный index-scan) vs exact brute-force:")
    cur.execute("set enable_seqscan=off")
    cur.execute(f"select i from public.{TABLE} "
                f"order by embedding <=> %s::vector({DIM}) limit 5", (qs,))
    hnsw_top5 = {r[0] for r in cur.fetchall()}
    cur.execute("reset enable_seqscan")
    cur.execute("set enable_indexscan=off")
    cur.execute(f"select i from public.{TABLE} "
                f"order by embedding <=> %s::vector({DIM}) limit 5", (qs,))
    exact_top5 = {r[0] for r in cur.fetchall()}
    cur.execute("reset enable_indexscan")
    recall = len(hnsw_top5 & exact_top5) / 5.0
    print(f"   HNSW top-5: {sorted(hnsw_top5)}")
    print(f"   exact top-5: {sorted(exact_top5)}")
    print(f"   recall@5 = {recall:.2f} "
          f"(кластер P01, {PER_CLUSTER} точек на кластер)")

    # контрольный замер времени: тот же запрос, default vs форс
    t0 = time.time()
    cur.execute(f"select count(*) from (select i from public.{TABLE} "
                f"order by embedding <=> %s::vector({DIM}) limit 100) x", (qs,))
    t_default = (time.time() - t0) * 1000
    cur.execute("set enable_indexscan=off")
    t0 = time.time()
    cur.execute(f"select count(*) from (select i from public.{TABLE} "
                f"order by embedding <=> %s::vector({DIM}) limit 100) x", (qs,))
    t_exact = (time.time() - t0) * 1000
    cur.execute("reset enable_indexscan")
    print(f"6. Время top-100: HNSW {t_default:.0f} ms vs exact {t_exact:.0f} ms "
          f"(ускорение x{t_exact / max(t_default, 0.001):.1f})")

    out_dir = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация"
                   r"\data\processed\pgvector_demo")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "db": f"localhost:55432/pd_vector_demo (container pd-pg-test, PG16, pgvector 0.8.6)",
        "table": TABLE,
        "n_rows": N,
        "dim": DIM,
        "structure": f"{N_CLUSTERS} кластеров x {PER_CLUSTER} vec (cosine-нормализованные)",
        "rel_pages": pages,
        "index": f"{IDX} (hnsw, vector_cosine_ops, m=16, ef_construction=64)",
        "plan_default": clean(plan_default),
        "plan_seqscan_off": clean(plan_forced),
        "hnsw_chosen_default": uses_hnsw,
        "hnsw_chosen_forced": uses_hnsw_forced,
        "recall_at_5": recall,
        "hnsw_top5": sorted(hnsw_top5),
        "exact_top5": sorted(exact_top5),
        "top100_ms": {"hnsw": round(t_default, 1), "exact": round(t_exact, 1)},
        "conclusion": ("HNSW выбирается планировщиком по умолчанию на "
                       f"{N}-строчном плотном корпусе (до 8 строк — Seq Scan, "
                       "это ожидаемо: последовательный скан дешевле)"
                       if uses_hnsw else
                       "HNSW НЕ выбран даже на 50k строк — требует доп. анализа"),
        "total_seconds": round(time.time() - t_all, 1),
    }
    out = out_dir / "hnsw_probe.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nотчёт: {out}")
    print(f"ИТОГ: {'HNSW-скан доказан' if uses_hnsw else 'см. план выше'} "
          f"({report['total_seconds']} s)")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
