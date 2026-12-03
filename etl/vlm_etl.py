# -*- coding: utf-8 -*-
"""vlm_etl.py — Описание картинок из PDF с помощью VLM (Ollama/SGLang OpenAI-compat API).

Назначение: отправка извлечённых изображений из архитектурных PDF в VLM-модель
для получения текстовых описаний чертежей, схем, фотопланов.

Production-свойства (проверены живым smoke на data/processed/vlm_demo/):
1. Даунскейл: изображение с пикселями > VLM_MAX_PIXELS (2048*1800) или файлом
   > VLM_PASSTHROUGH_MAX_BYTES перекодируется в JPEG (Pillow, LANCZOS, q88)
   ДО отправки в API. Крупные сканы (>~10 Мпикс) без даунскейла деградируют
   qwen2.5vl в цикл повторений (page_14_img0_x32: 139 Мпикс -> зацикливание).
2. repeat_penalty (VLM_REPEAT_PENALTY) в payload против деградации генерации.
3. Детектор цикла повторений (detect_repetition_loop) — помечает результат.
4. Resumability: на каждое изображение — отдельный json в
   data/processed/etl_output/vlm/<doc_id>/<stem>.vlm.json; существующий
   валидный результат пропуск (зачехлённые не расходуют токены). Результат
   с пометкой repetition_loop=True при повторном запуске пересчитывается.
5. Retry: до 3 попыток при ошибках сети/HTTP 5xx/429, backoff 2/4 s.
6. Прогресс: "VLM i/N <name> ... OK/ERR (T s, KKB sent)".

Запуск:
  python -m etl.vlm_etl                 # весь корп (505 картинок)
  python -m etl.vlm_etl --only page_14  # выборочно (подстрока в имени/пути)
  python -m etl.vlm_etl --limit 5       # первые N после фильтра
"""

import argparse
import base64
import io
import json
import logging
import os
import re
import sys
import time
import warnings
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx

from etl import config as etl_config

warnings.filterwarnings("ignore", module="PIL")
from PIL import Image  # noqa: E402

Image.MAX_IMAGE_PIXELS = None  # в корпусе есть 139 Мпикс — не считать бомбой

logger = logging.getLogger(__name__)

# Модель/API берутся из etl/config.py (смена VLM-модели = правка config.py
# или env VLM_MODEL_NAME / VLM_API_URL).
DEFAULT_MODEL = os.environ.get("VLM_MODEL_NAME") or etl_config.VLM_MODEL_NAME
DEFAULT_API_URL = os.environ.get("VLM_API_URL") or etl_config.VLM_API_URL
VLM_OUT_DIR = etl_config.ETL_OUTPUT_DIR / "vlm"

SYSTEM_PROMPT = (
    "Ты — специалист по строительной проектной документации и архитектурным чертежам. "
    "Опиши изображение по схеме: "
    "1) Тип (план, разрез, фасад, схема, фотоплан, таблица); "
    "2) Назначение/контекст (какой объект, какой раздел ПД); "
    "3) Ключевые параметры (размеры, отметки, площади, этажность — только видные на изображении); "
    "4) Подписи и надписи (перечисли читаемые); "
    "5) Особые отметки (эвакуация, доступ для инвалидов, материалы). "
    "Не выдумывай параметры, которых нет на изображении. Ответь на русском, компактно. "
    "Не повторяй одну и ту же строку или блок дважды."
)

USER_TEXT = (
    "Это изображение извлечено из PDF проектной документации (строительство, Москва). "
    "Опиши его по схеме из системного промпта."
)

_STEM_RE = re.compile(r"page_(\d+)_img(\d+)_x(\d+)$")
_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpx": "image/jpeg",
    ".jp2": "image/jpeg",
}
_RETRYABLE = {408, 429, 500, 502, 503, 504}


# ---------------------------------------------------------------------------
# Кодирование изображения (даунскейл перед отправкой)
# ---------------------------------------------------------------------------

def _encode_image_for_vlm(image_path: Path) -> Tuple[Optional[str], Dict]:
    """Возвращает (data_url base64, info). Перекодирует большие файлы в JPEG."""
    raw = image_path.read_bytes()
    ext = image_path.suffix.lower()
    info = {
        "orig_bytes": len(raw),
        "sent_bytes": len(raw),
        "sent_dims": None,
        "downscale": False,
        "mime": _MIME_BY_EXT.get(ext, "application/octet-stream"),
    }

    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            w, h = im.size
    except Exception:  # noqa: BLE001 — не декодировался: отправляем как есть
        return f"data:{info['mime']};base64,{base64.b64encode(raw).decode('ascii')}", info

    info["sent_dims"] = [w, h]
    need_resize = w * h > etl_config.VLM_MAX_PIXELS

    # Простой (passthrough): небольшой jpg/png отправляем без перекодирования.
    if (
        ext in (".jpg", ".jpeg", ".png")
        and not need_resize
        and len(raw) <= etl_config.VLM_PASSTHROUGH_MAX_BYTES
    ):
        if ext == ".png":
            info["mime"] = "image/png"
        else:
            info["mime"] = "image/jpeg"
        return f"data:{info['mime']};base64,{base64.b64encode(raw).decode('ascii')}", info

    # Ре-энкод: формат сохраняем (png -> PNG optimize: рендер текста остаётся
    # резким и компактным, JPEG q88 на печатных сканах только растит вес),
    # .jpx/.jp2 -> JPEG (JPEG-2000 в VLM-процессорах не поддерживается надёжно).
    out_fmt = "PNG" if ext == ".png" else "JPEG"
    with Image.open(io.BytesIO(raw)) as im:
        imc = im if out_fmt == "PNG" and im.mode in ("RGB", "L", "LA", "P") else im.convert("RGB")
        if need_resize:
            scale = (etl_config.VLM_MAX_PIXELS / (w * h)) ** 0.5
            # floor на обоих измерениях: w*s * h*s = лимит, floor(f)*floor(g) <= f*g
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            imc = imc.resize((new_w, new_h), Image.Resampling.LANCZOS)
            info["downscale"] = True
            info["sent_dims"] = [new_w, new_h]
        buf = io.BytesIO()
        if out_fmt == "PNG":
            imc.save(buf, format="PNG", optimize=True)
        else:
            imc.save(buf, format="JPEG", quality=etl_config.VLM_JPEG_QUALITY)
        data = buf.getvalue()

    info["mime"] = "image/png" if out_fmt == "PNG" else "image/jpeg"
    info["sent_bytes"] = len(data)
    return f"data:{info['mime']};base64,{base64.b64encode(data).decode('ascii')}", info


# ---------------------------------------------------------------------------
# Детектор цикла повторений в генерации VLM
# ---------------------------------------------------------------------------

def detect_repetition_loop(content: Optional[str], min_repeats: int = 5) -> Dict:
    """Эвристика: одна и та же строка >= min_repeats раз в нижней 60% текста.

    Лечит ровно ту деградацию, что поймана в page_14_img0_x32 (повтор
    буллитов "- \"Трасса движения ...\"" до конца генерации).
    """
    empty = {"loop": False, "reason": None, "line": None, "repeats": 0}
    if not content:
        return empty
    lines = [l.strip() for l in content.splitlines() if len(l.strip()) >= 8]
    if len(lines) < 15:
        return empty
    start = max(0, len(lines) - int(len(lines) * 0.6))
    tail = lines[start:]
    top_line, top_count = Counter(tail).most_common(1)[0]
    if top_count >= min_repeats:
        return {
            "loop": True,
            "reason": f"строка x{top_count} в хвосте текста",
            "line": top_line[:120],
            "repeats": top_count,
        }
    return empty


# ---------------------------------------------------------------------------
# Одиночный запрос
# ---------------------------------------------------------------------------

def describe_image_vlm(
    image_path,
    model_name: str = DEFAULT_MODEL,
    api_url: str = DEFAULT_API_URL,
    timeout: float = None,
    retries: int = 3,
) -> Dict:
    """Одно изображение в VLM. Возвращает dict:
    {ok, content?, error?, usage?, id?, elapsed_sec, image_info, repetition, request}.
    """
    image_path = Path(image_path)
    timeout = timeout or etl_config.VLM_TIMEOUT_SECONDS

    data_url, info = _encode_image_for_vlm(image_path)
    if data_url is None:
        return {"ok": False, "error": "не удалось прочитать изображение",
                "image_info": info, "repetition": detect_repetition_loop(None), "request": None}

    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_TEXT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        "temperature": 0.2,
        "max_tokens": etl_config.VLM_MAX_TOKENS,
        # Ollama OpenAI-compat: параметры генерации — в options (repetition_penalty
        # — native-опция; top-level поле сервер игнорирует, но не ломает запрос).
        "options": {"repeat_penalty": etl_config.VLM_REPEAT_PENALTY},
    }
    payload_report = json.loads(json.dumps(payload))
    payload_report["messages"][1]["content"][1]["image_url"]["url"] = f"data:{info['mime']};base64,<...{len(data_url)} chars...>"

    last_err: Optional[str] = None
    for attempt in range(1, retries + 1):
        t0 = time.time()
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(api_url, json=payload)
            dt = round(time.time() - t0, 1)
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return {
                    "ok": True,
                    "content": content,
                    "usage": data.get("usage", {}),
                    "id": data.get("id"),
                    "elapsed_sec": dt,
                    "image_info": info,
                    "repetition": detect_repetition_loop(content),
                    "request": payload_report,
                }
            last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code not in _RETRYABLE:
                break
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            dt = round(time.time() - t0, 1)
        if attempt < retries:
            wait = 2 * attempt
            logger.warning(f"  retry {attempt}/{retries - 1} через {wait}s: {last_err}")
            time.sleep(wait)

    return {
        "ok": False,
        "error": last_err,
        "elapsed_sec": dt if 'dt' in dir() else None,
        "image_info": info,
        "repetition": detect_repetition_loop(None),
        "request": payload_report,
    }


# ---------------------------------------------------------------------------
# Обход каталога кандидатов
# ---------------------------------------------------------------------------

def collect_candidate_images(images_dir: Path = None) -> List[Dict]:
    """Все сохранённые pdf_etl картинки (min_side >= порога) — кандидаты VLM."""
    base = Path(images_dir) if images_dir else etl_config.ETL_OUTPUT_DIR / "pdf" / "images"
    items: List[Dict] = []
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in _MIME_BY_EXT:
            continue
        m = _STEM_RE.match(f.stem)
        items.append({
            "doc_id": f.parent.name,
            "path": str(f),
            "rel_name": f"{f.parent.name}/{f.name}",
            "stem": f.stem,
            "page": int(m.group(1)) if m else 0,
            "img_idx": int(m.group(2)) if m else 0,
            "xref": int(m.group(3)) if m else 0,
            "bytes": f.stat().st_size,
        })
    return items


# ---------------------------------------------------------------------------
# Батч
# ---------------------------------------------------------------------------

def _is_valid_cache(out_file: Path) -> bool:
    """Кеш валиден: файл есть, json парсится, есть контент, нет ошибки,
    и цикл повторений НЕ помечен (помеченное пересчитываем на новом запуске)."""
    try:
        d = json.loads(out_file.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    if d.get("error"):
        return False
    if not (d.get("response") or {}).get("content", "").strip():
        return False
    if (d.get("repetition") or {}).get("loop"):
        return False
    return True


def _atomic_write_json(path: Path, obj: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def run_vlm_batch(
    items: List[Dict] = None,
    model_name: str = DEFAULT_MODEL,
    api_url: str = DEFAULT_API_URL,
    out_dir: Path = None,
    limit: Optional[int] = None,
    only: Optional[str] = None,
    timeout: float = None,
) -> Dict:
    """Прогон VLM по корпу кандидатов с кешем и run_summary.json.

    Args:
        items:      список из collect_candidate_images(); None — собрать весь корп.
        out_dir:    каталог результата (по умолчанию ETL_OUTPUT_DIR/vlm).
        limit:      обработать не больше N (из уже отфильтрованных).
        only:       подстрока в rel_name (директория doc_id + имя файла).
    """
    if items is None:
        items = collect_candidate_images()
    if only:
        items = [it for it in items if only in it["rel_name"]]
    if limit is not None:
        items = items[:limit]

    out_dir = Path(out_dir) if out_dir else VLM_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    total = len(items)
    summary_rows: List[Dict] = []
    done = cached = errors = loops = 0

    for n, it in enumerate(items, start=1):
        name = it["rel_name"]
        out_file = out_dir / it["doc_id"] / f"{it['stem']}.vlm.json"

        if _is_valid_cache(out_file):
            cached += 1
            try:
                d = json.loads(out_file.read_text(encoding="utf-8"))
                row = {"name": name, "ok": True, "cached": True,
                       "sec": d.get("elapsed_sec"), "chars": len(d.get("response", {}).get("content", ""))}
            except Exception:  # noqa: BLE001
                row = {"name": name, "ok": True, "cached": True, "sec": None, "chars": 0}
            logger.info(f"VLM {n}/{total} {name} ... CACHED")
            summary_rows.append(row)
            continue

        res = describe_image_vlm(it["path"], model_name, api_url, timeout=timeout)
        record = {
            "image": it["path"],
            "doc_id": it["doc_id"],
            "page": it["page"],
            "img_idx": it["img_idx"],
            "xref": it["xref"],
            "model": model_name,
            "ts": datetime.now(timezone.utc).isoformat(),
            "elapsed_sec": res.get("elapsed_sec"),
            "request": res.get("request"),
        }
        if res.get("ok"):
            done += 1
            if res["repetition"]["loop"]:
                loops += 1
            record["response"] = {
                "content": res["content"],
                "usage": res.get("usage", {}),
                "id": res.get("id"),
            }
            record["repetition"] = res["repetition"]
            record["image_info"] = {
                "orig_bytes": res["image_info"]["orig_bytes"],
                "sent_bytes": res["image_info"]["sent_bytes"],
                "sent_dims": res["image_info"]["sent_dims"],
                "downscale": res["image_info"]["downscale"],
                "mime": res["image_info"]["mime"],
            }
            ds = ", downscale" if res["image_info"]["downscale"] else ""
            status = f"OK ({res['elapsed_sec']} s, {res['image_info']['sent_bytes'] // 1024} KB sent{ds})"
            if res["repetition"]["loop"]:
                status += " [REPEATED!]"
            logger.info(f"VLM {n}/{total} {name} ... {status}")
            row = {"name": name, "ok": True, "cached": False, "sec": res["elapsed_sec"],
                   "chars": len(res["content"]), "loop": res["repetition"]["loop"],
                   "sent_kb": res["image_info"]["sent_bytes"] // 1024,
                   "downscale": res["image_info"]["downscale"]}
        else:
            errors += 1
            record["error"] = res.get("error")
            logger.error(f"VLM {n}/{total} {name} ... ERR: {res.get('error')}")
            row = {"name": name, "ok": False, "cached": False, "sec": res.get("elapsed_sec"),
                   "error": res.get("error")}
        summary_rows.append(row)
        _atomic_write_json(out_file, record)

    summary = {
        "model": model_name,
        "api": api_url,
        "ts": datetime.now(timezone.utc).isoformat(),
        "total": total,
        "done": done,
        "cached": cached,
        "errors": errors,
        "repetition_loops": loops,
        "params": {
            "max_pixels": etl_config.VLM_MAX_PIXELS,
            "jpeg_quality": etl_config.VLM_JPEG_QUALITY,
            "repeat_penalty": etl_config.VLM_REPEAT_PENALTY,
            "max_tokens": etl_config.VLM_MAX_TOKENS,
            "timeout_sec": timeout or etl_config.VLM_TIMEOUT_SECONDS,
        },
        "results": summary_rows,
    }
    _atomic_write_json(out_dir / "run_summary.json", summary)
    logger.info(
        f"ИТОГО: {total} (новых {done}, cached {cached}, ошибок {errors}, "
        f"циклов повторений {loops}) -> {out_dir / 'run_summary.json'}"
    )
    return summary


def describe_images_vlm(
    image_paths: List[str],
    model_name: str = DEFAULT_MODEL,
    api_url: str = DEFAULT_API_URL,
    out_dir: Path = None,
) -> List[dict]:
    """Совместимое с прежним API: список путей -> список результатов."""
    if not image_paths:
        logger.warning("Нет изображений для обработки VLM")
        return []

    items = []
    for p in image_paths:
        p = Path(p)
        m = _STEM_RE.match(p.stem)
        items.append({
            "doc_id": p.parent.name,
            "path": str(p),
            "rel_name": f"{p.parent.name}/{p.name}",
            "stem": p.stem,
            "page": int(m.group(1)) if m else 0,
            "img_idx": int(m.group(2)) if m else 0,
            "xref": int(m.group(3)) if m else 0,
            "bytes": p.stat().st_size if p.exists() else 0,
        })
    run_vlm_batch(items=items, model_name=model_name, api_url=api_url, out_dir=out_dir)

    results = []
    for it in items:
        out_file = (out_dir or VLM_OUT_DIR) / it["doc_id"] / f"{it['stem']}.vlm.json"
        if out_file.exists():
            try:
                d = json.loads(out_file.read_text(encoding="utf-8"))
                results.append({
                    "path": it["path"],
                    "description": (d.get("response") or {}).get("content"),
                    "metadata": d.get("image_info") or {},
                    "error": d.get("error"),
                })
                continue
            except Exception:  # noqa: BLE001
                pass
        results.append({
            "path": it["path"],
            "description": None,
            "metadata": {},
            "error": "не удалось получить результат VLM",
        })
    return results


def process_images_from_pdf_results(pdf_results: List[dict]) -> List[dict]:
    """Извлекает изображения из результатов PDF парсинга и описывает их.

    Args:
        pdf_results: результаты из etl.parse_all_pdfs_in_directory().

    Returns:
        [{"source_pdf", "page", "img_idx", "image_path", "description", "error"}, ...]
    """
    all_images: List[Dict] = []
    for res in pdf_results:
        if isinstance(res, dict) and "result" in res:
            pdf_result = res["result"]
            source_file = pdf_result.get("source_file", "unknown")
            for img in pdf_result.get("images", []):
                if not img.get("saved") or not img.get("path"):
                    continue
                if not Path(img["path"]).exists():
                    continue
                all_images.append({
                    "source_pdf": source_file,
                    "page": img.get("page", 0),
                    "img_idx": img.get("index", 0),
                    "image_path": img.get("path", ""),
                    "description": None,
                    "error": None,
                })

    logger.info(f"Всего изображений для обработки: {len(all_images)}")
    image_paths = [img["image_path"] for img in all_images if img["image_path"]]
    descriptions = describe_images_vlm(image_paths)

    for img_item, desc_result in zip(all_images, descriptions):
        img_item["description"] = desc_result.get("description")
        img_item["error"] = desc_result.get("error")
    return all_images


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: List[str] = None) -> int:
    import io as _io
    sys.stdout = _io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = _io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

    parser = argparse.ArgumentParser(description="VLM-описание картинок из PDF")
    parser.add_argument("--limit", type=int, default=None, help="не больше N изображений")
    parser.add_argument("--only", type=str, default=None, help="подстрока в имени/пути для фильтра")
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL)
    parser.add_argument("--api", type=str, default=DEFAULT_API_URL)
    parser.add_argument("--out", type=str, default=None, help="каталог результата")
    parser.add_argument("--timeout", type=float, default=None)
    args = parser.parse_args(argv)

    summary = run_vlm_batch(
        model_name=args.model,
        api_url=args.api,
        out_dir=Path(args.out) if args.out else None,
        limit=args.limit,
        only=args.only,
        timeout=args.timeout,
    )
    for r in summary["results"]:
        flag = "OK " if r["ok"] else "ERR"
        extra = "loop!" if r.get("loop") else ""
        print(f"  [{flag}] {r['name']} {r.get('sec') or ''}s {r.get('chars') or 0} ch {extra}".rstrip())
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
