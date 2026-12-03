import json
from pathlib import Path

ROOT = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация")
PROJ = ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
OUT = ROOT / "stage" / "planlens" / "out"

from planlens.tools import ReviewToolkit

kit = ReviewToolkit(max_chars=120000, output_dir=str(OUT),
                    sheet_tools=True, drawing_tools=True)

H_ARCH = kit.call("open_document", {"source": str(PROJ / "Раздел 3 _Объемно-планировочные и архитектурные решения_" / "3-1_77-314-25-П-АР.pdf")})["handle"]
H_REP = kit.call("open_document", {"source": str(PROJ / "Раздел 1 _Пояснительная записка_" / "1-1_77-314-25-П-СП.pdf")})["handle"]

def run(tag, tool, args, save_raw=True):
    print(f"\n##### {tag}: {tool}")
    r = kit.call(tool, args)
    d = OUT / f"demo_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    if save_raw:
        (d / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    txt = json.dumps(r, ensure_ascii=False)
    print(f"[{len(txt)} chars]")
    print(txt[:1500])
    return r

si = run("arch_sheet_index", "sheet_index", {"handle": H_ARCH})
cx = run("arch_crossrefs", "check_cross_references", {"handle": H_ARCH})
sm = run("arch_schedules", "check_schedule_marks", {"handle": H_ARCH})
rq = run("rep_quantities", "find_quantities", {"handle": H_REP})
ro = run("rep_roles", "document_roles", {"handle": H_REP, "ledger": True})
st = run("rep_structure", "document_structure", {"handle": H_REP})
