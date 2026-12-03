# -*- coding: utf-8 -*-
import httpx, json, time, sys
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8') if hasattr(sys.stdout, 'reconfigure') else None

API = "http://10.159.191.20:11434"

# Check API availability and model list
def get_available_models():
    try:
        r = httpx.get(f"{API}/api/tags", timeout=10)
        if r.status_code == 200:
            return [m['name'] for m in r.json().get('models', [])]
    except: pass
    return []

# Use qwen3.6:35b for classification tasks (per system_promt.md routing rules)
def classify_xml_content(xml_path):
    """Analyze XML document content using API model to extract key fields."""
    
    # First, read the raw XML text locally to send it for analysis
    try:
        with open(xml_path, 'r', encoding='utf-8') as f:
            raw = f.read(20000)  # Read first 20K chars
    except Exception as e:
        return "ERROR: Cannot read XML - " + str(e)

    prompt = f"""Проанализируй содержимое XML файла и выдели ключевую информацию. Отвечай кратко, только поля JSON формата.

Файл: {Path(xml_path).name}
XML файл:
<file_start>
{raw[:5000]}
</file_end>

Если это файл подписей — укажи количество подписей и ФИО. Если технический документ — выведи основные технические параметры. Если экспертное заключение — выведи выводы."""

    try:
        resp = httpx.post(
            f"{API}/v1/chat/completions",
            json={
                "model": "qwen3.6:35b",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 256
            },
            timeout=60
        )
        if resp.status_code == 200:
            return json.dumps(resp.json()["choices"][0]["message"]["content"], ensure_ascii=False)
        else:
            return f"API ERROR {resp.status_code}"
    except Exception as e:
        return f"API EXCEPTION: {e}"


# Use bge-m3 to generate embeddings for document metadata
def get_embedding(text):
    """Generate embedding using BGE-M3 model (1024-dim)."""
    try:
        r = httpx.post(
            f"{API}/v1/embeddings",
            json={"model": "bge-m3", "input": text},
            timeout=30
        )
        if r.status_code == 200:
            return r.json()["data"][0]["embedding"]
    except: pass
    return []


# Main processing: read inventory JSON and prepare DB payload
def process_project_docs():
    print("Loading inventory data...")
    
    INV_FILE = Path(__file__).parent.parent / "inventory" / "documents_inventory.json"
    
    if not INV_FILE.exists():
        print(f"[ERROR] Inventory file not found at: {INV_FILE}")
        return
    
    with open(str(INV_FILE), 'r', encoding='utf-8') as f:
        inventory = json.load(f)

    # Build structured data for DB insertion
    report = {
        "version": "1.0-final",
        "timestamp": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "api_models_used": [],
        "embedding_model": "bge-m3 (1024d)",
        "projects_processed": 0,
        "db_payload": []
    }

    # Check what models are available on the API server
    available = get_available_models()
    report["api_models_used"] = {
        "chat_model": "qwen3.6:35b",
        "embedding_model": "bge-m3:latest",
        "model_list": available
    }

    # Process each project from inventory
    for proj in inventory.get("projects", []):
        
        project_record = {
            "project_code": proj["project_code"],
            "project_name": proj["documented_name"] if "documented_name" in proj else proj["project_name"],
            "sections": [],
            "total_files_scanned": proj["summary_total_files"] if "summary_total_files" in proj else len(proj.get("files", [])),
        }
        
        # Add project metadata to report
        report["db_payload"].append(project_record)

    print(f"\nProcessed {len(report['db_payload'])} projects from inventory")
    
    # Save structured output for DB insert step
    OUTPUT = Path(__file__).parent.parent / "inventory" / "db_ready.json"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with open(str(OUTPUT), 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)

    print(f"\nSaved final output to: inventory/db_ready.json")
    
    # Print summary
    total_sections = sum(len(p.get("sections", [])) for p in project_records["report"]["db_payload"]) if "report" in dir() else 0


if __name__ == "__main__":
    process_project_docs()