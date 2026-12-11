// market-visualizer: 3D ribbon view (three.js). Sectors side by side, cumulative cap-weighted return over a trailing
// 7/14/21/28-session window, isometric orthographic camera. Click a sector to drill into its stocks.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const SECTOR_COLORS = { "Information Technology": "#4f8ff7", "Financials": "#36c26b", "Health Care": "#e05a8a", "Consumer Discretionary": "#f2a03d",
  "Communication Services": "#a874f0", "Industrials": "#8fa6bf", "Consumer Staples": "#d9cb4c", "Energy": "#e8653f", "Utilities": "#3cc7c7",
  "Real Estate": "#c28c5c", "Materials": "#86c653" };
const L = 120, DZ = 72, HY = 26, STEPS_DAY = 4680, RECENT = 720, FOCUS_SHARE = 0.22;
const BUCKET = { 7: 60, 14: 120, 21: 180, 28: 240 };     // older-history bar size in 5 s steps: 5, 10, 15, 20 minutes

const RB = { ready: false, active: false, days: 7, focus: true, level: "top", sector: -1, lanes: [], anim: null, hover: -1,
  N: 0, H: 0, hist: null, histTau: null, histSteps: 0, today: null, todayRows: [], todayN: 0, k: -1, live: false,
  sec: [], secOf: null, sectors: [], secIdx: [], secCap: [], lastTickWall: performance.now(), yScale: 1, yTarget: 1, sel: null };
window.RB = RB;

// ---------- three.js scene ----------
const wrap = document.getElementById("three");
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1)); renderer.setClearColor(0x0b0e14);
wrap.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.OrthographicCamera(-100, 100, 60, -60, -2000, 4000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.12; controls.zoomSpeed = 1.1; controls.screenSpacePanning = true;
const CENTER = new THREE.Vector3(L / 2, 6, DZ / 2);
const WHITE = new THREE.Color(1, 1, 1);
const BIG = new THREE.Sphere(new THREE.Vector3(L / 2, 0, DZ / 2), 400);
function resetIso() {
  const d = new THREE.Vector3(1, 1, 1).normalize().multiplyScalar(400);   // equal 45-degree-family angles to X, Y and Z (isometric)
  camera.position.copy(CENTER).add(d); camera.zoom = 1; camera.up.set(0, 1, 0); controls.target.copy(CENTER); camera.updateProjectionMatrix(); controls.update();
}
function resize() {
  const w = wrap.clientWidth, h = wrap.clientHeight; if (!w || !h) return;
  renderer.setSize(w, h, false); renderer.domElement.style.width = w + "px"; renderer.domElement.style.height = h + "px";
  const half = 64, asp = w / h; camera.left = -half * asp; camera.right = half * asp; camera.top = half; camera.bottom = -half; camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
const world = new THREE.Group(); scene.add(world);
const content = new THREE.Group(); world.add(content);       // shifted for the FIFO scroll between ticks
// floor and axes
const floorMat = new THREE.MeshBasicMaterial({ color: 0x111723, transparent: true, opacity: 0.9, side: THREE.DoubleSide, depthWrite: false });
const floor = new THREE.Mesh(new THREE.PlaneGeometry(L + 6, DZ + 6), floorMat); floor.rotation.x = -Math.PI / 2; floor.position.set(L / 2, -0.02, DZ / 2); world.add(floor);
const gridGeo = new THREE.BufferGeometry(); const gridLines = new THREE.LineSegments(gridGeo, new THREE.LineBasicMaterial({ color: 0x2a3446, transparent: true, opacity: 0.8 })); world.add(gridLines);
const seamGeo = new THREE.BufferGeometry(); const seam = new THREE.LineSegments(seamGeo, new THREE.LineDashedMaterial({ color: 0xffd84d, dashSize: 1.2, gapSize: 1.2, transparent: true, opacity: 0.7 })); world.add(seam);
// ribbons: tops, walls, edge lines (merged buffers, three draw calls)
const topGeo = new THREE.BufferGeometry(), wallGeo = new THREE.BufferGeometry(), lineGeo = new THREE.BufferGeometry();
const topMesh = new THREE.Mesh(topGeo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }));
const wallMesh = new THREE.Mesh(wallGeo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, opacity: 0.16, depthWrite: false }));
const lineMesh = new THREE.LineSegments(lineGeo, new THREE.LineBasicMaterial({ vertexColors: true }));
content.add(wallMesh, topMesh, lineMesh);
RB.geo = { topGeo, wallGeo, lineGeo }; RB.scene = scene;
for (const o of [topMesh, wallMesh, lineMesh, gridLines, seam]) o.frustumCulled = false;
const headGeo = new THREE.BoxGeometry(1.4, 1.4, 1); const headMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
let heads = null;
// overlay labels
const overlay = document.getElementById("threeLabels");
function lab(cls) { const d = document.createElement("div"); d.className = "lab " + (cls || ""); overlay.appendChild(d); return d; }

// ---------- data ----------
function cssColor(c) { return new THREE.Color(c); }
function setData(meta, histArr, todayAccess, todayN, live) {
  const N = meta.N; RB.N = N; RB.meta = meta; RB.live = live;
  RB.shares = Float64Array.from(meta.shares);
  const secNames = [...new Set(meta.sector)];
  RB.secOf = Int16Array.from(meta.sector, s => secNames.indexOf(s));
  const h = meta.hist; RB.H = h ? histArr.length / N : 0; RB.hist = histArr;
  RB.histTau = new Float64Array(RB.H); let off = 0, j = 0;
  if (h) for (const s of h.sessions) { for (let m = 0; m < s.n; m++) RB.histTau[j++] = off + (m + 1) * 12; off += s.n * 12; }
  RB.histSteps = off; RB.histSessions = h ? h.sessions : [];
  RB.todayAccess = todayAccess; RB.todayN = todayN;
  // sectors by total cap (prev close)
  const caps = meta.shares.map((s, i) => s * meta.prev_close[i]);
  RB.caps0 = caps;
  RB.sectors = secNames.map((name, s) => ({ name, s, cap: caps.reduce((a, c, i) => a + (RB.secOf[i] === s && isFinite(c) ? c : 0), 0),
    members: [...Array(N).keys()].filter(i => RB.secOf[i] === s).sort((a, b) => caps[b] - caps[a]) })).sort((a, b) => b.cap - a.cap);
  RB.secIdx = RB.sectors.map(() => new Float32Array(Math.max(16, RB.H + todayN + 4800)));
  RB.lastP = new Float32Array(N).fill(NaN); RB.nIdx = 0;
  for (let p = 0; p < RB.H + todayN; p++) pushIndex(p);
  RB.yInit = false; RB.yScale = 1; RB.ready = true; RB.level = "top"; RB.sector = -1; layoutLanes(false); updateCrumb(); resetIso();
}
function rowAt(p) { return p < RB.H ? RB.hist.subarray(p * RB.N, (p + 1) * RB.N) : RB.todayAccess(p - RB.H); }
function pushIndex(p) {         // chain-linked cap-weighted sector index; weights = shares x previous price
  const row = rowAt(p), N = RB.N;
  for (const sec of RB.sectors) {
    let num = 0, den = 0;
    for (const i of sec.members) { const a = RB.lastP[i], b = row[i]; if (isFinite(a) && isFinite(b) && a > 0) { const w = RB.shares[i] * a; if (isFinite(w)) { num += w * (b / a - 1); den += w; } } }
    const arr = RB.secIdx[RB.sectors.indexOf(sec)];
    if (p >= arr.length) { const n2 = new Float32Array(arr.length * 2); n2.set(arr); RB.secIdx[RB.sectors.indexOf(sec)] = n2; }
    const A = RB.secIdx[RB.sectors.indexOf(sec)];
    A[p] = p === 0 ? 100 : A[p - 1] * (1 + (den > 0 ? num / den : 0));
  }
  for (let i = 0; i < N; i++) if (isFinite(row[i])) RB.lastP[i] = row[i];
  RB.nIdx = p + 1;
}
function tauOf(p) { return p < RB.H ? RB.histTau[p] : RB.histSteps + (p - RB.H + 1); }
function lastIdx(tau, hiP) { let lo = 0, hi = hiP; if (tauOf(0) > tau) return -1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (tauOf(m) <= tau) lo = m; else hi = m - 1; } return lo; }

// ---------- lanes ----------
function laneColor(base, rank) { const c = cssColor(base); const hsl = {}; c.getHSL(hsl); c.setHSL(hsl.h, Math.min(0.9, hsl.s), Math.max(0.28, Math.min(0.72, hsl.l + (rank % 2 ? -0.1 : 0.06) - Math.min(0.12, rank * 0.004)))); return c; }
function layoutLanes(animateFrom) {
  let items;
  if (RB.level === "top") items = RB.sectors.map((sec, j) => ({ kind: "sector", j, name: sec.name, w: sec.cap, color: cssColor(SECTOR_COLORS[sec.name] || "#9aa"), cap: sec.cap }));
  else { const sec = RB.sectors[RB.sector]; items = sec.members.map((i, r) => ({ kind: "stock", i, name: RB.meta.tickers[i], w: Math.sqrt(Math.max(1, RB.caps0[i] || 1)), color: laneColor(SECTOR_COLORS[sec.name] || "#9aa", r), cap: RB.caps0[i] })); }
  // widths: sectors linear in cap (min 4.5%), stocks sqrt(cap) so small names stay visible; 18% gaps
  const tot = items.reduce((a, b) => a + b.w, 0); let minW = RB.level === "top" ? 0.045 * tot : 0.012 * tot;
  items.forEach(it => it.w = Math.max(it.w, minW)); const tot2 = items.reduce((a, b) => a + b.w, 0);
  const gap = 0.18, unit = DZ / (tot2 * (1 + gap)); let z = 0;
  for (const it of items) { const w = it.w * unit; it.z0 = z + w * gap / 2; it.z1 = it.z0 + w; z += w * (1 + gap); }
  if (animateFrom) { for (const it of items) { it.tz0 = it.z0; it.tz1 = it.z1; it.z0 = animateFrom.z0; it.z1 = animateFrom.z1; } RB.anim = { t0: performance.now(), dur: 750, items }; }
  RB.lanes = items;
  // labels
  overlay.innerHTML = ""; RB.labels = items.map((it, n) => { const d = lab(it.kind); d.style.borderLeftColor = "#" + it.color.getHexString(); return d; });
  RB.axisLabs = []; RB.headFlash = new Float32Array(items.length);
  if (heads) { content.remove(heads); heads.dispose(); }
  heads = new THREE.InstancedMesh(headGeo, headMat, items.length); heads.instanceMatrix.setUsage(THREE.DynamicDrawUsage); heads.frustumCulled = false; content.add(heads);
  rebuild(true);
}
// ---------- geometry ----------
let selIdx = null, selX = null, selN = 0;
function selectPoints() {
  const nowP = Math.min(RB.nIdx - 1, RB.H + RB.k); if (nowP < 1) return false;
  const tauNow = tauOf(nowP), W = RB.days * STEPS_DAY, tauStart = tauNow - W, tauR = tauNow - RECENT, B = BUCKET[RB.days];
  const idx = []; let p0 = lastIdx(tauStart, nowP); p0 = p0 < 0 ? 0 : (tauOf(p0) < tauStart ? p0 + 1 : p0);
  idx.push(p0);
  for (let e = Math.floor(tauStart / B) * B + B; e <= tauR; e += B) { const p = lastIdx(e, nowP); if (p > idx[idx.length - 1]) idx.push(p); }
  let pr = lastIdx(tauR, nowP) + 1; for (let p = Math.max(pr, idx[idx.length - 1] + 1); p <= nowP; p++) idx.push(p);
  selN = idx.length; selIdx = Int32Array.from(idx); selX = new Float32Array(selN);
  for (let n = 0; n < selN; n++) { const t = tauOf(idx[n]);
    selX[n] = RB.focus ? (t <= tauR ? L * (1 - FOCUS_SHARE) * (t - tauStart) / (W - RECENT) : L * (1 - FOCUS_SHARE) + L * FOCUS_SHARE * (t - tauR) / RECENT) : L * (t - tauStart) / W; }
  RB.tauNow = tauNow; RB.tauStart = tauStart; RB.tauR = tauR; RB.nowP = nowP;
  RB.dxStep = RB.focus ? L * FOCUS_SHARE / RECENT : L / W;
  return true;
}
function laneValues(it, out) {
  let last = NaN;
  for (let n = 0; n < selN; n++) { const p = selIdx[n]; let v = it.kind === "sector" ? RB.secIdx[it.j][p] : rowAt(p)[it.i]; if (!isFinite(v)) v = last; out[n] = v; if (isFinite(v)) last = v; }
  let base = NaN; for (let n = 0; n < selN; n++) if (isFinite(out[n])) { base = out[n]; break; }
  for (let n = 0; n < selN; n++) out[n] = isFinite(out[n]) && base > 0 ? out[n] / base - 1 : NaN;
}
function ensureAttr(geo, name, n, size) { let a = geo.getAttribute(name); if (!a || a.count < n) { a = new THREE.BufferAttribute(new Float32Array(Math.max(n, 1024) * size * 1.3 | 0), size); a.setUsage(THREE.DynamicDrawUsage); geo.setAttribute(name, a); } return a; }
let vals = [];
function rebuild(recalcSel) {
  if (!RB.ready) return;
  if (recalcSel && !selectPoints()) return;
  const M = RB.lanes.length, n = selN;
  if (n < 2 || !M) return;
  if (vals.length !== M || (vals[0] && vals[0].length < n)) vals = RB.lanes.map(() => new Float32Array(n + 64));
  let mx = 0.002;
  RB.lanes.forEach((it, m) => { laneValues(it, vals[m]); for (let k = 0; k < n; k++) { const v = Math.abs(vals[m][k]); if (v > mx && isFinite(v)) mx = v; } it.ret = vals[m][n - 1]; });
  RB.yTarget = HY / mx; if (recalcSel === true && !RB.yInit) { RB.yScale = RB.yTarget; RB.yInit = true; }
  if (!isFinite(RB.yScale) || RB.yScale <= 0) RB.yScale = RB.yTarget;
  const ys = RB.yScale;
  const pos = ensureAttr(topGeo, "position", M * n * 2, 3), col = ensureAttr(topGeo, "color", M * n * 2, 3);
  const wpos = ensureAttr(wallGeo, "position", M * n * 2, 3), wcol = ensureAttr(wallGeo, "color", M * n * 2, 3);
  const lpos = ensureAttr(lineGeo, "position", M * (n - 1) * 2, 3), lcol = ensureAttr(lineGeo, "color", M * (n - 1) * 2, 3);
  const P = pos.array, C = col.array, WP = wpos.array, WC = wcol.array, LP = lpos.array, LC = lcol.array;
  const up = new THREE.Color(0x2ee071), dn = new THREE.Color(0xff4d4d), tmp = new THREE.Color();
  let li = 0;
  for (let m = 0; m < M; m++) {
    const it = RB.lanes[m], v = vals[m], c = it.color, dim = RB.sel !== null && RB.sel !== m ? 0.35 : 1;
    const lcol0 = tmp.copy(c).lerp(WHITE, 0.45).multiplyScalar(dim), lr = lcol0.r, lg = lcol0.g, lb = lcol0.b;
    for (let k = 0; k < n; k++) {
      const y = isFinite(v[k]) ? v[k] * ys : 0, x = selX[k], o = (m * n + k) * 6;
      P[o] = x; P[o + 1] = y; P[o + 2] = it.z0; P[o + 3] = x; P[o + 4] = y; P[o + 5] = it.z1;
      const s = Math.min(1, Math.abs(y) / HY) * 0.45; tmp.copy(c).lerp(y >= 0 ? up : dn, s).multiplyScalar(dim);
      C[o] = C[o + 3] = tmp.r; C[o + 1] = C[o + 4] = tmp.g; C[o + 2] = C[o + 5] = tmp.b;
      WP[o] = x; WP[o + 1] = 0; WP[o + 2] = it.z1; WP[o + 3] = x; WP[o + 4] = y; WP[o + 5] = it.z1;
      WC[o] = WC[o + 3] = c.r * dim; WC[o + 1] = WC[o + 4] = c.g * dim; WC[o + 2] = WC[o + 5] = c.b * dim;
      if (k > 0) { const y0 = isFinite(v[k - 1]) ? v[k - 1] * ys : 0, q = li * 6;
        LP[q] = selX[k - 1]; LP[q + 1] = y0 + 0.05; LP[q + 2] = it.z1; LP[q + 3] = x; LP[q + 4] = y + 0.05; LP[q + 5] = it.z1;
        LC[q] = LC[q + 3] = lr; LC[q + 1] = LC[q + 4] = lg; LC[q + 2] = LC[q + 5] = lb; li++; }
    }
  }
  if (!RB.idxM || RB.idxM !== M || RB.idxN !== n) {
    const ind = new Uint32Array(M * (n - 1) * 6); let q = 0;
    for (let m = 0; m < M; m++) for (let k = 0; k < n - 1; k++) { const a = (m * n + k) * 2; ind[q++] = a; ind[q++] = a + 1; ind[q++] = a + 2; ind[q++] = a + 1; ind[q++] = a + 3; ind[q++] = a + 2; }
    topGeo.setIndex(new THREE.BufferAttribute(ind, 1)); wallGeo.setIndex(new THREE.BufferAttribute(ind, 1)); RB.idxM = M; RB.idxN = n;
  }
  topGeo.setDrawRange(0, M * (n - 1) * 6); wallGeo.setDrawRange(0, M * (n - 1) * 6); lineGeo.setDrawRange(0, li * 2);
  for (const a of [pos, col, wpos, wcol, lpos, lcol]) a.needsUpdate = true;
  for (const g of [topGeo, wallGeo, lineGeo, gridGeo, seamGeo]) g.boundingSphere = BIG;
  // heads
  const mtx = new THREE.Matrix4();
  for (let m = 0; m < M; m++) { const it = RB.lanes[m], v = vals[m][n - 1]; const y = isFinite(v) ? v * ys : 0;
    mtx.makeScale(1, 1, Math.max(0.6, it.z1 - it.z0)); mtx.setPosition(selX[n - 1] + 0.8, y, (it.z0 + it.z1) / 2); heads.setMatrixAt(m, mtx); }
  heads.instanceMatrix.needsUpdate = true;
  buildGrid();
}
function buildGrid() {
  // day boundaries on the floor, plus the focus seam
  const segs = [], ys = RB.yScale; RB.dayMarks = [];
  let off = 0; const xs = t => RB.focus ? (t <= RB.tauR ? L * (1 - FOCUS_SHARE) * (t - RB.tauStart) / (RB.days * STEPS_DAY - RECENT) : L * (1 - FOCUS_SHARE) + L * FOCUS_SHARE * (t - RB.tauR) / RECENT) : L * (t - RB.tauStart) / (RB.days * STEPS_DAY);
  const sess = RB.histSessions.concat([{ day: RB.meta.day, n: 390 }]);
  for (const s of sess) { if (off >= RB.tauStart && off <= RB.tauNow) { const x = xs(off); segs.push(x, 0, 0, x, 0, DZ); RB.dayMarks.push({ x, day: s.day }); } off += s.n * 12; }
  for (const pct of [-0.2, -0.1, -0.05, 0, 0.05, 0.1, 0.2]) { const y = pct * ys; if (Math.abs(y) <= HY * 1.15) segs.push(0, y, 0, L, y, 0); }
  segs.push(0, 0, DZ, L, 0, DZ, 0, 0, 0, 0, 0, DZ);
  gridGeo.setAttribute("position", new THREE.Float32BufferAttribute(segs, 3));
  if (RB.focus) { const x = L * (1 - FOCUS_SHARE); seamGeo.setAttribute("position", new THREE.Float32BufferAttribute([x, 0, 0, x, 0, DZ, x, 0, 0, x, HY, 0], 3)); seam.computeLineDistances(); seam.visible = true; } else seam.visible = false;
  RB.yTicks = [-0.2, -0.1, -0.05, 0, 0.05, 0.1, 0.2].filter(p => Math.abs(p * ys) <= HY * 1.15);
}
// ---------- labels and per-frame update ----------
const v3 = new THREE.Vector3();
function toScreen(x, y, z) { v3.set(x + content.position.x, y, z).project(camera); return [(v3.x + 1) / 2 * wrap.clientWidth, (1 - v3.y) / 2 * wrap.clientHeight]; }
function placeLabels() {
  if (!RB.labels || !vals.length) return;
  const n = selN, big = RB.level === "top" ? 99 : 28;
  RB.lanes.forEach((it, m) => { const d = RB.labels[m]; if (m >= big && RB.sel !== m) { d.style.display = "none"; return; }
    const [sx, sy] = toScreen(L + 3 + (RB.level === "top" ? (m % 2) * 9 : (m % 3) * 7), 0, (it.z0 + it.z1) / 2);
    d.style.display = "block"; d.style.transform = "translate(" + sx.toFixed(1) + "px," + (sy - 8).toFixed(1) + "px)";
    const r = it.ret, h = it.name + " <span class=" + (r >= 0 ? "pos" : "neg") + ">" + (isFinite(r) ? (r >= 0 ? "+" : "") + (r * 100).toFixed(2) + "%" : "--") + "</span>"; if (d._h !== h) { d.innerHTML = h; d._h = h; } });
  // axis labels
  if (!RB.axisDivs) RB.axisDivs = [];
  const need = (RB.dayMarks || []).length + (RB.yTicks || []).length + 1;
  while (RB.axisDivs.length < need) { const d = document.createElement("div"); d.className = "lab axis"; document.getElementById("threeAxis").appendChild(d); RB.axisDivs.push(d); }
  let a = 0; const step = Math.max(1, Math.ceil((RB.dayMarks || []).length / 10));
  (RB.dayMarks || []).forEach((dm, j) => { const d = RB.axisDivs[a++]; if (j % step) { d.style.display = "none"; return; } const [sx, sy] = toScreen(dm.x - content.position.x, 0, -2); d.style.display = "block"; d.style.transform = "translate(" + (sx - 6) + "px," + (sy - 18) + "px)"; d.textContent = dm.day.slice(5); });
  (RB.yTicks || []).forEach(p => { const d = RB.axisDivs[a++]; const [sx, sy] = toScreen(-content.position.x - 1, p * RB.yScale, 0); d.style.display = "block"; d.style.transform = "translate(" + (sx - 44) + "px," + (sy - 7) + "px)"; d.textContent = (p > 0 ? "+" : "") + (p * 100).toFixed(0) + "%"; });
  const d = RB.axisDivs[a++]; if (RB.focus) { const [sx, sy] = toScreen(L * (1 - FOCUS_SHARE) - content.position.x, HY + 1, 0); d.style.display = "block"; d.style.transform = "translate(" + (sx - 30) + "px," + (sy - 16) + "px)"; d.textContent = "last hour at 5 s"; } else d.style.display = "none";
  for (; a < RB.axisDivs.length; a++) RB.axisDivs[a].style.display = "none";
}
function frameLoop(now) {
  requestAnimationFrame(frameLoop);
  if (!RB.active || !RB.ready) return;
  if (RB.anim) { const t = Math.min(1, (now - RB.anim.t0) / RB.anim.dur), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    for (const it of RB.anim.items) { it.z0 = it.az0 === undefined ? (it.az0 = it.z0) + (it.tz0 - it.az0) * e : it.az0 + (it.tz0 - it.az0) * e; it.z1 = it.az1 === undefined ? (it.az1 = it.z1) + (it.tz1 - it.az1) * e : it.az1 + (it.tz1 - it.az1) * e; }
    rebuild(false); if (t >= 1) RB.anim = null; }
  // ease the vertical scale and scroll the content one 5 s step between ticks (FIFO)
  if (Math.abs(RB.yScale - RB.yTarget) / RB.yTarget > 0.01) { RB.yScale += (RB.yTarget - RB.yScale) * 0.08; rebuild(false); }
  const stepDur = RB.live ? 5000 : 5000 / (window.mv ? mv.S.speed : 10), playing = RB.live || (window.mv && mv.S.playing);
  const frac = playing ? Math.min(1, (now - RB.lastTickWall) / stepDur) : 0;
  content.position.x = -frac * (RB.dxStep || 0);
  // head flashes from the last tick
  const f = 1 - frac;
  if (heads && RB.tick) { const c = new THREE.Color(); RB.lanes.forEach((it, m) => { const t = RB.tick[m] || 0; const a = Math.min(1, Math.abs(t)) * (0.35 + 0.65 * f);
      c.setRGB(t >= 0 ? 0.18 + 0.1 * a : 0.4 + 0.6 * a, t >= 0 ? 0.35 + 0.53 * a : 0.2, t >= 0 ? 0.3 : 0.2); heads.setColorAt(m, c); }); if (heads.instanceColor) heads.instanceColor.needsUpdate = true; }
  controls.update(); renderer.render(scene, camera); placeLabels();
}
requestAnimationFrame(frameLoop);
// ---------- ticks ----------
function onTick(k) {
  if (!RB.ready) return;
  const prevK = RB.k; RB.k = k;
  while (RB.nIdx < RB.H + k + 1 && RB.nIdx < RB.H + RB.todayN) pushIndex(RB.nIdx);
  // last-tick direction per lane: stocks use the engine's tick in sigma units, sectors the sign of their 5 s return
  const fr = window.mv ? mv.frame(Math.min(k, (mv.S.mode === "live" ? mv.S.frames.length : mv.S.T) - 1)) : null;
  const nowP = RB.H + k;
  RB.tick = RB.lanes.map(it => { if (it.kind === "stock") return fr && fr.tick ? fr.tick[it.i] / 3 : 0;
    const A = RB.secIdx[it.j]; return nowP > 0 ? (A[nowP] / A[nowP - 1] - 1) / 0.0004 : 0; });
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
let downAt = null;
renderer.domElement.addEventListener("pointerdown", ev => { downAt = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener("pointerup", ev => {
  if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 4) return; const m = pick(ev); if (m < 0) return;
  const it = RB.lanes[m]; if (it.kind === "sector") drill(it.j); else if (window.mv) mv.openDrill(it.i);
});
renderer.domElement.addEventListener("pointermove", ev => {
  const m = pick(ev), tip = document.getElementById("tip");
  if (m !== RB.hover) { RB.hover = m; RB.sel = m >= 0 ? m : null; rebuild(false); }
  if (m < 0) { tip.style.display = "none"; renderer.domElement.style.cursor = "grab"; return; }
  renderer.domElement.style.cursor = "pointer"; const it = RB.lanes[m];
  const capNow = it.kind === "stock" ? RB.shares[it.i] * rowAt(RB.nowP)[it.i] : it.cap;
  tip.innerHTML = "<h4>" + it.name + (it.kind === "stock" ? " <span style='color:#7f8aa0;font-weight:400'>" + RB.meta.names[it.i] + "</span>" : "") + "</h4><table>" +
    "<tr><td>" + RB.days + "d return</td><td class=" + (it.ret >= 0 ? "pos" : "neg") + ">" + (isFinite(it.ret) ? (it.ret * 100).toFixed(2) + "%" : "--") + "</td></tr>" +
    (it.kind === "stock" ? "<tr><td>Price</td><td>" + rowAt(RB.nowP)[it.i].toFixed(2) + "</td></tr>" : "<tr><td>Stocks</td><td>" + RB.sectors[it.j].members.length + "</td></tr>") +
    "<tr><td>Mkt cap</td><td>" + (capNow >= 1e12 ? "$" + (capNow / 1e12).toFixed(2) + "T" : "$" + (capNow / 1e9).toFixed(1) + "B") + "</td></tr></table><div style='color:#7f8aa0;margin-top:4px'>" + (it.kind === "sector" ? "click to drill in" : "click for drilldown") + "</div>";
  tip.style.display = "block"; tip.style.left = Math.min(window.innerWidth - tip.offsetWidth - 8, ev.clientX + 14) + "px"; tip.style.top = Math.min(window.innerHeight - tip.offsetHeight - 8, ev.clientY + 14) + "px";
});
renderer.domElement.addEventListener("pointerleave", () => { document.getElementById("tip").style.display = "none"; RB.hover = -1; RB.sel = null; rebuild(false); });
renderer.domElement.addEventListener("wheel", () => { setTimeout(() => { if (RB.level === "top" && camera.zoom > 2.6 && RB.hover >= 0 && RB.lanes[RB.hover].kind === "sector") drill(RB.lanes[RB.hover].j); }, 50); }, { passive: true });
function drill(j) { const from = RB.lanes.find(l => l.kind === "sector" && l.j === j); RB.level = "sector"; RB.sector = j; RB.sel = null; RB.hover = -1; layoutLanes(from ? { z0: from.z0, z1: from.z1 } : null); updateCrumb(); resetIso(); }
function up() { if (RB.level === "top") return; const j = RB.sector; RB.level = "top"; RB.sector = -1; RB.sel = null; layoutLanes(null);
  const it = RB.lanes.find(l => l.j === j); if (it) { const t0 = it.z0, t1 = it.z1; RB.lanes.forEach(l => { l.tz0 = l.z0; l.tz1 = l.z1; l.z0 = l.z1 = l === it ? t0 : (l.z0 < t0 ? 0 : DZ); }); it.z0 = 0; it.z1 = DZ; RB.anim = { t0: performance.now(), dur: 650, items: RB.lanes }; }
  updateCrumb(); resetIso(); }
function updateCrumb() {
  const c = document.getElementById("crumb");
  c.innerHTML = RB.level === "top" ? "<b>S&amp;P 500</b> <span class=mut>&rsaquo; 11 GICS sectors, width = sector market cap. Click a sector to drill in.</span>"
    : "<a href='#' id=crumbTop>S&amp;P 500</a> &rsaquo; <b>" + RB.sectors[RB.sector].name + "</b> <span class=mut>" + RB.sectors[RB.sector].members.length + " stocks, width = sqrt(market cap). Click a stock for its drilldown.</span>";
  const a = document.getElementById("crumbTop"); if (a) a.onclick = e => { e.preventDefault(); up(); };
  const info = document.getElementById("rbInfo"); const h = RB.meta && RB.meta.hist;
  info.textContent = (h ? h.sessions.length + " prior sessions at 1-min closes (" + h.sessions[0].day + " to " + h.sessions[h.sessions.length - 1].day + ") + today at 5 s, all from Massive 1 s bars. " : "No back-filled history: today only. ") +
    "Drawn: last hour at 5 s, older in " + BUCKET[RB.days] / 12 + "-min closes. Y = cumulative return over the trailing " + RB.days + " sessions (" + RB.days * 4680 + " 5 s steps).";
}
// ---------- controls ----------
document.querySelectorAll("#winBtns button").forEach(b => b.onclick = () => { RB.days = +b.dataset.d; document.querySelectorAll("#winBtns button").forEach(x => x.classList.toggle("on", x === b)); RB.yInit = false; updateCrumb(); rebuild(true); });
document.getElementById("rbReset").onclick = resetIso;
document.getElementById("rbAxis").onclick = e => { RB.focus = !RB.focus; e.target.textContent = RB.focus ? "Time: focus" : "Time: linear"; rebuild(true); };
window.addEventListener("keydown", ev => { if (!RB.active || ev.target.tagName === "INPUT") return; if (ev.key === "Backspace" || ev.key === "Escape") up(); if (ev.key === "i" || ev.key === "I") resetIso(); });
// ---------- hooks from the main script ----------
RB.drill = drill; RB.up = up; RB.rebuild = rebuild; RB.renderer = renderer; RB.camera = camera; RB.resetIso = resetIso;
RB.laneScreen = m => { const it = RB.lanes[m], v = vals[m][selN - 1]; return toScreen(selX[selN - 1] - 2, isFinite(v) ? v * RB.yScale : 0, (it.z0 + it.z1) / 2); };
window.mvHooks = window.mvHooks || {};
mvHooks.replayLoaded = (meta, A) => { const T = meta.T, N = meta.N; setData(meta, A.hist_price || new Float32Array(0), k => A.price.subarray(k * N, (k + 1) * N), T, false); };
mvHooks.liveInit = (msg) => { const N = msg.meta.N; const hist = msg.hist_b64 ? new Float32Array(Uint8Array.from(atob(msg.hist_b64), c => c.charCodeAt(0)).buffer) : new Float32Array(0);
  const today = msg.today_b64 ? new Float32Array(Uint8Array.from(atob(msg.today_b64), c => c.charCodeAt(0)).buffer) : new Float32Array(0);
  RB.todayRows = []; for (let k = 0; k < (msg.today_n || 0); k++) RB.todayRows.push(today.subarray(k * N, (k + 1) * N));
  setData(msg.meta, hist, k => RB.todayRows[Math.min(k, RB.todayRows.length - 1)], RB.todayRows.length, true); onTick(RB.todayRows.length - 1); };
mvHooks.liveFrame = (price) => { RB.todayRows.push(Float32Array.from(price, v => v === null ? NaN : v)); RB.todayN = RB.todayRows.length; onTick(RB.todayRows.length - 1); };
mvHooks.step = (k) => { if (!RB.live) onTick(k); };
mvHooks.setActive = (on) => { RB.active = on; wrap.style.display = on ? "block" : "none"; document.getElementById("rbBar").style.display = on ? "flex" : "none"; if (on) { resize(); if (RB.dirty) { RB.dirty = false; rebuild(true); } } };
if (mvHooks.pending) { const p = mvHooks.pending; mvHooks.pending = null; p(); }
resize(); resetIso();
