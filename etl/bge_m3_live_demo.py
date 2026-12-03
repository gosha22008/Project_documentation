# -*- coding: utf-8 -*-
"""bge_m3_live_demo.py — живой пример BGE-M3 по OpenAI-compat API.

Что делает:
  1. Берёт 3 реальных текста (вопрос инспектора + 2 извлечённые строки ТЭП).
  2. Шлёт POST http://10.159.191.20:11434/v1/embeddings (model=bge-m3:latest,
     input=список текстов) — ВХОД.
  3. Получает векторы — ВЫХОД: размерность, нормы, косинусные сходства
     (семантика «вопрос ↔ ответы»).
  4. Сохраняет ВХОД/ВЫХОД в json (векторы полностью).

Запуск: python bge_m3_live_demo.py
"""
import math
import sys
import json
import time
import io
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

API_URL = "http://10.159.191.20:11434/v1/embeddings"
MODEL = "bge-m3:latest"
TIMEOUT = 300.0

# Реальные тексты проекта (вопрос инспектора на объекте + строки ТЭП)
TEXTS = [
    "Какова общая площадь жилых помещений без балконов в секции 1 ЖК Садовническая 10?",
    "residential_area_without_balcony: 41080.40 м² (Секция 1, sirius-AR v3)",
    "total_area: 41250.80 м² (Секция 1, sirius-AR v3)",
    "Сколько лифтов в подъезде 2? Лифты пассажирские, 2 шт.",
]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def main():
    payload = {"model": MODEL, "input": TEXTS}
    print(f"[embed] {len(TEXTS)} текстов -> {MODEL} @ {API_URL}")
    t0 = time.time()
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            resp = client.post(API_URL, json=payload)
    except Exception as e:  # noqa: BLE001
        print(f"ОШИБКА соединения: {e}")
        sys.exit(1)
    dt = time.time() - t0
    if resp.status_code != 200:
        print(f"HTTP {resp.status_code}: {resp.text[:400]}")
        sys.exit(1)
    data = resp.json()
    items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
    vectors = [it["embedding"] for it in items]
    usage = data.get("usage", {})

    print(f"OK за {dt:.2f} s; usage={usage}")
    for t, v in zip(TEXTS, vectors):
        norm = math.sqrt(sum(x * x for x in v))
        print(f"  dim={len(v)} norm={norm:.4f} :: {t[:70]}")

    print("\nКосинусные сходятствия (семантика):")
    pairs = [(0, 1, "вопрос — жилая без балк."), (0, 2, "вопрос — общая площадь"),
             (0, 3, "вопрос — лифты (отвлекающий)"), (1, 2, "жилая — общая площадь")]
    sim = {}
    for i, j, label in pairs:
        c = cosine(vectors[i], vectors[j])
        sim[f"{i}_{j}"] = {"label": label, "cosine": round(c, 4)}
        print(f"  cos({i},{j}) = {c:.4f}  [{label}]")

    out_dir = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация\data\processed\embed_demo")
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "model": MODEL,
        "api": API_URL,
        "ts": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(dt, 2),
        "request": {"model": MODEL, "input": TEXTS},
        "response": {
            "vectors": vectors,
            "vector_dim": [len(v) for v in vectors],
            "usage": usage,
            "id": data.get("id"),
            # первые 8 координат каждого вектора — для наглядности
            "vector_head8": [v[:8] for v in vectors],
        },
        "cosine_similarity": sim,
    }
    out = out_dir / "bge_m3_demo.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nсохранено: {out} ({out.stat().st_size//1024} KB)")


if __name__ == "__main__":
    main()
