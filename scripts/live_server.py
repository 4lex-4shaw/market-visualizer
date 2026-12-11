"""market-visualizer live server. Runs the same metric engine as the replay builder (engine.py) on a stream of
1-second bars and pushes a snapshot of every stock to the browser every 5 seconds over a WebSocket.

Sources
  --source massive-delayed  Massive WebSocket per-second aggregates (A.*) at wss://delayed.massive.com/stocks.
                            Alex's Massive plan includes this 15-minute-delayed feed; the real-time socket answers
                            "You don't have access real-time data". Before streaming, today's session so far is
                            back-filled from Massive REST 1-second aggregates so the engine and the browser start warm.
  --source massive-realtime wss://socket.massive.com/stocks (needs a real-time plan).
  --source tiingo-iex       Tiingo IEX real-time feed (token /workspace/.secrets/tiingo_token.txt or TIINGO_TOKEN).
                            Real time, but IEX only (a few percent of consolidated volume). Default thresholdLevel 6
                            (last price), which Alex's Tiingo plan allows; TIINGO_THRESHOLD=5 (full top of book, mids)
                            is refused by that plan. The engine is warmed with the
                            Massive delayed back-fill and the 15-minute gap is skipped in one step.
  --source replay           Re-streams a recorded day's 1-second bars from data/raw/sec at --speed x real time.
Dollar volume: volume x VWAP of each 1 s bar, summed per stock per 5 s frame (dv).
Benzinga news: cached headlines for the history window are sent at init and a poller asks Massive's /benzinga/v2/news for new stories every 10 s (needs the Benzinga News add-on). The Tiingo IEX
last-price feed carries no volume, so turnover there covers only the Massive back-fill.
Options: no real-time options source is wired, so the latest OPRA-derived snapshot in data/derived/options_<day>.npz is
sent with its age in seconds.
Usage: python scripts/live_server.py --source massive-delayed [--tickers AAPL,MSFT] [--port 8765]
Key: MASSIVE_API_KEY from MASSIVE_ENV or /home/box/secrets/massive.env (never printed or sent)."""
import argparse, asyncio, base64, collections, datetime as dt, glob, gzip, json, os, pathlib, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, websockets
R = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R / "scripts"))
from engine import Engine, STEPS_PER_DAY
import s03_baseline as B
ET = "America/New_York"

def key():
    p = os.environ.get("MASSIVE_ENV", "/home/box/secrets/massive.env")
    return [l.split("=", 1)[1].strip().strip('"') for l in open(p) if l.startswith("MASSIVE_API_KEY=")][0]

def r4(a, nd=5):
    return [None if not np.isfinite(x) else float(f"{x:.{nd}g}") for x in np.asarray(a, float)]

class Hub:
    def __init__(self, u, day, base, delayed):
        self.u, self.day, self.delayed = u, day, delayed
        self.N = len(u); self.tick = u.ticker.tolist(); self.ix = {t: i for i, t in enumerate(self.tick)}
        self.open_ms = int(pd.Timestamp(day + " 09:30", tz=ET).value // 10**6)
        groups = sorted(u.industry_group.unique()); gmap = {g: k for k, g in enumerate(groups)}
        self.g = u.industry_group.map(gmap).values
        self.subs = sorted(u.sub_industry.unique()); self.sub_of = u.sub_industry.map({x: k for k, x in enumerate(self.subs)}).values
        sh = u.shares.values.astype(float)
        self.sh = np.where(np.isfinite(sh), sh, np.nan)
        self.prev = base["prev_close"]; w = self.sh * self.prev; w = np.where(np.isfinite(w), w, np.nanmedian(w))
        self.capw = np.where(np.isfinite(self.sh * self.prev), self.sh * self.prev, 0)
        self.eng = Engine(self.g, w, base["base_var5"], B.seed_corr(base["r1"], self.g, w))
        self.bars = [collections.deque(maxlen=900) for _ in range(self.N)]   # (start_ms, close)
        self.spy = collections.deque(maxlen=900); self.spy_prev = base.get("spy_prev", np.nan)
        self.next_grid = self.open_ms + 5000; self.latest = 0; self.frames = []; self.clients = set()
        self.opt = load_options(self.tick, base["rv20"])
        models = {}
        mf = R / "data/derived/drive_models.json"
        if mf.exists():
            for f in json.loads(mf.read_text()):
                t = f["name"].split(" ")[0]
                if t not in models or f["modified"] > models[t]["modified"]: models[t] = f
        alias = {"GOOG": "GOOGL", "FOX": "FOXA", "NWS": "NWSA"}
        self.meta = dict(project="market-visualizer", kind="live", day=day, open_ms=self.open_ms, step_ms=5000, T=STEPS_PER_DAY, N=self.N,
            tickers=self.tick, names=u.name.tolist(), sector=u.sector.tolist(), subs=self.subs, sub=[int(x) for x in self.sub_of],
            dv_source="Massive 1 s bars: volume x bar VWAP, summed per GICS sub-industry (Wikipedia S&P 500 table)", group=self.g.tolist(), groups=groups,
            group_codes=[int(u[u.industry_group == x].ig_code.iloc[0]) for x in groups], shares=r4(self.sh, 8), prev_close=r4(self.prev, 8),
            rv20=r4(base["rv20"]), spy_prev=float(self.spy_prev), delayed=delayed,
            model_links=[(models.get(t) or models.get(alias.get(t, "")) or {}).get("link") for t in self.tick],
            options=None if self.opt is None else dict(day=self.opt["day"], note="last OPRA-derived snapshot, not live"))

    def on_bar(self, sym, s, c, dv=0.0):
        if sym == "SPY": self.spy.append((s, c))
        i = self.ix.get(sym)
        if i is not None: self.bars[i].append((s, c, dv))
        self.latest = max(self.latest, s + 1000)

    def price_at(self, dq, grid):
        p = np.nan
        for b in reversed(dq):
            if b[0] + 1000 <= grid: p = b[1]; break
        return p

    def dv_in(self, dq, grid):   # dollar volume of 1 s bars that started inside the 5 s bucket ending at grid
        tot = 0.0
        for b in reversed(dq):
            if b[0] < grid - 5000: break
            if b[0] < grid: tot += b[2]
        return tot

    def step_until(self, upto):
        out = []
        while self.next_grid <= min(upto, self.open_ms + STEPS_PER_DAY * 5000):
            grid = self.next_grid
            P = np.array([self.price_at(d, grid) for d in self.bars])
            k = (grid - self.open_ms) // 5000 - 1
            res = self.eng.step(P, int(k * 5 // 60))
            pf = res["price"]
            dv = np.array([self.dv_in(d, grid) for d in self.bars])
            dayret = np.where(np.isfinite(pf / self.prev), pf / self.prev - 1, 0)
            idx = float((dayret * self.capw).sum() / self.capw.sum())
            fr = dict(type="frame", k=int(k), t=int(grid), price=r4(pf, 7), tick=r4(res["tick"], 3), relvol=r4(res["relvol"], 3), vol=r4(res["vol"], 3),
                      vov=r4(res["vov"], 3), corr=r4(res["corr"], 3), idx_ret=idx, spy=self.price_at(self.spy, grid), dv=[int(x) for x in dv])
            if not np.isfinite(fr["spy"]): fr["spy"] = None
            if self.opt is not None:
                fr["opt"] = dict(age=(grid - self.opt["t_ms"]) / 1000, **{k2: self.opt[k2] for k2 in ("iv60", "iv30", "skew", "term", "ivrv")})
            self.frames.append(fr); out.append(fr); self.next_grid += 5000
        return out

def load_options(tick, rv20):
    fs = sorted(glob.glob(str(R / "data/derived/options_*.npz")))
    if not fs: return None
    o = np.load(fs[-1], allow_pickle=True); day = fs[-1].split("_")[-1][:10]
    pos = {t: j for j, t in enumerate(o["tickers"])}
    def last(f):
        a = o[f]; out = np.full(len(tick), np.nan)
        for i, t in enumerate(tick):
            j = pos.get(t)
            if j is None: continue
            col = a[:, j]; ok = np.where(np.isfinite(col))[0]
            if len(ok): out[i] = col[ok[-1]]
        return out
    d = {f: last(f) for f in ("iv60", "iv30", "skew", "term")}
    d["ivrv"] = d["iv60"] / rv20
    t_ms = int(pd.Timestamp(day + " 09:30", tz=ET).value // 10**6 + (int(o["minutes"][-1]) + 1) * 60000)
    return dict(day=day, t_ms=t_ms, **{k: r4(v, 4) for k, v in d.items()})

def prepare(day, tickers, backfill):
    import s02_fetch_massive as F
    root = R / "data/raw/live" / day
    d0 = pd.Timestamp(day)
    mf, mt = str((d0 - pd.Timedelta(days=36)).date()), str((d0 - pd.Timedelta(days=1)).date())
    jobs = list(tickers) + ["SPY"]
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda t: F.one(t, root=root, day=mt, min_from=mf, min_to=mt, kinds=("min", "day"), day_from=str((d0 - pd.Timedelta(days=45)).date())), jobs))
    sec = {}
    if backfill:
        stamp = time.strftime("%H%M%S"); bf = root / f"sec_backfill_{stamp}"
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda t: F.one(t, root=bf, day=day, kinds=("sec",)), jobs))
        for t in jobs:
            p = bf / "sec" / f"{t}.json.gz"
            if p.exists(): sec[t] = json.load(gzip.open(p))["results"]
    B.RAW = root
    return sec

async def run(args):
    u = pd.read_csv(R / "data/universe.csv")
    if args.tickers: u = u[u.ticker.isin(args.tickers.split(","))].reset_index(drop=True)
    day = args.day or dt.datetime.now(dt.timezone.utc).astimezone(pd.Timestamp.now(tz=ET).tz).strftime("%Y-%m-%d")
    if args.source == "replay":
        B.RAW = R / "data/raw"; sec = {}
        for t in list(u.ticker) + ["SPY"]:
            p = R / "data/raw/sec" / f"{t}.json.gz"
            if p.exists(): sec[t] = json.load(gzip.open(p))["results"]
    else:
        print("fetching baseline and back-fill from Massive REST ...", flush=True)
        sec = prepare(day, u.ticker.tolist(), backfill=True)
    have = [t for t in u.ticker if (B.RAW / "min" / f"{t}.json.gz").exists()]
    u = u[u.ticker.isin(have)].reset_index(drop=True)
    base = B.build(u, day)
    sp = B.load("day", "SPY")
    if len(sp):
        sp["d"] = pd.to_datetime(sp.t, unit="ms"); base["spy_prev"] = float(sp[sp.d < pd.Timestamp(day)].c.iloc[-1])
    hub = Hub(u, day, base, delayed=(args.source == "massive-delayed"))
    hub.hist_b64 = None; hub.hist_dv_b64 = None
    hub.news = []; hub.news_ids = set(); hub.news_t = 0; hub.news_polled = None
    try:
        import s08_fetch_news as NW
        first_day = (pd.Timestamp(day) - pd.Timedelta(days=45)).strftime("%Y-%m-%d"); k = key()
        for dd in pd.date_range(first_day, pd.Timestamp(day)): NW.fetch_day(dd.strftime("%Y-%m-%d"), k)   # cached days are skipped; today is refreshed
        lo = int((pd.Timestamp(day + " 09:30", tz=ET) - pd.Timedelta(days=45)).value // 10**6); hi = int((pd.Timestamp(day + " 16:00", tz=ET)).value // 10**6)
        hub.news = NW.news_items(hub.tick, lo, hi); hub.news_ids = {n[1] for n in hub.news}; hub.news_t = max([n[0] for n in hub.news] or [0])
        hub.meta["news_max_tickers"] = NW.MAX_TICKERS; print("benzinga stories loaded", len(hub.news), flush=True)
    except Exception as ex:
        print("no news:", repr(ex)[:200], flush=True)
    try:
        import s07_build_history as H
        from s06_fetch_history import sessions
        prior = [d for d in sessions("2026-01-01", day) if d < day and (H.OUT / f"{d}.npz").exists()][-28:]
        if prior:
            hp, sess = H.load_hist(prior, hub.tick); sp, _ = H.load_hist(prior, ["SPY"])
            hub.hist_b64 = base64.b64encode(hp.astype(np.float32).tobytes()).decode()
            hub.meta["hist"] = dict(sessions=sess, step_s=60, source="Massive REST 1-second aggregates, 1-minute closes")
            for d in prior: H.build_dv(d, hub.tick + ["SPY"])
            hub.hist_dv_b64 = base64.b64encode(H.q_dv(H.load_hist_dv(prior, hub.tick)).tobytes()).decode(); hub.meta["dv_lnmax"] = H.LNMAX
            print("history sessions", prior[0], "..", prior[-1], flush=True)
    except Exception as ex:
        print("no history:", repr(ex)[:200], flush=True)
    hub.meta["source"] = args.source
    print(f"universe {hub.N} stocks, baseline days {base['days'][0]}..{base['days'][-1]}, options {'from ' + hub.opt['day'] if hub.opt else 'none'}", flush=True)
    events = sorted(((b["t"], t, b["c"], (b.get("vw") or b["c"]) * (b.get("v") or 0)) for t, rows in sec.items() for b in rows if b["t"] >= hub.open_ms - 3600_000), key=lambda x: x[0])

    async def broadcast(frames):
        if not frames or not hub.clients: return
        msgs = [json.dumps(f, separators=(",", ":")) for f in frames]
        for ws in list(hub.clients):
            try:
                for m in msgs: await ws.send(m)
            except Exception: hub.clients.discard(ws)

    async def broadcast_any(msg):
        data = json.dumps(msg, separators=(",", ":"))
        for ws in list(hub.clients):
            try: await ws.send(data)
            except Exception: hub.clients.discard(ws)

    async def handler(ws):
        hub.clients.add(ws)
        today = np.array([f["price"] for f in hub.frames], dtype=float) if hub.frames else np.zeros((0, hub.N))
        today = np.where(np.isfinite(today), today, np.nan).astype(np.float32)
        import s07_build_history as H7
        tdv = H7.q_dv(np.array([f["dv"] for f in hub.frames], dtype=np.float64)) if hub.frames else np.zeros((0, hub.N), np.uint16)
        await ws.send(json.dumps(dict(type="init", meta=hub.meta, history=hub.frames[-args.history:],
                                      hist_b64=hub.hist_b64, today_b64=base64.b64encode(today.tobytes()).decode(), today_n=int(today.shape[0]), hist_dv_b64=hub.hist_dv_b64, today_dv_b64=base64.b64encode(tdv.tobytes()).decode(), news=hub.news,
                                      today_k0=int(hub.frames[0]["k"]) if hub.frames else 0), separators=(",", ":")))
        try: await ws.wait_closed()
        finally: hub.clients.discard(ws)

    server = await websockets.serve(handler, args.host, args.port, max_size=None)
    if args.source != "replay": asyncio.create_task(news_poller(hub, broadcast_any))
    print(f"serving ws://{args.host}:{args.port}", flush=True)
    if args.source == "replay":
        ei = 0
        while hub.next_grid <= hub.open_ms + STEPS_PER_DAY * 5000:
            g = hub.next_grid
            while ei < len(events) and events[ei][0] + 1000 <= g: hub.on_bar(events[ei][1], events[ei][0], events[ei][2], events[ei][3]); ei += 1
            await broadcast(hub.step_until(g)); await asyncio.sleep(5.0 / args.speed)
        return
    # back-fill today's session so far, then stream
    ei = 0
    while ei < len(events):   # interleave bars and 5 s steps so the per-stock buffers never drop unprocessed bars
        g = hub.next_grid
        while ei < len(events) and events[ei][0] + 1000 <= g: hub.on_bar(events[ei][1], events[ei][0], events[ei][2], events[ei][3]); ei += 1
        if ei >= len(events): break
        hub.step_until(g)
        if g > hub.open_ms + STEPS_PER_DAY * 5000: break
    print(f"back-filled {len(hub.frames)} frames up to {pd.Timestamp(hub.next_grid - 5000, unit='ms', tz='UTC').tz_convert(ET):%H:%M:%S} ET", flush=True)
    if args.source == "tiingo-iex":
        await run_tiingo(hub, broadcast); return
    url = "wss://delayed.massive.com/stocks" if args.source == "massive-delayed" else "wss://socket.massive.com/stocks"
    subs = ",".join("A." + t for t in list(hub.tick) + ["SPY"])
    while True:
        try:
            async with websockets.connect(url, max_size=None, open_timeout=20) as feed:
                await feed.recv(); await feed.send(json.dumps({"action": "auth", "params": key()}))
                auth = json.loads(await feed.recv())
                if not any(m.get("status") == "auth_success" for m in auth): print("auth failed", auth, flush=True); return
                await feed.send(json.dumps({"action": "subscribe", "params": subs}))
                last_emit = time.time()
                while True:
                    try: raw = await asyncio.wait_for(feed.recv(), 1.0)
                    except asyncio.TimeoutError: raw = None
                    if raw:
                        for e in json.loads(raw):
                            if e.get("ev") == "A": hub.on_bar(e["sym"], e["s"], e["c"], (e.get("vw") or e["c"]) * (e.get("v") or 0))
                            elif e.get("ev") == "status" and e.get("status") == "error": print("feed:", e.get("message"), flush=True)
                    if time.time() - last_emit >= 5:
                        last_emit = time.time(); fr = hub.step_until(hub.latest)
                        await broadcast(fr)
                        if fr: print(f"frame {fr[-1]['k']} data time {pd.Timestamp(fr[-1]['t'], unit='ms', tz='UTC').tz_convert(ET):%H:%M:%S} ET clients {len(hub.clients)}", flush=True)
        except Exception as ex:
            print("feed error, reconnecting:", repr(ex)[:200], flush=True); await asyncio.sleep(5)

async def news_poller(hub, send, every=10):
    """Poll Massive's Benzinga endpoint for new stories and push them to the browsers. Stories reach the endpoint within about a minute of publication."""
    import s08_fetch_news as NW
    k = key(); ix = {t: i for i, t in enumerate(hub.tick)}
    while True:
        await asyncio.sleep(every)
        try:
            since = pd.Timestamp(max(hub.news_t, int(time.time() * 1000) - 3600_000) - 180_000, unit="ms", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
            rows = await asyncio.get_running_loop().run_in_executor(None, lambda: NW.fetch_range(since, "2099-01-01T00:00:00Z", k))
            new = []
            for r in rows:
                r["ts"] = int(pd.Timestamp(r["published"]).value // 10**6); hub.news_t = max(hub.news_t, r["ts"])
                if r["benzinga_id"] in hub.news_ids: continue
                hub.news_ids.add(r["benzinga_id"]); it = NW.to_item(r, ix)
                if it: new.append(it); hub.news.append(it)
            hub.news_polled = time.time()
            if new: await send(dict(type="news", items=new, latest=hub.news_t)); print(f"news +{len(new)} latest {pd.Timestamp(hub.news_t, unit='ms', tz='UTC').tz_convert(ET):%H:%M:%S} ET", flush=True)
        except Exception as ex:
            print("news poll error:", repr(ex)[:160], flush=True)

def tiingo_token():
    v = os.environ.get("TIINGO_TOKEN")
    return v.strip() if v else pathlib.Path("/workspace/.secrets/tiingo_token.txt").read_text().strip()

async def run_tiingo(hub, broadcast):
    tmap = {t.lower().replace(".", "-"): t for t in list(hub.tick) + ["SPY"]}
    now_grid = int(time.time() * 1000) // 5000 * 5000
    if hub.next_grid < now_grid:
        hub.next_grid = now_grid   # skip the delayed-feed gap
    while True:
        try:
            async with websockets.connect("wss://api.tiingo.com/iex", max_size=None, open_timeout=20) as feed:
                await feed.send(json.dumps({"eventName": "subscribe", "authorization": tiingo_token(),
                                            "eventData": {"thresholdLevel": int(os.environ.get("TIINGO_THRESHOLD", "6")), "tickers": list(tmap)}}))
                last_emit = time.time(); n = 0
                while True:
                    try: raw = await asyncio.wait_for(feed.recv(), 1.0)
                    except asyncio.TimeoutError: raw = None
                    if raw:
                        m = json.loads(raw)
                        if m.get("messageType") == "A":
                            d = m["data"]
                            if len(d) == 3:      # thresholdLevel 6: [timestamp, ticker, last price]
                                sym, ts, px = tmap.get(str(d[1]).lower()), d[0], d[2]
                            else:                # thresholdLevel 5: full top of book, use the mid when quoted
                                sym, ts = tmap.get(str(d[3]).lower()), d[1]
                                px = d[6] if d[0] == "Q" and d[6] else (d[9] if d[0] == "T" else None)
                            if sym and px:
                                hub.on_bar(sym, int(pd.Timestamp(ts).value // 10**6) - 1000, float(px)); n += 1
                    if time.time() - last_emit >= 5:
                        last_emit = time.time(); fr = hub.step_until(int(time.time() * 1000) // 5000 * 5000)
                        await broadcast(fr)
                        if fr: print(f"frame {fr[-1]['k']} {pd.Timestamp(fr[-1]['t'], unit='ms', tz='UTC').tz_convert(ET):%H:%M:%S} ET updates {n} clients {len(hub.clients)}", flush=True)
        except Exception as ex:
            print("tiingo error, reconnecting:", repr(ex)[:200], flush=True); await asyncio.sleep(5)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="massive-delayed", choices=["massive-delayed", "massive-realtime", "tiingo-iex", "replay"])
    ap.add_argument("--day"); ap.add_argument("--tickers"); ap.add_argument("--speed", type=float, default=10)
    ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=8765); ap.add_argument("--history", type=int, default=720)
    asyncio.run(run(ap.parse_args()))
