"""Choose the OPRA instruments to extract for one day: for each universe stock, the listed expiries that bracket 30 and
60 calendar days, strikes within 60%..150% of the previous close. Symbology comes from the cbbo-1m DBN metadata
(pc_dump_symbology.py output, OSI raw symbols). Writes data/opra/selected_instruments_<day>.csv.gz"""
import sys, pathlib, numpy as np, pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]
DAY = sys.argv[1] if len(sys.argv) > 1 else "2026-12-09"
s = pd.read_csv(R / f"data/opra/sym_{DAY}.csv.gz")
s = s[s.raw_symbol.str.len() == 21]
s["underlying"] = s.raw_symbol.str[:6].str.strip()
s["exp"] = pd.to_datetime(s.raw_symbol.str[6:12], format="%y%m%d")
s["instrument_class"] = s.raw_symbol.str[12]
s["strike_price"] = s.raw_symbol.str[13:].astype(int) / 1000
s["dte"] = (s.exp - pd.Timestamp(DAY)).dt.days
u = pd.read_csv(R / "data/universe.csv")
b = np.load(R / f"data/derived/baseline_{DAY}.npz")
pc = dict(zip(u.ticker, b["prev_close"]))
keep = []
s = s[(s.dte >= 5) & (s.dte <= 130)]
by = dict(tuple(s.groupby("underlying")))
for t in u.ticker:
    x = by.get(t.replace(".", ""))
    if x is None: continue
    ex = sorted(x.dte.unique()); pick = set()
    for tgt in (30, 60):
        lo = [e for e in ex if e <= tgt]; hi = [e for e in ex if e >= tgt]
        if lo: pick.add(lo[-1])
        if hi: pick.add(hi[0])
    x = x[x.dte.isin(pick)]
    p = pc.get(t)
    if p and np.isfinite(p): x = x[(x.strike_price >= 0.6 * p) & (x.strike_price <= 1.5 * p)]
    keep.append(x.assign(ticker=t))
k = pd.concat(keep)
k["exp"] = k.exp.dt.strftime("%Y-%m-%d")
k[["instrument_id", "raw_symbol", "underlying", "ticker", "exp", "dte", "instrument_class", "strike_price"]].to_csv(R / f"data/opra/selected_instruments_{DAY}.csv.gz", index=False)
print(len(k), "instruments for", k.ticker.nunique(), "stocks; no options:", sorted(set(u.ticker) - set(k.ticker)))
