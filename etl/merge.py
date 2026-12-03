# -*- coding: utf-8 -*-
"""merge.py — Слияние Markdown, JSON из XML и VML дескрипторов изображений.

Назначение: объединение результатов всех трёх ETL источников в единый 
структурированный документ для последующего чанкинга.

Алгоритм слияния:
1. Markdown текста (из pdf_etl.py — Docling или PyMuPDF)
2. JSON extracted_fields (из xml_etl.py — кадастровые/конструкционные данные)
3. VLM descriptions (из vlm_etl.py — описания картинок из PDF)
4. Метаданные (project_id, building_id, stage_id, document_version_id, fno_group)

Результат: единый JSON снапшот для каждой версии документа.

Структура выходного merged JSON:
{
  "document_id": uuid,
  "version_number": int,
  "source_files": [pdf_path, xml_paths],
  "fno_group_code": str,
  "sections": [
    {
      "type": "markdown" | "xml_fields" | "image_description",
      "content": str|dict,
      "metadata": {...},
      "source_priority": int  # XML > VML > Markdown для RAG-контекста
    }
  ]
}
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def merge_document_content(
    pdf_result: dict,
    xml_results: List[dict],
    vlm_descriptions: List[dict],
    metadata: dict
) -> dict:
    """Сливает контент из PDF, XML и VML источников.

    Args:
        pdf_result: результат от pdf_etl.parse_pdf_file().
        xml_results: результаты от etl.xml_etl.parse_all_xml_in_directory().
        vlm_descriptions: описания изображений от etl.vlm_etl.describe_images_vlm().
        metadata: внешние метаданные (project_id, building_id, fno_group_code и др.).

    Returns:
        Единый merged document JSON для сохранения в БД или файловую очередь.
    """
    output = {
        "merged_at": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata,
        "sections": [],
        "summary": {},
    }

    # 1. Markdown контент из PDF
    if pdf_result and pdf_result.get('status') == 'success':
        markdown_content = pdf_result.get('markdown', '')
        output['sections'].append({
            "type": "markdown",
            "source_file": pdf_result.get('source_file', ''),
            "content_type": "full_text",
            "content": markdown_content,
            "page_count": pdf_result.get('page_count', 0),
            "has_tables": len(pdf_result.get('tables', [])) > 0,
            "length_chars": len(markdown_content),
            "source_priority": 3,  # Markdown — низший приоритет по точности
        })
        
        output['summary']['pdf_pages'] = pdf_result.get('page_count', 0)
        output['summary']['extracted_images_count'] = len(pdf_result.get('images', []))

    # 2. XML поля (самый структурированный источник — максимальный приоритет)
    for xml_res in xml_results:
        if 'result' not in xml_res:
            continue
        
        xml_data = xml_res['result']
        
        tec = xml_data.get('tec', [])
        docs = xml_data.get('referenced_documents', [])
        output['sections'].append({
            "type": "xml_fields",
            "source_file": xml_res.get('file', ''),
            "content_type": "epd_structured",
            "content": json.dumps(xml_data, ensure_ascii=False),
            "root_tag": xml_data.get('root_tag', ''),
            "document_kind": xml_data.get('document_info', {}).get('kind'),
            "signature_file": bool(xml_data.get('signature_file', False)),
            "object_name": (xml_data.get('object') or {}).get('name', ''),
            "tec_field_count": len(tec),
            "tec_review_count": sum(1 for t_ in tec if t_.get('needs_review')),
            "tec_matched": sorted({t_['field_code'] for t_ in tec if t_['field_code'] != 'other_indicators'}),
            "fno_codes": sorted({d.get('fno_code') for d in docs if d.get('fno_code')}),
            "cadastral_numbers": xml_data.get('cadastral_numbers', []),
            "clause": xml_data.get('document_info', {}),
            "source_priority": 1,  # XML — максимальный приоритет
        })

        output['summary'].setdefault('xml_fields_total', 0)
        output['summary']['xml_fields_total'] += len(tec)

    # 3. VLM описания изображений (средний приоритет)
    for vlm_desc in vlm_descriptions:
        output['sections'].append({
            "type": "image_description",
            "source_file": vlm_desc.get('path', ''),
            "source_pdf_page": vlm_desc.get('page', -1),
            "content_type": "vlm_description",
            "content": vlm_desc.get('description', ''),
            "vlm_model": "qwen2.5vl:32b",
            "error": vlm_desc.get('error', None),
            "source_priority": 2,  # VLM — средний приоритет
        })
        
        output['summary'].setdefault('vlm_descriptions_total', 0)
        output['summary']['vlm_descriptions_total'] += 1

    logger.info(
        f"Слияние: {len(output['sections'])} секций, "
        f"{output.get('summary', {})}"
    )
    
    return output


def save_merge_result(merged_doc: dict, output_dir: str) -> str:
    """Сохраняет merged документ в JSON на диск.

    Args:
        merged_doc: результат merge_document_content().
        output_dir: директория для сохранения.

    Returns:
        Путь к сохраненному файлу.
    """
    from pathlib import Path as P
    
    path = P(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    
    filename = f"merged_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    file_path = path / filename
    
    with open(str(file_path), 'w', encoding='utf-8') as f:
        json.dump(merged_doc, f, ensure_ascii=False, indent=2)
    
    logger.info(f"Merged сохранен: {file_path} ({file_path.stat().st_size} bytes)")
    return str(file_path)


def load_merge_result(input_path: str) -> dict:
    """Загружает ранее сохраненный merged документ."""
    with open(input_path, 'r', encoding='utf-8') as f:
        return json.load(f)
