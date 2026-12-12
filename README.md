# market-visualizer

A new way to watch intraday moves across the S&P 500 at 5-second frequency. The main view (Ribbons 3D) draws the 11
GICS sectors as side-by-side ribbons in an isometric 3D chart, each ribbon as wide as the sector's market cap and indexed
to 100 at the start of a 1d, 7d, 14d, 21d or 28d window, with the sector's turnover drawn underneath and a volume profile
at the right end. Click a sector for its GICS sub-industries, and a sub-industry for its stocks. Every lane has two tracks
underneath: turnover and the number of Benzinga stories.
Two secondary views (Cluster and Risk) place every stock as a circle near the anchor of its GICS industry group and encode
market cap, the last tick, volatility, vol of vol, implied vol, skew and the implied-to-realised vol ratio.

The same metric engine runs on a recorded session (Replay) or on a stream of 1-second bars (Live).

![ribbons 3D, sectors](docs/ribbons_top.png)

![ribbons 3D, Information Technology sub-industries](docs/ribbons_sector.png)

![ribbons 3D, Information Technology stocks grouped by sub-industry](docs/ribbons_grouped.png)

![ribbons 3D, stock tracks (turnover blue, Benzinga stories gold)](docs/ribbons_stock_tracks.png)

![hover linking on the Information Technology sector](docs/ribbons_hover_link.png)

![std devs mode, sectors, 7d](docs/ribbons_sigma_top.png)

![std devs mode, stock hover tooltip with timestamp, index, price and sigma](docs/ribbons_sigma_hover_stock.png)

![hover tooltip with timestamp](docs/ribbons_hover_time.png)

![cluster view](docs/cluster.png)

![risk view, 60d IV vs skew](docs/risk_iv_skew.png)

![drilldown](docs/drilldown.png)

## What you see

**Ribbons 3D** (default tab, key 1)
- **Camera**: orthographic, looking down the (1, 1, 1) diagonal, so time (X), return (Y) and the lanes (Z) sit at 45 degrees
  to the screen. Drag to orbit, right-drag to pan, wheel to zoom. Reset isometric (key I) returns to the start view.
- **Top level**: 11 ribbons, one per GICS sector, cap-weighted and chain-linked (weights = shares x previous price, so a
  5 s return is the cap-weighted mean of its stocks' 5 s returns). Lane width is linear in sector market cap with a floor
  of 4.5% of the depth, so Real Estate and Materials stay visible. The largest sector sits at the back.
- **Sector level**: click a sector ribbon (or zoom past 2.6x while hovering it) to see one ribbon per GICS sub-industry,
  each a cap-weighted index of its stocks built the same way. The Show button (key S) switches to every stock in the
  sector, grouped by sub-industry: each group's stocks are adjacent, groups are separated by a gap, and the group name
  sits at the left end of the group. Sub-industries come from the "GICS Sub-Industry" column of the Wikipedia S&P 500
  constituents table (data/universe.csv, built by s01_universe.py); 128 sub-industries cover the 503 stocks.
- **Sub-industry level**: click a sub-industry ribbon for its stocks. The breadcrumb, Esc or Backspace goes back one level.
  Sub-industry and stock lane widths are proportional to the square root of market cap (floors 2.5% and 1.2%), because
  linear widths would leave small lanes under a pixel wide.
- **Height**: every ribbon (sector, sub-industry and stock) is indexed to 100 at the first point of the window; the axis on
  the back wall shows index levels. Ribbons are flat strips in the lane colour with no fills or walls underneath. The head
  box at each ribbon's leading edge flashes green or red on every 5 s tick, and its label follows it.
- **Turnover track** (blue-tinted bars under each ribbon): dollar volume divided by market cap at that moment, as % of cap per
  hour, so bars of different lengths and lanes are comparable. Sector lanes use the sector's total, sub-industry lanes the
  sub-industry's, and stock lanes the stock's own volume and cap (stock views: sub-industry drill-down and grouped stocks).
  Bars are at least 1 minute long. The bar scale is the 98th percentile of the bars in view (stated on the floor at the front
  left); the opening and closing auction minutes exceed it and are clipped.
- **News track** (gold bars, beside the turnover bars): the number of Benzinga stories in each bar's time span, for every
  lane at every level (a group counts a story once however many of its members it names). Bar height is relative to the
  largest count in view (minimum scale 4). Hover a gold bar to list its headlines with times in ET. Relevance rule: a story
  counts for a ticker when Benzinga tags that ticker and tags at most 5 tickers in total, which drops roundups and
  watchlists (11% of the stories that name an S&P 500 stock). Benzinga's data carries no primary-ticker flag. Stories
  published outside market hours (pre-market, after the close, weekends, holidays) are counted in the next session's opening
  bar, because the time axis has no overnight; hovering shows their real times.
- **Volume profile**: to the right of each group's newest endpoint, separated from it by a gap, a horizontal histogram of the same turnover summed over the
  window by the group's index level (24 bins over the visible index range). Bar length is relative to the largest bin in view.
  The hover tooltip gives the window's total turnover as % of the group's cap.
- **Dollar volume**: volume x VWAP of each Massive 1-second bar, summed per stock per 5 s bucket (history: per minute, log-quantised
  to 16 bits, 0.04% error); group turnover is the sum over its members. Odd lots are included because Massive aggregates include them.
- **Windows**: 1d / 7d / 14d / 21d / 28d. 1d is the viewed session at every 5 s close, indexed to 100 at the prior close; it
  widens as the session runs rather than scrolling. The other windows are that many trading sessions of 5 s steps (4,680
  per full session) and scroll.
- **Price / Std devs**: the toggle next to the window buttons switches the vertical axis. Price is the indexed view
  (window start = 100). Std devs plots each series' move since the window start in units of its own volatility:
  ln(P_t / P_start) / (sigma_t * sqrt(elapsed minutes)). sigma_t is strictly causal: it is the sample standard deviation (n - 1)
  of that series' own 1-minute log returns over a trailing lookback that ends at t and is as long as the selected window
  (one session on 1d, otherwise 7, 14, 21 or 28 sessions). The lookback uses history from before the window start where it
  exists (history begins 2026-10-29) and is a shorter expanding lookback where less exists. Only completed 1-minute returns
  whose minute end is at or before t are used, so a point inside a minute does not include that minute's unfinished return,
  and each return uses only bars up to its end. A point with fewer than 30 returns is not drawn. The returns are sampled at
  every 1-minute boundary (history is stored at 1-minute closes, today at every 12th 5 s point, carrying the last price
  forward), so the mix of 5 s and decimated drawing never enters sigma. Prefix sums of the returns and their squares make
  each lookup fast. Sectors and sub-industries use their own index series. Everything is recomputed on every rebuild, so the
  values follow the rolling window, window changes and live ticks, and stay causal. Lane labels show the latest value, the
  back-wall axis shows sigma ticks, the tooltip shows the value and the causal 1-minute sigma at the hovered time and latest,
  and the info line states the definition. The volume profile bins stay binned by indexed level and are placed on the sigma
  axis at ln(level) / (sigma_now * sqrt(minutes from the window start to the newest point)), using the causal sigma at the
  newest point. scripts/check_ribbons.py includes a no-lookahead test: it records sigma_t, truncates the data at a random
  step, recomputes, and checks that every sigma_t at or before that step is unchanged, at sector, sub-industry and stock
  level on 1d, 7d and 28d.
- **Cutoff split**: every lane (ribbon, turnover bars, news bars) has a physical gap of 6 units along the time axis at the
  boundary where the decimated history meets the full 5 s last hour. The cutoff is the last bucket end at or before one hour
  ago (exactly one hour ago on 1d). Short yellow ticks on each lane's tracks, dashed lines on the floor and the label
  "cutoff: last N min at 5 s" mark it. The gap appears whenever at least one hour of the session has passed and there is
  history before the cutoff, on every window including 1d, and in both Time: focus and Time: linear.
- **Faded tracks**: turnover, news and volume profile bars are drawn faded (blended toward the background, opacity 0.55 to
  0.6) so they do not crowd the price ribbons; the hovered lane's bars return to full strength.
- **Hover timestamps**: every tooltip (ribbon, turnover bar, news bar, volume profile) shows the ET time under the cursor,
  taken from the nearest drawn data point or bar to the cursor along the time axis. In the 5 s region (1d, or after the
  cutoff) it is the exact time to the second, e.g. Dec 9, 2026 12:24:50 ET. In decimated history the ribbon tooltip gives
  the bucket close and the span the bucket covers, e.g. Dec 7, 2026 11:20:00 to 11:25:00 ET. Turnover and news bars show
  the span the bar covers, and the volume profile shows the window range it covers. The tooltip also shows the indexed
  level (latest, and at the hovered time), the stock price at the hovered time, and the sigma value at the hovered time
  and latest.
- **FIFO**: on every 5 s tick the newest point enters at the right edge and the oldest leaves the left edge; between ticks
  the whole chart slides one step left so the motion is continuous. In Replay the tick rate follows the playback speed.
- **Time axis**: Time: focus (default) gives the last hour 11% of the width so 5 s moves are visible next to four weeks
  of history; Time: linear spaces all trading time evenly. Overnight gaps are removed in both.
- **Hover linking**: hovering a lane's ribbon, its turnover bars, its news bars, its volume profile or its label highlights all
  of them together (brighter colours and a white outlined label) and dims every other lane. It works at every level: sector,
  sub-industry, stock, and grouped stocks. Hovering a gold bar also lists its headlines. Clicking a label acts like clicking the ribbon.
- **Labels** are re-projected from their 3D anchors (the head box for lanes, the left end for groups, the axes for axis text)
  on every rendered frame, so they stay attached through orbit, pan, zoom, damping and the drill animation. A label tries
  several offsets around its anchor to avoid others; labels behind the camera or off screen are hidden.
- **Click a stock** to open the same drilldown panel as the other views: intraday price, correlation,
  relative vol, 60d and 30d IV, IV/RV, skew and the link to its 3-statement model in Google Sheets.

**Decimation** (what is drawn, and why). The browser holds 1-minute closes for the 28 prior sessions (built from Massive
1-second bars) and every 5 s close for the current session. A 28-day window at 5 s would be 131,040 points per ribbon and
about 10 million vertices at sector level, so the view draws:
- the last hour (720 steps) at full 5 s resolution;
- older data as the close of fixed buckets: 5 minutes (7d), 10 minutes (14d), 15 minutes (21d), 20 minutes (28d);
- 1d: no decimation, every 5 s close of the session (up to 4,681 points per ribbon).
Buckets are aligned to absolute trading time, so a point does not change value as the window scrolls; one bucket drops off
the left edge each time a whole bucket of new steps has arrived. Every drawn point is a real close at that timestamp (no
averaging or smoothing), so drawn highs and lows inside a bucket can be missed. The info line at the bottom left states
the bucket size in use. About 1,260 points per ribbon are drawn in the 7d to 28d windows. Turnover is never decimated: each bar sums every
underlying row it covers.

**Cluster view** (key 2)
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

**Risk view** (key 3; V toggles Cluster and Risk): a scatter with selectable axes: relative vol, vol of vol, 60d IV, IV/RV, skew, correlation.
Drag on empty space to lasso; the selection stays highlighted when you switch views. Esc clears.

**Drilldown**: click a stock for its intraday price, correlation, relative vol, 60d and 30d IV, IV/RV and skew over the
session, plus a link to its 3-statement earnings model in Google Sheets.

Controls: Play/Pause (Space), speed 1x / 10x / 60x, time scrubber, arrow keys jump one minute, clock in ET, SPY and the
cap-weighted constituent return as the index readout.

## Benzinga news

Source: Alex's Massive "Benzinga News" add-on, GET https://api.massive.com/benzinga/v2/news (his full-record archive is at
D:/massive-benzinga on his PC, 2009-04 to 2026-12-07). scripts/s08_fetch_news.py caches headline fields only (id, published,
title, tickers, channels) per UTC day in data/raw/benzinga (never committed; licensed). The endpoint is real time: new stories
appeared 1 to 4 seconds after their published timestamp in a test, with a stray one at 60 s. There is no WebSocket for it on Massive.
Live mode: live_server.py loads the cached stories at start, then polls the endpoint every 10 s and pushes new ones; the info
line shows the latest story time. Prices on the massive-delayed feed run 15 minutes behind, and the news bars only show stories
up to the price clock.

    python scripts/s08_fetch_news.py 2026-10-01      # cache headlines from a date to today (a finished day is never refetched)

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
    # 28 prior sessions of 1 s bars for the Ribbons 3D history (about 17 minutes and 1.1 GB for 30 sessions x 504 tickers)
    python scripts/s06_fetch_history.py 2026-10-29 2026-12-10   # cache: data/raw/sec_hist/<day>/sec/<ticker>.json.gz
    python scripts/s08_fetch_news.py 2026-10-01      # Benzinga headlines (needs the Benzinga News add-on on the Massive key)
    python scripts/s07_build_history.py 2026-10-29 2026-12-10   # 5 s close and dollar-volume grids: data/derived/hist5s/<day>.npz and <day>_dv.npz
    python scripts/s04_build_replay.py 2026-12-09   # writes output/replay_<day>.mvz (adds 1-minute closes and per-stock dollar volume for the 28 prior sessions, 5 s dollar volume for the day, and the Benzinga headlines; about 37 MB)

docs/ holds a copy of app/index.html, app/ribbons.js and app/vendor/ (three.js r170, MIT) for GitHub Pages; copy them after edits.

Open it: run python -m http.server 8000 in the repo root, then go to
http://localhost:8000/app/index.html?data=../output/replay_2026-12-09.mvz . Without ?data= the page asks for a local
.mvz file, which is read in the browser and never uploaded.

## Live mode

    python scripts/live_server.py --source massive-delayed            # full universe, 15-minute delayed, back-filled from the open
    python scripts/live_server.py --source tiingo-iex --tickers AAPL,MSFT,NVDA   # real-time IEX last prices
    python scripts/live_server.py --source replay --day 2026-12-09 --speed 60    # same engine over a recorded day

On start the server loads the 28 most recent sessions before --day that exist in data/derived/hist5s (run s06 and
s07 first; the info line shows the first and last history session) and sends them with today's frames so the ribbons open with full history.
The server computes metrics incrementally and pushes one snapshot for every stock each 5 s on ws://127.0.0.1:8765.
In the app press Live (or open index.html?live=1). Live options IV and skew show the last OPRA-derived snapshot with
its age, because no real-time options feed is wired yet.

## GitHub Pages

The app is published at https://4lex-4shaw.github.io/market-visualizer/ . It carries no data: load a local .mvz replay
file or connect it to a live server running on your own machine (ws://localhost:8765).

## Checks

    python scripts/check_app.py output/replay_2026-12-09.mvz     # headless Chrome: console errors, playback, view toggle, lasso, drilldown, screenshots
    python scripts/check_app.py --live ws://127.0.0.1:8765
    python scripts/check_ribbons.py output/replay_2026-12-09.mvz # Ribbons 3D: FIFO, windows, drill-down, stock panel, screenshots
    python scripts/check_ribbons.py --live ws://127.0.0.1:8765

## Known limitations

- The Tiingo IEX source sends last prices only, so turnover in that mode covers only the Massive back-fill of the session. News polling works in every live source.
- Group market cap for turnover uses SEC cover shares times the live price, so buybacks and issuance since the filing are not reflected.

- Massive 1-second bars are trade-based; thinly traded names print in well under half of the 5 s buckets, so their
  5 s returns are lumpy and their short-horizon correlation is biased low.
- Options metrics are computed every 5 minutes from 1-minute consolidated BBO snapshots; names with sparse or wide
  quotes have no IV or skew.
- Ribbons 3D shows prior sessions at 1-minute resolution in the browser (5 s grids exist on disk), to keep the replay
  file at about 24 MB and the live init message small. Only the current session is at 5 s.
- History sessions skip 2026-11-26 (Thanksgiving); 2026-11-27 is a half session (2,520 steps).
- Market cap uses the latest SEC cover shares, not the share count on the session date.
