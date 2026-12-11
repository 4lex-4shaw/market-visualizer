"""Runs on Alex's PC: dump instrument_id -> OSI raw symbol from the DBN metadata of a cbbo-1m file (read-only on D:).
Keeps only mappings active on the file's day. Output gzip csv."""
import sys, databento as db, csv, gzip, datetime as dt
src, out = sys.argv[1], sys.argv[2]
day = dt.date.fromisoformat(src.replace("\\", "/").split("/")[-1].split("_")[1])
md = db.DBNStore.from_file(src).metadata
n = 0
with gzip.open(out, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["raw_symbol", "instrument_id"])
    for raw, iv in md.mappings.items():
        for x in iv:
            s, e = x["start_date"], x["end_date"]
            s = s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s)[:10]); e = e if isinstance(e, dt.date) else dt.date.fromisoformat(str(e)[:10])
            if s <= day < e: w.writerow([raw, x["symbol"]]); n += 1
print("done", n)
