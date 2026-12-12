"""Headless check of the 3D ribbon view (Chrome + SwiftShader WebGL): loads a replay (or a live server), checks console
errors, FIFO scrolling, the 1d..28d windows, the turnover track and volume profile, sector -> sub-industry -> stock
navigation, the stock drilldown panel, and that every label stays on its projected 3D anchor at several camera azimuths.
Screenshots go to output/ (prefix live_ in live mode).
Usage: python scripts/check_ribbons.py [replay .mvz relative to repo root] [--live ws://127.0.0.1:8765]"""
import os, sys, math, random, functools, http.server, socketserver, threading, pathlib
from playwright.sync_api import sync_playwright
R = pathlib.Path(__file__).resolve().parents[1]
args = sys.argv[1:]; live = None
if "--live" in args: live = args[args.index("--live") + 1]; args = [a for a in args if a not in ("--live", live)]
data = args[0] if args else "output/replay_2026-12-09.mvz"
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(R))); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
errs = []; out = R / "output"; pre = "live_" if live else ""
ANCHOR_JS = """() => { const bad = [], seen = []; const cam = RB.camera; cam.updateMatrixWorld();
  const chk = (d, a) => { if (d.style.display === 'none' || !d.dataset.ax) return; const v = new RB.THREE.Vector3(...a).project(cam);
    const w = document.getElementById('three').clientWidth, h = document.getElementById('three').clientHeight, sx = (v.x + 1) / 2 * w, sy = (1 - v.y) / 2 * h;
    const m = /translate\\(([-\\d.]+)px,\\s*([-\\d.]+)px\\)/.exec(d.style.transform); const lx = +m[1] - +d.dataset.ox, ly = +m[2] - +d.dataset.oy;
    const e = Math.hypot(lx - sx, ly - sy); seen.push(e); if (e > 3) bad.push([d.textContent.slice(0, 20), e.toFixed(1)]); };
  RB.labels.forEach((d, m) => chk(d, RB.headAnchor(m)));
  return { checked: seen.length, maxErr: seen.length ? Math.max(...seen).toFixed(2) : null, bad: bad.slice(0, 5) }; }"""
def orbit(pg, az_deg, el_deg=35.26):
    pg.evaluate(f"""() => {{ const c = RB.controls, t = c.target, r = RB.camera.position.distanceTo(t), az = {az_deg} * Math.PI / 180, el = {el_deg} * Math.PI / 180;
      RB.camera.position.set(t.x + r * Math.cos(el) * Math.sin(az), t.y + r * Math.sin(el), t.z + r * Math.cos(el) * Math.cos(az)); c.update(); }}""")
    pg.wait_for_timeout(900)

FAILS = []
def link_test(pg, level, shot=None):
    """Hover the ribbon, turnover bars, news bars, volume profile and label of one lane; all five must resolve to the same lane and light up the same set."""
    pg.wait_for_function("!RB.anim && Math.abs(RB.yScale - RB.yTarget) / RB.yTarget <= 0.01 && Math.abs(RB.yLo - RB.yLoT) * RB.yScale <= 0.05", timeout=60000); pg.wait_for_timeout(300)
    M = pg.evaluate("RB.lanes.length"); res = {}
    for m in range(M):
        pts = {k: pg.evaluate(f"RB.probe('{k}', {m})") for k in ("ribbon", "vol", "news", "prof", "label")}
        if all(pts.values()): break
    else: m, pts = None, {}
    if m is None: FAILS.append(level + ": no lane with all five hover targets reachable"); print(level, "hover link: no lane with all targets"); return
    want = pg.evaluate(f"({{vol: RB.volHit.filter(x => x === {m}).length, news: RB.newsHit.filter(h => h[2] === {m}).length, prof: RB.profHit.filter(x => x === {m}).length}})")
    rows = []
    for k in pts:
        pg.mouse.move(5, 300); pg.wait_for_timeout(250); x, y = pg.evaluate(f"RB.probe('{k}', {m})") or pts[k]; pg.mouse.move(x, y); pg.wait_for_timeout(450)
        st = pg.evaluate("({sel: RB.sel, lit: RB.lit, hotLabels: [...document.querySelectorAll('.lab.hot')].map(d => RB.labels.indexOf(d)), dimmed: document.querySelectorAll('.lab.dimmed').length, tip: document.getElementById('tip').style.display === 'block' ? document.getElementById('tip').innerText.slice(0, 40) : ''})")
        # live ticks keep adding bars, so compare with the lane's element counts as they are at the moment of the hover
        want = pg.evaluate(f"({{vol: RB.volHit.filter(x => x === {m}).length, news: RB.newsHit.filter(h => h[2] === {m}).length, prof: RB.profHit.filter(x => x === {m}).length}})")
        ok = st["sel"] == m and st["lit"]["vol"] == want["vol"] and st["lit"]["news"] == want["news"] and st["lit"]["prof"] == want["prof"] and st["hotLabels"] == [m] and st["dimmed"] >= pg.evaluate("RB.labels.filter(d => d.style.display !== 'none').length") - 1
        if k == "news" and "Benzinga" not in st["tip"]: ok = False
        rows.append((k, ok)); 
        if shot and k == shot[0]: pg.screenshot(path=str(shot[1]))
        if not ok: FAILS.append(f"{level}/{k}: {st} want {want}")
    print(f"hover link [{level}] lane {m} ({pg.evaluate(f'RB.lanes[{m}].name')}): elements lit vol {want['vol']} news {want['news']} profile {want['prof']} label 1 ->", ", ".join(f"{k}:{'ok' if ok else 'FAIL'}" for k, ok in rows))
    pg.mouse.move(5, 300); pg.wait_for_timeout(300)


def time_test(pg, level):
    """Hover the ribbon (history and last hour), a turnover bar, a news bar and the volume profile; each tooltip must carry an ET timestamp."""
    pg.wait_for_timeout(300); res = []
    for kind, q in (("ribbon", 0.3), ("ribbon", 0.95), ("vol", 0.3), ("news", 0.2), ("prof", 0.5)):
        c = pg.evaluate(f"RB.probeAt('vol', 0, {q})" if kind == "vol" else f"RB.probeAny('{kind}', 0, {q})" if kind in ("news", "prof") else f"RB.ptScreen('{kind}', 0, {q})")
        if not c: res.append(f"{kind}@{q}: no point"); FAILS.append(level + " time " + kind); continue
        pg.mouse.move(5, 300); pg.wait_for_timeout(200); pg.mouse.move(c[0], c[1]); pg.wait_for_timeout(450)
        t = pg.inner_text("#tip").replace("\n", " | ").replace("\t", " ") if pg.evaluate("document.getElementById('tip').style.display") == "block" else ""
        hit = pg.evaluate("RB.lastHit ? RB.lastHit.kind : null")
        need = {"ribbon": ("Time", "Bucket close"), "vol": ("Bar covers",), "news": ("bar covers",), "prof": ("Profile covers",)}[kind]
        ok = " ET" in t and any(x in t for x in need) and (kind != "news" or "Benzinga" in t)
        if kind == "ribbon" and q == 0.95 and "Time Dec" not in t and "Time " not in t: ok = False
        if not ok: FAILS.append(f"{level} time {kind}@{q}: {t[:120]}")
        res.append(f"{kind}@{q}: " + ("ok " if ok else "FAIL ") + t[:95])
        if kind == "ribbon" and q == 0.3 and level == "sectors": pg.screenshot(path=str(out / f"{pre}ribbons_hover_time.png"))
    print(f"hover time [{level}]", " || ".join(res)); pg.mouse.move(5, 300); pg.wait_for_timeout(200)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    pg = b.new_page(viewport={"width": 1680, "height": 980})
    pg.on("console", lambda m: errs.append(m.type + ": " + m.text[:300]) if m.type in ("error", "warning") else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    if live:
        pg.goto(f"http://127.0.0.1:{port}/app/vendor/LICENSE-three.txt"); pg.evaluate(f"localStorage.mvWs = '{live}'")
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?live=1")
        pg.wait_for_function("window.RB && RB.ready && RB.live", timeout=300000)
    else:
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?data=../{data}")
        pg.wait_for_function("window.RB && RB.ready", timeout=120000)
        pg.evaluate("mv.setStep(2160)")
    pg.wait_for_timeout(1500)
    print("lanes", pg.evaluate("RB.lanes.length"), "history rows", pg.evaluate("RB.H"), "sub-industries", pg.evaluate("RB.G"), "volume", pg.evaluate("RB.hasDv"))
    t0 = pg.evaluate("[RB.tauStart, RB.tauNow]")
    if live: pg.wait_for_timeout(11000)
    else: pg.evaluate("mv.S.speed = 1; mv.S.playing = true; mv.updPlay()"); pg.wait_for_timeout(10500); pg.evaluate("mv.S.playing = false; mv.updPlay()")
    print("FIFO, window start/end in 5 s steps", t0, "->", pg.evaluate("[RB.tauStart, RB.tauNow]"))
    print("turnover owners", pg.evaluate("RB.owners.map(o => o.name + ' ' + (o.total * 100).toFixed(2) + '%').slice(0, 4)"), "max rate %/hr", pg.evaluate("(RB.maxRate * 100).toFixed(3)"))
    pg.screenshot(path=str(out / f"{pre}ribbons_top_7d.png"))
    print("labels vs anchors, isometric", pg.evaluate(ANCHOR_JS))
    for az in (20, 110, 200):
        orbit(pg, az); print(f"labels vs anchors, azimuth {az}", pg.evaluate(ANCHOR_JS))
        if az == 110: pg.screenshot(path=str(out / f"{pre}ribbons_rotated.png"))
    pg.evaluate("RB.resetIso()"); pg.wait_for_timeout(600)
    for d in ("1", "28"):
        pg.click(f"#winBtns button[data-d='{d}']"); pg.wait_for_timeout(1800)
        print(d + "d: points per series", pg.evaluate("RB.idxN"), "| index range", pg.evaluate("[(RB.vLo * 100).toFixed(2), (RB.vHi * 100).toFixed(2)]"))
        pg.screenshot(path=str(out / f"{pre}ribbons_top_{d}d.png"))
    pg.click("#winBtns button[data-d='7']"); pg.wait_for_timeout(800)
    time_test(pg, "sectors")
    link_test(pg, "sectors", (("vol", out / f"{pre}ribbons_hover_link_sector.png")))
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.level") != "sector": print("click missed, drilling by call"); pg.evaluate("RB.drill(0)"); pg.wait_for_timeout(1500)
    pg.mouse.move(5, 300); pg.wait_for_timeout(600)
    print("sector:", pg.inner_text("#crumb")[:140], "| lanes", pg.evaluate("RB.lanes.map(l => l.name).slice(0, 5)"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_subindustries.png"))
    link_test(pg, "sub-industries")
    orbit(pg, 140); print("labels vs anchors, sub-industries azimuth 140", pg.evaluate(ANCHOR_JS)); pg.evaluate("RB.resetIso()"); pg.wait_for_timeout(600)
    pg.click("#rbStocks"); pg.wait_for_timeout(1500); pg.mouse.move(5, 300); pg.wait_for_timeout(500)
    print("grouped stocks:", pg.evaluate("RB.lanes.length"), "lanes in", pg.evaluate("RB.owners.length"), "groups; group labels shown", pg.evaluate("RB.grpLabels.filter(d => d.style.display !== 'none').length"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_stocks_grouped.png"))
    link_test(pg, "grouped stocks")
    pg.click("#rbStocks"); pg.wait_for_timeout(1000)
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.level") != "sub": print("click missed, drilling by call"); pg.evaluate("RB.drillSub(RB.lanes[0].ref)"); pg.wait_for_timeout(1500)
    print("sub-industry:", pg.inner_text("#crumb")[:140])
    time_test(pg, "stocks in sub-industry")
    link_test(pg, "stocks in sub-industry", (("news", out / f"{pre}ribbons_hover_link_stock.png")))
    print("stock owners", pg.evaluate("RB.owners.filter(o => o.kind === 'stock').length"), "| stories in view per owner", pg.evaluate("RB.owners.slice(0, 6).map(o => o.name + ':' + o.cnt)"),
          "| volume bars", pg.evaluate("RB.owners[0].bars.filter(b => b[2] > 0).length"), "| news bars", pg.evaluate("RB.newsHit.length"))
    xy = next(c for c in (pg.evaluate(f"RB.probe('news', {m})") for m in range(pg.evaluate("RB.lanes.length"))) if c)
    pg.mouse.move(xy[0], xy[1]); pg.wait_for_timeout(400); tip = pg.inner_text("#tip") if pg.evaluate("document.getElementById('tip').style.display") == "block" else "(no tooltip)"
    print("news hover:", tip.replace("\n", " | ")[:300]); pg.screenshot(path=str(out / f"{pre}ribbons_news_hover.png"))
    pg.mouse.move(5, 300); pg.wait_for_timeout(300)
    pg.evaluate("RB.controls.target.set(104, 3, 40); RB.camera.zoom = 3.4; RB.camera.updateProjectionMatrix(); RB.controls.update()"); pg.wait_for_timeout(900)
    pg.screenshot(path=str(out / f"{pre}ribbons_stock_tracks_zoom.png")); pg.evaluate("RB.resetIso()"); pg.wait_for_timeout(500)
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1200)
    print("stock panel:", pg.evaluate("mv.S.drill >= 0 ? mv.S.meta.tickers[mv.S.drill] : null"))
    pg.screenshot(path=str(out / f"{pre}ribbons_subindustry_drilldown.png"))
    pg.click("#close"); pg.keyboard.press("Escape"); pg.wait_for_timeout(500); pg.keyboard.press("Escape"); pg.wait_for_timeout(800); print("back to", pg.evaluate("RB.level"))
    pg.keyboard.press("2"); pg.wait_for_timeout(600); print("tab", pg.evaluate("mv.S.view")); pg.keyboard.press("1")
    # std-dev mode: toggle, labels in sigma, split kept, tooltip shows index, sigma at the hovered time and ET timestamp, at every level and window
    pg.keyboard.press("1"); pg.wait_for_timeout(800)
    pg.click("#modeBtns button[data-m=sigma]"); pg.wait_for_timeout(1500)
    for level, nav in (("sectors", None), ("sub-industries", "RB.drill(0)"), ("stocks in sub-industry", "RB.drillSub(RB.lanes[0].ref)")):
        if nav: pg.evaluate(nav); pg.wait_for_timeout(1500)
        for d in ("7", "1", "28"):
            pg.click(f"#winBtns button[data-d='{d}']"); pg.wait_for_timeout(1800)
            lab = pg.evaluate("[...document.querySelectorAll('*')].filter(e => e.children.length === 0 && e.offsetParent && /σ$/.test(e.textContent.trim())).length")
            ticks = pg.evaluate("RB.yTicks.filter(t => t.sig).length")
            c = pg.evaluate("RB.ptScreen('ribbon', 0, 0.6)")
            pg.mouse.move(5, 300); pg.wait_for_timeout(200); pg.mouse.move(c[0], c[1]); pg.wait_for_timeout(450)
            t = pg.inner_text("#tip").replace("\n", " | ").replace("\t", " ") if pg.evaluate("document.getElementById('tip').style.display") == "block" else ""
            ok = pg.evaluate("RB.mode") == "sigma" and lab > 0 and ticks > 0 and " ET" in t and "sigma at that time" in t and "Index" in t and (pg.evaluate("RB.splitOn") or d == "1")
            if not ok: FAILS.append(f"sigma {level} {d}d: labels {lab} ticks {ticks} split {pg.evaluate('RB.splitOn')} tip {t[:100]}")
            print(f"sigma [{level}] {d}d:", "ok" if ok else "FAIL", f"labels with sigma {lab}, sigma ticks {ticks}, split {pg.evaluate('RB.splitOn')} |", t[:150])
            if level == "sectors" and d == "7": pg.screenshot(path=str(out / f"{pre}ribbons_sigma_top_7d.png"))
    pg.click("#winBtns button[data-d='7']"); pg.wait_for_timeout(1200)
    pg.click("#modeBtns button[data-m=price]"); pg.wait_for_timeout(1200)
    print("back to price mode:", pg.evaluate("RB.mode"), "sigma labels left", pg.evaluate("[...document.querySelectorAll('*')].filter(e => e.children.length === 0 && e.offsetParent && /σ$/.test(e.textContent.trim())).length"))
    # no-lookahead: sigma_t and the plotted std-dev value at every point must be unchanged when the data after a random step k is removed
    import random
    rnd = random.Random(20261212)
    pg.evaluate("mv.setStep(4000)"); pg.evaluate("RB.up()"); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.mode") != "sigma": pg.click("#modeBtns button[data-m=sigma]"); pg.wait_for_timeout(1200)
    for level, nav in (("sectors", "RB.level !== 'top' ? RB.up() : 0"), ("sub-industries", "RB.drill(0)"), ("stocks in sub-industry", "RB.drillSub(RB.lanes[0].ref)")):
        pg.evaluate(nav); pg.wait_for_timeout(1500)
        for d in ("1", "7", "28"):
            pg.evaluate("mv.setStep(4000)"); pg.click(f"#winBtns button[data-d='{d}']"); pg.wait_for_timeout(1500)
            full = pg.evaluate("RB.sigmaDump()"); k = rnd.randint(900, 3800)
            pg.evaluate(f"mv.setStep({k})"); pg.wait_for_timeout(1200)
            cut = pg.evaluate("RB.sigmaDump()"); nowp = cut["nowP"]
            bad = 0; cmp_n = 0; nan_n = 0; lanes = 0; worst = 0.0; plotted_bad = 0
            for lf, lc in zip(full["lanes"], cut["lanes"]):
                lanes += 1; fm = {q[0]: q for q in lf["pts"]}
                for q in lc["pts"]:
                    if q[0] > nowp or q[0] not in fm: continue
                    f = fm[q[0]]; cmp_n += 1
                    sf, sc = f[2], q[2]
                    if sf is None or sc is None or (isinstance(sf, float) and sf != sf) or (isinstance(sc, float) and sc != sc):
                        nan_n += 1
                        if not ((sf is None or sf != sf) and (sc is None or sc != sc)): bad += 1
                        continue
                    if sf != sc: bad += 1; worst = max(worst, abs(sf - sc))
            # the plotted value uses the window start as its base, which moves when the data is truncated on multi-day windows;
            # recover sigma_t from the plotted value and the indexed ratio, ln(ratio) / (value * sqrt(elapsed minutes)), and compare that
            imp_n = 0; imp_bad = 0
            for lf, lc in zip(full["lanes"], cut["lanes"]):
                fm = {q[0]: q for q in lf["pts"]}; t0f = lf["pts"][0][1]; t0c = lc["pts"][0][1]
                for q in lc["pts"]:
                    if q[0] > nowp or q[0] not in fm: continue
                    f = fm[q[0]]
                    def implied(run, pt, t0):
                        v, r = pt[4], pt[5]
                        if v is None or r is None or v != v or r != r or not v or not r > 0: return None
                        el = (pt[1] - t0) / 12
                        return math.log(r) / (v * math.sqrt(el)) if el > 0 else None
                    ia, ib = implied(full, f, t0f), implied(cut, q, t0c)
                    if ia is None or ib is None: continue
                    imp_n += 1
                    if abs(ia - ib) > 1e-6 * max(1e-12, abs(ia)): imp_bad += 1
            bad += imp_bad
            ok = bad == 0 and cmp_n > 0
            if not ok: FAILS.append(f"lookahead {level} {d}d k={k}: {bad} of {cmp_n} differ")
            print(f"no-lookahead [{level}] {d}d: truncate at step {k} (nowP {nowp}):", "ok" if ok else "FAIL", f"{cmp_n} sigma_t values compared across {lanes} lanes, {imp_n} plotted values checked via implied sigma_t, {bad} differ, {nan_n} undrawn")
            pg.evaluate("mv.setStep(4000)"); pg.wait_for_timeout(800)
    pg.click("#modeBtns button[data-m=price]"); pg.wait_for_timeout(800)
    b.close()
print("console errors/warnings:", errs if errs else "none"); print("hover link failures:", FAILS if FAILS else "none")
