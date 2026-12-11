"""Headless check of the 3D ribbon view (Chrome + SwiftShader WebGL): loads a replay (or a live server), checks console
errors, FIFO scrolling, the 1d..28d windows, the turnover track and volume profile, sector -> sub-industry -> stock
navigation, the stock drilldown panel, and that every label stays on its projected 3D anchor at several camera azimuths.
Screenshots go to output/ (prefix live_ in live mode).
Usage: python scripts/check_ribbons.py [replay .mvz relative to repo root] [--live ws://127.0.0.1:8765]"""
import os, sys, math, functools, http.server, socketserver, threading, pathlib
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
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.level") != "sector": print("click missed, drilling by call"); pg.evaluate("RB.drill(0)"); pg.wait_for_timeout(1500)
    pg.mouse.move(5, 300); pg.wait_for_timeout(600)
    print("sector:", pg.inner_text("#crumb")[:140], "| lanes", pg.evaluate("RB.lanes.map(l => l.name).slice(0, 5)"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_subindustries.png"))
    orbit(pg, 140); print("labels vs anchors, sub-industries azimuth 140", pg.evaluate(ANCHOR_JS)); pg.evaluate("RB.resetIso()"); pg.wait_for_timeout(600)
    pg.click("#rbStocks"); pg.wait_for_timeout(1500); pg.mouse.move(5, 300); pg.wait_for_timeout(500)
    print("grouped stocks:", pg.evaluate("RB.lanes.length"), "lanes in", pg.evaluate("RB.owners.length"), "groups; group labels shown", pg.evaluate("RB.grpLabels.filter(d => d.style.display !== 'none').length"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_stocks_grouped.png"))
    pg.click("#rbStocks"); pg.wait_for_timeout(1000)
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.level") != "sub": print("click missed, drilling by call"); pg.evaluate("RB.drillSub(RB.lanes[0].ref)"); pg.wait_for_timeout(1500)
    print("sub-industry:", pg.inner_text("#crumb")[:140])
    x, y = pg.evaluate("RB.laneClick(0)"); pg.mouse.move(x, y); pg.wait_for_timeout(300); pg.mouse.click(x, y); pg.wait_for_timeout(1200)
    print("stock panel:", pg.evaluate("mv.S.drill >= 0 ? mv.S.meta.tickers[mv.S.drill] : null"))
    pg.screenshot(path=str(out / f"{pre}ribbons_subindustry_drilldown.png"))
    pg.click("#close"); pg.keyboard.press("Escape"); pg.wait_for_timeout(500); pg.keyboard.press("Escape"); pg.wait_for_timeout(800); print("back to", pg.evaluate("RB.level"))
    pg.keyboard.press("2"); pg.wait_for_timeout(600); print("tab", pg.evaluate("mv.S.view")); pg.keyboard.press("1")
    b.close()
print("console errors/warnings:", errs if errs else "none")
