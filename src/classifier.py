# -*- coding: utf-8 -*-
"""Классификатор секций и документов ПД по Приказу Минстроя №928/пр."""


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

SECTION_CLASSIFICATION = {
    1:   {'section_code': 'ПЗ', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Пояснительная записка'},
    2:   {'section_code': 'ПЗУ', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Схема планировочной организации ЗУ'},
    3:   {'section_code': 'АР', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Объемно-планировочные решения'},
    4:   {'section_code': 'КР', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Конструктивные решения'},
    5:   {'section_code': 'ИОС', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Инженерное оборудование (базовый)'},
    51:  {'section_code': 'ЭЭ', 'doc_type': 'pd_section', 'fno_groups': ['05.03'], 'label': 'Система электроснабжения'},
    52:  {'section_code': 'ВК(в)', 'doc_type': 'pd_section', 'fno_groups': ['12.01'], 'label': 'Система водоснабжения'},
    53:  {'section_code': 'ВК(к)', 'doc_type': 'pd_section', 'fno_groups': ['12.01'], 'label': 'Система водоотведения'},
    54:  {'section_code': 'ОВ/Т', 'doc_type': 'pd_section', 'fno_groups': ['05.04'], 'label': 'Отопление, вентиляция'},
    55:  {'section_code': 'СВ', 'doc_type': 'pd_section', 'fno_groups': ['12.01'], 'label': 'Сети связи'},
    6:   {'section_code': 'ТХ', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Технологические решения'},
    7:   {'section_code': 'ПОС/ПОД', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Проект организации строительства'},
    8:   {'section_code': 'ООС', 'doc_type': 'pd_section', 'fno_groups': ['12.01'], 'label': 'Мероприятия по охране окружающей среды'},
    9:   {'section_code': 'ПБ', 'doc_type': 'pd_section', 'fno_groups': ['01.06'], 'label': 'Мероприятия по обеспечению пожарной безопасности'},
    10:  {'section_code': 'ТБЭ', 'doc_type': 'pd_section', 'fno_groups': ['01.02'], 'label': 'Требования к безопасной эксплуатации'},
    11:  {'section_code': 'ОДИ', 'doc_type': 'pd_section', 'fno_groups': ['01.06'], 'label': 'Мероприятия по обеспечению доступа инвалидов'},
    13:  {'section_code': 'Иное', 'doc_type': 'pd_section', 'fno_groups': [], 'label': 'Иная документация'},
}


def detect_section_info(folder_name: str):
    import re
    match = re.search(r'(?:Раздел\s*)(\d+)', folder_name, re.IGNORECASE)
    if not match:
        return (0, 'UNKNOWN', folder_name[:50] if folder_name else 'Unknown')

    sec_num = int(match.group(1))
    
    sub_match = re.search(r'(?:Раздел\s*\d+)?\.(\d+)', folder_name, re.IGNORECASE)
    if match and sub_match and sec_num == 5:
        sub = int(sub_match.group(1))
        info = SUBSECTION_CODE_MAP.get((sec_num, sub))
        if info:
            return (sec_num, info[0], info[1])

    code_info = SECTION_CODE_MAP.get(sec_num)
    if not code_info:
        return (sec_num, 'UNKNOWN', folder_name[:50])
    
    return (sec_num, code_info[0] or 'UNKNOWN', 
            code_info[1] or folder_name[:50]) if code_info else None


def classify_section_from_name(folder_name: str, section_number: int) -> dict:
    sub_code = section_number * 10 if folder_name and re.search(r'\.(\d+)', folder_name) else 0
    
    classification = SECTION_CLASSIFICATION.get(sub_code) or \
                     SECTION_CLASSIFICATION.get(section_number)
    
    if not classification:
        classification = {
            'section_code': 'UNKNOWN',
            'doc_type': 'pd_section',
            'fno_groups': [],
            'label': f'Неизвестный раздел {section_number}',
        }

    return {**classification, 'source': f'Раздел {section_number}_{folder_name}'}


def classify_document_from_filename(filename: str) -> dict:
    name_lower = filename.lower()
    
    if name_lower.endswith('.sig'):
        return {'doc_type': 'signature_file', 'source_kind': 'other'}
    elif name_lower.endswith('.xml'):
        return {'doc_type': 'cadastral_xml', 'source_kind': 'xml'}
    elif name_lower.endswith('.pdf'):
        if any(k in name_lower for k in ('заключен', 'эксперт')):
            return {'doc_type': 'expertise_conclusion', 'source_kind': 'pdf'}
        elif 'подтвержден' in name_lower or 'приказ' in name_lower.lower():
            return {'doc_type': 'permit', 'source_kind': 'pdf'}
        else:
            return {'doc_type': 'pd_section', 'source_kind': 'pdf'}
    elif name_lower.endswith(('.jpg', '.jpeg')):
        return {'doc_type': 'drawing', 'source_kind': 'jpg'}
    
    return {'doc_type': 'other', 'source_kind': 'other'}


def classify_project_structure(scan_result: dict) -> list:
    results = []
    
    for proj in scan_result['projects']:
        proj_classif = {
            'project_code': proj['project_code'],
            'project_name': proj['project_name'],
            'oks_type': 'nonlinear',
            'fno_groups': ['01.02'],
            'sections': [],
        }
        
        for sec in proj['sections']:
            sec_classif = classify_section_from_name(sec['folder_name'], sec['section_number'])
            
            docs = []
            for pdf_name in sec.get('pdf_files', []):
                doc_info = classify_document_from_filename(pdf_name)
                docs.append({'filename': pdf_name, 'doc_type': doc_info['doc_type'], 'source_kind': doc_info['source_kind']})

            for xml_name in sec.get('xml_files', []):
                doc_info = classify_document_from_filename(xml_name)
                docs.append({'filename': xml_name, 'doc_type': doc_info['doc_type'], 'source_kind': doc_info['source_kind']})
            
            sec_classif['documents'] = docs
            results.append({**proj_classif, 'section': sec_classif})
    
    return results


def validate_fno_groups(fno_groups: list) -> bool:
    import re
    for code in fno_groups:
        if not re.match(r'^[0-9]{2}\.[0-9]{2}$', code):
            return False
    return True
