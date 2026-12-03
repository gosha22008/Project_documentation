# -*- coding: utf-8 -*-
"""chunking.py — Чанкинг объединённых документов по заголовкам и таблицам.

Назначение: разбивка merged document JSON на чанки для векторизации.
Заголовок/таблица = один чанк (требование системы RAG).

Алгоритм чанкинга:
1. Парсинг_merged_ документа по типам секций (markdown/xml_fields/image_desc)
2. Для Markdown: разбиение по заголовкам (# headings, ### subsections)
3. Для таблиц: каждый строка таблицы = отдельный чанк
4. Извлечение метаданных для каждого чанка (source_file, page_num, fno_group)

Структура выходного чанка:
{
  "chunk_id": uuid,
  "source_doc": str,
  "section_type": "markdown" | "xml_fields" | "image_desc",
  "content": str,       # текстовое содержание чанка
  "metadata": {
    "source_file": str,
    "page_num": int|None,
    "heading": str|null,
    "table_ref": str|null,
    "fno_group_code": str|null,
    "extraction_method": "markdown_headings" | "table_row" | "vlm_description",
  },
  "length_tokens": int,  # примерная оценка (len/4)
}

Требования к коду:
- Chunking должен быть детерминированным
- Каждый чанк независимо векторизуем без потери контекста
"""

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone
import uuid

logger = logging.getLogger(__name__)


def chunk_document(merged_doc: dict, max_chunk_size: int = 512) -> List[dict]:
    """Разбивает merged document JSON на чанки.

    Args:
        merged_doc: результат от etl.merge.merge_document_content().
        max_chunk_size: максимальный размера чанка в токенах (512 = ~2048 chars).

    Returns:
        Список чанков для векторизации.
    """
    chunks = []
    
    for section in merged_doc.get('sections', []):
        chunk_type = section.get('type')
        
        if chunk_type == 'markdown':
            markdown_chunks = _chunk_markdown_by_headings(section, max_chunk_size)
            chunks.extend(markdown_chunks)
            
        elif chunk_type == 'xml_fields':
            xml_chunks = _chunk_xml_attributes(section, max_chunk_size)
            chunks.extend(xml_chunks)
            
        elif chunk_type == 'image_description':
            image_chunks = _chunk_image_description(section, max_chunk_size)
            chunks.extend(image_chunks)
    
    logger.info(f"Чанкинг: {len(chunks)} чанков из merged document")
    return chunks


def _chunk_markdown_by_headings(section: dict, max_chunk_size: int = 512) -> List[dict]:
    """Разбивает Markdown по заголовкам (H1→H3)."""
    content = section.get('content', '')
    lines = content.split('\n')
    
    current_chunk = []
    current_heading = None
    chunks = []
    
    for line in lines:
        # Определение заголовка Markdown
        heading_match = re.match(r'^(#{1,3})\s+(.+?)$', line)
        
        if heading_match:
            # Если есть текущий чанк и новый заголовок — завершаем текущий
            if current_chunk and current_heading:
                chunk_text = '\n'.join(current_chunk).strip()
                
                if len(chunk_text) > 10:  # пропускаем слишком короткие
                    chunks.append({
                        "chunk_id": str(uuid.uuid4()),
                        "source_section_type": "markdown",
                        "content": chunk_text,
                        "metadata": {
                            "source_file": section.get('source_file', ''),
                            "page_num": None,  # Markdown объединяет страницы
                            "heading": current_heading,
                            "table_ref": None,
                            "fno_group_code": section.get('fno_group_code'),
                            "extraction_method": "markdown_headings",
                            "heading_level": heading_match.group(1).count('#'),
                        },
                        "length_tokens": _estimate_tokens(chunk_text),
                    })
                
                current_chunk = []
            
            # Начинаем новый чанк с заголовка
            current_heading = heading_match.group(2).strip()
            current_chunk = [heading_match.group(0)]
        
        else:
            current_chunk.append(line)
    
    # Завершение последнего чанка
    if current_chunk and current_heading:
        chunk_text = '\n'.join(current_chunk).strip()
        if len(chunk_text) > 10:
            chunks.append({
                "chunk_id": str(uuid.uuid4()),
                "source_section_type": "markdown",
                "content": chunk_text,
                "metadata": {
                    "source_file": section.get('source_file', ''),
                    "page_num": None,
                    "heading": current_heading,
                    "table_ref": None,
                    "fno_group_code": section.get('fno_group_code'),
                    "extraction_method": "markdown_headings",
                    "heading_level": heading_match.group(1).count('#') if 'heading_match' in dir() else 3,
                },
                "length_tokens": _estimate_tokens(chunk_text),
            })
    
    return chunks


def _chunk_xml_attributes(section: dict, max_chunk_size: int = 512) -> List[dict]:
    """Разбивает XML атрибуты на чанки по кластерам (кадастр/геоданные/инфо)."""
    xml_data_str = section.get('content', '')
    
    # Парсим JSON обратно из строки секции
    try:
        xml_data = json.loads(xml_data_str)
    except json.JSONDecodeError:
        logger.warning(f"Ошибка парсинга XML content: не JSON")
        return []
    
    chunks = []
    
    # Кадастровые данные (высокий приоритет — всегда отдельный чанк)
    cadastre_data = xml_data.get('cadastre_data', {})
    if cadastre_data:
        cadastre_chunk = {
            "chunk_id": str(uuid.uuid4()),
            "source_section_type": "xml_fields",
            "content": json.dumps(cadastre_data, ensure_ascii=False),
            "metadata": {
                "source_file": section.get('source_file', ''),
                "page_num": None,
                "heading": "kaдастровые данные",
                "table_ref": None,
                "fno_group_code": xml_data.get('fno_group'),
                "extraction_method": "xml_attributes",
                "data_type": "cadastre",
            },
            "length_tokens": _estimate_tokens(json.dumps(cadastre_data)),
        }
        chunks.append(cadastre_chunk)
    
    # Геометрические данные (точни координат)
    geodata = xml_data.get('geodata', [])
    if geodata:
        geo_chunk = {
            "chunk_id": str(uuid.uuid4()),
            "source_section_type": "xml_fields",
            "content": json.dumps(geodata, ensure_ascii=False),
            "metadata": {
                "source_file": section.get('source_file', ''),
                "page_num": None,
                "heading": "геометрические данные",
                "table_ref": None,
                "fno_group_code": xml_data.get('fno_group'),
                "extraction_method": "xml_attributes",
                "data_type": "geometric",
            },
            "length_tokens": _estimate_tokens(json.dumps(geodata)),
        }
        chunks.append(geo_chunk)
    
    # Информация о документе
    doc_info = xml_data.get('document_info', {})
    if doc_info:
        info_chunk = {
            "chunk_id": str(uuid.uuid4()),
            "source_section_type": "xml_fields",
            "content": json.dumps(doc_info, ensure_ascii=False),
            "metadata": {
                "source_file": section.get('source_file', ''),
                "page_num": None,
                "heading": "информация о документе",
                "table_ref": None,
                "fno_group_code": xml_data.get('fno_group'),
                "extraction_method": "xml_attributes",
                "data_type": "document_info",
            },
            "length_tokens": _estimate_tokens(json.dumps(doc_info)),
        }
        chunks.append(info_chunk)
    
    # Технические характеристики
    tech_specs = xml_data.get('technical_specs', {})
    if tech_specs:
        specs_chunk = {
            "chunk_id": str(uuid.uuid4()),
            "source_section_type": "xml_fields",
            "content": json.dumps(tech_specs, ensure_ascii=False),
            "metadata": {
                "source_file": section.get('source_file', ''),
                "page_num": None,
                "heading": "технические характеристики",
                "table_ref": None,
                "fno_group_code": xml_data.get('fno_group'),
                "extraction_method": "xml_attributes",
                "data_type": "technical_specs",
            },
            "length_tokens": _estimate_tokens(json.dumps(tech_specs)),
        }
        chunks.append(specs_chunk)
    
    return chunks


def _chunk_image_description(section: dict, max_chunk_size: int = 512) -> List[dict]:
    """Чанки для VLM описаний изображений."""
    description = section.get('content', '')
    
    if not description:
        return []
    
    return [{
        "chunk_id": str(uuid.uuid4()),
        "source_section_type": "image_description",
        "content": description,
        "metadata": {
            "source_file": section.get('path', ''),
            "page_num": section.get('source_pdf_page'),
            "heading": "Описание изображения VLM",
            "table_ref": None,
            "fno_group_code": section.get('fno_group_code'),
            "extraction_method": "vlm_description",
            "image_path": section.get('path', ''),
        },
        "length_tokens": _estimate_tokens(description),
    }]


def save_chunks(chunks: List[dict], output_path: str) -> str:
    """Сохраняет чанки в JSON файл."""
    path = Path(output_path)
    
    # Создание директории если не существует
    path.parent.mkdir(parents=True, exist_ok=True)
    
    with open(str(path), 'w', encoding='utf-8') as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)
    
    logger.info(f"Чанки сохранены: {path} ({len(chunks)} чанков)")
    return str(path)


def _estimate_tokens(text: str) -> int:
    """Определяет примерное количество токенов (примерно len/4 для русского)."""
    # Для латиницы ~1 ткен = 4 символа, кириллица меньше
    return max(1, len(text) // 4)
