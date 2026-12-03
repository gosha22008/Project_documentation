import json
from pathlib import Path

ROOT = Path(r"C:\Users\egoshinyd\Desktop\Проектаня документация")
PROJ = ROOT / "Documents" / "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
OUT = ROOT / "stage" / "planlens" / "out"

from planlens.tools import ReviewToolkit

kit = ReviewToolkit(max_chars=120000, output_dir=str(OUT),
                    sheet_tools=True, drawing_tools=True)

R13 = PROJ / "Раздел 1 _Пояснительная записка_" / "1-3_77-314-25-П-ИРД.pdf"
RPSO = PROJ / "Нераспознанные документы по заявлению РНС" / "20_Отчёт_РПСО_2026-07-01.pdf"

def open_(name, path):
    r = kit.call("open_document", {"source": str(path)})
    print(f"\n########## {name} ({path.name}): {r.get('n_pages')}p, by_kind={r.get('pages_by_kind')}, to_view={r.get('pages_to_view')}")
    (OUT / f"open_{name}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r["handle"]

h13 = open_("r13", R13)
hrp = open_("rpsso", RPSO)

def run(tag, tool, args):
    print(f"\n##### {tag}: {tool}")
    r = kit.call(tool, args)
    d = OUT / f"demo_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    txt = json.dumps(r, ensure_ascii=False)
    print(f"[{len(txt)} chars]")
    print(txt[:1200])
    return r

run("r13_quantities", "find_quantities", {"handle": h13})
run("r13_search_eta", "search_document", {"handle": h13, "pattern": "этаж"})
run("r13_read_p0", "read_document", {"handle": h13, "pages": 0})
run("rpsso_roles", "document_roles", {"handle": hrp, "ledger": True})
run("rpsso_search_skv", "search_document", {"handle": hrp, "pattern": "скважин", "max_hits": 8})
