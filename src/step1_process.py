# -*- coding: utf-8 -*-
"""
FINAL STEP 1: Complete system for project documentation processing.
Uses PowerShell for file inventory + Python API for XML analysis + JSON payload for DB load.
"""
import os, sys, json
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOC_DIR = PROJECT_ROOT / "Documents"
# Use ascii-safe path for JSON output that Python can handle
OUTPUT_FILE = str(PROJECT_ROOT / "inventory" / "db_ready.json").replace("\u041f\u0440...", "/temp/db_ready.json")


def load_inventory():
    """Load the inventory we already generated."""
    inv_file = PROJECT_ROOT / "inventory" / "documents_inventory.json"
    if not inv_file.exists():
        return None
    with open(str(inv_file), "r", encoding="utf-8") as f:
        return json.load(f)
