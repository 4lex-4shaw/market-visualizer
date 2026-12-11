"""market-visualizer. Runs on Alex's PC (read-only on D:). Streams the Databento OPRA cbbo-1m file for one day and keeps only the
selected instrument_ids during regular hours. Output: parquet with ts (UTC minute), instrument_id, bid, ask, bid_sz, ask_sz."""
import sys, time, pathlib, numpy as np, pandas as pd, databento as db
src, sel, out = sys.argv[1], sys.argv[2], sys.argv[3]
ids = np.array(sorted(pd.read_csv(sel).instrument_id.astype(np.uint32).unique()), dtype=np.uint32)
store = db.DBNStore.from_file(src)
t0 = time.time(); parts = []; n = 0
day = pathlib.Path(src).name.split("_")[1]
lo = np.datetime64(day + "T14:30:00", "ns").astype(np.int64); hi = np.datetime64(day + "T21:00:00", "ns").astype(np.int64)
for arr in store.to_ndarray(count=5_000_000):
    n += len(arr)
    m = np.isin(arr["instrument_id"], ids)
    ts = arr["ts_recv"].astype(np.int64)
    m &= (ts >= lo) & (ts <= hi)
    if m.any():
        a = arr[m]
        parts.append(pd.DataFrame({"ts": a["ts_recv"].astype(np.int64), "instrument_id": a["instrument_id"].astype(np.uint32),
            "bid": a["bid_px_00"].astype(np.float64) / 1e9, "ask": a["ask_px_00"].astype(np.float64) / 1e9,
            "bid_sz": a["bid_sz_00"].astype(np.uint32), "ask_sz": a["ask_sz_00"].astype(np.uint32)}))
    if n % 100_000_000 < 5_000_000: print(f"{n:,} records {time.time()-t0:.0f}s kept {sum(len(p) for p in parts):,}", flush=True)
df = pd.concat(parts, ignore_index=True)
# keep the last quote per instrument per 5-minute bucket (snapshots at minutes 4, 9, ... after 09:30 ET)
open_ns = lo
df["b"] = ((df.ts - open_ns) // 60_000_000_000 + 1) // 5
df = df.sort_values(["instrument_id", "ts"]).groupby(["instrument_id", "b"]).tail(1).drop(columns=["b", "bid_sz", "ask_sz"])
df["bid"] = df.bid.astype("float32"); df["ask"] = df.ask.astype("float32")
df.loc[df.bid > 1e6, "bid"] = np.nan; df.loc[df.ask > 1e6, "ask"] = np.nan
df.to_parquet(out, index=False, compression="zstd")
print("DONE", n, len(df), f"{time.time()-t0:.0f}s", flush=True)
