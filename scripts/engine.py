"""Incremental 5-second metric engine. The same class runs on a replay (s03_build_replay.py) and on a live stream
(live_server.py): call step(prices) once per 5-second snapshot with the latest real price per stock (NaN = no print yet).

Per stock, vectorised over N stocks:
  r5        log return over the last 5 s (0 when the stock did not print)
  tick_sig  r5 / sigma5_prev, where sigma5_prev is the EWMA 5 s vol before this update (clipped to +/-8)
  var5      EWMA of r5^2, half-life VOL_HL steps, seeded with the same-time-of-day baseline
  vol       annualised sqrt(var5 * 4680 * 252)
  relvol    sqrt(var5 / base_var5[time of day])
  rv1m      rolling 1-minute realised vol (last 12 r5), sampled every step into a 1-hour ring buffer (720)
  vov       std(rv1m over last hour) / mean(rv1m over last hour), then EWMA-smoothed with half-life VOV_HL steps
  corr      EWMA correlation (half-life CORR_HL steps) of the stock's 60 s return with the leave-one-out,
            cap-weighted 60 s return of its GICS industry group; updated every step on overlapping 30 s returns,
            seeded from 1-minute returns over the prior 20 sessions.
"""
import numpy as np

STEPS_PER_DAY = 4680  # 6.5 h / 5 s
ANN = STEPS_PER_DAY * 252
VOL_HL, CORR_HL, VOV_HL = 60, 360, 120   # 5 min, 30 min, 10 min
CORR_K = 12                              # 60 s returns (coarser returns limit the Epps effect on sparse names)
VOV_WIN, RV_WIN = 720, 12                # 1 hour of 1-minute vols

def lam(hl): return 0.5 ** (1.0 / hl)

class Engine:
    def __init__(self, group_idx, weights, base_var5, seed):
        """group_idx: (N,) int industry-group id; weights: (N,) cap weights; base_var5: (N, 390) baseline per-5s
        variance by minute of day; seed: dict with cxx, cyy, cxy (N,) at the CORR_K return scale."""
        self.N = len(group_idx); self.g = np.asarray(group_idx); self.w = np.asarray(weights, float)
        self.G = int(self.g.max()) + 1
        self.base = np.asarray(base_var5, float)
        self.var5 = self.base[:, 0].copy()
        self.cxx, self.cyy, self.cxy = (np.asarray(seed[k], float).copy() for k in ("cxx", "cyy", "cxy"))
        self.hist = np.full((CORR_K + 1, self.N), np.nan)   # last CORR_K+1 log prices
        self.r2buf = np.zeros((RV_WIN, self.N)); self.rvbuf = np.full((VOV_WIN, self.N), np.nan)
        self.vov = np.full(self.N, np.nan); self.lp = np.full(self.N, np.nan); self.k = 0

    def step(self, prices, minute_of_day):
        lp_new = np.log(np.asarray(prices, float))
        have = np.isfinite(lp_new)
        lp = np.where(have, lp_new, self.lp)
        r5 = np.where(np.isfinite(self.lp) & np.isfinite(lp), lp - self.lp, 0.0)
        self.lp = lp
        m = int(np.clip(minute_of_day, 0, 389)); base = self.base[:, m]
        sig_prev = np.sqrt(self.var5)
        tick = np.clip(np.where(sig_prev > 0, r5 / sig_prev, 0.0), -8, 8)
        a = lam(VOL_HL); self.var5 = a * self.var5 + (1 - a) * r5 * r5
        relvol = np.sqrt(self.var5 / base)
        vol = np.sqrt(self.var5 * ANN)
        # vol of vol
        self.r2buf[self.k % RV_WIN] = r5 * r5
        rv1 = np.sqrt(self.r2buf.sum(0) / RV_WIN * ANN)
        self.rvbuf[self.k % VOV_WIN] = rv1 if self.k >= RV_WIN - 1 else np.nan
        n_ok = np.isfinite(self.rvbuf).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            mu = np.nanmean(self.rvbuf, 0) if n_ok.max() > 0 else np.full(self.N, np.nan)
            sd = np.nanstd(self.rvbuf, 0) if n_ok.max() > 0 else np.full(self.N, np.nan)
            raw = np.where((n_ok >= 60) & (mu > 0), sd / mu, np.nan)
        b = lam(VOV_HL)
        self.vov = np.where(np.isfinite(self.vov), np.where(np.isfinite(raw), b * self.vov + (1 - b) * raw, self.vov), raw)
        # correlation with leave-one-out cap-weighted group basket, CORR_K-step returns
        self.hist = np.roll(self.hist, -1, 0); self.hist[-1] = lp
        x = self.hist[-1] - self.hist[0]
        okx = np.isfinite(x); x0 = np.where(okx, x, 0.0); w = np.where(okx, self.w, 0.0)
        S = np.bincount(self.g, w * x0, self.G); W = np.bincount(self.g, w, self.G)
        den = W[self.g] - w
        y = np.where(den > 0, (S[self.g] - w * x0) / np.where(den > 0, den, 1), np.nan)
        upd = okx & np.isfinite(y) & (self.k >= CORR_K)
        c = lam(CORR_HL)
        self.cxx = np.where(upd, c * self.cxx + (1 - c) * x0 * x0, self.cxx)
        self.cyy = np.where(upd, c * self.cyy + (1 - c) * np.nan_to_num(y) ** 2, self.cyy)
        self.cxy = np.where(upd, c * self.cxy + (1 - c) * x0 * np.nan_to_num(y), self.cxy)
        with np.errstate(invalid="ignore", divide="ignore"):
            corr = np.clip(self.cxy / np.sqrt(self.cxx * self.cyy), -1, 1)
        self.k += 1
        return dict(price=np.exp(lp), r5=r5, tick=tick, vol=vol, relvol=relvol, vov=self.vov.copy(), corr=corr)
