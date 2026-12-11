// market-visualizer: 3D ribbon view (three.js). Sectors, GICS sub-industries and stocks side by side as cap-width ribbons,
// indexed to 100 at the start of a trailing 1/7/14/21/28-session window, with a turnover track under every group ribbon
// and a turnover-by-price volume profile at its right end. Isometric orthographic camera.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const SECTOR_COLORS = { "Information Technology": "#4f8ff7", "Financials": "#36c26b", "Health Care": "#e05a8a", "Consumer Discretionary": "#f2a03d",
  "Communication Services": "#a874f0", "Industrials": "#8fa6bf", "Consumer Staples": "#d9cb4c", "Energy": "#e8653f", "Utilities": "#3cc7c7",
  "Real Estate": "#c28c5c", "Materials": "#86c653" };
const L = 120, DZ = 72, HY = 24, VH = 7, Y0 = VH + 3, STEPS_DAY = 4680, RECENT = 720, FOCUS_SHARE = 0.22;
const BUCKET = { 1: 1, 7: 60, 14: 120, 21: 180, 28: 240 };   // drawn bar size in 5 s steps: 5 s, 5, 10, 15, 20 minutes
const PROF_X = L + 2.5, PROF_LEN = 14, NBINS = 24;

const RB = { ready: false, active: false, days: 7, focus: true, level: "top", sector: -1, sub: -1, showStocks: false, lanes: [], owners: [], anim: null, hover: -1,
  N: 0, H: 0, k: -1, live: false, lastTickWall: performance.now(), yScale: 1, yTarget: 1, yLo: 0, yLoT: 0, sel: null };
window.RB = RB;

// ---------- scene ----------
const wrap = document.getElementById("three");
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1)); renderer.setClearColor(0x0b0e14);
wrap.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.OrthographicCamera(-100, 100, 60, -60, -2000, 4000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.12; controls.zoomSpeed = 1.1; controls.screenSpacePanning = true;
const CENTER = new THREE.Vector3(L / 2 + 4, Y0 / 2 + 6, DZ / 2);
const BIG = new THREE.Sphere(new THREE.Vector3(L / 2, 10, DZ / 2), 400);
function resetIso() {
  const d = new THREE.Vector3(1, 1, 1).normalize().multiplyScalar(400);   // equal angles to X, Y and Z (isometric)
  camera.position.copy(CENTER).add(d); camera.zoom = 1; camera.up.set(0, 1, 0); controls.target.copy(CENTER); camera.updateProjectionMatrix(); controls.update();
}
function resize() {
  const w = wrap.clientWidth, h = wrap.clientHeight; if (!w || !h) return;
  renderer.setSize(w, h, false); renderer.domElement.style.width = w + "px"; renderer.domElement.style.height = h + "px";
  const half = 68, asp = w / h; camera.left = -half * asp; camera.right = half * asp; camera.top = half; camera.bottom = -half; camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
const world = new THREE.Group(); scene.add(world);
const content = new THREE.Group(); world.add(content);       // shifted one 5 s step between ticks (FIFO scroll)
const floor = new THREE.Mesh(new THREE.PlaneGeometry(L + 6, DZ + 6), new THREE.MeshBasicMaterial({ color: 0x111723, transparent: true, opacity: 0.9, side: THREE.DoubleSide, depthWrite: false }));
floor.rotation.x = -Math.PI / 2; floor.position.set(L / 2, -0.03, DZ / 2); world.add(floor);
const gridGeo = new THREE.BufferGeometry(); const gridLines = new THREE.LineSegments(gridGeo, new THREE.LineBasicMaterial({ color: 0x2a3446, transparent: true, opacity: 0.8 })); world.add(gridLines);
const seamGeo = new THREE.BufferGeometry(); const seam = new THREE.LineSegments(seamGeo, new THREE.LineDashedMaterial({ color: 0xffd84d, dashSize: 1.2, gapSize: 1.2, transparent: true, opacity: 0.7 })); world.add(seam);
// price ribbons: flat top strip in the lane colour plus an edge line (no walls, no return tint)
const topGeo = new THREE.BufferGeometry(), lineGeo = new THREE.BufferGeometry(), volGeo = new THREE.BufferGeometry(), profGeo = new THREE.BufferGeometry();
const topMesh = new THREE.Mesh(topGeo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, opacity: 0.55, depthWrite: false }));
const lineMesh = new THREE.LineSegments(lineGeo, new THREE.LineBasicMaterial({ vertexColors: true }));
const volMesh = new THREE.Mesh(volGeo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, opacity: 0.85 }));
const profMesh = new THREE.Mesh(profGeo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, opacity: 0.8 }));
content.add(topMesh, lineMesh, volMesh); world.add(profMesh);
RB.geo = { topGeo, lineGeo, volGeo, profGeo }; RB.scene = scene;
for (const o of [topMesh, lineMesh, volMesh, profMesh, gridLines, seam]) o.frustumCulled = false;
const headGeo = new THREE.BoxGeometry(1.4, 1.4, 1); const headMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
let heads = null;
const overlay = document.getElementById("threeLabels");
function lab(cls) { const d = document.createElement("div"); d.className = "lab " + (cls || ""); overlay.appendChild(d); return d; }

// ---------- data ----------
function setData(meta, histArr, todayAccess, todayN, live, histDv, todayDv) {
  const N = meta.N; RB.N = N; RB.meta = meta; RB.live = live;
  RB.shares = Float64Array.from(meta.shares);
  const caps = meta.shares.map((s, i) => s * meta.prev_close[i]); RB.caps0 = caps;
  const secNames = [...new Set(meta.sector)];
  const subNames = meta.subs || secNames, subOf = meta.sub || meta.sector.map(s => secNames.indexOf(s));
  RB.hasDv = !!(meta.subs && (histDv || todayDv)); RB.G = subNames.length; RB.subOf = Int16Array.from(subOf);
  RB.subs = subNames.map((name, g) => ({ name, g, members: [], cap: 0 }));
  for (let i = 0; i < N; i++) { const sb = RB.subs[subOf[i]]; sb.members.push(i); sb.sec = meta.sector[i]; if (isFinite(caps[i])) sb.cap += caps[i]; }
  RB.subs.forEach(sb => sb.members.sort((a, b) => caps[b] - caps[a]));
  RB.sectors = secNames.map(name => { const subs = RB.subs.filter(sb => sb.sec === name).sort((a, b) => b.cap - a.cap);
    return { name, subs: subs.map(sb => sb.g), cap: subs.reduce((a, sb) => a + sb.cap, 0), members: subs.flatMap(sb => sb.members) }; }).sort((a, b) => b.cap - a.cap);
  RB.sectors.forEach((sec, j) => sec.subs.forEach(g => RB.subs[g].j = j));
  const h = meta.hist; RB.H = h ? histArr.length / N : 0; RB.hist = histArr; RB.histDv = histDv; RB.todayDv = todayDv;
  RB.histTau = new Float64Array(RB.H); let off = 0, q = 0;
  if (h) for (const s of h.sessions) { for (let m = 0; m < s.n; m++) RB.histTau[q++] = off + (m + 1) * 12; off += s.n * 12; }
  RB.histSteps = off; RB.histSessions = h ? h.sessions : [];
  RB.todayAccess = todayAccess; RB.todayN = todayN;
  const cap = RB.H + 4700, G = RB.G, J = RB.sectors.length;
  RB.subIdx = [...Array(G)].map(() => new Float64Array(cap)); RB.subCap = [...Array(G)].map(() => new Float64Array(cap)); RB.subTov = [...Array(G)].map(() => new Float32Array(cap));
  RB.secIdx = [...Array(J)].map(() => new Float64Array(cap)); RB.secCap = [...Array(J)].map(() => new Float64Array(cap)); RB.secTov = [...Array(J)].map(() => new Float32Array(cap));
  RB.lastP = new Float64Array(N).fill(NaN); RB.nIdx = 0;
  RB.sNum = new Float64Array(G); RB.sDen = new Float64Array(G); RB.sCap = new Float64Array(G);
  for (let p = 0; p < RB.H + todayN; p++) pushIndex(p);
  RB.yInit = false; RB.ready = true; RB.level = "top"; RB.sector = -1; RB.sub = -1; layoutLanes(false); updateCrumb(); resetIso();
}
function rowAt(p) { return p < RB.H ? RB.hist.subarray(p * RB.N, (p + 1) * RB.N) : RB.todayAccess(p - RB.H); }
function dvAt(p) { const G = RB.G; if (p < RB.H) return RB.histDv ? RB.histDv.subarray(p * G, (p + 1) * G) : null; return RB.todayDv ? RB.todayDv(p - RB.H) : null; }
function pushIndex(p) {   // chain-linked cap-weighted indices (weights = shares x previous price), group caps and turnover
  if (p >= RB.subIdx[0].length) return;
  const row = rowAt(p), N = RB.N, G = RB.G, sh = RB.shares, lp = RB.lastP, sN = RB.sNum, sD = RB.sDen, sC = RB.sCap, so = RB.subOf;
  sN.fill(0); sD.fill(0); sC.fill(0);
  for (let i = 0; i < N; i++) { const a = lp[i], b = row[i], s = sh[i]; if (!isFinite(s)) continue;
    if (isFinite(a) && isFinite(b) && a > 0) { const w = s * a; sN[so[i]] += w * (b / a - 1); sD[so[i]] += w; }
    const c = isFinite(b) ? b : a; if (isFinite(c)) sC[so[i]] += s * c; }
  const dv = dvAt(p);
  for (let g = 0; g < G; g++) { const A = RB.subIdx[g]; A[p] = p === 0 ? 100 : A[p - 1] * (1 + (sD[g] > 0 ? sN[g] / sD[g] : 0)); RB.subCap[g][p] = sC[g];
    RB.subTov[g][p] = dv && sC[g] > 0 ? (dv[g] || 0) / sC[g] : 0; }
  RB.sectors.forEach((sec, j) => { let n = 0, d = 0, c = 0, v = 0; for (const g of sec.subs) { n += sN[g]; d += sD[g]; c += sC[g]; if (dv) v += dv[g] || 0; }
    const A = RB.secIdx[j]; A[p] = p === 0 ? 100 : A[p - 1] * (1 + (d > 0 ? n / d : 0)); RB.secCap[j][p] = c; RB.secTov[j][p] = c > 0 ? v / c : 0; });
  for (let i = 0; i < N; i++) if (isFinite(row[i])) lp[i] = row[i];
  RB.nIdx = p + 1;
}
function tauOf(p) { return p < RB.H ? RB.histTau[p] : RB.histSteps + (p - RB.H + 1); }
function lastIdx(tau, hiP) { let lo = 0, hi = hiP; if (tauOf(0) > tau) return -1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (tauOf(m) <= tau) lo = m; else hi = m - 1; } return lo; }
function seriesOf(o) { return o.kind === "sector" ? RB.secIdx[o.ref] : o.kind === "sub" ? RB.subIdx[o.ref] : null; }
function tovOf(o) { return o.kind === "sector" ? RB.secTov[o.ref] : RB.subTov[o.ref]; }

// ---------- lanes ----------
function shade(base, rank) { const c = new THREE.Color(base); const hsl = {}; c.getHSL(hsl); c.setHSL(hsl.h, Math.min(0.9, hsl.s), Math.max(0.3, Math.min(0.72, hsl.l + (rank % 2 ? -0.1 : 0.06) - Math.min(0.12, rank * 0.006)))); return c; }
function layoutLanes(animateFrom) {
  // items carry kind (sector | sub | stock), ref, name, width weight, colour and the group they belong to
  let items = [], groups = [];
  if (RB.level === "top") RB.sectors.forEach((sec, j) => { items.push({ kind: "sector", ref: j, name: sec.name, w: sec.cap, color: new THREE.Color(SECTOR_COLORS[sec.name] || "#9aa"), cap: sec.cap, grp: j }); groups.push(j); });
  else {
    const sec = RB.sectors[RB.sector], base = SECTOR_COLORS[sec.name] || "#9aa";
    const subs = RB.level === "sub" ? [RB.sub] : sec.subs;
    if (RB.level === "sector" && !RB.showStocks) subs.forEach((g, r) => { const sb = RB.subs[g]; items.push({ kind: "sub", ref: g, name: sb.name, w: Math.sqrt(Math.max(1, sb.cap)), color: shade(base, r), cap: sb.cap, grp: g }); groups.push(g); });
    else subs.forEach((g, r) => { groups.push(g); RB.subs[g].members.forEach((i, k) => items.push({ kind: "stock", ref: i, i, name: RB.meta.tickers[i], w: Math.sqrt(Math.max(1, RB.caps0[i] || 1)), color: shade(base, r * 3 + k), cap: RB.caps0[i], grp: g })); });
  }
  const tot = items.reduce((a, b) => a + b.w, 0), minW = (RB.level === "top" ? 0.045 : items[0] && items[0].kind === "sub" ? 0.025 : 0.012) * tot;
  items.forEach(it => it.w = Math.max(it.w, minW));
  const tot2 = items.reduce((a, b) => a + b.w, 0), gap = 0.18, stockMode = items.length && items[0].kind === "stock";
  const groupGap = stockMode && groups.length > 1 ? 0.035 * tot2 : 0;         // extra space between sub-industry groups
  const unit = DZ / (tot2 * (1 + gap) + groupGap * (groups.length - 1)); let z = 0, prevG = null;
  for (const it of items) { if (stockMode && prevG !== null && it.grp !== prevG) z += groupGap * unit; prevG = it.grp;
    const w = it.w * unit; it.z0 = z + w * gap / 2; it.z1 = it.z0 + w; z += w * (1 + gap); }
  if (animateFrom) { for (const it of items) { it.tz0 = it.z0; it.tz1 = it.z1; it.z0 = animateFrom.z0; it.z1 = animateFrom.z1; } RB.anim = { t0: performance.now(), dur: 750, items }; }
  RB.lanes = items;
  // turnover owners: each sector or sub-industry ribbon owns its track; in stock mode each sub-industry group does
  RB.owners = stockMode ? groups.map(g => { const ls = items.filter(it => it.grp === g); return { kind: "sub", ref: g, name: RB.subs[g].name, lanes: ls, color: ls[0].color }; })
    : items.map(it => ({ kind: it.kind, ref: it.ref, name: it.name, lanes: [it], color: it.color }));
  overlay.innerHTML = "";
  RB.labels = items.map(it => { const d = lab(it.kind); d.style.borderLeftColor = "#" + it.color.getHexString(); return d; });
  RB.grpLabels = stockMode ? RB.owners.map(o => { const d = lab("grp"); d.style.borderLeftColor = "#" + o.color.getHexString(); d.textContent = o.name; return d; }) : [];
  if (heads) { content.remove(heads); heads.dispose(); }
  heads = new THREE.InstancedMesh(headGeo, headMat, Math.max(1, items.length)); heads.instanceMatrix.setUsage(THREE.DynamicDrawUsage); heads.frustumCulled = false; content.add(heads);
  rebuild(true);
}
// ---------- point selection (honest decimation) ----------
let selIdx = null, selX = null, selN = 0;
function selectPoints() {
  const nowP = Math.min(RB.nIdx - 1, RB.H + RB.k); if (nowP < 1) return false;
  const tauNow = tauOf(nowP), one = RB.days === 1;
  // 1d: the viewed session from the prior close to now, every 5 s point; otherwise a trailing window of whole sessions
  const W = one ? Math.max(12, tauNow - RB.histSteps) : RB.days * STEPS_DAY, tauStart = tauNow - W, focus = RB.focus && W > 2 * RECENT, tauR = focus ? tauNow - RECENT : tauStart, B = BUCKET[RB.days];
  const idx = [];
  if (one) { for (let p = Math.max(0, Math.min(RB.H - 1, nowP - 1)); p <= nowP; p++) idx.push(p); }
  else { let p0 = lastIdx(tauStart, nowP); p0 = p0 < 0 ? 0 : (tauOf(p0) < tauStart ? p0 + 1 : p0); idx.push(p0);
    for (let e = Math.floor(tauStart / B) * B + B; e <= tauR; e += B) { const p = lastIdx(e, nowP); if (p > idx[idx.length - 1]) idx.push(p); }
    const pr = lastIdx(tauR, nowP) + 1; for (let p = Math.max(pr, idx[idx.length - 1] + 1); p <= nowP; p++) idx.push(p); }
  selN = idx.length; selIdx = Int32Array.from(idx); selX = new Float32Array(selN);
  const xs = t => { t = Math.max(t, tauStart); return focus ? (t <= tauR ? L * (1 - FOCUS_SHARE) * (t - tauStart) / (W - RECENT) : L * (1 - FOCUS_SHARE) + L * FOCUS_SHARE * (t - tauR) / RECENT) : L * (t - tauStart) / W; };
  for (let n = 0; n < selN; n++) selX[n] = xs(tauOf(idx[n]));
  RB.xs = xs; RB.focusOn = focus; RB.W = W;
  RB.tauNow = tauNow; RB.tauStart = tauStart; RB.tauR = tauR; RB.nowP = nowP;
  RB.dxStep = one ? 0 : focus ? L * FOCUS_SHARE / RECENT : L / W;
  return true;
}
function laneValues(it, out) {   // value / value at the window start (1 = index 100)
  const S = seriesOf(it); let last = NaN;
  for (let n = 0; n < selN; n++) { const p = selIdx[n]; let v = S ? S[p] : rowAt(p)[it.i]; if (!isFinite(v)) v = last; out[n] = v; if (isFinite(v)) last = v; }
  let base = NaN; for (let n = 0; n < selN; n++) if (isFinite(out[n])) { base = out[n]; break; }
  for (let n = 0; n < selN; n++) out[n] = isFinite(out[n]) && base > 0 ? out[n] / base : NaN;
}
// turnover: bars of at least one minute along the time axis, and the volume profile by indexed price level
function computeTurnover() {
  const p0 = selIdx[0], p1 = selIdx[selN - 1];
  let lo = Infinity, hi = -Infinity; for (const v of vals) for (let n = 0; n < selN; n++) { const x = v[n]; if (isFinite(x)) { if (x < lo) lo = x; if (x > hi) hi = x; } }
  if (!isFinite(lo)) { lo = 0.99; hi = 1.01; } if (hi - lo < 0.002) { const m = (hi + lo) / 2; lo = m - 0.001; hi = m + 0.001; }
  RB.vLo = lo; RB.vHi = hi;
  let maxRate = 0, maxBin = 0;
  for (const o of RB.owners) {
    const T = tovOf(o), S = seriesOf(o), base = S[p0] || S[p0 + 1];
    o.bars = []; o.bins = new Float32Array(NBINS); o.total = 0;
    let acc = 0, span = 0, x0 = selX[0];
    for (let n = 1; n < selN; n++) {
      for (let p = selIdx[n - 1] + 1; p <= selIdx[n]; p++) { const t = T[p]; acc += t; o.total += t;
        const b = Math.floor((S[p] / base - lo) / (hi - lo) * NBINS); o.bins[Math.max(0, Math.min(NBINS - 1, b))] += t; }
      span += tauOf(selIdx[n]) - tauOf(selIdx[n - 1]);
      if (span >= 12 || n === selN - 1) { const rate = span > 0 ? acc / span * 720 : 0; o.bars.push([x0, selX[n], rate]); if (rate > maxRate) maxRate = rate; acc = 0; span = 0; x0 = selX[n]; }
    }
    for (const v of o.bins) if (v > maxBin) maxBin = v;
  }
  // bar height scale: 98th percentile of bar rates in view, so open and close auction minutes do not flatten the rest; taller bars are clipped
  const rates = RB.owners.flatMap(o => o.bars.map(b => b[2])).filter(r => r > 0).sort((a, b) => a - b);
  RB.maxRate = rates.length ? rates[Math.min(rates.length - 1, Math.floor(rates.length * 0.98))] : 0; RB.peakRate = maxRate; RB.maxBin = maxBin;
}
// ---------- geometry ----------
function ensureAttr(geo, name, n, size) { let a = geo.getAttribute(name); if (!a || a.count < n) { a = new THREE.BufferAttribute(new Float32Array(Math.max(n, 1024) * size * 1.3 | 0), size); a.setUsage(THREE.DynamicDrawUsage); geo.setAttribute(name, a); } return a; }
let vals = [];
function yOf(v) { return isFinite(v) ? Y0 + (v - RB.yLo) * RB.yScale : Y0; }
function rebuild(recalcSel) {
  if (!RB.ready) return;
  if (recalcSel && !selectPoints()) return;
  const M = RB.lanes.length, n = selN;
  if (n < 2 || !M) return;
  if (vals.length !== M || (vals[0] && vals[0].length < n)) vals = RB.lanes.map(() => new Float32Array(n + 64));
  if (recalcSel) { RB.lanes.forEach((it, m) => { laneValues(it, vals[m]); it.ret = vals[m][n - 1] - 1; }); computeTurnover();
    RB.yTarget = HY / (RB.vHi - RB.vLo); RB.yLoT = RB.vLo; if (!RB.yInit) { RB.yScale = RB.yTarget; RB.yLo = RB.yLoT; RB.yInit = true; } }
  if (!isFinite(RB.yScale) || RB.yScale <= 0) { RB.yScale = RB.yTarget; RB.yLo = RB.yLoT; }
  const pos = ensureAttr(topGeo, "position", M * n * 2, 3), col = ensureAttr(topGeo, "color", M * n * 2, 3);
  const lpos = ensureAttr(lineGeo, "position", M * (n - 1) * 2, 3), lcol = ensureAttr(lineGeo, "color", M * (n - 1) * 2, 3);
  const P = pos.array, C = col.array, LP = lpos.array, LC = lcol.array, tmp = new THREE.Color(), W = new THREE.Color(1, 1, 1);
  let li = 0;
  for (let m = 0; m < M; m++) {
    const it = RB.lanes[m], v = vals[m], dim = RB.sel !== null && RB.sel !== m ? 0.35 : 1;
    const cr = it.color.r * dim, cg = it.color.g * dim, cb = it.color.b * dim; tmp.copy(it.color).lerp(W, 0.45).multiplyScalar(dim); const lr = tmp.r, lg = tmp.g, lb = tmp.b;
    for (let k = 0; k < n; k++) {
      const y = yOf(v[k]), x = selX[k], o = (m * n + k) * 6;
      P[o] = x; P[o + 1] = y; P[o + 2] = it.z0; P[o + 3] = x; P[o + 4] = y; P[o + 5] = it.z1;
      C[o] = C[o + 3] = cr; C[o + 1] = C[o + 4] = cg; C[o + 2] = C[o + 5] = cb;
      if (k > 0) { const q = li * 6; LP[q] = selX[k - 1]; LP[q + 1] = yOf(v[k - 1]) + 0.05; LP[q + 2] = it.z1; LP[q + 3] = x; LP[q + 4] = y + 0.05; LP[q + 5] = it.z1;
        LC[q] = LC[q + 3] = lr; LC[q + 1] = LC[q + 4] = lg; LC[q + 2] = LC[q + 5] = lb; li++; }
    }
  }
  if (RB.idxM !== M || RB.idxN !== n) {
    const ind = new Uint32Array(M * (n - 1) * 6); let q = 0;
    for (let m = 0; m < M; m++) for (let k = 0; k < n - 1; k++) { const a = (m * n + k) * 2; ind[q++] = a; ind[q++] = a + 1; ind[q++] = a + 2; ind[q++] = a + 1; ind[q++] = a + 3; ind[q++] = a + 2; }
    topGeo.setIndex(new THREE.BufferAttribute(ind, 1)); RB.idxM = M; RB.idxN = n;
  }
  topGeo.setDrawRange(0, M * (n - 1) * 6); lineGeo.setDrawRange(0, li * 2);
  for (const a of [pos, col, lpos, lcol]) a.needsUpdate = true;
  buildVolume();
  for (const g of [topGeo, lineGeo, volGeo, profGeo, gridGeo, seamGeo]) g.boundingSphere = BIG;
  const mtx = new THREE.Matrix4();
  for (let m = 0; m < M; m++) { const it = RB.lanes[m]; mtx.makeScale(1, 1, Math.max(0.6, it.z1 - it.z0)); mtx.setPosition(selX[n - 1] + 0.8, yOf(vals[m][n - 1]), (it.z0 + it.z1) / 2); heads.setMatrixAt(m, mtx); }
  heads.instanceMatrix.needsUpdate = true;
  buildGrid();
}
function quads(geo, rects) {   // rects: [x0, y0, x1, y1, z, r, g, b] vertical quads in the plane z
  const pos = ensureAttr(geo, "position", rects.length * 6, 3), col = ensureAttr(geo, "color", rects.length * 6, 3), P = pos.array, C = col.array;
  rects.forEach((r, i) => { const [x0, y0, x1, y1, z, cr, cg, cb] = r, o = i * 18;
    const v = [x0, y0, x1, y0, x1, y1, x0, y0, x1, y1, x0, y1]; for (let k = 0; k < 6; k++) { P[o + k * 3] = v[k * 2]; P[o + k * 3 + 1] = v[k * 2 + 1]; P[o + k * 3 + 2] = z; C[o + k * 3] = cr; C[o + k * 3 + 1] = cg; C[o + k * 3 + 2] = cb; } });
  geo.setDrawRange(0, rects.length * 6); pos.needsUpdate = col.needsUpdate = true;
}
function ownerZ(o) { const a = o.lanes[0], b = o.lanes[o.lanes.length - 1]; return [(a.z0 + b.z1) / 2, a.z0, b.z1]; }
function buildVolume() {
  const bars = [], prof = [], show = RB.hasDv && RB.maxRate > 0;
  volMesh.visible = profMesh.visible = show; if (!show) return;
  const bh = (RB.vHi - RB.vLo) / NBINS * RB.yScale;
  RB.owners.forEach((o, oi) => {
    const [zc] = ownerZ(o), dim = RB.sel !== null && !o.lanes.includes(RB.lanes[RB.sel]) ? 0.35 : 1, c = o.color.clone().multiplyScalar(0.8 * dim);
    for (const [x0, x1, rate] of o.bars) { const hh = Math.min(1, rate / RB.maxRate) * VH; if (hh > 0.01) bars.push([x0 + (x1 - x0) * 0.08, 0, x1 - (x1 - x0) * 0.08, hh, zc, c.r, c.g, c.b]); }
    for (let b = 0; b < NBINS; b++) { const v = o.bins[b]; if (!(v > 0)) continue; const y = Y0 + (RB.vLo + (b + 0.5) / NBINS * (RB.vHi - RB.vLo) - RB.yLo) * RB.yScale;
      prof.push([PROF_X, y - bh * 0.42, PROF_X + v / RB.maxBin * PROF_LEN, y + bh * 0.42, zc, c.r, c.g, c.b]); }
  });
  quads(volGeo, bars); quads(profGeo, prof);
}
function niceStep(range, n) { const raw = range / n, e = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / e; return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * e; }
function buildGrid() {
  const segs = [], xs = RB.xs; RB.dayMarks = [];
  let off = 0; const sess = RB.histSessions.concat([{ day: RB.meta.day, n: 390 }]);
  for (const s of sess) { if (off >= RB.tauStart && off <= RB.tauNow) { const x = xs(off); segs.push(x, 0, 0, x, 0, DZ); RB.dayMarks.push({ x, day: s.day }); } off += s.n * 12; }
  if (RB.days === 1) { RB.dayMarks = []; for (let h = 10; h <= 16; h++) { const t = RB.histSteps + (h * 60 - 570) * 12; if (t > RB.tauStart && t <= RB.tauNow) { const x = xs(t); segs.push(x, 0, 0, x, 0, DZ); RB.dayMarks.push({ x, day: h + ":00" }); } } }
  // index levels (window start = 100) on the back wall; turnover baseline and top on the floor edge
  const lo = 100 * RB.vLo, hi = 100 * RB.vHi, st = niceStep(hi - lo, 5); RB.yTicks = [];
  for (let v = Math.ceil(lo / st) * st; v <= hi + 1e-9; v += st) { const y = Y0 + (v / 100 - RB.yLo) * RB.yScale; segs.push(0, y, 0, L, y, 0); RB.yTicks.push({ v, y, st }); }
  segs.push(0, Y0, 0, 0, Y0 + HY, 0, 0, 0, DZ, L, 0, DZ, 0, 0, 0, 0, 0, DZ, 0, VH, 0, L, VH, 0);
  gridGeo.setAttribute("position", new THREE.Float32BufferAttribute(segs, 3));
  if (RB.focusOn) { const x = L * (1 - FOCUS_SHARE); seamGeo.setAttribute("position", new THREE.Float32BufferAttribute([x, 0, 0, x, 0, DZ, x, 0, 0, x, Y0 + HY, 0], 3)); seam.computeLineDistances(); seam.visible = true; } else seam.visible = false;
}
// ---------- labels: re-projected from their 3D anchors on every rendered frame ----------
const v3 = new THREE.Vector3();
function project(x, y, z) {   // world coordinates -> CSS pixels, or null when behind the camera or off screen
  v3.set(x, y, z).project(camera); const w = wrap.clientWidth, h = wrap.clientHeight;
  if (!(v3.z >= -1 && v3.z <= 1)) return null; const sx = (v3.x + 1) / 2 * w, sy = (1 - v3.y) / 2 * h;
  if (sx < -40 || sx > w + 40 || sy < -20 || sy > h + 20) return null; return [sx, sy];
}
function toScreen(x, y, z) { return project(x + content.position.x, y, z) || [NaN, NaN]; }
function headAnchor(m) { const it = RB.lanes[m]; return [selX[selN - 1] + 0.8 + 0.7 + content.position.x, yOf(vals[m][selN - 1]), (it.z0 + it.z1) / 2]; }
const OFFS = [[8, -9], [8, 5], [8, -23], [8, 19], [-1, -9], [-1, 5], [8, -37], [8, 33], [-1, -23], [-1, 19]];   // pixel offsets from the anchor tried in order to avoid overlaps; -1 = left of the anchor
function place(d, anchor, rects, keep) {
  const s = anchor && project(...anchor); if (!s) { d.style.display = "none"; d.dataset.ax = ""; return; }
  d.style.display = "block"; const w = d.offsetWidth || 80, h = d.offsetHeight || 15;
  let pick = OFFS[0], ok = false;
  for (const o0 of OFFS) { const o = o0[0] < 0 ? [-8 - w, o0[1]] : o0, r = [s[0] + o[0], s[1] + o[1], w, h]; if (!rects.some(q => r[0] < q[0] + q[2] + 2 && q[0] < r[0] + r[2] + 2 && r[1] < q[1] + q[3] + 1 && q[1] < r[1] + r[3] + 1)) { pick = o; ok = true; break; } }
  if (!ok && !keep) { d.style.display = "none"; d.dataset.ax = ""; return; }
  rects.push([s[0] + pick[0], s[1] + pick[1], w, h]);
  d.style.transform = "translate(" + (s[0] + pick[0]).toFixed(1) + "px," + (s[1] + pick[1]).toFixed(1) + "px)";
  d.dataset.ax = s[0].toFixed(1); d.dataset.ay = s[1].toFixed(1); d.dataset.ox = pick[0]; d.dataset.oy = pick[1];
}
function placeLabels() {
  if (!RB.labels || !vals.length || selN < 2) return;
  camera.updateMatrixWorld(); const rects = [];
  const order = RB.lanes.map((_, m) => m).sort((a, b) => (RB.lanes[b].cap || 0) - (RB.lanes[a].cap || 0));
  const big = RB.level === "top" || (RB.lanes[0] && RB.lanes[0].kind === "sub") ? 99 : 30;
  order.forEach((m, r) => { const it = RB.lanes[m], d = RB.labels[m];
    const ret = it.ret, h = it.name + " <span class=" + (ret >= 0 ? "pos" : "neg") + ">" + (isFinite(ret) ? (100 * (1 + ret)).toFixed(1) : "--") + "</span>";
    if (d._h !== h) { d.innerHTML = h; d._h = h; }
    if (r >= big && RB.sel !== m) { d.style.display = "none"; d.dataset.ax = ""; return; }
    place(d, headAnchor(m), rects, (it.kind === "stock" ? r < 5 : true) || RB.sel === m); });
  RB.grpLabels.forEach((d, oi) => { const o = RB.owners[oi], [zc] = ownerZ(o); place(d, [-1.5, 0, zc], rects, true); });
  if (!RB.axisDivs) RB.axisDivs = [];
  const marks = RB.dayMarks || [], ticks = RB.yTicks || [], need = marks.length + ticks.length + 3;
  while (RB.axisDivs.length < need) { const d = document.createElement("div"); d.className = "lab axis"; document.getElementById("threeAxis").appendChild(d); RB.axisDivs.push(d); }
  let a = 0; const step = Math.max(1, Math.ceil(marks.length / 10)), arects = [];
  const put = (txt, anchor, dx, dy, cls) => { const d = RB.axisDivs[a++]; d.className = "lab axis" + (cls ? " " + cls : ""); const s = project(...anchor); if (!s) { d.style.display = "none"; return; }
    d.textContent = txt; d.style.display = "block"; d.style.transform = "translate(" + (s[0] + dx).toFixed(1) + "px," + (s[1] + dy).toFixed(1) + "px)"; d.dataset.ax = s[0].toFixed(1); d.dataset.ay = s[1].toFixed(1); d.dataset.ox = dx; d.dataset.oy = dy; };
  marks.forEach((dm, j) => { if (j % step) { RB.axisDivs[a++].style.display = "none"; return; } put(RB.days === 1 ? dm.day : dm.day.slice(5), [dm.x, 0, -2], -6, -18); });
  ticks.forEach(t => put(t.v.toFixed(t.st < 1 ? 1 : 0), [-1, t.y, 0], -44, -7));
  put("turnover: bar top = " + (RB.maxRate * 100).toFixed(RB.maxRate * 100 < 1 ? 2 : 1) + "% of cap/hr", [-1, 0, DZ + 3], -60, 6, "vol");
  put(RB.focusOn ? "last hour at 5 s" : "", [L * (1 - FOCUS_SHARE), Y0 + HY + 1, 0], -30, -16);
  put(RB.hasDv && RB.maxRate > 0 ? "turnover by index level" : "", [PROF_X, Y0 + HY + 1, 0], 0, -16, "vol");
  for (; a < RB.axisDivs.length; a++) RB.axisDivs[a].style.display = "none";
}
function frameLoop(now) {
  requestAnimationFrame(frameLoop);
  if (!RB.active || !RB.ready) return;
  if (RB.anim) { const t = Math.min(1, (now - RB.anim.t0) / RB.anim.dur), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    for (const it of RB.anim.items) { if (it.az0 === undefined) { it.az0 = it.z0; it.az1 = it.z1; } it.z0 = it.az0 + (it.tz0 - it.az0) * e; it.z1 = it.az1 + (it.tz1 - it.az1) * e; }
    rebuild(false); if (t >= 1) { RB.anim.items.forEach(it => { delete it.az0; delete it.az1; }); RB.anim = null; } }
  if (Math.abs(RB.yScale - RB.yTarget) / RB.yTarget > 0.01 || Math.abs(RB.yLo - RB.yLoT) * RB.yScale > 0.05) { RB.yScale += (RB.yTarget - RB.yScale) * 0.08; RB.yLo += (RB.yLoT - RB.yLo) * 0.08; rebuild(false); }
  const stepDur = RB.live ? 5000 : 5000 / (window.mv ? mv.S.speed : 10), playing = RB.live || (window.mv && mv.S.playing);
  const frac = playing ? Math.min(1, (now - RB.lastTickWall) / stepDur) : 0;
  content.position.x = -frac * (RB.dxStep || 0);
  const f = 1 - frac;   // red/green flash on each lane's head marker after a tick
  if (heads && RB.tick) { const c = new THREE.Color(); RB.lanes.forEach((it, m) => { const t = RB.tick[m] || 0; const a = Math.min(1, Math.abs(t)) * (0.35 + 0.65 * f);
      c.setRGB(t >= 0 ? 0.18 + 0.1 * a : 0.4 + 0.6 * a, t >= 0 ? 0.35 + 0.53 * a : 0.2, t >= 0 ? 0.3 : 0.2); heads.setColorAt(m, c); }); if (heads.instanceColor) heads.instanceColor.needsUpdate = true; }
  controls.update(); camera.updateMatrixWorld(); renderer.render(scene, camera); placeLabels();
}
requestAnimationFrame(frameLoop);
// ---------- ticks ----------
function onTick(k) {
  if (!RB.ready) return;
  RB.k = k;
  while (RB.nIdx < RB.H + k + 1 && RB.nIdx < RB.H + RB.todayN) pushIndex(RB.nIdx);
  const fr = window.mv ? mv.frame(Math.min(k, (mv.S.mode === "live" ? mv.S.frames.length : mv.S.T) - 1)) : null;
  const nowP = Math.min(RB.nIdx - 1, RB.H + k);
  RB.tick = RB.lanes.map(it => { if (it.kind === "stock") return fr && fr.tick ? fr.tick[it.i] / 3 : 0;
    const A = seriesOf(it); return nowP > 0 ? (A[nowP] / A[nowP - 1] - 1) / 0.0004 : 0; });
  RB.lastTickWall = performance.now();
  if (RB.active) rebuild(true); else RB.dirty = true;
}
// ---------- interaction ----------
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
function pick(ev) {
  const r = renderer.domElement.getBoundingClientRect(); mouse.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera); const hits = ray.intersectObject(topMesh, false);
  if (!hits.length || RB.idxN < 2) return -1; return Math.floor(hits[0].faceIndex / (2 * (RB.idxN - 1)));
}
function activate(m) { const it = RB.lanes[m]; if (!it) return; if (it.kind === "sector") drill(it.ref); else if (it.kind === "sub") drillSub(it.ref); else if (window.mv) mv.openDrill(it.i); }
let downAt = null;
renderer.domElement.addEventListener("pointerdown", ev => { downAt = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener("pointerup", ev => { if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 4) return; const m = pick(ev); if (m >= 0) activate(m); });
const fmtCap = c => c >= 1e12 ? "$" + (c / 1e12).toFixed(2) + "T" : "$" + (c / 1e9).toFixed(1) + "B";
renderer.domElement.addEventListener("pointermove", ev => {
  const m = pick(ev), tip = document.getElementById("tip");
  if (m !== RB.hover) { RB.hover = m; RB.sel = m >= 0 ? m : null; rebuild(false); }
  if (m < 0) { tip.style.display = "none"; renderer.domElement.style.cursor = "grab"; return; }
  renderer.domElement.style.cursor = "pointer"; const it = RB.lanes[m], o = RB.owners.find(q => q.lanes.includes(it));
  const capNow = it.kind === "stock" ? RB.shares[it.i] * rowAt(RB.nowP)[it.i] : it.kind === "sector" ? RB.secCap[it.ref][RB.nowP] : RB.subCap[it.ref][RB.nowP];
  const wl = RB.days === 1 ? "session" : RB.days + "d";
  tip.innerHTML = "<h4>" + it.name + (it.kind === "stock" ? " <span style='color:#7f8aa0;font-weight:400'>" + RB.meta.names[it.i] + "</span>" : "") + "</h4><table>" +
    "<tr><td>Index (" + wl + " start = 100)</td><td class=" + (it.ret >= 0 ? "pos" : "neg") + ">" + (isFinite(it.ret) ? (100 * (1 + it.ret)).toFixed(2) : "--") + "</td></tr>" +
    (it.kind === "stock" ? "<tr><td>Price</td><td>" + rowAt(RB.nowP)[it.i].toFixed(2) + "</td></tr><tr><td>Sub-industry</td><td>" + RB.subs[it.grp].name + "</td></tr>"
      : "<tr><td>Stocks</td><td>" + (it.kind === "sector" ? RB.sectors[it.ref].members.length : RB.subs[it.ref].members.length) + "</td></tr>") +
    "<tr><td>Mkt cap</td><td>" + fmtCap(capNow) + "</td></tr>" +
    (o && RB.hasDv ? "<tr><td>" + (o.lanes.length > 1 ? o.name + " turnover" : "Turnover") + " (" + wl + ")</td><td>" + (o.total * 100).toFixed(2) + "% of cap</td></tr>" : "") +
    "</table><div style='color:#7f8aa0;margin-top:4px'>" + (it.kind === "stock" ? "click for drilldown" : "click to drill in") + "</div>";
  tip.style.display = "block"; tip.style.left = Math.min(window.innerWidth - tip.offsetWidth - 8, ev.clientX + 14) + "px"; tip.style.top = Math.min(window.innerHeight - tip.offsetHeight - 8, ev.clientY + 14) + "px";
});
renderer.domElement.addEventListener("pointerleave", () => { document.getElementById("tip").style.display = "none"; RB.hover = -1; RB.sel = null; rebuild(false); });
renderer.domElement.addEventListener("wheel", () => { setTimeout(() => { if (camera.zoom > 2.6 && RB.hover >= 0 && RB.lanes[RB.hover] && RB.lanes[RB.hover].kind !== "stock") activate(RB.hover); }, 50); }, { passive: true });
function drill(j) { const from = RB.lanes.find(l => l.kind === "sector" && l.ref === j); RB.level = "sector"; RB.sector = j; RB.sub = -1; RB.sel = null; RB.hover = -1; RB.yInit = false; layoutLanes(from ? { z0: from.z0, z1: from.z1 } : null); updateCrumb(); resetIso(); }
function drillSub(g) { const from = RB.lanes.find(l => l.kind === "sub" && l.ref === g); RB.level = "sub"; RB.sector = RB.subs[g].j; RB.sub = g; RB.sel = null; RB.hover = -1; RB.yInit = false; layoutLanes(from ? { z0: from.z0, z1: from.z1 } : null); updateCrumb(); resetIso(); }
function up() { if (RB.level === "top") return; RB.sel = null; RB.yInit = false;
  if (RB.level === "sub") { RB.level = "sector"; RB.sub = -1; } else { RB.level = "top"; RB.sector = -1; }
  layoutLanes(null); updateCrumb(); resetIso(); }
function updateCrumb() {
  const c = document.getElementById("crumb"), sec = RB.sectors[RB.sector], top = "<a href='#' id=crumbTop>S&amp;P 500</a>";
  if (RB.level === "top") c.innerHTML = "<b>S&amp;P 500</b> <span class=mut>&rsaquo; 11 GICS sectors, width = sector market cap. Click a sector for its sub-industries.</span>";
  else if (RB.level === "sector") c.innerHTML = top + " &rsaquo; <b>" + sec.name + "</b> <span class=mut>" + (RB.showStocks ? sec.members.length + " stocks grouped by " + sec.subs.length + " GICS sub-industries, width = sqrt(cap). Click a stock for its drilldown."
    : sec.subs.length + " GICS sub-industries, width = sqrt(cap). Click one for its stocks.") + "</span>";
  else c.innerHTML = top + " &rsaquo; <a href='#' id=crumbSec>" + sec.name + "</a> &rsaquo; <b>" + RB.subs[RB.sub].name + "</b> <span class=mut>" + RB.subs[RB.sub].members.length + " stocks, width = sqrt(cap). Click a stock for its drilldown.</span>";
  const a = document.getElementById("crumbTop"); if (a) a.onclick = e => { e.preventDefault(); RB.level = "sector"; up(); };
  const b = document.getElementById("crumbSec"); if (b) b.onclick = e => { e.preventDefault(); up(); };
  const sb = document.getElementById("rbStocks"); if (sb) { sb.style.display = RB.level === "sector" ? "" : "none"; sb.textContent = RB.showStocks ? "Show: stocks by sub-industry" : "Show: sub-industries"; }
  const info = document.getElementById("rbInfo"), h = RB.meta && RB.meta.hist;
  info.textContent = (h ? h.sessions.length + " prior sessions at 1-min closes (" + h.sessions[0].day + " to " + h.sessions[h.sessions.length - 1].day + ") + today at 5 s, all from Massive 1 s bars. " : "No back-filled history: today only. ") +
    (RB.days === 1 ? "1d: the viewed session at every 5 s close, indexed to 100 at the prior close. " : "Drawn: last hour at 5 s, older in " + BUCKET[RB.days] / 12 + "-min closes, indexed to 100 at the window start (" + RB.days + " sessions). ") +
    (RB.hasDv ? "Bars under each ribbon: dollar volume / group market cap, % per hour (1-min or longer bars). Right end: the same turnover summed by index level over the window." : "No volume in this data source.");
}
// ---------- controls ----------
document.querySelectorAll("#winBtns button").forEach(b => b.onclick = () => { RB.days = +b.dataset.d; document.querySelectorAll("#winBtns button").forEach(x => x.classList.toggle("on", x === b)); RB.yInit = false; updateCrumb(); rebuild(true); });
document.getElementById("rbReset").onclick = resetIso;
document.getElementById("rbAxis").onclick = e => { RB.focus = !RB.focus; e.target.textContent = RB.focus ? "Time: focus" : "Time: linear"; rebuild(true); };
const toggleStocks = () => { if (RB.level !== "sector") return; RB.showStocks = !RB.showStocks; RB.sel = null; RB.yInit = false; layoutLanes(null); updateCrumb(); };
document.getElementById("rbStocks").onclick = toggleStocks;
window.addEventListener("keydown", ev => { if (!RB.active || ev.target.tagName === "INPUT") return; if (ev.key === "Backspace" || ev.key === "Escape") up(); if (ev.key === "i" || ev.key === "I") resetIso(); if (ev.key === "s" || ev.key === "S") toggleStocks(); });
// ---------- hooks from the main script ----------
RB.drill = drill; RB.drillSub = drillSub; RB.up = up; RB.toggleStocks = toggleStocks; RB.rebuild = rebuild; RB.renderer = renderer; RB.camera = camera; RB.controls = controls; RB.resetIso = resetIso; RB.content = content; RB.THREE = THREE;
RB.headAnchor = headAnchor; RB.laneScreen = m => { const s = project(...headAnchor(m)), r = wrap.getBoundingClientRect(); return s ? [s[0] + r.left, s[1] + r.top] : [NaN, NaN]; };
RB.laneClick = m => { const it = RB.lanes[m]; const s = project(selX[Math.floor(selN * 0.6)] + content.position.x, yOf(vals[m][Math.floor(selN * 0.6)]), (it.z0 + it.z1) / 2); const r = wrap.getBoundingClientRect(); return s ? [s[0] + r.left, s[1] + r.top] : null; };   // page coordinates
const b64f = s => s ? new Float32Array(Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer) : null;
window.mvHooks = window.mvHooks || {};
mvHooks.replayLoaded = (meta, A) => { const T = meta.T, N = meta.N, G = meta.subs ? meta.subs.length : 0;
  setData(meta, A.hist_price || new Float32Array(0), k => A.price.subarray(k * N, (k + 1) * N), T, false, A.hist_dvg || null, A.dvg ? k => A.dvg.subarray(k * G, (k + 1) * G) : null); };
mvHooks.liveInit = (msg) => { const N = msg.meta.N, G = msg.meta.subs ? msg.meta.subs.length : 0; const hist = b64f(msg.hist_b64) || new Float32Array(0), today = b64f(msg.today_b64) || new Float32Array(0), tdv = b64f(msg.today_dvg_b64);
  RB.todayRows = []; RB.todayDvRows = []; for (let k = 0; k < (msg.today_n || 0); k++) { RB.todayRows.push(today.subarray(k * N, (k + 1) * N)); RB.todayDvRows.push(tdv && G ? tdv.subarray(k * G, (k + 1) * G) : new Float32Array(G)); }
  setData(msg.meta, hist, k => RB.todayRows[Math.min(k, RB.todayRows.length - 1)], RB.todayRows.length, true, b64f(msg.hist_dvg_b64), G ? k => RB.todayDvRows[Math.min(k, RB.todayDvRows.length - 1)] : null); onTick(RB.todayRows.length - 1); };
mvHooks.liveFrame = (price, dvg) => { RB.todayRows.push(Float32Array.from(price, v => v === null ? NaN : v)); RB.todayDvRows.push(Float32Array.from(dvg || [], v => v === null ? 0 : v)); RB.todayN = RB.todayRows.length; onTick(RB.todayRows.length - 1); };
mvHooks.step = (k) => { if (!RB.live) onTick(k); };
mvHooks.setActive = (on) => { RB.active = on; wrap.style.display = on ? "block" : "none"; document.getElementById("rbBar").style.display = on ? "flex" : "none"; if (on) { resize(); if (RB.dirty) { RB.dirty = false; rebuild(true); } } };
if (mvHooks.pending) { const p = mvHooks.pending; mvHooks.pending = null; p(); }
resize(); resetIso();
