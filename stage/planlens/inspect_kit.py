import inspect
from planlens.tools.toolkit import ReviewToolkit
members = inspect.getmembers(ReviewToolkit, predicate=inspect.isfunction)
print("=== REVIEWTOOLKIT METHODS ===")
for name, fn in members:
    if name.startswith('_') and name not in ('__init__',):
        continue
    try:
        sig = str(inspect.signature(fn))
    except Exception:
        sig = "..."
    doc = (fn.__doc__ or "").strip().splitlines()
    first = doc[0] if doc else ""
    print(f"  {name}{sig}  :: {first[:90]}")

print()
print("=== TOOL_NAME HANDLERS in call_json ===")
src = inspect.getsource(ReviewToolkit.call_json)
import re
for m in re.findall(r'("(\w+)")\s*:', src):
    pass
print(src[:4000])
