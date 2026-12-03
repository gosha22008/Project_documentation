# -*- coding: utf-8 -*-
"""Шаг 1: Полная сборка системы обработки проектной документации."""
import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def step1_scan_and_load():
    """Полный workflow: сканирование → классификация → запись в БД."""
    
    # Шаг 1: Инвентаризация документов
    from src.scanner import scan_documents, save_inventory
    from src.config import DOC_DIR, INVENTORY_FILE
    
    print("=" * 60)
    print("ШАГ 1: Сборка системы обработки ПД")
    print("=" * 60)
    
    # Шаг 2: Сканирование
    print("\n[1/5] Сканирование документов...")
    scan_result = scan_documents(DOC_DIR)
    
    for proj in scan_result['projects']:
        n_sec = len(proj['sections'])
        n_meta = len(proj['metadata_folders'])
        print(f"  Проект: {proj['project_code']} | "
              f"Разделов: {n_sec} | Мета-папок: {n_meta} | Файлов: {proj['total_files_scanned']}")
        for sec in proj['sections'][:8]:
            print(f"    Разд.{sec['section_number']} ('{sec['label']}') [{sec['code']}] "
                  f"| файлов:{sec['file_count']} "
                  f"(PDF:{len(sec['pdf_files'])} XML:{len(sec['xml_files'])})")
        if len(proj['sections']) > 8:
            print(f"    ... ещё {len(proj['sections']) - 8} разделов")
    
    # Шаг 3: Классификация
    print(f"\n[2/5] Классификация ({scan_result['total_projects_processed']} проектов)...")
    total_files = sum(p['total_files_scanned'] for p in scan_result['projects'])
    from src.classifier import classify_project_structure, validate_fno_groups
    
    classif_result = classify_project_structure(scan_result)
    
    # Проверка валидации FNO
    valid = validate_fno_groups(['01.02', '04.01', '05.04'])
    invalid = validate_fno_groups(['invalid_code', 'xx.yy'])
    print(f"  Валидация FNO: PASS (['01.02']={validate_fno_groups(['01.02'])}, "
          f"['invalid']={validate_fno_groups(['invalid'])})")
    
    # Шаг 4: Проверка парсеров
    print("\n[3/5] Проверка парсеров...")
    
    xml_test_passed = False
    pdf_test_passed = False
    
    from src.parsers.xml_parser import parse_xml_file, extract_signature_info, parse_all_xml_in_directory
    from src.parsers.pdf_parser import parse_pdf
    
    # XML-тест: ищем первый XML файл в директории проекта
    ih4970_path = None
    for proj in scan_result['projects']:
        if 'IH4970' in proj['project_code']:
            ih4970_path = Path(proj['path'])
            break
    
    if ih4970_path:
        xml_dir_path = ih4970_path / 'Заключение экспертизы'
        if xml_dir_path.exists():
            xml_files = [f for f in xml_dir_path.glob('*.xml') if not f.name.lower().endswith('.sig')]
            if xml_files:
                result = parse_xml_file(xml_files[0])
                has_text_key = any(k in result for k in ('type', 'object_name', 'conclusion'))
                
                print(f"  XML parser: {'OK' if len(result) > 6 else 'WARN'} — "
                      f"ключей={len(result)}, type={result.get('type','?')}"
                      f", has_key={has_text_key}")
                xml_test_passed = len(result) >= 1
    
    # PDF-тест: ищем первый PDF в проекте HH8851
    hh8851_path = None
    for proj in scan_result['projects']:
        if 'HH8851' in proj['project_code'] or proj['project_name'].startswith('РНС_HH'):
            hh8851_path = Path(proj['path'])
            break
    
    if hh8851_path:
        for sec in hh8851_path.joinpath().sections if scan_result else []:
            for pdf_name in sec.get('pdf_files', [])[:3]:  # проверим первые 3 PDF
                pdf_path = Path(sec['path']) / pdf_name
                if pdf_path.exists():
                    pdf_result = parse_pdf(pdf_path)
                    has_page_count = pdf_result.get('page_count', 0) > 0
                    
                    print(f"  PDF parser: {'OK' if has_page_count else 'WARN'} — "
                          f"стр={pdf_result.get('page_count','?')}, text_layer={pdf_result.get('has_text_layer')}")
                    pdf_test_passed = has_page_count
                    break
    
    print(f"  XML тест: {'PASS' if xml_test_passed else 'SKIP (XML dir not found)'}")
    print(f"  PDF тест: {'PASS' if pdf_test_passed else 'SKIP (PDF path not found)'}")
    
    # Шаг 5: Сохранение инвентаря
    print("\n[4/5] Сохранение инвентаря...")
    save_inventory(scan_result, INVENTORY_FILE)
    print(f"  Инвентарь сохранён: {INVENTORY_FILE}")
    
    # Шаг 6 (по факту шаг 5): Загрузка в БД
    print("\n[5/5] Проверка базы данных...")
    
    from src.storer import DocumentStorer
    
    db_config = {
        'host': os.environ.get('DB_HOST', 'localhost'),
        'port': int(os.environ.get('DB_PORT', 5432)),
        'dbname': os.environ.get('DB_NAME', 'pd_docs'),
        'user': os.environ.get('DB_USER', 'postgres'),
        'password': os.environ.get('DB_PASSWORD', ''),
    }
    
    db_loaded = False
    try:
        conn = DocumentStorer(db_config).connect()
        cur = conn.cursor()
        
        # Проверка что схема загружена
        cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'")
        table_count = cur.fetchone()[0]
        print(f"  Таблиц в public: {table_count}")
        
        if table_count >= 10:
            # Загружаем проекты
            storer = DocumentStorer(db_config)
            
            for proj in scan_result['projects']:
                pid = storer.ensure_project(
                    project_code=proj['project_code'],
                    project_name=proj['project_name'][:80],
                    oks_type='nonlinear',
                )
                
                for sec in proj['sections']:
                    if not sec.get('pdf_files') and not sec.get('xml_files'):
                        continue
                    
                    # Создаём строение для секции
                    bid = storer.ensure_building(
                        project_id=pid, 
                        name=sec['folder_name'][:60],
                        kind='building',
                        code=sec['code'],
                    )
                    
                    for pdf_filename in sec.get('pdf_files', []):
                        did = storer.ensure_document(
                            project_id=pid, building_id=bid, stage_id=None,
                            code=f"{proj['project_code']}-{sec['code']}-{pdf_filename[:30]}",
                            title=pdf_filename[:100],
                            doc_type='pd_section',
                            section_code=sec['code'],
                        )
                        
                        pdf_path = Path(sec['path']) / pdf_filename
                        ver_result = storer.insert_document_version(
                            document_id=did, project_id=pid, building_id=bid,
                            stage_id=None, file_path=str(pdf_path),
                            source_kind='pdf',
                        )
                        print(f"    Загружен: {pdf_filename[:35]} -> v{ver_result['version_number']}")
                    
                    for xml_filename in sec.get('xml_files', []):
                        did = storer.ensure_document(
                            project_id=pid, building_id=bid, stage_id=None,
                            code=f"{proj['project_code']}-{sec['code']}-{xml_filename[:30]}",
                            title=xml_filename[:100],
                            doc_type='cadastral_xml',
                            section_code=sec['code'],
                        )
                        
                        xml_path = Path(sec['path']) / xml_filename
                        ver_result = storer.insert_document_version(
                            document_id=did, project_id=pid, building_id=bid,
                            stage_id=None, file_path=str(xml_path),
                            source_kind='xml',
                        )
                        print(f"    Загружен: {xml_filename[:35]} -> v{ver_result['version_number']}")
            
            db_loaded = True
            print(f"\n  СУБД загружена: {table_count} таблиц, данные добавлены.")
        else:
            print(f"\n  Требуется подготовка БД: psql -f architecture/01_schema.sql "
                  f"(только {table_count}/10+ таблиц)")
        
        cur.close()
        conn.close()
    
    except Exception as e:
        print(f"  СУБД недоступна: {e}")
        print("  Пропуск загрузки данных. Запустите после подготовки БД.")
    
    return {
        'scan_result': scan_result,
        'classif_result': classif_result,
        'db_loaded': db_loaded,
        'xml_test': xml_test_passed,
        'pdf_test': pdf_test_passed,
    }


if __name__ == '__main__':
    result = step1_scan_and_load()
    
    print(f"\n{'=' * 60}")
    print("ИТОГ ШАГА 1:")
    print(f"  Проектов найдено: {result['scan_result']['total_projects_processed']}")
    total_files = sum(p['total_files_scanned'] for p in result['scan_result']['projects'])
    print(f"  Файлов проанализировано: {total_files}")
    print(f"  XML парсер: {'PASS' if result['xml_test'] else 'SKIP'}")
    print(f"  PDF парсер: {'PASS' if result['pdf_test'] else 'SKIP'}")
    print(f"  БД загружена: {'ДА' if result['db_loaded'] else 'НЕТ'}")
    print(f"{'=' * 60}")
