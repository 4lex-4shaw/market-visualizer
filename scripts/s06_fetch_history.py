"""market-visualizer. Back-fill real Massive REST 1-second aggregates for the trailing sessions of every universe stock
(plus SPY), most recent session first. Append-only cache: data/raw/sec_hist/<day>/sec/<T>.json.gz is never overwritten.
Usage: python scripts/s06_fetch_history.py 2026-10-29 2026-12-10
Sessions = weekdays in the range minus NYSE full-day holidays (listed below for the range in use)."""
import sys, pathlib, time, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
R = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R / "scripts"))
HOLIDAYS = {"2026-11-26", "2026-12-25", "2027-01-01", "2026-09-07", "2026-07-03"}
HALF_DAYS = {"2026-11-27": "13:00", "2026-12-24": "13:00"}

def sessions(a, b):
    d = pd.bdate_range(a, b)
    return [x.strftime("%Y-%m-%d") for x in d if x.strftime("%Y-%m-%d") not in HOLIDAYS]

if __name__ == "__main__":
    import s02_fetch_massive as F
    a, b = sys.argv[1], sys.argv[2]
    u = pd.read_csv(R / "data/universe.csv"); tick = u.ticker.tolist() + ["SPY"]
    days = sessions(a, b)[::-1]
    print("sessions", len(days), days[-1], "..", days[0], flush=True)
    t0 = time.time()
    for day in days:
        root = R / "data/raw/sec_hist" / day
        with ThreadPoolExecutor(10) as ex:
            res = list(ex.map(lambda t: F.one(t, root=root, day=day, kinds=("sec",)), tick))
        empty = [t for t, r in res if r.get("sec") == 0]
        print(day, "done", f"{time.time()-t0:.0f}s", "empty:", empty[:20], len(empty), flush=True)
