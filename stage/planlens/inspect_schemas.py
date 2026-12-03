import json
from planlens.tools import TOOL_SPECS, SHEET_TOOL_SPECS

want = ["open_document", "document_page_map", "read_document", "search_document",
        "find_quantities", "document_roles", "render_page_thumbnails", "render_page",
        "document_structure", "sheet_index", "check_cross_references",
        "find_like", "plan_grid", "measure", "plan_symbols", "annotate_document",
        "log_grid", "document_markups"]
for s in TOOL_SPECS + SHEET_TOOL_SPECS:
    if s["name"] not in want:
        continue
    sc = s.get("parameters", {})
    props = sc.get("properties", {})
    req = sc.get("required", [])
    print(f"== {s['name']} (required: {req})")
    for k, v in props.items():
        t = v.get("type")
        if isinstance(t, list):
            t = "|".join(x for x in t if x != "null")
        desc = (v.get("description") or "").replace("\n", " ")[:100]
        print(f"   {k}: {t}  # {desc}")
    print()
