import json, urllib.request, urllib.error
KEY = [l.split("=",1)[1].strip().strip('"') for l in open("/home/box/secrets/massive.env") if l.startswith("MASSIVE_API_KEY=")][0]
for path in ["/v3/quotes/AAPL?timestamp=2026-12-09&limit=2", "/v3/trades/AAPL?timestamp=2026-12-09&limit=2",
             "/v3/snapshot/options/AAPL?limit=2", "/v2/snapshot/locale/us/markets/stocks/tickers/AAPL",
             "/v2/aggs/ticker/O:AAPL270219C00280000/range/1/minute/2026-12-09/2026-12-09?limit=3",
             "/v2/aggs/ticker/I:SPX/range/1/second/2026-12-09/2026-12-09?limit=3"]:
    try:
        with urllib.request.urlopen("https://api.massive.com" + path + "&apiKey=" + KEY, timeout=30) as r: j = json.loads(r.read())
        s = json.dumps(j)[:300]
    except urllib.error.HTTPError as e: s = f"HTTP {e.code} {e.read()[:200]}"
    print(path.split("?")[0], "->", s)
