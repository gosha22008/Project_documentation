# -*- coding: utf-8 -*-
"""Парсер PDF-файлов проектной документации через PyMuPDF."""


def parse_pdf(pdf_path, max_pages=200):
    """Извлечь текст и структуру из PDF. Требует установленный PyMuPDF (fitz)."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {'error': 'PyMuPDF (fitz) не установлен', 'pdf_path': str(pdf_path)}

    if not pdf_path.exists():
        return {'error': f'Файл не найден: {pdf_path}', 'pdf_path': str(pdf_path)}

    doc = fitz.open(str(pdf_path))
    page_count = len(doc)

    # Текстовый слой
    sample_pages = min(5, page_count)
    has_text_layer = False
    title_preview = ''
    
    if page_count > 0:
        for i in range(sample_pages):
            text = doc[i].get_text().strip()
            if text:
                has_text_layer = True
                break
        
        # Титульный лист
        try:
            first_page_text = doc[0].get_text()
            title_preview = first_page_text[:3000] if first_page_text else ''
        except Exception:
            pass

    doc.close()

    # Классификация раздела по названию/тексту титульного листа
    section_code_guess = 'UNKNOWN'
    
    text_for_guess = (title_preview or pdf_path.name).upper()
    
    # Приоритетная классификация по имени файла
    name_upper = pdf_path.name.upper()
    code_patterns = [
        ('ПЗУ', ['ПЗУ']),
        ('ПЗ', ['ПОЯСН']),
        ('АР', ['АР ', 'АРХИТ', '_AR_', '/AP/']),
        ('КР', ['КР ', 'КОНСТР', '_KR_']),
        ('ТХ', ['ТЕХН', ' TECHNOLOG']),
        ('ПОС/ПОД', ['ПОС', 'ПОД'], 9),
        ('ООС', ['ООС', 'ОКРУЖ СРЕД']),
        ('ПБ', ['ПБ ', 'ПОЖАР']),
        ('ИОС', ['ИОС', 'ИНЖЕНЕРНОЕ', 'ИНЖЕНИЕ']),
    ]
    
    for code, patterns in code_patterns:
        for pat in patterns:
            if pat in name_upper or pat in text_for_guess[:200]:
                section_code_guess = code
                break

    # Попробовать найти разделы из первой страницы
    import re
    sections_found = []
    
    # Паттерн "Раздел N" или "Section N"
    for m in re.finditer(r'[Rr]аздел\s*(\d{1,2})[/_.]?\s*([А-ЯA-Zа-яa-z\s]+)', title_preview):
        sec_num = int(m.group(1))
        sec_label = m.group(2).strip()[:50]
        sections_found.append({'number': sec_num, 'label': sec_label})

    # Паттерн для содержания ("1. Пояснительная...")
    for m in re.finditer(r'(\d+)\.\s*([А-ЯA-Zа-яa-z][А-Яа-я\s\.]{3,50})', title_preview):
        sec_num = int(m.group(1))
        if 1 <= sec_num <= 15:
            sec_label = m.group(2).strip()[:60]
            # Не дублировать уже найденное
            if not sections_found or sections_found[-1]['number'] != sec_num:
                sections_found.append({'number': sec_num, 'label': sec_label})

    return {
        'pdf_path': str(pdf_path),
        'filename': pdf_path.name,
        'page_count': page_count,
        'has_text_layer': has_text_layer,
        'title_page_preview': title_preview[:2000] if title_preview else '',
        'sections_detected': sections_found,
        'section_code_guess': section_code_guess,
        'needs_docling_ocr': not has_text_layer and page_count > 50,
    }
