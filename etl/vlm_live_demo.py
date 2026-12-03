# -*- coding: utf-8 -*-
"""vlm_live_demo.py — живой пример VLM qwen2.5vl:32b по OpenAI-compat API.

Что делает:
  1. Берёт реальную картинку из data/processed/etl_output/pdf/images/ (кандидат VLM).
  2. Формирует payload (system+user: image_url base64 + text) — ВХОД.
  3. Шлёт POST http://10.159.191.20:11434/v1/chat/completions (model=qwen2.5vl:32b).
  4. Сохраняет ВХОД/ВЫХОД/тайминги в json — что именно подали и что вернулось модель.

Запуск: python vlm_live_demo.py <path-to-image> [path-to-image ...]
"""
import base64
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

API_URL = "http://10.159.191.20:11434/v1/chat/completions"
MODEL = "qwen2.5vl:32b"
TIMEOUT = 600.0

SYSTEM_PROMPT = (
    "Ты — специалист по строительной проектной документации и архитектурным чертежам. "
    "Опиши изображение по схеме: "
    "1) Тип (план, разрез, фасад, схема, фотоплан, таблица); "
    "2) Назначение/контекст (какой объект, какой раздел ПД); "
    "3) Ключевые параметры (размеры, отметки, площади, этажность — только видные на изображении); "
    "4) Подписи и надписи (перечисли читаемые); "
    "5) Особые отметки (эвакуация, доступ для инвалидов, материалы). "
    "Не выдумывай параметры, которых нет на изображении. Ответь на русском, компактно."
)

USER_TEXT = (
    "Это изображение извлечено из PDF проектной документации (строительство, Москва). "
    "Опиши его по схеме из системного промпта."
)


def mime(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def build_payload(image_path: Path) -> dict:
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_TEXT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime(image_path)};base64,{b64}"},
                    },
                ],
            },
        ],
        "temperature": 0.2,
        "max_tokens": 1200,
    }


def main():
    images = [Path(p) for p in sys.argv[1:]] or []
    if not images:
        print("usage: python vlm_live_demo.py <image> [...]")
        sys.exit(2)
    out_dir = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация\data\processed\vlm_demo")
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = []
    for img in images:
        if not img.exists():
            print(f"[skip] файл не найден: {img}")
            continue
        payload = build_payload(img)
        # в отчёт пишем payload без бинарного б64 (остальное дословно)
        payload_report = json.loads(json.dumps(payload))
        payload_report["messages"][1]["content"][1]["image_url"]["url"] = (
            f"data:{mime(img)};base64,<...{len(payload['messages'][1]['content'][1]['image_url']['url'])} chars...>"
        )

        print(f"[vlm] {img.name} ({img.stat().st_size//1024} KB) -> {MODEL} ...", flush=True)
        t0 = time.time()
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                resp = client.post(API_URL, json=payload)
            dt = time.time() - t0
            if resp.status_code != 200:
                print(f"  HTTP {resp.status_code}: {resp.text[:300]}")
                summary.append({"image": str(img), "error": f"HTTP {resp.status_code}", "sec": round(dt, 1)})
                continue
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            print(f"  OK за {dt:.1f} s, tokens: {usage.get('prompt_tokens')}->{usage.get('completion_tokens')}")
            print("  --- НАЧАЛО ОПИСАНИЯ ---")
            print(content)
            print("  --- КОНЕЦ ОПИСАНИЯ ---")
            result = {
                "image": str(img),
                "image_bytes": img.stat().st_size,
                "image_mime": mime(img),
                "model": MODEL,
                "elapsed_sec": round(dt, 1),
                "request": payload_report,
                "response": {
                    "content": content,
                    "usage": usage,
                    "id": data.get("id"),
                },
            }
        except Exception as e:  # noqa: BLE001
            dt = time.time() - t0
            print(f"  ОШИБКА за {dt:.1f} s: {e}")
            result = {"image": str(img), "model": MODEL, "error": str(e), "elapsed_sec": round(dt, 1)}
        fname = out_dir / (img.stem + ".vlm.json")
        fname.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  сохранено: {fname}")
        summary.append({
            "image": img.name,
            "sec": result.get("elapsed_sec"),
            "ok": "error" not in result,
            "usage": result.get("response", {}).get("usage"),
        })

    (out_dir / "run_summary.json").write_text(
        json.dumps({
            "model": MODEL,
            "api": API_URL,
            "ts": datetime.now(timezone.utc).isoformat(),
            "results": summary,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nsummary: {out_dir/'run_summary.json'}")


if __name__ == "__main__":
    main()
