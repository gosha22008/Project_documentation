import json
from pathlib import Path
from collections import Counter

ROOT = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация")
PROJ = ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
OUT = ROOT / "stage" / "planlens" / "out"
OUT.mkdir(parents=True, exist_ok=True)

files = []
for p in sorted(PROJ.rglob("*")):
    if p.is_file():
        files.append({"rel": p.relative_to(PROJ).as_posix(), "ext": p.suffix.lower(),
                      "size_kb": p.stat().st_size // 1024})

exts = Counter(f["ext"] for f in files)
out = {"project": PROJ.name, "total_files": len(files), "by_ext": dict(exts),
       "files": files}
(OUT / "inventory.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
print(out["total_files"], dict(exts))
print("--- PDFs ---")
for f in files:
    if f["ext"] == ".pdf":
        print(f["size_kb"], "KB", f["rel"])
