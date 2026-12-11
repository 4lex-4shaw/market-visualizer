"""market-visualizer. Fetch real Massive (ex-Polygon) REST data for the universe. Append-only cache: an existing file is never overwritten.
 - 1-second aggregates for the session day  -> data/raw/sec/<T>.json.gz
 - 1-minute aggregates for the 20 prior sessions (baseline same-time-of-day vol) -> data/raw/min/<T>.json.gz
 - daily aggregates (prev close)  -> data/raw/day/<T>.json.gz
 - ticker details for tickers without shares in caps.csv -> data/raw/details/<T>.json
Key: MASSIVE_API_KEY from /home/box/secrets/massive.env (never printed)."""
import json, gzip, os, sys, time, pathlib, urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]
KEY = [l.split("=",1)[1].strip().strip('"') for l in open("/home/box/secrets/massive.env") if l.startswith("MASSIVE_API_KEY=")][0]
DAY = sys.argv[1] if len(sys.argv) > 1 else "2026-12-09"
MIN_FROM, MIN_TO = "2026-11-06", "2026-12-08"
def get(url):
    sep = "&" if "?" in url else "?"
    for a in range(6):
        try:
            with urllib.request.urlopen(url + sep + "apiKey=" + KEY, timeout=60) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504): time.sleep(2 ** a); continue
            return {"error": e.code}
        except Exception: time.sleep(2 ** a)
    return {"error": "retries"}
def aggs(t, mult, span, a, b):
    url = f"https://api.massive.com/v2/aggs/ticker/{urllib.parse.quote(t)}/range/{mult}/{span}/{a}/{b}?adjusted=true&sort=asc&limit=50000"
    out = []; st = None
    while url:
        j = get(url)
        if "error" in j: st = j["error"]; break
        out += j.get("results", []) or []
        url = j.get("next_url"); st = j.get("status")
    return out, st
def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".part"); 
    with gzip.open(tmp, "wt") as f: json.dump(obj, f)
    os.replace(tmp, p)
def one(t, root=None, day=None, min_from=None, min_to=None, kinds=("sec", "min", "day"), day_from="2026-11-01"):
    root = root or (R / "data/raw"); day = day or DAY; min_from = min_from or MIN_FROM; min_to = min_to or MIN_TO
    spec = {"sec": (1, "second", day, day), "min": (1, "minute", min_from, min_to), "day": (1, "day", day_from, day)}
    res = {}
    for kind in kinds:
        p = root / kind / f"{t}.json.gz"
        if p.exists(): res[kind] = "cached"; continue
        rows, st = aggs(t, *spec[kind])
        save(p, {"ticker": t, "status": st, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": rows})
        res[kind] = len(rows)
    return t, res
if __name__ == "__main__":
    u = pd.read_csv(R / "data/universe.csv")
    tick = u.ticker.tolist()
    with ThreadPoolExecutor(8) as ex:
        for i, (t, r) in enumerate(ex.map(one, tick)):
            if i % 50 == 0 or not all(v for v in r.values()): print(i, t, r, flush=True)
    for t in u[u.shares.isna()].ticker:
        p = R / "data/raw/details" / f"{t}.json"
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(get(f"https://api.massive.com/v3/reference/tickers/{urllib.parse.quote(t)}?date={DAY}")))
    print("done", flush=True)
