# -*- coding: utf-8 -*-
"""Единая точка конфигурации проекта."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOC_DIR = PROJECT_ROOT / "Documents"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"
SCHEMA_DIR = PROJECT_ROOT / "architecture"
INVENTORY_FILE = PROJECT_ROOT / "inventory" / "documents_inventory.json"

# Ollama API (удалённый сервер)
OLLAMA_BASE_URL = "http://10.159.191.20:11434/v1"
OLLAMA_CHAT = f"{OLLAMA_BASE_URL}/chat/completions"
OLLAMA_EMBED = f"{OLLAMA_BASE_URL}/embeddings"

# Модели
CHAT_MODEL = "qwen3.6:35b"          # основная модель для чата
EMBEDDING_MODEL = "bge-m3:latest"   # эмбеддинги (1024d)
VL_MODEL = "qwen2.5vl:32b"         # компьютерное зрение
HEAVY_MODEL = "qwen2.5:72b-instruct-q4_K_M"  # тяжёлая классификация
LIGHT_MODEL = "qwen2.5:14b-instruct-q4_K_M"  # лёгкие задачи

# PostgreSQL / Supabase (заполнить перед запуском)
DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "pd_docs",
    "user": "postgres",
    "password": "",
}

PGVECTOR_ENABLED = True
DOCLING_ENABLED = False
VLM_ENABLED = False

MAX_PDF_PAGES = 200
BATCH_SIZE_VLM = 3
