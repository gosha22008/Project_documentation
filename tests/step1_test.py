# -*- coding: utf-8 -*-
"""Тесты для Шаг 1: сборка системы обработки ПД."""
import sys
import os
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_all_tests():
    results = []
    
    # Тест 1: Config
    try:
        from src.config import PROJECT_ROOT, DOC_DIR, CHAT_MODEL, EMBEDDING_MODEL
        ok = True if str(PROJECT_ROOT).endswith('Проектаня документация') and DOC_DIR.exists() else False
        results.append(('Импорт config.py', ok, ''))
        print(f"  [1/6] config: {'PASS' if ok else 'FAIL'} - {CHAT_MODEL}")
    except Exception as e:
        results.append(('Импорт config.py', False, str(e)))
        print(f"  [1/6] config: FAIL")
    
    # Тест 2: Scanner
    try:
        from src.scanner import scan_documents
        result = scan_documents(DOC_DIR)
        
        ok = True
        if result['total_projects_processed'] != 2:
            ok = False
        else:
            total_files = sum(p['total_files_scanned'] for p in result['projects'])
            if total_files < 10:
                ok = False
            else:
                has_hh = any('HH8851' in str(p.get('path', '')) for p in result['projects'])
                has_ih = any('IH4970' in str(p.get('path', '')) for p in result['projects'])
                if not (has_hh and has_ih):
                    ok = False
        
        results.append(('Инвентаризация scanner.py', ok, f"projects={result['total_projects_processed']} files={sum(p['total_files_scanned'] for p in result['projects'])}"))
        print(f"  [2/6] scanner: {'PASS' if ok else 'FAIL'}")
    except Exception as e:
        results.append(('Инвентаризация scanner.py', False, str(e)))
        print(f"  [2/6] scanner: FAIL - {e}")
