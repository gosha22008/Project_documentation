# -*- coding: utf-8 -*-
"""Полная инвентаризация всех проектов в Documents/."""
import json
from pathlib import Path
from datetime import datetime, timezone
import os


SECTION_CODE_MAP = {
    1:   ('ПЗ', 'Пояснительная записка'),
    2:   ('ПЗУ', 'Схема планировочной организации ЗУ'),
    3:   ('АР', 'Объемно-планировочные решения'),
    4:   ('КР', 'Конструктивные решения'),
    5:   ('ИОС', 'Инженерное оборудование (базовый)'),
}

SUBSECTION_CODE_MAP = {
    (5, 1): ('ЭЭ', 'Система электроснабжения'),
    (5, 2): ('ВК(в)', 'Система водоснабжения'),
    (5, 3): ('ВК(к)', 'Система водоотведения'),
    (5, 4): ('ОВ/Т', 'Отопление, вентиляция, кондиционирование'),
    (5, 5): ('СВ', 'Сети связи'),
}


def _detect_section_info(folder_name: str) -> tuple:
    import re
    match = re.search(r'(?:Раздел\s*)(\d+)', folder_name, re.IGNORECASE)
    if not match:
        return (0, 'UNKNOWN', folder_name[:50])

    sec_num = int(match.group(1))
    
    # Подразделы 5.x
    sub_match = re.search(r'(?:Раздел\s*\d+)?\.(\d+)', folder_name, re.IGNORECASE)
    if match and sub_match and sec_num == 5:
        sub = int(sub_match.group(1))
        info = SUBSECTION_CODE_MAP.get((sec_num, sub))
        if info:
            return (sec_num, info[0], info[1])

    code_info = SECTION_CODE_MAP.get(sec_num, ('UNKNOWN', ''))
    return (sec_num, code_info[0] if code_info else 'UNKNOWN', 
            code_info[1] if code_info and code_info[1] else folder_name[:50])


def _analyze_section(folder_path: Path) -> dict:
    files = list(folder_path.rglob('*'))
    pdfs = [f for f in files if f.suffix.lower() == '.pdf' and not f.name.lower().endswith('.sig')]
    xmls = [f for f in files if f.suffix.lower() == '.xml' and not f.name.lower().endswith('.sig')]
    jpegs = [f for f in files if f.suffix.lower() in ('.jpg', '.jpeg')]
    sig_files = [f for f in files if f.suffix.lower() == '.sig']

    sec_num, code, label = _detect_section_info(folder_path.name)

    return {
        'section_number': sec_num,
        'code': code,
        'label': label,
        'folder_name': folder_path.name,
        'path': str(folder_path),
        'file_count': len(pdfs) + len(xmls) + len(jpegs) + len(sig_files),
        'pdf_files': [f.name for f in pdfs],
        'xml_files': [f.name for f in xmls],
        'jpg_files': [f.name for f in jpegs],
        'sig_count': len(sig_files),
    }


class SectionScanner:
    def __init__(self, doc_dir: Path):
        self.doc_dir = doc_dir

    def scan_all_projects(self) -> dict:
        projects = []
        for pf in sorted(self.doc_dir.iterdir()):
            if not pf.is_dir():
                continue
            project_data = self._scan_one_project(pf)
            if project_data['sections'] or project_data['metadata_folders']:
                projects.append(project_data)
        return {
            'version': '1.0',
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'total_projects_processed': len(projects),
            'projects': projects,
        }

    def _scan_one_project(self, proj_folder: Path) -> dict:
        parts = proj_folder.name.split('_')
        prefix = parts[0] if len(parts) >= 1 else 'UNK'
        code = f"{prefix}-{parts[1] if len(parts) >= 2 else ''}"

        sections = []
        meta_folders = []
        total_files = 0

        for item in sorted(proj_folder.iterdir()):
            if not item.is_dir():
                continue

            name = item.name
            is_section = name.startswith('Раздел') or name.startswith('раздел')

            if is_section:
                sec_data = _analyze_section(item)
                sections.append(sec_data)
                total_files += sec_data['file_count']
            else:
                fc = len(list(item.rglob('*')))
                meta_folders.append({'name': name, 'file_count': fc})

        return {
            'project_code': code,
            'project_name': proj_folder.name,
            'path': str(proj_folder),
            'sections': sections,
            'metadata_folders': meta_folders,
            'total_files_scanned': total_files,
        }


def scan_documents(doc_dir: Path) -> dict:
    """Публичный интерфейс для инвентаризации."""
    scanner = SectionScanner(doc_dir)
    return scanner.scan_all_projects()


def save_inventory(result: dict, output_path: Path) -> None:
    os.makedirs(output_path.parent, exist_ok=True)
    with open(str(output_path), 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    import sys
    if sys.platform == 'win32' and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    doc_path = Path(__file__).resolve().parent.parent / 'Documents'
    result = scan_documents(doc_path)
    
    print(f"Сканирование завершено: {result['total_projects_processed']} проектов, "
          f"{sum(p['total_files_scanned'] for p in result['projects'])} файлов")
    
    for proj in result['projects']:
        n_s = len(proj['sections'])
        n_m = len(proj['metadata_folders'])
        print(f"\n  Проект: {proj['project_code']} | "
              f"Разделов: {n_s} | Мета-папок: {n_m} | Файлов: {proj['total_files_scanned']}")
        for sec in proj['sections'][:8]:
            print(f"    Разд.{sec['section_number']} ({sec['code']}): "
                  f"{sec['file_count']} файлов (PDF:{len(sec['pdf_files'])} XML:{len(sec['xml_files'])})")
        if len(proj['sections']) > 8:
            print(f"    ... ещё {len(proj['sections']) - 8}")