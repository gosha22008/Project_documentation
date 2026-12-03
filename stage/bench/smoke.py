import json, urllib.request, threading, time
B = 'http://127.0.0.1:8790'
_gt = json.load(urllib.request.urlopen(B + '/gt.json', timeout=10))
def gt_n(dk):
    return len([g for g in _gt if g['doc'] == dk])

def run_one(dk, src, timeout=150):
    """Один SSE-ридер на прогон (как браузер): события текущей пайплайна не потеряны."""
    got = {"r": None, "last": None, "pages": []}
    stop = threading.Event()
    def rd():
        try:
            r = urllib.request.urlopen(B + '/events', timeout=timeout)
        except Exception as e:
            got["r"] = {"error": str(e)}
            stop.set(); return
        for line in r:
            if not line.startswith(b'data:'):
                continue
            m = json.loads(line[5:])
            if m.get("doc") != dk or m.get("src") != src:
                continue
            if m.get("stage") == "result":
                got["r"] = m
            elif m.get("stage") == "error":
                got["r"] = m
            elif m.get("stage") == "page":
                got["pages"].append(m.get("page"))
            got["last"] = m
            if m.get("stage") in ("result", "error"):
                stop.set(); return
    t = threading.Thread(target=rd, daemon=True)
    t.start()
    time.sleep(0.3)  # дать SSE подключиться до запуска
    req = urllib.request.Request(B + '/run', data=json.dumps({"doc": dk, "src": src}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    urllib.request.urlopen(req, timeout=5)
    stop.wait(timeout)
    return got["r"], time.time() - t0, got["pages"]

print(f"{'doc':9}{'src':4}{'wall':>7}{'scand':>7}{'tep':>5}{'gt':>7}{'P':>7}{'R':>7}  extra")
for dk in ('pz', 'pzu', 'schema'):
    for src in ('A', 'B'):
        r, wall, pages = run_one(dk, src)
        if r is None:
            print(f"{dk:9}{src:4}{'?':>7}  TIMEOUT (last page {pages[-1] if pages else '?'})")
            continue
        if 'error' in r or 'exception' in r:
            print(f"{dk:9}{src:4}{wall:>6.1f}s  ERR {str(r.get('error') or r.get('msg'))[:60]}")
            continue
        extra = ''
        if src == 'B':
            dg = (r.get('extra') or {}).get('drawing_geometry_p15')
            extra = f"  dg_p15={dg}" if dg else '  (fq=0: рус. ёд. не в планлens-каталоге)'
        print(f"{dk:9}{src:4}{wall:>6.1f}s {len(pages):>7} {r['n_tep']:>5}{r['gt_hits']:>4}/"
              f"{gt_n(dk):<3} {r['precision']:>7.3f}{r['recall']:>7.3f}{extra}")
