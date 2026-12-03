# -*- coding: utf-8 -*-
"""Парсер XML-документов проектной документации (заключения экспертизы, кадастр)."""
import os
from pathlib import Path
from typing import Any


def parse_xml_file(xml_path: Path) -> dict[str, Any]:
    """Извлечь ключевые поля из XML файла ПД."""
    from lxml import etree
    
    result = {}
    
    try:
        tree = etree.parse(str(xml_path))
        root = tree.getroot()
        
        tag_names_to_find = [
            'document_number', 'doc_number', 'number', 'reg_number',
            'conclusion', 'result', 'status', 'verdict',
            'object_name', 'building', 'address', 'location',
            'signatory', 'signer', 'issued_by', 'approving_authority',
            'date_issued', 'issue_date', 'date',
            'name', 'title', 'description', 'text',
            'author', 'organization', 'position',
        ]
        
        for elem in root.iter():
            local = etree.QName(elem.tag).localname.lower()
            text = (elem.text or '').strip()
            if not text:
                continue
            
            for tag_key in tag_names_to_find:
                if local == tag_key or tag_key in local or local in tag_key:
                    result.setdefault(tag_key, text)
        
        # Атрибуты корневого элемента
        for attr_name, attr_val in root.attrib.items():
            key = etree.QName(attr_name).localname.lower()
            if key and attr_val.strip():
                result.setdefault(key, attr_val.strip())
        
        # Определяем тип по имени файла
        file_stem = xml_path.stem.lower()
        if any(k in file_stem for k in ('заключен', 'эксперт')):
            result['type'] = 'expertise_conclusion'
        elif any(k in file_stem for k in ('кадастр', 'реестр')):
            result['type'] = 'cadastral'
        else:
            if any(k in result for k in ('conclusion', 'verdict')):
                result['type'] = 'expertise_conclusion'
            elif any(k in result for k in ('object_name', 'reg_number', 'address')):
                result['type'] = 'cadastral'
            else:
                result['type'] = 'unknown_xml'
        
        # Файлы с ЭЦП (XML+sig) - не требуют VLM
        result['needs_vlm'] = False
        
    except etree.XMLSyntaxError as e:
        result['error'] = f'XML parse error: {e}'
        try:
            raw = xml_path.read_bytes()[:500].decode('utf-8', errors='replace')
            result['raw_error_fragment'] = raw
        except Exception:
            pass
    
    return result


def extract_signature_info(sig_path: Path) -> dict[str, Any]:
    """Извлечь информацию о электронной цифровой подписи (.sig)."""
    try:
        content = sig_path.read_bytes()
        is_xml_sig = b'<?xml' in content if len(content) > 5 else False
        return {
            'exists': True,
            'size': len(content),
            'type': 'xml_sig' if is_xml_sig else 'binary_sig',
        }
    except Exception:
        return {'exists': False}


def parse_all_xml_in_directory(doc_dir: Path) -> list[dict[str, Any]]:
    """Парсить все XML файлы в директории (рекурсивно)."""
    results = []
    
    for xml_file in sorted(doc_dir.rglob('*.xml')):
        if xml_file.name.lower().endswith('.sig'):
            continue
            
        result = parse_xml_file(xml_file)
        relative_path = str(xml_file.relative_to(doc_dir.parent))
        
        # Ищем .sig рядом
        sig_name = xml_file.stem + '.sig'
        sig_match = doc_dir / sig_name
        if not sig_match.exists():
            for parent in [xml_file.parent] + list(xml_file.parents):
                sig_path = parent / sig_name
                if sig_path.exists():
                    sig_match = sig_path
                    break
        
        sig_info = extract_signature_info(sig_match) if sig_match.exists() else {'exists': False}
        
        results.append({**result, 'file': relative_path, 'signature': sig_info})
    
    return results


if __name__ == '__main__':
    import sys
    if sys.platform == 'win32' and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    # Тест на реальном XML из Documents/
    xml_dir = Path(__file__).resolve().parent.parent / \
              'Documents' / 'РНС_IH4970-13-0001-000' / \\
              'IH4970-13-0001-001_ЗЭ_77-2-1-3-031410-2026_ПД_2026-11-17' / 'Заключение экспертизы'
    
    if not xml_dir.exists():
        print(f"XML dir not found: {xml_dir}")
    else:
        xmls = [f for f in xml_dir.glob('*.xml') if not f.name.lower().endswith('.sig')]
        if not xmls:
            print("No XML files found.")
        else:
            first = parse_xml_file(xmls[0])
            print(f"Type: {first.get('type', 'unknown')}")
            print(f"Keys ({len(first)}): {sorted(first.keys())}")
