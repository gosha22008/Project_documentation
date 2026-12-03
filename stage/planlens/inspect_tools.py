import planlens.tools as plt
specs = plt.TOOL_SPECS
print("SHEETS:", len(plt.SHEET_TOOL_SPECS), "DRAWING:", len(plt.DRAWING_TOOL_SPECS))
for s in specs:
    name = s.get("name", s.get("function", {}).get("name"))
    desc = (s.get("description") or s.get("function", {}).get("description") or "").replace("\n", " ")
    print(f"- {name}: {desc[:160]}")
