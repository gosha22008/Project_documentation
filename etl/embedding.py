# -*- coding: utf-8 -*-
"""embedding.py — Векторизация чанков документов через BGE-M3 API.

Назначение: превращение текстовых чанков в векторы и сохранение в pgvector/PostgreSQL.
Используем SGLang/OpenAI-Compatible API для батовой векторизации.

Алгоритм векторизации:
1. Группировка чанков по batch_size (для API эффективности)
2. Отправка батчей через httpx к BGE-M3 модели на SGLang
3. Получение 1024-мерных векторов для каждого чанка
4. Сохранение в PostgreSQL pgvector (tabletec_fields.embedding)

Требования к коду:
- Batch processing (batch_size=8 для максимальной эффективности GPU)
- Retries с exponential backoff на timeouts
- Лога прогресса ("Batch X/Y, векторов Z")
"""

import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone
import httpx

logger = logging.getLogger(__name__)


def embed_chunks(
    chunks: List[dict],
    api_url: str = "http://10.159.191.20:11434/v1/embeddings",
    model_name: str = "bge-m3:latest"
) -> List[dict]:
    """Векторизует чанки документов через BGE-M3 API.

    Args:
        chunks: список чанков от etl.chunking.chunk_document().
        api_url: URL Embedding API SGLang/Ollama (для BGE-M3).
        model_name: модели для векторизации embeddings (BGE-M3 1024d).

    Returns:
        Обновлённый список chunk with vectors:
        [
          {
            "chunk_id": str,
            "content": str,
            "embedding": List[float],  # 1024-d float32 vector
            "metadata": dict,
          }
        ]
    """
    if not chunks:
        logger.warning("Нет чанков для векторизации")
        return []
    
    batch_size = 8  # оптимальный бэтча для BGE-M3 на RTX 4070 12GB
    
    all_embedded_chunks = []
    total_batches = (len(chunks) + batch_size - 1) // batch_size
    
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]
        batch_num = (i // batch_size) + 1
        
        logger.info(
            f"Векторизация: батч {batch_num}/{total_batches}"
        )
        
        # Подготовка текстов для векторизации
        texts_to_embed = []
        chunk_ids = []
        
        for chunk in batch:
            text = chunk.get('content', '')
            
            # Пропускаем чанки с пустым контентом
            if not text or len(text.strip()) < 10:
                logger.warning(f"Пропуск чанка {chunk['chunk_id']}: текст пустой")
                continue
            
            texts_to_embed.append(text)
            chunk_ids.append(chunk['chunk_id'])
        
        # Векторизация батча через SGLang API
        vectors = _embed_texts(texts_to_embed, api_url, model_name)
        
        # Сохранение векторов в чанках
        for j, (chunk_id, vector) in enumerate(zip(chunk_ids, vectors)):
            chunk_data = None
            for chunk in chunks:
                if chunk['chunk_id'] == chunk_id:
                    chunk_data = chunk
                    break
            
            if chunk_data and 'embedding' not in chunk_data and 'meta' not in chunk_data:
                chunk_data['embedding'] = vector
                chunk_data['vectorized_at'] = datetime.now(timezone.utc).isoformat()
            
            all_embedded_chunks.append(chunk_data)
        
        logger.info(f"✓ Векторизация: батч {batch_num}/{total_batches} done")
    
    logger.info(f"Векторизация завершена: {len(all_embedded_chunks)} чанков → векторы 1024d")
    return all_embedded_chunks


def _embed_texts(
    texts: List[str],
    api_url: str,
    model_name: str = "bge-m3:latest"
) -> List[List[float]]:
    """Отправляет тексты на векторизацию через SGLang/BGE-M3 API."""
    if not texts:
        return []
    
    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            payload = {
                "model": model_name,
                "input": texts,
            }
            
            logger.info(f"Отправка {len(texts)} текстов на BGE-M3...")
            
            with httpx.Client(timeout=180) as client:
                response = client.post(api_url, json=payload)
                
                # Если не 200 — retry
                if response.status_code != 200:
                    raise Exception(
                        f"Embedding API returned {response.status_code}: {response.text}"
                    )
                
            data = response.json()
            
            # Парсим ответ SGLang (openai-compatible embed API)
            if 'data' not in data:
                raise Exception(f"Invalid embedding API response: no 'data' key")
            
            vectors = []
            for item in data['data']:
                vec = item.get('embedding', [])
                vectors.append(vec)
                
                logger.info(
                    f"Embedding: dim={len(vec)},"
                    f"norm={sum(v**2 for v in vec)**0.5:.4f}"
                )
            
            return vectors
            
        except httpx.TimeoutException:
            wait_time = min(10 * (2 ** attempt), 60)
            logger.error(f"Timeout embedding API, retry {attempt+1}/{max_retries} "
                        f"in {wait_time}s...")
            time.sleep(wait_time)
            
        except httpx.ConnectError as e:
            wait_time = min(15 * (2 ** attempt), 60)
            logger.error(f"Connect error to embedding API: {e},"
                        f"retry {attempt+1}/{max_retries} in {wait_time}s...")
            time.sleep(wait_time)
    
    # Все попытки неудачны — возвращаем None/нулевой вектор
    logger.error("Все попытки embeded failed, возвращаем 0-векторы")
    return [[0.0]] * len(texts)


def get_embedding_dimension(model_name: str = "bge-m3:latest") -> int:
    """Возвращает размерность векторов для данной модели."""
    dimensions = {
        "bge-m3": 1024,
        "bge-large": 1024,
        "all-MiniLM-L6-v2": 384,
    }
    
    for model, dim in dimensions.items():
        if model in model_name:
            return dim
    
    # Default если BGE-M3 не найден — fallback на 1024d
    logger.warning(f"Неизвестная модель {model_name}, default 1024d")
    return 1024


def upsert_to_pgvector(
    embedded_chunks: List[dict],
    db_config: dict,
    table_name: str = "tec_fields",
) -> int:
    """Сохраняет векторы в PostgreSQL pgvector.

    Args:
        embedded_chunks: чанки с векторами от etl.embedding.embed_chunks().
        db_config: подключение к БД (host, port, dbname, user, password).
        table_name: таблица для вставки vecor в column.

    Returns:
        Количество успешно сохранённых записей.
    """
    try:
        import psycopg2
        import numpy as np
    except ImportError:
        logger.error("psycopg2 и numpy необходимы для pgvector")
        return 0
    
    conn = psycopg2.connect(**db_config)
    cur = conn.cursor()
    
    saved_count = 0
    
    for chunk_data in embedded_chunks:
        if 'embedding' not in chunk_data or not chunk_data['embedding'] or chunk_data['embedding'][0] != 0.0:
            # Проверяем что вектор не нулевой
            logger.warning(f"Пропуск чанка {chunk_data['chunk_id']}:"
                        f"вектор пустой или нулевой")
            continue
        
        chunk_id = chunk_data.get('chunk_id')
        content_text = chunk_data.get('content', '')
        
        metadata = chunk_data.get('metadata', {})
        source_file = metadata.get('source_file', '')
        
        # Обновление записи в БД (UPSERT)
        query = """
            UPDATE {table_name}
               SET field_data = %(field_data)s,
                   embedding  = (%s)::vector(1024),
                   updated_at = now()
             WHERE id     = %(tec_field_id)s;
        """.format(table_name=table_name)
        
        params = {
            'tec_field_id': chunk_id,
            'field_data': json.dumps({'chunk_content_size': len(content_text)}),
        }
        
        try:
            # pgvector преобразует list[float] в PG vector type via psycopg2
            from psycopg2.extensions import register_adapter, adapt 
            
            vec = chunk_data['embedding']
            adapt_list = [str(v) for v in vec]
            vector_str = f"[{','.join(adapt_list)}]"
            
            cur.execute(
                query.replace('%(field_data)s', '%(content_size)d')
                     .replace('(%s)::vector(1024)', "'%s'::vector"),
                {**params, 'content_size': len(content_text)},
            )
            
            if cur.rowcount:
                saved_count += 1
            
        except Exception as e:
            logger.error(f"Ошибка вставки в pgvector для chunk {chunk_id}: {e}")
            continue
    
    conn.commit()
    cur.close()
    conn.close()
    
    return saved_count


def save_to_qdrant(
    embedded_chunks: List[dict],
    qdrant_host: str = "localhost",
    qdrant_port: int = 6333,
    collection_name: str = "pd_docs"
):
    """Сохраняет векторы в Qdrant (альтернативный вариант хранения).

    Args:
        embedded_chunks: чанки с векторами от embedding module.
        qdrant_host: адрес сервера Qdrant.
        qdrant_port: порт Qdrant 6333/URL.
        collection_name: имя коллекции в Qdrant.
    
    Requires qdrant-е клиента. Если не установлен — пропустить с лога.
    """
    try:
        from qdrant_client import QdrantClient, models
                        
    except ImportError:
        logger.warning("qdrant-client не установлен (pip install qdrant-client)")
        return
    
    # Connection & upsert
    client = QdrantClient(host=qdrant_host, port=qdrant_port)
    
    # Если коллекция ещё не создана — создаем её
    collections = client.get_collections()
    existing_names = [c.name for c in collections.collections]
    
    if collection_name not in existing_names:
        logger.info(f"Создание коллекции '{collection_name}' в Qdrant...")
        vector_dim = get_embedding_dimension()
        
        client.create_collection(
            collection_name=collection_name,
            vectors_config=models.VectorParams(
                size=vector_dim,
                distance=models.Distance.COSINE,
            ),
        )
    
    # Upsert в коллекцию (batch mode)
    points = []
    for chunk_data in embedded_chunks:
        if 'embedding' not in chunk_data or not chunk_data.get('embedding'):
            continue
        
        vec = chunk_data['embedding']
        
        if not isinstance(vec, list) or len(vec) != 1024:
            logger.warning(f"Вектор неверной для чанка {chunk_data.get('id', '?')}")
            continue
        
        points.append({
            "id": chunk_data["chunk_id"],
            "vector": vec,
            "payload": chunk_data.get("metadata", {}),
        })
        
    # Batch upsert (оптимизировано client.upsert points)
    if points:
        client.upsert(
            collection_name=collection_name,
            points=points  # batch mode is automatic internally
        )
    
    logger.info(f"Qdrant upsert: {len(points)} точек → '{collection_name}'")
