"""Headless check of the 3D ribbon view (Chrome + SwiftShader WebGL): loads a replay (or a live server), checks console
errors, FIFO scrolling, window toggles, drill-down and the stock panel, and saves screenshots to output/.
Usage: python scripts/check_ribbons.py [replay .mvz relative to repo root] [--live ws://127.0.0.1:8765]"""
import os, sys, functools, http.server, socketserver, threading, pathlib
from playwright.sync_api import sync_playwright
R = pathlib.Path(__file__).resolve().parents[1]
args = sys.argv[1:]; live = None
if "--live" in args: live = args[args.index("--live") + 1]; args = [a for a in args if a not in ("--live", live)]
data = args[0] if args else "output/replay_2026-12-09.mvz"
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(R))); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
errs = []; out = R / "output"
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    pg = b.new_page(viewport={"width": 1680, "height": 980})
    pg.on("console", lambda m: errs.append(m.type + ": " + m.text[:300]) if m.type in ("error", "warning") else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    pre = "live_" if live else ""
    if live:
        pg.goto(f"http://127.0.0.1:{port}/app/vendor/LICENSE-three.txt"); pg.evaluate(f"localStorage.mvWs = '{live}'")
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?live=1")
        pg.wait_for_function("window.RB && RB.ready && RB.live", timeout=240000)
    else:
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?data=../{data}")
        pg.wait_for_function("window.RB && RB.ready", timeout=120000)
        pg.evaluate("mv.setStep(2160)")
    pg.wait_for_timeout(1500)
    print("lanes", pg.evaluate("RB.lanes.length"), "history points", pg.evaluate("RB.H"), "points drawn per series", pg.evaluate("RB.idxN"))
    # FIFO: the window start moves forward one 5 s step per tick
    t0 = pg.evaluate("[RB.tauStart, RB.tauNow]")
    if live: pg.wait_for_timeout(11000)
    else: pg.evaluate("mv.S.speed = 1; mv.S.playing = true; mv.updPlay()"); pg.wait_for_timeout(10500); pg.evaluate("mv.S.playing = false; mv.updPlay()")
    t1 = pg.evaluate("[RB.tauStart, RB.tauNow]")
    print("window start/end in 5 s steps", t0, "->", t1)
    if not live: pg.evaluate("mv.S.speed = 1; mv.S.playing = true; mv.updPlay()"); pg.wait_for_timeout(2600)
    pg.screenshot(path=str(out / f"{pre}ribbons_top_7d.png"))
    pg.click("#winBtns button[data-d='28']"); pg.wait_for_timeout(1800)
    print("28d: points per series", pg.evaluate("RB.idxN"), "bucket info", pg.inner_text("#rbInfo")[:160])
    pg.screenshot(path=str(out / f"{pre}ribbons_top_28d.png"))
    pg.click("#winBtns button[data-d='14']"); pg.wait_for_timeout(800)
    # drill into the largest sector by clicking its ribbon
    x, y = pg.evaluate("RB.laneScreen(0)")
    pg.mouse.move(x, y + 46); pg.wait_for_timeout(300); pg.mouse.click(x, y + 46); pg.wait_for_timeout(1500)
    if pg.evaluate("RB.level") != "sector": pg.evaluate("RB.drill(RB.lanes[0].j)"); pg.wait_for_timeout(1500)
    print("drilled:", pg.inner_text("#crumb")[:120], "lanes", pg.evaluate("RB.lanes.length"))
    pg.mouse.move(5, 300); pg.wait_for_timeout(500)
    print("frames/s in the 76-lane sector view (software WebGL, so a floor):", pg.evaluate("new Promise(r => { let n = 0; const t0 = performance.now(); const f = () => { n++; if (performance.now() - t0 < 3000) requestAnimationFrame(f); else r(Math.round(n / 3)); }; requestAnimationFrame(f); })"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_14d.png"))
    x, y = pg.evaluate("RB.laneScreen(0)")
    pg.mouse.click(x, y + 46); pg.wait_for_timeout(1200)
    print("stock panel:", pg.evaluate("mv.S.drill >= 0 ? mv.S.meta.tickers[mv.S.drill] : null"))
    pg.screenshot(path=str(out / f"{pre}ribbons_sector_drilldown.png"))
    pg.click("#close"); pg.click("#crumbTop"); pg.wait_for_timeout(1000); print("back to", pg.evaluate("RB.level"))
    pg.keyboard.press("2"); pg.wait_for_timeout(600); print("tab", pg.evaluate("mv.S.view")); pg.keyboard.press("1")
    b.close()
print("console errors/warnings:", errs if errs else "none")
