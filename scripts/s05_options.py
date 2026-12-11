"""Options metrics per stock from Alex's real Databento OPRA cbbo-1m quotes (consolidated BBO, 1-minute), every 5 minutes.
Inputs: data/opra/opra_sel_<day>.parquet (from pc_extract_opra.py), data/opra/selected_instruments.csv.gz,
        Massive 1 s stock bars (spot), FRED DTB3 3-month T-bill rate for the day (discount rate).
Method per snapshot minute and per (stock, expiry):
  quotes: last cbbo-1m record per option at or before the snapshot, mid = (bid+ask)/2, needs bid>0 and spread <= 60% of mid
  forward: put-call parity F = K + (C - P) / DF at the 3 strikes with the smallest |C - P| (median). This implies the
           carry, so dividends are captured by the implied forward instead of a dividend model. DF = exp(-r T).
  IV: Black-76 on the forward, out-of-the-money side only (puts K < F, calls K >= F), vectorised bisection.
  ATM IV: linear interpolation of IV in log(K/F) at 0.
  25-delta: Black-76 forward delta with each option's own IV; IV interpolated at put delta -0.25 and call delta +0.25.
  Constant maturity (30 d, 60 d): ATM total variance iv^2*T interpolated linearly in T between bracketing expiries;
  skew interpolated linearly in T. skew60 = IV(25d put) - IV(25d call) (vol points); when either side does not
  bracket 25 delta, the 90% / 110% forward-moneyness IV difference is used and flagged.
  term = iv30 - iv60.  Expiry time = 16:00 ET on expiry date, act/365."""
import sys, gzip, json, pathlib, numpy as np, pandas as pd
from scipy.special import ndtr
R = pathlib.Path(__file__).resolve().parents[1]
DAY = sys.argv[1] if len(sys.argv) > 1 else "2026-12-09"
EVERY = 5

def b76(F, K, T, s, cp):
    sq = s * np.sqrt(T); d1 = (np.log(F / K) + 0.5 * sq * sq) / sq; d2 = d1 - sq
    return np.where(cp > 0, F * ndtr(d1) - K * ndtr(d2), K * ndtr(-d2) - F * ndtr(-d1)), d1

def implied(price_fwd, F, K, T, cp):
    lo = np.full(price_fwd.shape, 0.005); hi = np.full(price_fwd.shape, 6.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi); p, _ = b76(F, K, T, mid, cp)
        big = p > price_fwd; hi = np.where(big, mid, hi); lo = np.where(big, lo, mid)
    iv = 0.5 * (lo + hi)
    intrinsic = np.maximum(cp * (F - K), 0)
    return np.where((price_fwd > intrinsic + 1e-6) & (iv < 5.9) & (iv > 0.006), iv, np.nan)

def interp_at(x, y, x0):
    o = np.argsort(x); x, y = x[o], y[o]; k = np.isfinite(y); x, y = x[k], y[k]
    if len(x) < 2 or x0 < x[0] or x0 > x[-1]: return np.nan
    return float(np.interp(x0, x, y))

def main():
    rate = pd.read_csv(R / "data/raw/fred_dtb3_2026-12.csv"); r = float(rate[rate.observation_date == DAY].DTB3.iloc[0]) / 100
    sel = pd.read_csv(R / f"data/opra/selected_instruments_{DAY}.csv.gz")
    q = pd.read_parquet(R / f"data/opra/opra_sel5_{DAY}.parquet")
    open_ns = pd.Timestamp(DAY + " 09:30", tz="America/New_York").value
    q["m"] = ((q.ts - open_ns) // 60_000_000_000).astype(int)
    q = q.merge(sel[["instrument_id", "ticker", "exp", "instrument_class", "strike_price"]], on="instrument_id")
    q = q.sort_values(["instrument_id", "m"])
    exp_ns = {e: pd.Timestamp(e[:10] + " 16:00", tz="America/New_York").value for e in sel.exp.unique()}
    tick = sorted(sel.ticker.unique()); ti = {t: i for i, t in enumerate(tick)}
    # spot at end of each minute from 1 s bars
    spot = np.full((390, len(tick)), np.nan)
    for t in tick:
        p = R / "data/raw/sec" / f"{t}.json.gz"
        if not p.exists(): continue
        res = json.load(gzip.open(p))["results"]
        tt = np.array([x["t"] for x in res], np.int64); cc = np.array([x["c"] for x in res])
        ends = open_ns // 10**6 + (np.arange(390) + 1) * 60000
        k = np.searchsorted(tt, ends - 1000, side="right") - 1
        spot[:, ti[t]] = np.where((k >= 0) & (tt[np.clip(k, 0, None)] >= open_ns // 10**6 - 3600_000), cc[np.clip(k, 0, None)], np.nan)
    mins = list(range(EVERY - 1, 390, EVERY))
    S = len(mins); NT = len(tick)
    out = {k: np.full((S, NT), np.nan) for k in ("iv30", "iv60", "skew", "term", "atm_spot")}
    method = np.zeros((S, NT), np.int8)   # 1 = 25-delta, 2 = 90/110 moneyness
    for si, m0 in enumerate(mins):
        snap = q[q.m <= m0].groupby("instrument_id").tail(1)
        snap = snap[(snap.bid > 0) & (snap.ask > 0) & (snap.ask >= snap.bid)]
        snap = snap[(snap.ask - snap.bid) <= 0.6 * (snap.ask + snap.bid) / 2]
        now_ns = open_ns + (m0 + 1) * 60_000_000_000
        snap = snap.assign(mid=(snap.bid + snap.ask) / 2, T=snap.exp.map(exp_ns).sub(now_ns) / (365 * 86400e9))
        rows = []
        for (t, e), g in snap.groupby(["ticker", "exp"], sort=False):
            T = g["T"].iloc[0]; DF = np.exp(-r * T)
            c = g[g.instrument_class == "C"].set_index("strike_price").mid; p = g[g.instrument_class == "P"].set_index("strike_price").mid
            both = c.index.intersection(p.index)
            if len(both) < 3: continue
            diff = (c[both] - p[both]); best = diff.abs().nsmallest(3).index
            F = float(np.median(best.values + diff[best].values / DF))
            if not np.isfinite(F) or F <= 0: continue
            K = g.strike_price.values; cp = np.where(g.instrument_class.values == "C", 1, -1)
            otm = ((cp < 0) & (K < F)) | ((cp > 0) & (K >= F))
            K, cp, px = K[otm], cp[otm], g.mid.values[otm] / DF
            if len(K) < 4: continue
            iv = implied(px, F, K, T, cp)
            lk = np.log(K / F); atm = interp_at(lk, iv, 0.0)
            _, d1 = b76(F, K, T, np.where(np.isfinite(iv), iv, 0.3), cp)
            delta = np.where(cp > 0, ndtr(d1), ndtr(d1) - 1)
            pm, cm = cp < 0, cp > 0
            p25 = interp_at(delta[pm], iv[pm], -0.25); c25 = interp_at(delta[cm], iv[cm], 0.25)
            sk, meth = (p25 - c25, 1) if np.isfinite(p25) and np.isfinite(c25) else (interp_at(lk, iv, np.log(0.9)) - interp_at(lk, iv, np.log(1.1)), 2)
            rows.append((t, T, atm, sk, meth, F))
        if not rows: continue
        df = pd.DataFrame(rows, columns=["t", "T", "atm", "sk", "meth", "F"])
        for t, g in df.groupby("t"):
            g = g.sort_values("T"); j = ti[t]
            for tgt, key in ((30, "iv30"), (60, "iv60")):
                Tt = tgt / 365; gg = g[np.isfinite(g.atm)]
                lo, hi = gg[gg["T"] <= Tt], gg[gg["T"] >= Tt]
                if len(lo) and len(hi):
                    a, b = lo.iloc[-1], hi.iloc[0]
                    if b["T"] == a["T"]: w = a.atm ** 2 * a["T"]
                    else: w = np.interp(Tt, [a["T"], b["T"]], [a.atm ** 2 * a["T"], b.atm ** 2 * b["T"]])
                    out[key][si, j] = np.sqrt(w / Tt) if w > 0 else np.nan
                    if key == "iv60":
                        gs = g[np.isfinite(g.sk)]; lo2, hi2 = gs[gs["T"] <= Tt], gs[gs["T"] >= Tt]
                        if len(lo2) and len(hi2):
                            a2, b2 = lo2.iloc[-1], hi2.iloc[0]
                            out["skew"][si, j] = a2.sk if b2["T"] == a2["T"] else np.interp(Tt, [a2["T"], b2["T"]], [a2.sk, b2.sk])
                            method[si, j] = max(a2.meth, b2.meth)
            out["atm_spot"][si, j] = spot[m0, j]
        if si % 10 == 0: print(si, m0, "iv60 ok", np.isfinite(out["iv60"][si]).sum(), "skew ok", np.isfinite(out["skew"][si]).sum(), flush=True)
    out["term"] = out["iv30"] - out["iv60"]
    np.savez_compressed(R / f"data/derived/options_{DAY}.npz", tickers=np.array(tick), minutes=np.array(mins), method=method,
        skew_method="25-delta put IV minus 25-delta call IV at 60 d (method=1); 90%/110% forward-moneyness IV difference where 25 delta does not bracket (method=2)",
        notes=f"Databento OPRA cbbo-1m mids, every {EVERY} min; Black-76 on put-call-parity implied forward (dividends via forward); r = DTB3 {r:.4f}",
        **out)
    last = slice(-6, None)
    print("stocks with iv60 (any):", int(np.isfinite(out["iv60"]).any(0).sum()), "of", NT, "median iv60 close", np.nanmedian(out["iv60"][-1]),
          "median skew", np.nanmedian(out["skew"][-1]), "method2 share", float((method == 2).sum() / max(1, (method > 0).sum())))

if __name__ == "__main__":
    main()
