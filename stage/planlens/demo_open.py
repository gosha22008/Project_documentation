import json, sys
from pathlib import Path

ROOT = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация")
PROJ = ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"

from planlens.tools import ReviewToolkit

OUT = ROOT / "stage" / "planlens" / "out"
OUT.mkdir(parents=True, exist_ok=True)

targets = {
    "report": PROJ / "Раздел 1 _Пояснительная записка_" / "1-1_77-314-25-П-СП.pdf",
    "arch": PROJ / "Раздел 3 _Объемно-планировочные и архитектурные решения_" / "3-1_77-314-25-П-АР.pdf",
}

kit = ReviewToolkit(max_chars=60000, output_dir=str(OUT),
                    sheet_tools=True, drawing_tools=True)

report = {}
for name, path in targets.items():
    print(f"\n########## {name}: {path.name}")
    r = kit.call("open_document", {"source": str(path)})
    handle = r.get("handle")
    print("handle:", handle)
    (OUT / f"demo_open_{name}.json").write_text(
        json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    # print compact summary
    keys = {k: (v if isinstance(v, (int, float, str, bool)) else
                (len(v) if isinstance(v, (list, dict)) else type(v).__name__))
            for k, v in (r or {}).items()}
    print("keys:", keys)
    report[name] = {"path": path.as_posix(), "handle_summary": keys}

(OUT / "demo_handles.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print("\nsaved to", OUT)
