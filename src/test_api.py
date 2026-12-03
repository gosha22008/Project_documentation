# -*- coding: utf-8 -*-
"""Test API connection to model server."""
import httpx
import json
import sys

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8') if hasattr(sys.stdout, 'reconfigure') else None

API = "http://10.159.191.20:11434"

print("=" * 60)
print("TESTING API CONNECTION")
print("=" * 60)

# Test 1: List models via /api/tags
try:
    res = httpx.get(f"{API}/api/tags", timeout=15)
    print(f"\n1. Tags API status: {res.status_code}")
    if res.status_code == 200:
        data = res.json()
        models = data.get("models", [])
        print(f"   Models available: {len(models)}")
        for m in models:
            print(f"   - {m['name']} (~{round(m.get('size', 0) / 1e9, 1)} GB)")
except Exception as e:
    print(f"\n1. Tags API FAILED: {e}")

# Test 2: Chat with qwen3.6:35b
try:
    res = httpx.post(
        f"{API}/v1/chat/completions",
        json={
            "model": "qwen3.6:35b",
            "messages": [
                {"role": "user", "content": "Привет. Отвечай кратко по-русски. Ты готов к работе?"}
            ],
            "temperature": 0.1,
            "max_tokens": 50
        },
        timeout=30
    )
    print(f"\n2. Chat API status: {res.status_code}")
    if res.status_code == 200:
        out = res.json()["choices"][0]["message"]["content"]
        print(f"   Response: {out.strip()}")
    else:
        print(f"   Error: {res.text[:300]}")
except Exception as e:
    print(f"\n2. Chat API FAILED: {e}")

# Test 3: Embeddings with bge-m3
try:
    res = httpx.post(
        f"{API}/v1/embeddings",
        json={
            "model": "bge-m3",
            "input": "Проектная документация"
        },
        timeout=20
    )
    print(f"\n3. Embedding API status: {res.status_code}")
    if res.status_code == 200:
        emb_data = res.json()
        vec = emb_data.get("data", [{}])[0].get("embedding", [])
        print(f"   embedding size: {len(vec)}")
        if len(vec) > 1:
            print(f"   sample: [{vec[0]:.4f}, {vec[1]:.4f}, {vec[2]:.4f}, {vec[3]:.4f}...]")
    else:
        print(f"   Error: {res.text[:300]}")
except Exception as e:
    print(f"\n3. Embedding API FAILED: {e}")

# Test 4: GigaChat model
try:
    res = httpx.post(
        f"{API}/v1/chat/completions",
        json={
            "model": "hf.co/ai-sage/GigaChat3.1-10B-A1.8B-GGUF:Q4_K_M",
            "messages": [
                {"role": "user", "content": "Какая модель? Отвечай по делу."}
            ],
            "temperature": 0.1,
            "max_tokens": 50
        },
        timeout=30
    )
    print(f"\n4. GigaChat model status: {res.status_code}")
    if res.status_code == 200:
        out = res.json()["choices"][0]["message"]["content"]
        print(f"   Response: {out.strip()}")
    else:
        print(f"   Error: {res.text[:300]}")
except Exception as e:
    print(f"\n4. GigaChat FAILED: {e}")

# Test 5: Classification models
for model_name in ["gk-npa-review:14b-v2", "gk-function-review:14b-v1"]:
    try:
        res = httpx.post(
            f"{API}/v1/chat/completions",
            json={
                "model": model_name,
                "messages": [
                    {"role": "user", "content": "test"}
                ],
                "temperature": 0.1,
                "max_tokens": 5
            },
            timeout=15
        )
        print(f"\n5. Model '{model_name}' status: {res.status_code}")
    except Exception as e:
        print(f"\n5. Model '{model_name}' FAILED: {e}")

print("\n" + "=" * 60)
print("TESTS COMPLETE")
print("=" * 60)
