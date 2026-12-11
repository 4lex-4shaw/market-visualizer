# market-visualizer

A new way to watch intraday moves across the S&P 500 at 5-second frequency. Every stock is a circle that floats near the
anchor of its GICS industry group, and its distance from the anchor shows how far it has decoupled from its peers.
Circle size, flashes, rings, wobble and halos carry market cap, the last tick, volatility, vol of vol, implied vol,
skew and the implied-to-realised vol ratio at the same time.

The same metric engine runs on a recorded session (Replay) or on a stream of 1-second bars (Live).

![cluster view](docs/cluster.png)

![risk view, 60d IV vs skew](docs/risk_iv_skew.png)

![drilldown](docs/drilldown.png)

## What you see

**Cluster view**
- **Anchors**: the 25 GICS industry groups, ordered by GICS code so related groups sit next to each other.
- **Distance from anchor**: 1 minus the stock's rolling correlation with a leave-one-out, cap-weighted basket of its
  industry group. A stock trading on its own news drifts outward; when the market moves as one block everything collapses inward.
- **Area**: market cap (shares x live price).
- **Flash**: green or red on each 5 s tick, brightness = the 5 s move in sigma units, fading over the 5 seconds.
- **Fill tint**: return on the day.
- **Ring thickness**: realised vol relative to the stock's own same-time-of-day baseline.
- **Ring wobble**: vol of vol.
- **Ring asymmetry**: thicker bottom half = steep put skew, thicker top half = call skew dominates.
- **Halo**: 60-day IV divided by 20-day realised vol, blue where options are cheap and orange where they are rich.
- **Trails**: the last 15 positions. Positions ease between updates. The 40 largest caps are labelled.

**Risk view** (key V): a scatter with selectable axes: relative vol, vol of vol, 60d IV, IV/RV, skew, correlation.
Drag on empty space to lasso; the selection stays highlighted when you switch views. Esc clears.

**Drilldown**: click a stock for its intraday price, correlation, relative vol, 60d and 30d IV, IV/RV and skew over the
session, plus a link to its 3-statement earnings model in Google Sheets.

Controls: Play/Pause (Space), speed 1x / 10x / 60x, time scrubber, arrow keys jump one minute, clock in ET, SPY and the
cap-weighted constituent return as the index readout.

## Metrics (scripts/engine.py, scripts/s05_options.py)

| Metric | Definition |
|---|---|
| 5 s return | log change of the last price over the 5 s step (0 if the stock did not trade) |
| Tick size | 5 s return / the EWMA 5 s vol before the update, clipped to +/-8 sigma |
| Vol | EWMA of squared 5 s returns, half-life 5 minutes, annualised (4,680 steps x 252 days) |
| Relative vol | EWMA vol / baseline vol for the same minute of day. Baseline = mean squared 1-minute return in that minute over the 20 prior regular sessions (Massive 1-minute bars), smoothed with a centred 15-minute window, scaled to 5 s |
| Vol of vol | std / mean of the rolling 1-minute realised vol over the last hour (coefficient of variation), EWMA-smoothed with a 10-minute half-life |
| Correlation | EWMA (30-minute half-life) correlation between the stock's 60 s return and the leave-one-out cap-weighted 60 s return of its industry group, recomputed every 5 s on overlapping 60 s returns. 60 s returns limit the Epps effect. Seeded from 1-minute returns over the prior 20 sessions |
| 60d / 30d ATM IV | from OPRA consolidated BBO mids (Databento cbbo-1m), every 5 minutes. Forward from put-call parity at the three strikes with the smallest call-put gap, so dividends and carry come from the market instead of a dividend model. Black-76 IV on out-of-the-money options, ATM by interpolation in log(K/F), constant maturity by linear interpolation of total variance between the expiries that bracket 30 and 60 days. Discount rate = FRED DTB3 for the day |
| Term slope | IV30 - IV60 |
| Skew | 60-day 25-delta put IV minus 25-delta call IV (Black-76 forward deltas, each option's own IV), interpolated in time to 60 days. When an expiry's quotes do not bracket 25 delta, the 90% minus 110% forward-moneyness IV difference is used (flagged per stock) |
| IV/RV | IV60 / 20-day close-to-close realised vol ending the day before the session |

## Data sources

- **Stocks, replay**: Massive (formerly Polygon) REST 1-second aggregates, one request per stock per day. They are
  trade-based, so snapshots use the last trade price forward-filled. Quotes (mids) need a Massive Advanced plan.
- **Baseline**: Massive REST 1-minute and daily aggregates.
- **Universe and GICS**: Wikipedia's List of S&P 500 companies (sub-industry), mapped to industry groups with Wikipedia's GICS table.
- **Shares**: SEC cover-page shares from the sp500-forward-fcf-multiple project (caps.csv), with Massive ticker details for share classes it does not split out.
- **Options**: Databento OPRA cbbo-1m files stored locally (D:\databento-opra\data\raw\cbbo-1m), with instrument symbology from the files' own DBN metadata.
- **Live**: Massive delayed WebSocket per-second aggregates (wss://delayed.massive.com/stocks), or Tiingo IEX real-time top of book.

No vendor data, replay files or keys are in this repository. You build replay files from your own data.

## Setup

    python -m pip install -r requirements.txt
    # keys (never committed): MASSIVE_API_KEY=... in /home/box/secrets/massive.env or set MASSIVE_ENV to your .env path
    # optional: Tiingo token in /workspace/.secrets/tiingo_token.txt or TIINGO_TOKEN

## Build a replay file

    python scripts/s01_universe.py                  # needs data/raw/wiki_sp500.html and wiki_gics.html saved from Wikipedia
    python scripts/s02_fetch_massive.py 2026-12-09  # 1 s bars for the day, 1-minute and daily bars for the baseline
    python scripts/s03_baseline.py 2026-12-09
    # options (optional), on the machine that holds the OPRA files:
    #   python scripts/pc_dump_symbology.py <cbbo-1m file> sym_<day>.csv.gz      -> data/opra/
    python scripts/s05a_select_options.py 2026-12-09
    #   python scripts/pc_extract_opra.py <cbbo-1m file> selected_instruments_<day>.csv.gz opra_sel5_<day>.parquet  -> data/opra/
    python scripts/s05_options.py 2026-12-09
    python scripts/s04_build_replay.py 2026-12-09   # writes output/replay_<day>.mvz

docs/index.html is a copy of app/index.html for GitHub Pages (cp app/index.html docs/index.html after edits).

Open it: run python -m http.server 8000 in the repo root, then go to
http://localhost:8000/app/index.html?data=../output/replay_2026-12-09.mvz . Without ?data= the page asks for a local
.mvz file, which is read in the browser and never uploaded.

## Live mode

    python scripts/live_server.py --source massive-delayed            # full universe, 15-minute delayed, back-filled from the open
    python scripts/live_server.py --source tiingo-iex --tickers AAPL,MSFT,NVDA   # real-time IEX mids
    python scripts/live_server.py --source replay --day 2026-12-09 --speed 60    # same engine over a recorded day

The server computes metrics incrementally and pushes one snapshot for every stock each 5 s on ws://127.0.0.1:8765.
In the app press Live (or open index.html?live=1). Live options IV and skew show the last OPRA-derived snapshot with
its age, because no real-time options feed is wired yet.

## GitHub Pages

The app is published at https://4lex-4shaw.github.io/market-visualizer/ . It carries no data: load a local .mvz replay
file or connect it to a live server running on your own machine (ws://localhost:8765).

## Checks

    python scripts/check_app.py output/replay_2026-12-09.mvz     # headless Chrome: console errors, playback, view toggle, lasso, drilldown, screenshots
    python scripts/check_app.py --live ws://127.0.0.1:8765

## Known limitations

- Massive 1-second bars are trade-based; thinly traded names print in well under half of the 5 s buckets, so their
  5 s returns are lumpy and their short-horizon correlation is biased low.
- Options metrics are computed every 5 minutes from 1-minute consolidated BBO snapshots; names with sparse or wide
  quotes have no IV or skew.
- Market cap uses the latest SEC cover shares, not the share count on the session date.
