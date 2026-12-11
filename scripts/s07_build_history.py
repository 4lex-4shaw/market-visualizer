"""market-visualizer. Turn the back-filled Massive 1-second bars into per-session 5-second close grids, then into the
1-minute history the 3D ribbon view loads.
  data/derived/hist5s/<day>.npz   close[steps, N] float32 at the end of each 5 s bucket of the regular session
                                  (last trade so far, forward-filled; before a stock's first trade of the day the
                                  previous session's last close is carried), tickers, steps (4680, or 2520 on a
                                  13:00 half day), first_trade_step per stock. Written once, never overwritten.
  load_hist(days, tickers)        -> (prices [H, N] float32 at 1-minute closes, session list) for the replay file / live server
Usage: python scripts/s07_build_history.py 2026-10-29 2026-12-10"""
import sys, gzip, json, pathlib, numpy as np, pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R / "scripts"))
from s06_fetch_history import sessions, HALF_DAYS
OUT = R / "data/derived/hist5s"

def steps_for(day):
    close = HALF_DAYS.get(day, "16:00"); h, m = map(int, close.split(":"))
    return ((h * 60 + m) - 570) * 12

def build_day(day, tickers, prev_close=None):
    p = OUT / f"{day}.npz"
    if p.exists(): return p
    S = steps_for(day); open_ms = int(pd.Timestamp(day + " 09:30", tz="America/New_York").value // 10**6)
    ends = open_ms + (np.arange(S) + 1) * 5000
    C = np.full((S, len(tickers)), np.nan, np.float32); first = np.full(len(tickers), -1, np.int32); nb = np.zeros(len(tickers), np.int32)
    for i, t in enumerate(tickers):
        f = R / "data/raw/sec_hist" / day / "sec" / f"{t}.json.gz"
        if not f.exists() and day == "2026-12-09": f = R / "data/raw/sec" / f"{t}.json.gz"
        if not f.exists(): continue
        res = json.load(gzip.open(f))["results"]
        if not res: continue
        tt = np.array([r["t"] for r in res], np.int64); cc = np.array([r["c"] for r in res], np.float64)
        m = (tt >= open_ms) & (tt < ends[-1]); tt, cc = tt[m], cc[m]; nb[i] = len(tt)
        if not len(tt): continue
        k = np.searchsorted(tt, ends - 1000, side="right") - 1
        C[:, i] = np.where(k >= 0, cc[np.clip(k, 0, None)], np.nan)
        first[i] = int(np.argmax(k >= 0))
    if prev_close is not None:
        C = np.where(np.isnan(C), prev_close[None, :], C)
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(p, close=C, tickers=np.array(tickers), steps=S, first_trade_step=first, rth_bars=nb)
    return p

def load_hist(days, tickers):
    """1-minute closes (every 12th 5 s close) for the given sessions, columns aligned to tickers (NaN where absent)."""
    rows = []; sess = []
    for d in days:
        z = np.load(OUT / f"{d}.npz", allow_pickle=True); pos = {t: j for j, t in enumerate(z["tickers"])}
        C = z["close"][11::12]
        A = np.full((C.shape[0], len(tickers)), np.nan, np.float32)
        for i, t in enumerate(tickers):
            j = pos.get(t)
            if j is not None: A[:, i] = C[:, j]
        rows.append(A); sess.append(dict(day=d, n=int(C.shape[0])))
    return np.concatenate(rows, 0), sess

if __name__ == "__main__":
    u = pd.read_csv(R / "data/universe.csv"); tick = u.ticker.tolist() + ["SPY"]
    prev = None; rep = []
    for day in sessions(sys.argv[1], sys.argv[2]):
        if not (R / "data/raw/sec_hist" / day / "sec").exists() and day != "2026-12-09": print("no data for", day); continue
        p = build_day(day, tick, prev)
        z = np.load(p, allow_pickle=True); C = z["close"]
        prev = np.where(np.isfinite(C[-1]), C[-1], prev if prev is not None else np.nan).astype(np.float32)
        have = (z["rth_bars"] > 0).sum()
        rep.append((day, int(z["steps"]), int(have), [t for t, n in zip(tick, z["rth_bars"]) if n == 0][:8]))
        print(*rep[-1], flush=True)
