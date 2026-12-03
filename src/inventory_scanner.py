# -*- coding: utf-8 -*-
"""Inventory scanner for project documentation (PP RF No. 87 structure).
Runs from script location, not CWD to avoid encoding issues.
"""
import os
import sys
import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone

# Handle encoding on Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8') if hasattr(sys.stdout, 'reconfigure') else None

SCRIPT_DIR = Path(__file__).resolve().parent.parent
DOCUMENTS_DIR = SCRIPT_DIR / "Documents"
OUTPUT_FILE = SCRIPT_DIR / "inventory" / "documents_inventory.json"

SECTION_CODES = {
    1: {"code": "ПЗ", "name": "Пояснительная записка"},
    2: {"code": "ПЗУ", "name": "Схема планировочной организации земельного участка"},
    3: {"code": "АР", "name": "Объемно-планировочные и архитектурные решения (АР)"},
    4: {"code": "КР", "name": "Конструктивные решения (КР)"},
    5: {"code": "ИОС", "name": "Сведения об инженерном оборудовании"},
    6: {"code": "ТХ", "name": "Технологические решения"},
    7: {"code": "ПОС/ПОД", "name": "Проект организации строительства/демонтируемых объектов"},
    8: {"code": "ООС", "name": "Мероприятия по охране окружающей среды"},
    9: {"code": "ПБ", "name": "Мероприятия по обеспечению пожарной безопасности"},
    10: {"code": "ТБЭ", "name": "Требования к обеспечению безопасной эксплуатации"},
    11: {"code": "ОДИ", "name": "Мероприятия по обеспечению доступа инвалидов"},
    13: {"code": "OTHER", "name": "Иная документация"},
}

SUB_SECTIONS_5 = {
    "5.1": {"code": "ЭЭ", "name": "Система электроснабжения"},
    "5.2": {"code": "ВК(в)", "name": "Система водоснабжения"},
    "5.3": {"code": "ВК(к)", "name": "Система водоотведения"},
    "5.4": {"code": "ОВ/Т", "name": "Отопление, вентиляция и кондиционирование воздуха, теплотрассы"},
    "5.5": {"code": "СВ", "name": "Сети связи"},
}


def compute_short_hash(filepath):
    sha = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha.update(chunk)
    return sha.hexdigest()[:16]


def extract_section_info(name):
    """Parse 'Раздел 3 _Объемно-планировочные и архитектурные решения_' -> section info."""
    if "Раздел 5" in name:
        for sub_k, sub_v in SUB_SECTIONS_5.items():
            if sub_k in name:
                return {"section_number": 5, "sub_section": sub_k, "code": sub_v["code"],
                        "name": sub_v["name"], "is_sub": True}
    
    for num, info in SECTION_CODES.items():
        marker = f"Раздел {num}_" if num < 10 else f"Раздел {num} "
        if marker.lower() in name.replace("_", "").lower() or f"раздел{num}" in name.lower().replace("иную", ""):
            return {"section_number": num, "code": info["code"], "name": info["name"], "is_sub": False}
    
    # Check for раздел 7, 10, 11, 13 patterns like "Раздел 10 _..."
    idx = name.lower().find("раздел ")
    if idx >= 0:
        rest = name[idx+7:].split("_")[0].strip()
        try:
            n = int(rest)
            if n in SECTION_CODES:
                return {"section_number": n, "code": SECTION_CODES[n]["code"], 
                        "name": SECTION_CODES[n]["name"], "is_sub": False}
        except ValueError:
            pass
    
    return {"section_number": None, "code": "OTHER", "name": name, "is_sub": False}


def parse_xml_file(filepath):
    """Parse XML using lxml, extract key fields."""
    result = {"filename": filepath.name, "size_bytes": filepath.stat().st_size, "parsed": False}
    
    from lxml import etree
    
    try:
        tree = etree.parse(str(filepath))
        root = tree.getroot()
        
        texts = []
        for elem in root.iter():
            if elem.text and elem.text.strip():
                texts.append(elem.text.strip())
        
        # Extract signature info from XML filenames like "56В-26.xml" 
        result["file_type"] = "expert_conclusion_xml" if any(k in filepath.name.lower() for k in ["заключение", "signature"]) else "technical"
        result["has_root_element"] = root.tag
        result["root_ns"] = str(root.tag).split("}")[-1] if "}" in root.tag else root.tag
        
        # Collect all elements count
        total_elts = sum(1 for _ in root.iter())
        result["total_elements"] = total_elts
        result["parsed"] = True
        result["summary_text_chars"] = len(" ".join(texts)) if texts else 0
        
    except etree.XMLSyntaxError as e:
        result["parse_error"] = str(e)
        result["parsed"] = False
    except Exception as e:
        result["parse_error"] = str(e)
        result["parsed"] = False
    
    return result


def classify_doc(filename):
    fname_lower = filename.lower()
    if "cadastral" in fname_lower or "кадастр" in fname_lower:
        return "cadastral"
    if "conclusion" in fname_lower or "заключение" in fname_lower:
        return "expert_conclusion"
    if "signature" in fname_lower or ".sig" in fname_lower:
        return "signature"
    if "пд_основной" in fname_lower or "утверждает" in fname_lower:
        return "approval_order"
    return "other_document"


def scan_projects():
    projects_list = []
    
    if not DOCUMENTS_DIR.exists():
        print(f"[ERROR] Documents directory not found: {DOCUMENTS_DIR}")
        return {"error": str(DOCUMENTS_DIR)}
    
    project_dirs = sorted([d for d in DOCUMENTS_DIR.iterdir() if d.is_dir() and d.name.startswith("РНС")])
    
    total_docs_all = 0
    total_xml_all = 0
    total_empty_subs = 0
    
    for pidx, proj_dir in enumerate(project_dirs):
        print(f"[{pidx+1}/2] Scanning project: {proj_dir.name[:80]}...")
        
        # Generate project code from folder name
        parts = proj_dir.name.split("_")
        if len(parts) >= 2:
            pcode = f"RNS-{parts[1]}"[:30]
        elif len(parts) == 1:
            pcode = f"UNK-{proj_dir.name[:20]}"
        else:
            pcode = "UNKNOWN"
        
        proj_info = {
            "project_name": proj_dir.name,
            "project_code": pcode,
            "project_type": "РНС",
            "sections": [],
            "other_folders": [],
            "empty_subsections": [],
            "file_counts": {"pdf": 0, "xml": 0, "pdf_sig": 0, "jpg": 0, "docx": 0, "xls": 0, "total_files": 0},
            "xml_parsed_count": 0
        }
        
        # Scan subdirectories of project
        for subdir in sorted(proj_dir.iterdir()):
            if not subdir.is_dir():
                continue
            
            if subdir.name.startswith("Раздел"):
                sec_info = extract_section_info(subdir.name)
                
                # Count all files in section folder
                file_entries = []
                pdf_in_sec = 0
                xml_in_sec = 0
                signatures_in_sec = 0
                sub_file_count = 0
                
                for fp in sorted(subdir.rglob("*")):
                    if not fp.is_file():
                        continue
                    
                    ext = fp.suffix.lower()
                    is_in_subfolder = fp.parent != subdir
                    rel = str(fp.relative_to(proj_dir))
                    
                    # Classify by filename/extension
                    doc_type = "other"
                    if ext == ".pdf":
                        pdf_in_sec += 1
                        doc_type = "document"
                        if fp.name.lower().endswith(".pdf.sig"):
                            signatures_in_sec += 1
                            doc_type = "signature"
                    elif ext == ".xml" and not fp.name.endswith(".sig"):
                        xml_in_sec += 1
                        # Parse XML
                        xml_result = parse_xml_file(fp)
                        if xml_result["parsed"]:
                            xml_result["category"] = classify_doc(fp.name)
                            file_entries.append(xml_result)
                    elif ext == ".jpg" or ext == ".jpeg":
                        doc_type = "drawing"
                    elif ext in [".docx", ".doc"]:
                        doc_type = "document_doc"
                    
                    sub_file_count += 1
                    
                    file_entries.append({
                        "name": fp.name,
                        "ext": ext,
                        "size_bytes": fp.stat().st_size,
                        "hash_prefix": compute_short_hash(fp),
                        "in_subfolder": is_in_subfolder
                    })
                
                proj_info["file_counts"]["pdf"] += pdf_in_sec
                proj_info["file_counts"]["xml"] += xml_in_sec
                proj_info["file_counts"]["pdf_sig"] += signatures_in_sec
                proj_info["file_counts"]["total_files"] += sub_file_count
                
                # Find empty subsection folders within this section
                for subsub in sorted(subdir.iterdir()):
                    if subsub.is_dir():
                        inner_count = sum(1 for _ in subsub.rglob("*") if _.is_file())
                        if inner_count == 0:
                            proj_info["empty_subsections"].append(str(subsub.relative_to(proj_dir)))
                
                proj_info["sections"].append({
                    "section_number": sec_info["section_number"] or 0,
                    "sub_section": sec_info.get("sub_section"),
                    "code": sec_info["code"],
                    "name_normalized": sec_info["name"],
                    "file_count": sub_file_count,
                    "pdf_count": pdf_in_sec,
                    "xml_count": xml_in_sec,
                    "signature_files": signatures_in_sec,
                    "has_content": sub_file_count > 0,
                    "files_sample": [f for f in file_entries if isinstance(f, dict) and "name" in f][:30]
                })
                
                proj_info["xml_parsed_count"] += len([e for e in file_entries if isinstance(e, dict) and "parsed" in e])
            
            else:
                proj_info["other_folders"].append(subdir.name)
        
        projects_list.append(proj_info)
        total_docs_all += proj_info["file_counts"]["total_files"]
        total_xml_all += proj_info["xml_parsed_count"]
    
    result = {
        "version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "script_dir": str(SCRIPT_DIR),
        "documents_dir": str(DOCUMENTS_DIR),
        "summary": {
            "total_projects": len(project_dirs),
            "total_documents_across_all": total_docs_all,
            "total_xml_parsed": total_xml_all,
        },
        "projects": projects_list
    }
    
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    
    with open(str(OUTPUT_FILE), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    
    return result


if __name__ == "__main__":
    result = scan_projects()
    
    print("\n" + "=" * 60)
    print("INVENTORY SUMMARY")
    print("=" * 60)
    print(f"Total projects: {result['summary']['total_projects']}")
    print(f"Total documents scanned: {result['summary']['total_documents_across_all']}")
    print(f"Total XML parsed: {result['summary']['total_xml_parsed']}")
    
    for proj in result["projects"]:
        print(f"\n--- Project: {proj['project_code']} ---")
        print(f"  Folders: {', '.join(proj['other_folders'][:5])}")
        print(f"  PDFs: {proj['file_counts']['pdf']}, XML: {proj['file_counts']['xml']}, Signatures: {proj['file_counts']['pdf_sig']}")
        print(f"  Empty subsections: {len(proj['empty_subsections'])}")
        for sec in proj["sections"]:
            status = "HAS files" if sec["has_content"] else "EMPTY"
            sub_str = f" [{sec['sub_section']}]" if sec.get("sub_section") else ""
            print(f"    Sec {sec['section_number']:2d} ('{sec['code']}') {status}{sub_str}: {sec['file_count']} files, {sec['xml_count']} xml, {sec['signature_files']} sigs")
