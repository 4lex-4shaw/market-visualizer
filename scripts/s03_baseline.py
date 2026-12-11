"""Baseline per stock from real Massive 1-minute bars of the 20 regular sessions before the session day.
 base_var5[i, m]  same-time-of-day per-5s variance: mean over days of the squared 1-minute log return in minute m,
                  smoothed with a centred 15-minute rolling mean, divided by 12 (1 min = 12 x 5 s).
 seed cxx/cyy/cxy 1-minute moments of stock vs leave-one-out cap-weighted industry-group basket, scaled to the engine's CORR_K return horizon.
 rv20             20-day close-to-close realised vol (annualised) from daily bars ending the day before the session.
 prev_close       previous session close.
Writes data/derived/baseline_<day>.npz"""
import gzip, json, sys, pathlib, numpy as np, pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]
DAY = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "2026-12-09"
RAW = R / "data/raw"   # live_server.py points this at data/raw/live/<day>

def load(kind, t):
    p = RAW / kind / f"{t}.json.gz"
    if not p.exists(): return pd.DataFrame()
    j = json.load(gzip.open(p)); return pd.DataFrame(j["results"])

def build(u, day=DAY):
    tick = u.ticker.tolist(); N = len(tick)
    d0 = pd.Timestamp(day)
    mins = {}
    for t in tick:
        m = load("min", t)
        if m.empty: continue
        ts = pd.to_datetime(m.t, unit="ms", utc=True).dt.tz_convert("America/New_York")
        m = m.assign(ts=ts, d=ts.dt.normalize().dt.tz_localize(None), mod=(ts.dt.hour * 60 + ts.dt.minute - 570))
        m = m[(m["mod"] >= 0) & (m["mod"] < 390) & (m.d < d0)]
        mins[t] = m
    days = sorted(set().union(*[set(m.d.unique()) for m in mins.values()]))
    probe = list(mins.values())[:50]
    days = [d for d in days if sum((m.d == d).sum() > 300 for m in probe) > len(probe) / 2][-20:]   # full sessions only
    D = len(days); di = {d: k for k, d in enumerate(days)}
    LP = np.full((N, D, 390), np.nan)
    for i, t in enumerate(tick):
        m = mins.get(t)
        if m is None: continue
        m = m[m.d.isin(di)]
        LP[i, m.d.map(di).values, m["mod"].values] = np.log(m.c.values)
    # forward fill within day
    df = pd.DataFrame(LP.reshape(N * D, 390).T).ffill().T.values.reshape(N, D, 390)
    r1 = np.diff(df, axis=2, prepend=np.nan)
    r1[:, :, 0] = np.nan  # skip overnight gap
    r1 = np.nan_to_num(r1)
    sq = (r1 ** 2).mean(1)                                   # (N, 390)
    sq = pd.DataFrame(sq.T).rolling(15, center=True, min_periods=1).mean().values.T
    fallback = np.nanmedian(np.where(sq > 0, sq, np.nan), axis=1, keepdims=True)
    sq = np.where(sq > 0, sq, np.nan_to_num(fallback, nan=1e-8))
    base_var5 = np.maximum(sq / 12.0, 1e-12)
    # daily
    prev_close = np.full(N, np.nan); rv20 = np.full(N, np.nan)
    for i, t in enumerate(tick):
        dd = load("day", t)
        if dd.empty: continue
        dd["d"] = pd.to_datetime(dd.t, unit="ms", utc=True).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
        dd = dd[dd.d < d0]
        if len(dd): prev_close[i] = dd.c.iloc[-1]
        lr = np.diff(np.log(dd.c.values))[-20:]
        if len(lr) >= 15: rv20[i] = lr.std(ddof=1) * np.sqrt(252)
    return dict(days=np.array([str(d.date()) for d in days]), base_var5=base_var5, r1=r1, prev_close=prev_close, rv20=rv20)

def seed_corr(r1, g, w):
    N = r1.shape[0]; x = r1.reshape(N, -1)
    G = g.max() + 1
    S = np.zeros((G, x.shape[1])); W = np.zeros(G)
    np.add.at(S, g, w[:, None] * x); np.add.at(W, g, w)
    den = (W[g] - w)[:, None]
    y = np.where(den > 0, (S[g] - w[:, None] * x) / np.where(den > 0, den, 1), 0)
    from engine import CORR_K
    f = CORR_K * 5 / 60.0
    cxx = (x * x).mean(1) * f; cyy = (y * y).mean(1) * f; cxy = (x * y).mean(1) * f
    return dict(cxx=np.maximum(cxx, 1e-14), cyy=np.maximum(cyy, 1e-14), cxy=cxy)

if __name__ == "__main__":
    u = pd.read_csv(R / "data/universe.csv")
    b = build(u)
    print("baseline days:", b["days"][0], "to", b["days"][-1], len(b["days"]))
    print("prev_close missing:", u.ticker[np.isnan(b["prev_close"])].tolist(), "rv20 missing:", u.ticker[np.isnan(b["rv20"])].tolist())
    np.savez_compressed(R / f"data/derived/baseline_{DAY}.npz", **{k: v for k, v in b.items() if k != "r1"}, r1=b["r1"].astype(np.float32))
