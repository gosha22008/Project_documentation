# -*- coding: utf-8 -*-
"""Константы ETL-пайплайна (отдельно от src/config.py)."""
import os
from pathlib import Path

# Единая точка подключения к БД (переопределяется переменными окружения).
DB = dict(
    host=os.environ.get("PD_DB_HOST", "localhost"),
    port=int(os.environ.get("PD_DB_PORT", "55432")),
    dbname=os.environ.get("PD_DB_NAME", "pdtest"),
    user=os.environ.get("PD_DB_USER", "postgres"),
    password=os.environ.get("PD_DB_PASSWORD", "postgres"),
)
EMBED_API = os.environ.get("PD_EMBED_API", "http://10.159.191.20:11434/v1/embeddings")
EMBED_MODEL = os.environ.get("PD_EMBED_MODEL", "bge-m3:latest")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ETL_OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "etl_output"
VLM_BATCH_SIZE = 3
# VLM-модель и API (OpenAI-compat, поддерживающие image_url в messages).
# Замена модели = поменять эти две строки (и опц. VLM_MAX_TOKENS).
VLM_MODEL_NAME = "hf.co/unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL"
VLM_API_URL = "http://10.159.191.20:11434/v1/chat/completions"
VLM_TIMEOUT_SECONDS = 240
# Даунскейл перед отправкой в VLM: лимит пикселей (2048*1800). Крупные сканы
# (страница > ~8 Мпикс) в qwen2.5vl деградируют в цикл повторений
# (см. data/processed/vlm_demo/page_14_img0_x32: 139 Мпикс -> зацикливание).
VLM_MAX_PIXELS = 3_686_400
VLM_JPEG_QUALITY = 88
# Защита от повторов в генерации (Ollama options.repeat_penalty).
VLM_REPEAT_PENALTY = 1.2
VLM_MAX_TOKENS = 1200
# Порог, до которого исходный файл отправляем без перекодирования.
VLM_PASSTHROUGH_MAX_BYTES = 700 * 1024
EMBEDDING_CHUNK_SIZE = 512  # токенов на чанк (BGE-M3)
EMBEDDING_SIMILARITY_TOP_K = 50

# PDF-экстракция: минимальная короткая сторона (px) встроенного растрового
# изображения, чтобы его сохранить на диск как кандидата на VLM-дескриптор.
# Меньше (логотипы, штампы, иконки) — только метаданные в jsonb, файл не пишем.
# Выбор 1000: в корпусе Двух проектов (3854 стр.) min_side>=1000 -> ~505 из 8435
# уникальных xref; чертежи/схемы/фотопланы проходят, шум — нет.
PDF_VLM_MIN_IMAGE_SIDE = 1000

# Печатный текст: порог символов на страницу, при котором страница считается
# «с текстом» (не считает колонтитул из 5 символов текстом, но и не сбрасывает
# страницу с абзацем).
PDF_TEXT_PAGE_MIN_CHARS = 30

# Таймаут одного PDF в изолированном подпроцессе (сек). Крупный файл (500+ стр.
# с таблицами) в одиночку укладывается в ~2-3 мин; 4 мин — запас на медленный диск.
# 10 мин (600 с) отменяем: 3 файла ПД вешали парсер, 600 с × 2 ретрая × 3 файла
# = до часа мёртвого времени на каждом запуске.
PDF_SUBPROCESS_TIMEOUT_SEC = int(os.environ.get("PD_PDF_TIMEOUT", "240"))
PDF_ENABLE_TABLES = os.environ.get("PD_PDF_TABLES", "1") == "1"

# --- OCR fallback (RapidOCR / PP-OCRv5 eslav mobile, onnxruntime) ---
# Страницы без текстового слоя (textless) рендерят в PNG и распознают.
# eslav =PP-OCRv5, обучен на «славянских» языках: кириллица читает стабильно
# (на стр. 57 ГКЗУ — 1103 кирилл. знака); ru-модели v6 small мусорит.
OCR_DPI = 200
OCR_TEXT_SCORE = 0.55
# Порог доли кириллицы в распознанном тексте страницы: ниже — результат
# помечаем review (страница может быть чистым чертежом/графикой без надписей).
OCR_MIN_CYR_SHARE = 0.10
