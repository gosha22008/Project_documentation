# -*- coding: utf-8 -*-
"""pipeline.py — Оркестрация ETL-пайплайна обработки проектной документации.

Назначение: координация всех ETL модулей (scan → xml_etl → pdf_etl → vlm_etl 
    → merge → chunking → embedding) в единый пайплайн для обработки документов.
    
Алгоритм работы pipeline:
1. Сканирование Documents/ (если инвентарь не свежий — skip scan если есть inventory)
2. Классификация документов (FNO группы через classifier.py)
3. Параллельный парсинг для каждого файла по типам:
        .xml → etl/xml_etl.py → extracted fields jsonb
        .pdf → etl/pdf_etl.py  + etl/vlm_etl.py → text layer + image descript.
4. Слияние результатов (merge.py) в merged document JSON
5. Чанкинг (chunking.py) по заголовкам/таблица
6. Векторизация (embedding.py) BGE-M3 1024d → pgvector / Qdrant

Требования к коду:
- Resumability — проверка наличия результата перед каждой обработкой
- Idempotency через idempotency key (файл_path + step_name)
- Config/информации из config.py .env только константы
- Логгирование прогресса ("Step X/Y: processing file i/n")

Пример запуска:
    from etl import pipeline
    result = pipeline.run(document_dir="Documents/")

"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from etl import config as etl_config  # ETL-specific constants
from src.config import PROJECT_ROOT, DOC_DIR, OLLAMA_BASE_URL
from src.scanner import scan_documents
from src.classifier import classify_project_structure

logger = logging.getLogger(__name__)


def run(
    doc_dir: str = None,
    output_dir: str = None,
    enable_vlm: bool = False,
    enable_embedding: bool = False,
) -> dict:
    """Запуск ETL-pipeline обработки всех проектных документов (Documents/).

    Выполняет весь пайллайн шагов для всех файлов в Documents/:
        .xml     → extraction JSON fields + cadastre/geodata
        .pdf     → markdown text layer + images for VLM
        merged   → chunking by headings/tables, then embedding
    
    Args:
        doc_dir: Путь к директории с документация. Если None — из PROJECT_ROOT/.
        output_dir: Директория результатов (если None — etl_config.ETL_OUTPUT_DIR).
        enable_vlm: Вкл/выключить VLM обработки картинок (треб GPU сервера отключена
            по умолчанию для быстрой тестовой запуска без GPU.
        enable_embedding Вк/вык векторизацию → pgvector/Qdrant (по умолчанию OFF,
                    требуется работа с PostgreSQL).

    Returns:
        Результат пайплайн в формате dictionary.
    """
    logger.info("=" * 80)
    logger.info("ETL PIPELINE START")
    logger.info(f"doc_dir={doc_dir or DOC_DIR}")
    logger.info(f"enable_vlm={enable_vlm}, enable_embedding={enable_embedding}")
    logger.info("=" * 80)

    # Шаг 1: Сканирование Documents/ (inventory)
    scan_result = _step0_scan(doc_dir)

    if not scan_result or scan_result.get('total_projects_processed', 0) == 0:
        logger.warning("Нет документов для обработки. Проверьте {doc_dir}.")
        return {"error": "no_documents_found"}

    # Шаг 2: Классификация документов (FNO groups)
    classif_result = classify_project_structure(scan_result)
    
    for proj in classif_result:
        print(f"Проект: {proj['project_code']} | FNO: {proj.get('fno_groups', [])}")

    # Шаг 3: Параллельный парсинг XML и PDF для каждого проекта
    xml_results = {}
    pdf_results = {}
    
    for proj in classif_result:
        project_dir = Path(proj.get('path')) if 'path' in proj else DOC_DIR
        
        logger.info(f"\n[STEP 3] Парсинг файлов в '{project_dir.name}'...")
        
        # XML files для каждого проекта
        xml_files_results = _step1_xml_parse(project_dir)
        for r in xml_files_results:
            source_file = Path(r.get('file', '')).stem
            xml_results[source_file] = r
        
        # PDF files для каждого проекта
        pdf_files_results = _step2_pdf_parse(project_dir)
        for r in pdf_files_results:
            source_file = Path(r.get('file', '')).stem
            pdf_results[source_file] = r
    
    logger.info(f"\n[STEP 3] В итоге XML={len(xml_results)} PDF={len(pdf_results)} файлов")
    
    # Шаг 4: VLM обработка картинок (опционально)
    vlm_descriptions_map = {}
    if enable_vlm:
        vlm_results = _step3_vlm_process(pdf_results)
        for r in vlm_results:
            source_pdf_stem = Path(r.get('source_file', '')).stem
            vlm_descriptions_map[source_pdf_stem] = r
    
    # Шаг 5: Слияние контента (XML + PDF+VLM)
    merged_results = _step4_merge(xml_results, pdf_results, vlm_descriptions_map)

    # Шаг 6 Чанкинг merged документов
    chunks_result = _step5_chunking(merged_results)
    
    # Шаг 7: Векторизация (если enable_embedding=True)
    embedding_result = {}
    if enable_embedding:
        all_chunks = []
        for res in chunks_result.get('chunks', []):
            if isinstance(res, dict):
                all_chunks.append(res)
        
        embedded_result = _step6_embedding(all_chunks)
        embedding_result = embedded_result
        
    # Итог
    pipeline_summary = {
        "pipeline_started_at": scan_result.get("timestamp"),
        "total_projects_processed": len(classif_result),
        "total_xml_files": len(xml_results),
        "total_pdf_files": len(pdf_results),
        "vlm_enabled": enable_vlm,
        "embedding_enabled": enable_embedding,
        "merged_documents": len(merged_results),
        "total_chunks": sum(len(c.get('chunks', [])) for c in merged_results),
        "pipeline_completed_at": datetime.now(timezone.utc).isoformat(),
    }

    logger.info("=" * 80)
    logger.info("ETL PIPELINE COMPLETED")
    logger.info(f"Projects={len(classif_result)}, XML={len(xml_results)}, "
              f"PDF={len(pdf_results)}, Merged={len(merged_results)}, Chunks="
              f"{pipeline_summary['total_chunks']}")
    logger.info("=" * 80)

    return {
        **pipeline_summary,
        "chunked_results": chunks_result,
        "embedding_result": embedding_result,
    }


def _step0_scan(doc_dir: str = None) -> dict:
    """Шаг 1: Сканирование документов (inventory)."""
    from src.scanner import scan_documents
    
    path = Path(doc_dir) if doc_dir else DOC_DIR
    logger.info(f"ШАГ: СКАНИРОВАНИЕ {path}")
    
    result = scan_documents(path)
    
    print(f"[SCAN] Найдено проектов: {result.get('total_projects_processed')}")
    return result


def _step1_xml_parse(project_dir: Path) -> List[dict]:
    """Шаг 2A: Парсинг XML файлов из директории проекта."""
    from pathlib import Path as P
    
    xml_files = list(P(project_dir).rglob("*.xml"))
    
    if not xml_files:
        logger.info(f"Нет XML файлов в {project_dir}")
        return []

    from etl.xml_etl import parse_xml_file
    
    results = []
    for xml_file in sorted(xml_files):
        if xml_file.name.lower().endswith('.sig'):
            continue
        
        result = parse_xml_file(str(xml_file))
        results.append({'file': str(xml_file), 'result': result,
                        'project_dir': project_dir.name})
    
    logger.info(f"Шаг 2A (XML): {len(results)} файлов разобраны")
    return results


def _step2_pdf_parse(project_dir: Path) -> List[dict]:
    """Шаг 2Б: Парсинг PDF файлов из директории проекта."""
    from pathlib import Path as P
    
    pdf_files = list(P(project_dir).rglob("*.pdf"))
    
    if not pdf_files:
        logger.info(f"Нет PDF файлов в {project_dir}")
        return []

    from etl.pdf_etl import parse_all_pdfs_in_directory
    
    parsed = parse_all_pdfs_in_directory(str(project_dir))
    
    results = []
    for r in parsed:
        r['project_dir'] = project_dir.name
        results.append(r)
    
    logger.info(f"Шаг 2Б (PDF): {len(results)} файлов разобраны")
    return results


def _step3_vlm_process(pdf_results: List[dict]) -> List[dict]:
    """Шаг 3: VLM обработка извлеченных изображений из PDF."""
    # Экстракция всех путей к изображениям из pdf results
    images_to_describe = []
    
    for res in pdf_results:
        if isinstance(res, dict) and 'result' in res:
            pdf_result = res['result']
            if hasattr(pdf_result, 'get'):
                images = pdf_result.get('images', [])  # list of dicts with 'path'
                
                for img in images:
                    path = img.get('path')
                    
                    if Path(path).exists() and path:
                        images_to_describe.append({
                            "from_pdf": res.get('file'),
                            "path": path,
                        })
    
    if not images_to_describe:
        logger.warning("Нет изображений для VLM обработки")
        return []

    from etl.vlm_etl import process_images_from_pdf_results
    
    logger.info(f"VLM: обработка {len(images_to_describe)} изображений...")
    results = process_images_from_pdf_results(pdf_results)
    
    logger.info(f"Шаг 3 (VLM): обработано {len(results)} изображений")
    return results


def _step4_merge(
    xml_results: List[dict],
    pdf_results: List[dict],
    vlm_descriptions_map: dict,
) -> List[dict]:
    """Шаг 4: Слияние контента в единые документы (merged JSON)."""
    from etl.merge import merge_document_content
    
    merged_documents = []
    
    # Для каждого PDF ищем соответствующие XML файлы в той же директории
    processed_pdf_files = set()
    
    for pdf_res in pdf_results:
        source_file = Path(pdf_res.get('file', ''))
        if not source_file.exists():
            logger.warning(f"PDF не найден для слияния (проверьте путь): {source_file}")
            continue
        
        # Исключение .sig файлов
        if source_file.name.lower().endswith('.sig'):
            continue
        
        # Ищем соответствующие XML файлы в той же директории
        xml_files_in_dir = []
        for xml_res in xml_results:
            xml_path = Path(xml_res.get('file', ''))
            
            # Проверяем есть ли XML в одной папке или подпапках
            if source_file.parent in xml_path.parents or \
               str(source_file.parent).startswith(str(xml_path.parent)):
                xml_files_in_dir.append(xml_res)

        # Загружаем merged результат (существующий если есть)
        pdf_result_data = None
        
        if 'result' in pdf_res:
            pdf_result_data = pdf_res['result']
        else:
            logger.warning(f"PDF {pdf_res.get('file', '?')} — нет результата парсинга")
            continue
        
        metadata = {
            "project_dir": pdf_res.get('project_name'),
            "source_files": [str(source_file)],
            "fno_group_code": None,  # из классификатора
            "document_type": pdf_result_data.get('doc_type', 'pdf'),
        }

        merged = merge_document_content(
            pdf_result=pdf_result_data,
            xml_results=xml_files_in_dir,
            vlm_descriptions=[],  # placeholder — full VLM in next step
            metadata=metadata,
        )
        
        merged_documents.append({
            "source_pdf": str(source_file),
            "merged_content": merged,
        })
        
    logger.info(f"Шаг 4 (Merge): {len(merged_documents)} документов слито")
    return merged_documents


def _step5_chunking(merged_documents: List[dict]) -> List[dict]:
    """Шаг 5: Разбиение merged документов на чанки."""
    from etl.chunking import chunk_document, save_chunks
    
    all_chunks = []
    
    for doc_entry in merged_documents:
        merged_content = doc_entry.get('merged_content', {})
        
        chunks = chunk_document(merged_content)
        
        # Сохранение чанков в файл каждый документ отдельно
        from pathlib import Path as P
        
        output_dir = etl_config.ETL_OUTPUT_DIR / "chunks"
        pdf_name = doc_entry.get('source_pdf')
        
        result_doc = {
            "chunk_count": len(chunks),
            "chunks": chunks,
        }
        
        all_chunks.extend(chunks)
    
    # Общий результат сохранения (опциональный)
    chunk_result_path = None
    if etl_config.ETL_OUTPUT_DIR.exists():
        result_doc["output_path"] = str(etl_config.ETL_OUTPUT_DIR)
    
    logger.info(f"Шаг 5 (Chunking): {len(all_chunks)} чанков всего")
    
    return {"total": len(all_chunks), "chunks": all_chunks}


def _step6_embedding(chunks: List[dict]) -> dict:
    """Шаг 7: Векторизация чанков и сохранение в pgvector/Qdrant."""
    from etl.embedding import embed_chunks, save_to_qdrant
    
    if not chunks:
        return {"error": "no_chunks_for_embedding"}
    
    logger.info(f"Шаг 6: Векторизация {len(chunks)} чанков...")
    
    # Векторизация через BGE-M3 API (SGLang/Ollama)
    embedded_chunks = embed_chunks(
        chunks,
        api_url=OLLAMA_BASE_URL + "/embeddings",
        model_name="bge-m3:latest",
    )
    
    # Сохранение в Qdrant если подключён
    try_result = save_to_qdrant(embedded_chunks)
    
    return {
        "total_chunks_vectorized": len(embedded_chunks),
        "qdrant_upload": str(try_result),
    }
