# -*- coding: utf-8 -*-
"""ocr_etl.py — OCR fallback: распознавание страниц PDF без текстового слоя.

Назначение: для страниц, у которых pdf_etl отметил ``textless`` (нет печатного
текста — скан-картинка), рендерим страницу в PNG (PyMuPDF) и распознаём текст
через RapidOCR (PP-OCRv5 eslav mobile, onnxruntime, CPU). Результат кладём в
markdown-фрагмент, который merge.py соединит в единый документ.

Почему eslav: модели PP-OCRv6 small (de facto default в rapidocr 3.x) НЕ
читают кириллицу — вместо «приложение № 1 к Договору» дают
«HpHokeHHe N 1». PP-OCRv5 eslav (скачивается автоматически) читает стабильно.

Resumability: на каждую страницу — отдельный json
data/processed/etl_output/ocr/<doc_id>/page_<n>.ocr.json; существующий
валидный результат (есть текст ИЛИ осознанно пустая страница) пропускается.

Запуск:
  python -m etl.ocr_etl                  # все textless-страницы всего корпуса
  python -m etl.ocr_etl --only 13aab0795567   # один документ (doc_id)
  python -m etl.ocr_etl --limit 10          # первые N страниц
"""

import argparse
import io
import json
import logging
import os
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pymupdf  # fitz

warnings.filterwarnings("ignore")
from etl import config as etl_config  # noqa: E402

logger = logging.getLogger(__name__)

OVR_RESULTS_DIR = etl_config.ETL_OUTPUT_DIR / "pdf" / "results"
OCR_OUT_DIR = etl_config.ETL_OUTPUT_DIR / "ocr"

# Ленивая загрузка OCR-движка: быстрая проверка импорта не тянет модель.
_OCR_ENGINE = None


def _get_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import OCRVersion, ModelType, LangRec
        import logging as _logging
        _logging.getLogger("RapidOCR").setLevel(_logging.ERROR)
        _OCR_ENGINE = RapidOCR(params={
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.lang_type": LangRec.ESLAV,
            "Global.text_score": etl_config.OCR_TEXT_SCORE,
        })
    return _OCR_ENGINE


def render_pdf_page(pdf_path: Path, page_no: int, dpi: int = None) -> bytes:
    """Рендерит 1-индексную страницу в PNG (в memory).

    Длинные пути (>260, Windows MAX_PATH): MuPDF сам не открывает — читаем
    байты через \\?-префикс и открываем из stream (как pdf_etl._open_pdf).
    """
    dpi = dpi or etl_config.OCR_DPI
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception:
        st = pdf_etl_stat(pdf_path)
        with open(st, "rb") as f:
            doc = pymupdf.open(stream=f.read())
    try:
        page = doc[page_no - 1]
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def pdf_etl_stat(pdf_path: Path) -> str:
    """stat-абсолютный путь: обычный → \\?-версия (MAX_PATH)."""
    from etl.pdf_etl import _long_path_prefix
    p = str(pdf_path)
    if os.path.exists(p):
        return p
    lp = _long_path_prefix(os.path.abspath(p))
    if lp and os.path.exists(lp):
        return lp
    raise FileNotFoundError(f"PDF не найден: {p}")


def recognize_png(png_bytes: bytes) -> Dict:
    """RapidOCR по PNG. Возвращает {text, lines, chars, cyr_share, sec}."""
    engine = _get_engine()
    t0 = time.time()
    result = engine(png_bytes)
    dt = round(time.time() - t0, 1)
    texts = list(result.txts or [])
    scores = list(result.scores or [])
    text = " ".join(texts)
    cyr = sum(1 for c in text if "а" <= c <= "я" or "А" <= c <= "Я")
    alpha = sum(1 for c in text if c.isalpha())
    cyr_share = (cyr / alpha) if alpha else 0.0
    return {
        "text": text,
        "lines": len(texts),
        "chars": len(text),
        "cyr": cyr,
        "cyr_share": round(cyr_share, 3),
        "sec": dt,
        "scores": [round(s, 3) for s in scores],
        "markdown": _to_markdown(texts),
    }


def _to_markdown(texts: List[str]) -> str:
    """Простой markdown: абзацы из строк, пустая строка между блоками > 4 строк."""
    if not texts:
        return ""
    out = []
    run = 0
    for t in texts:
        out.append(t)
        run += 1
        if run == 4:
            out.append("")
            run = 0
    return "\n".join(out).strip()


# ---------------------------------------------------------------------------
# Сбор целей (textless-страницы)
# ---------------------------------------------------------------------------

def collect_ocr_targets(results_dir: Path = None) -> List[Dict]:
    """Все textless-страницы из результатов pdf_etl.

    Returns: [{"doc_id","source_path","page"}, ...] (1-индексные page).
    """
    base = Path(results_dir) if results_dir else OVR_RESULTS_DIR
    targets: List[Dict] = []
    for f in sorted(base.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        source_path = d.get("source_path")
        if not source_path:
            continue
        for p in d.get("result", {}).get("pages", []):
            if p.get("textless"):
                targets.append({
                    "doc_id": f.stem,
                    "source_path": source_path,
                    "page": p["page"],
                })
    return targets


# ---------------------------------------------------------------------------
# Батч
# ---------------------------------------------------------------------------

def _is_valid_cache(out_file: Path) -> bool:
    try:
        d = json.loads(out_file.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    if d.get("error"):
        return False
    # Валиден, если есть текст ИЛИ страница осознанно пустая (чертёж).
    return "text" in d or d.get("empty_render") is True


def _atomic_write_json(path: Path, obj: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def run_ocr_batch(
    targets: List[Dict] = None,
    out_dir: Path = None,
    limit: Optional[int] = None,
    only: Optional[str] = None,
) -> Dict:
    """Прогон OCR по textless-страницам с кешем и run_summary.json."""
    if targets is None:
        targets = collect_ocr_targets()
    if only:
        targets = [t for t in targets if only in t["doc_id"] or only in Path(t["source_path"]).name]
    if limit is not None:
        targets = targets[:limit]

    out_dir = Path(out_dir) if out_dir else OCR_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    total = len(targets)
    done = cached = errors = empty = 0
    total_cyr = 0
    rows: List[Dict] = []

    for n, t in enumerate(targets, start=1):
        label = f"{t['doc_id']}/p{t['page']}"
        out_file = out_dir / t["doc_id"] / f"page_{t['page']}.ocr.json"

        if _is_valid_cache(out_file):
            cached += 1
            try:
                d = json.loads(out_file.read_text(encoding="utf-8"))
                chars = len(d.get("text", ""))
            except Exception:  # noqa: BLE001
                chars = 0
            if d.get("empty_render"):
                empty += 1
            total_cyr += d.get("cyr", 0)
            logger.info(f"OCR {n}/{total} {label} ... CACHED ({chars} ch)")
            rows.append({"name": label, "ok": True, "cached": True, "chars": chars})
            continue

        src = Path(t["source_path"])
        from etl.pdf_etl import _pdf_exists
        try:
            if not _pdf_exists(src):
                raise FileNotFoundError(f"PDF не найден: {src}")
            png = render_pdf_page(src, t["page"])
            ocr = recognize_png(png)
            record = {
                "doc_id": t["doc_id"],
                "page": t["page"],
                "source_path": str(src),
                "model": "PP-OCRv5-eslav-mobile (RapidOCR onnxruntime)",
                "dpi": etl_config.OCR_DPI,
                "ts": datetime.now(timezone.utc).isoformat(),
                "elapsed_sec": ocr["sec"],
                "lines": ocr["lines"],
                "chars": ocr["chars"],
                "cyr": ocr["cyr"],
                "cyr_share": ocr["cyr_share"],
                "text": ocr["text"],
                "markdown": ocr["markdown"],
                "review": ocr["cyr_share"] < etl_config.OCR_MIN_CYR_SHARE and ocr["chars"] > 0,
                "empty_render": False,
            }
            done += 1
            total_cyr += ocr["cyr"]
            if ocr["chars"] == 0:
                empty += 1
                record["empty_render"] = True
            status = f"OK ({ocr['sec']}s, {ocr['chars']} ch, кирилл {ocr['cyr']}"
            if record["review"]:
                status += ", REVIEW"
            if ocr["chars"] == 0:
                status += ", ПУСТО"
            logger.info(f"OCR {n}/{total} {label} ... {status})")
            rows.append({"name": label, "ok": True, "cached": False,
                         "chars": ocr["chars"], "cyr": ocr["cyr"],
                         "review": record["review"], "empty": ocr["chars"] == 0,
                         "sec": ocr["sec"]})
        except Exception as e:  # noqa: BLE001
            errors += 1
            logger.error(f"OCR {n}/{total} {label} ... ERR: {e}")
            record = {
                "doc_id": t["doc_id"],
                "page": t["page"],
                "source_path": str(src),
                "error": f"{type(e).__name__}: {e}",
                "ts": datetime.now(timezone.utc).isoformat(),
            }
            rows.append({"name": label, "ok": False, "cached": False, "error": record["error"]})
        _atomic_write_json(out_file, record)

    summary = {
        "engine": "PP-OCRv5-eslav-mobile (RapidOCR onnxruntime)",
        "dpi": etl_config.OCR_DPI,
        "ts": datetime.now(timezone.utc).isoformat(),
        "total": total,
        "done": done,
        "cached": cached,
        "errors": errors,
        "empty_pages": empty,
        "total_cyrillic_chars": total_cyr,
        "results": rows,
    }
    _atomic_write_json(out_dir / "run_summary.json", summary)
    logger.info(
        f"ИТОГО: {total} (новых {done}, cached {cached}, ошибок {errors}, "
        f"пустых {empty}, кирилл. знаков {total_cyr}) -> {out_dir / 'run_summary.json'}"
    )
    return summary


def main(argv: List[str] = None) -> int:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

    parser = argparse.ArgumentParser(description="OCR textless-страниц из PDF")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only", type=str, default=None, help="doc_id или часть имени PDF")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args(argv)

    summary = run_ocr_batch(out_dir=Path(args.out) if args.out else None,
                            limit=args.limit, only=args.only)
    for r in summary["results"]:
        flag = "OK " if r["ok"] else "ERR"
        extra = "review" if r.get("review") else ("пусто" if r.get("empty") else "")
        sec = r.get("sec") if r.get("sec") is not None else ""
        print(f"  [{flag}] {r['name']} {sec} {r.get('chars') or 0} ch {extra}".rstrip())
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
