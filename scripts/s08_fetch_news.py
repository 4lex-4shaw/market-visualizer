"""market-visualizer: Benzinga news headlines from Alex's Massive "Benzinga News" add-on (GET https://api.massive.com/benzinga/v2/news).
Only headline fields are kept (benzinga_id, published, title, tickers, channels); bodies and images are not fetched.
Cache (never committed, licensed): data/raw/benzinga/<YYYY-MM-DD>.jsonl.gz, one file per UTC publication date. A finished
day is written once and never rewritten; today's file is replaced on each run (it is partial until the day ends).
Alex's archive of the full records is D:/massive-benzinga/<year>/<year>-<month>.jsonl.gz (same endpoint, through 2026-12-07).
Usage: python scripts/s08_fetch_news.py 2026-10-01 [2026-12-11]      key: MASSIVE_API_KEY from MASSIVE_ENV or /home/box/secrets/massive.env (never printed)"""
import sys, os, gzip, json, time, datetime as dt, pathlib, urllib.request, urllib.parse, urllib.error
R = pathlib.Path(__file__).resolve().parents[1]; OUT = R / "data/raw/benzinga"
BASE = "https://api.massive.com/benzinga/v2/news"; FIELDS = "benzinga_id,published,title,tickers,channels"

def key():
    p = os.environ.get("MASSIVE_ENV", "/home/box/secrets/massive.env")
    return [l.split("=", 1)[1].strip().strip('"') for l in open(p) if l.startswith("MASSIVE_API_KEY=")][0]

def get(url, k):
    for i in range(8):
        try:
            u = url if "apiKey=" in url else url + ("&" if "?" in url else "?") + "apiKey=" + k
            return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "market-visualizer/1"}), timeout=60).read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504): time.sleep(min(60, 2 ** i)); continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError): time.sleep(min(60, 2 ** i))
    raise RuntimeError("retries exhausted")

def fetch_range(a, b, k):
    """Stories with a <= published < b (ISO timestamps), oldest first."""
    q = urllib.parse.urlencode({"published.gte": a, "published.lt": b, "sort": "published.asc", "limit": 50000, "fields": FIELDS})
    url = BASE + "?" + q; rows = []
    while url:
        j = get(url, k); rows += j.get("results") or []; url = j.get("next_url")
    return rows

def fetch_day(day, k):
    p = OUT / f"{day}.jsonl.gz"; today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    if p.exists() and day < today: return p, 0
    d0 = dt.date.fromisoformat(day); d1 = d0 + dt.timedelta(days=1)
    rows = fetch_range(day + "T00:00:00Z", d1.isoformat() + "T00:00:00Z", k)
    OUT.mkdir(parents=True, exist_ok=True); tmp = p.with_suffix(".part")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        for r in rows: f.write(json.dumps(r, separators=(",", ":")) + "\n")
    tmp.replace(p); return p, len(rows)

def load_stories(day_from, day_to):
    """All cached stories with day_from <= UTC date <= day_to as dicts with ts (ms since epoch), id, title, tickers."""
    out = []; d = dt.date.fromisoformat(day_from); e = dt.date.fromisoformat(day_to)
    while d <= e:
        p = OUT / f"{d.isoformat()}.jsonl.gz"
        if p.exists():
            for l in gzip.open(p, "rt", encoding="utf-8"):
                r = json.loads(l); r["ts"] = int(dt.datetime.strptime(r["published"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp() * 1000); out.append(r)
        d += dt.timedelta(days=1)
    return out

MAX_TICKERS = 5   # a story counts for a ticker only if Benzinga tags at most this many tickers on it

def to_item(s, ix, max_tickers=MAX_TICKERS):
    """[published ms, benzinga id, title, [universe column indices of the tagged tickers]] or None when the story does not qualify."""
    idx = sorted({ix[t] for t in s["tickers"] if t in ix})
    if idx and len(s["tickers"]) <= max_tickers:
        return [s["ts"], s["benzinga_id"], s["title"], idx]

def news_items(tickers, first_ms, last_ms, max_tickers=MAX_TICKERS):
    """Cached Benzinga headlines in [first_ms, last_ms] that mention a universe ticker and tag at most max_tickers tickers."""
    ix = {t: i for i, t in enumerate(tickers)}; f = dt.datetime.fromtimestamp(first_ms / 1000, dt.timezone.utc); l = dt.datetime.fromtimestamp(last_ms / 1000, dt.timezone.utc)
    out = []
    for s in load_stories(f.strftime("%Y-%m-%d"), l.strftime("%Y-%m-%d")):
        if first_ms <= s["ts"] <= last_ms:
            it = to_item(s, ix, max_tickers)
            if it: out.append(it)
    return out

if __name__ == "__main__":
    a = sys.argv[1]; b = sys.argv[2] if len(sys.argv) > 2 else dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    k = key(); d = dt.date.fromisoformat(a); e = dt.date.fromisoformat(b)
    while d <= e:
        p, n = fetch_day(d.isoformat(), k); print(d, "cached" if n == 0 else f"{n} stories", flush=True); d += dt.timedelta(days=1)
