"""Build the replay file for one session from real Massive 1-second bars, the baseline, and (if present) OPRA options metrics.
5 s snapshots: the price of each stock at the end of each 5 s bucket is the close of its last 1 s bar so far in the
regular session (last trade, forward-filled). Massive 1 s aggregates are trade-based; quotes are not in Alex's plan,
so mid prices are not available. Output: output/replay_<day>.mvz (gzip binary, see pack.py)."""
import gzip, json, sys, pathlib, numpy as np, pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R / "scripts"))
from engine import Engine, STEPS_PER_DAY
import pack, s03_baseline as B
DAY = sys.argv[1] if len(sys.argv) > 1 else "2026-12-09"
HIST_DAYS = 28

def five_sec_grid(t_list, day):
    open_ms = int(pd.Timestamp(day + " 09:30", tz="America/New_York").value // 10**6)
    return open_ms, open_ms + np.arange(1, STEPS_PER_DAY + 1) * 5000   # snapshot times (end of bucket)

def stock_series(t, open_ms, ends):
    p = R / "data/raw/sec" / f"{t}.json.gz"
    if not p.exists(): return None, 0
    res = json.load(gzip.open(p))["results"]
    if not res: return None, 0
    tt = np.array([r["t"] for r in res], np.int64); cc = np.array([r["c"] for r in res], float)
    m = (tt >= open_ms) & (tt < ends[-1]); tt, cc = tt[m], cc[m]
    if len(tt) == 0: return None, 0
    idx = np.searchsorted(tt, ends - 1000, side="right") - 1   # bars starting at or before end-1s
    out = np.where(idx >= 0, cc[np.clip(idx, 0, None)], np.nan)
    return out, len(np.unique((tt - open_ms) // 5000)) / STEPS_PER_DAY

def shares_for(u):
    sh = u.shares.values.astype(float); src = np.where(np.isfinite(sh), "sp500-forward-fcf-multiple caps.csv (SEC cover shares)", "")
    for i, t in enumerate(u.ticker):
        if np.isfinite(sh[i]): continue
        p = R / "data/raw/details" / f"{t}.json"
        if p.exists():
            r = json.loads(p.read_text()).get("results", {})
            v = r.get("share_class_shares_outstanding") or r.get("weighted_shares_outstanding")
            if v: sh[i] = v; src[i] = "Massive ticker details (share_class_shares_outstanding)"
    return sh, src

def news_meta(u, prior, day):
    """Benzinga headlines (Alex's Massive Benzinga News add-on, cached by s08_fetch_news.py) from 18 h before the first history session
    to the close of the replay day; see s08.to_item for the relevance rule."""
    try: import s08_fetch_news as NW
    except Exception as ex: print("no news:", ex); return None
    first = (pd.Timestamp(prior[0] + " 09:30", tz="America/New_York") - pd.Timedelta(hours=18)) if prior else pd.Timestamp(day + " 00:00", tz="America/New_York")
    last = pd.Timestamp(day + " 16:00", tz="America/New_York")
    items = NW.news_items(u.ticker.tolist(), first.value // 10**6, last.value // 10**6); print("news stories", len(items))
    return dict(items=items, max_tickers=NW.MAX_TICKERS, source="Benzinga News via Massive REST /benzinga/v2/news (headlines only)")

def main():
    u = pd.read_csv(R / "data/universe.csv")
    open_ms, ends = five_sec_grid(None, DAY)
    cols = []; cov = []; keep = []; missing = []
    for i, t in enumerate(u.ticker):
        s, c = stock_series(t, open_ms, ends)
        if s is None or np.isfinite(s).sum() == 0: missing.append(t); continue
        cols.append(s); cov.append(c); keep.append(i)
    u = u.iloc[keep].reset_index(drop=True); P = np.stack(cols, 1)   # (T, N)
    sh, shsrc = shares_for(u)
    nosh = u.ticker[~np.isfinite(sh)].tolist()
    if nosh:
        k = np.isfinite(sh); u, P, sh, shsrc = u[k].reset_index(drop=True), P[:, k], sh[k], shsrc[k]
        cov = list(np.array(cov)[k]); missing += [f"{t} (no shares)" for t in nosh]
    b = B.build(u, DAY)
    groups = sorted(u.industry_group.unique()); gmap = {g: k for k, g in enumerate(groups)}; g = u.industry_group.map(gmap).values
    w = sh * b["prev_close"]; w = np.where(np.isfinite(w), w, np.nanmedian(w))
    seed = B.seed_corr(b["r1"], g, w)
    eng = Engine(g, w, b["base_var5"], seed)
    T, N = P.shape
    out = {k: np.zeros((T, N), np.float32) for k in ("tick", "vol", "relvol", "vov", "corr")}
    first = np.where(np.isfinite(P), P, np.nan)
    for k in range(T):
        res = eng.step(P[k], k * 5 // 60)
        for f in out: out[f][k] = res[f]
    Pf = pd.DataFrame(P).ffill().values
    capw = sh * b["prev_close"]
    dayret = Pf / b["prev_close"] - 1
    idx_ret = np.nansum(np.nan_to_num(dayret) * capw, 1) / capw.sum()
    spy, _ = stock_series("SPY", open_ms, ends)
    spy = pd.Series(spy).ffill().values
    spy_prev = B.load("day", "SPY"); spy_prev["d"] = pd.to_datetime(spy_prev.t, unit="ms")
    spy_prev_c = float(spy_prev[spy_prev.d < pd.Timestamp(DAY)].c.iloc[-1])
    arrays = dict(price=Pf.astype(np.float32), tick=pack.q_tick(out["tick"]), relvol=pack.q_log(out["relvol"], 4),
                  vol=pack.q_log(out["vol"], 6), vov=pack.q_vov(out["vov"]), corr=pack.q_corr(out["corr"]),
                  idx_ret=idx_ret.astype(np.float32), spy=spy.astype(np.float32))
    opt_meta = None
    of = R / f"data/derived/options_{DAY}.npz"
    if of.exists():
        o = np.load(of, allow_pickle=True); ot = list(o["tickers"]); pos = {t: j for j, t in enumerate(ot)}
        M = o["iv60"].shape[0]
        for f in ("iv30", "iv60", "skew", "term", "atm_spot"):
            a = np.full((M, N), np.nan, np.float32)
            for i, t in enumerate(u.ticker):
                if t in pos: a[:, i] = o[f][:, pos[t]]
            arrays["opt_" + f] = a
        rv = b["rv20"].astype(np.float32)
        arrays["opt_ivrv"] = (arrays["opt_iv60"] / rv[None, :]).astype(np.float32)
        opt_meta = dict(minutes=[int(x) for x in o["minutes"]], skew_method=str(o["skew_method"]), notes=str(o["notes"]))
    models = {}
    mf = R / "data/derived/drive_models.json"
    if mf.exists():
        for f in json.loads(mf.read_text()):
            t = f["name"].split(" ")[0]
            if t not in models or f["modified"] > models[t]["modified"]: models[t] = f
    alias = {"GOOG": "GOOGL", "FOX": "FOXA", "NWS": "NWSA"}
    model_links = [(models.get(t) or models.get(alias.get(t, "")) or models.get(t.replace(".", "-")) or {}).get("link") for t in u.ticker]
    # trailing history for the 3D ribbon view: 1-minute closes of the HIST_DAYS sessions before DAY
    hist_meta = None; prior = []
    import s07_build_history as H
    subs = sorted(u.sub_industry.unique()); smap = {x: k for k, x in enumerate(subs)}; sub_of = u.sub_industry.map(smap).values
    try:
        import s07_build_history as H
        from s06_fetch_history import sessions
        prior = [d for d in sessions("2026-01-01", DAY) if d < DAY]
        prior = [d for d in prior if (H.OUT / f"{d}.npz").exists()][-HIST_DAYS:]
        if prior:
            hp, sess = H.load_hist(prior, u.ticker.tolist())
            arrays["hist_price"] = hp.astype(np.float32)
            sp, _ = H.load_hist(prior, ["SPY"]); arrays["hist_spy"] = sp[:, 0].astype(np.float32)
            hist_meta = dict(sessions=sess, step_s=60, source="Massive REST 1-second aggregates, 1-minute closes (last trade in each minute)")
        H.build_dv(DAY, u.ticker.tolist() + ["SPY"])
        arrays["dv"] = H.q_dv(H.dv_stock(DAY, u.ticker.tolist(), 1)[:T])
        if prior: arrays["hist_dv"] = H.q_dv(H.load_hist_dv(prior, u.ticker.tolist()))
    except Exception as ex:
        print("no history:", ex)
    news = news_meta(u, prior if hist_meta else [], DAY)
    meta = dict(project="market-visualizer", hist=hist_meta, news=news, dv_lnmax=H.LNMAX, model_links=model_links, kind="replay", day=DAY, open_ms=open_ms, step_ms=5000, T=T, N=N,
                tickers=u.ticker.tolist(), names=u.name.tolist(), sector=u.sector.tolist(),
                subs=subs, sub=[int(x) for x in sub_of], dv_source="Massive 1 s bars: volume x bar VWAP per stock, log-quantised uint16", group=g.tolist(), groups=groups, group_codes=[int(u[u.industry_group == x].ig_code.iloc[0]) for x in groups],
                shares=[float(x) for x in sh], prev_close=[float(x) for x in b["prev_close"]], rv20=[float(x) for x in b["rv20"]],
                coverage5s=[round(float(x), 3) for x in cov], spy_prev=spy_prev_c, missing=missing, options=opt_meta,
                baseline_days=b["days"].tolist(), source="Massive REST 1-second aggregates (trade-based); baseline Massive 1-minute bars")
    (R / "output").mkdir(exist_ok=True)
    pack.write(R / f"output/replay_{DAY}.mvz", meta, arrays)
    print("N", N, "T", T, "missing", missing, "options", bool(opt_meta))
    print("median corr at close", np.nanmedian(out["corr"][-1]), "median relvol", np.nanmedian(out["relvol"][-1]), "median vov", np.nanmedian(out["vov"][-1]))
    print("idx ret close", idx_ret[-1], "spy", spy[-1] / spy_prev_c - 1)

if __name__ == "__main__":
    main()
