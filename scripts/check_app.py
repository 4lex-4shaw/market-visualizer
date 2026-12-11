"""Headless check of the web app with Playwright/Chromium: loads a replay, checks console errors, exercises playback,
the Cluster and Risk views, axis dropdowns, lasso and the drilldown, and writes screenshots to output/.
Usage: python scripts/check_app.py [replay file relative to repo root] [--live ws://127.0.0.1:8765]"""
import os, sys, time, threading, functools, http.server, socketserver, pathlib
from playwright.sync_api import sync_playwright
R = pathlib.Path(__file__).resolve().parents[1]
args = sys.argv[1:]
live = None
if "--live" in args: live = args[args.index("--live") + 1]; args = [a for a in args if a not in ("--live", live)]
data = args[0] if args else "output/replay_2026-12-09.mvz"
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(R))); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
errs = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    pg = b.new_page(viewport={"width": 1680, "height": 980}, device_scale_factor=1)
    pg.on("console", lambda m: errs.append(m.type + ": " + m.text) if m.type in ("error", "warning") else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    if live:
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?live=1")
        pg.evaluate(f"localStorage.mvWs = '{live}'"); pg.goto(f"http://127.0.0.1:{port}/app/index.html?live=1")
        pg.wait_for_function("window.mv && mv.S.mode === 'live' && mv.S.frames.length > 0", timeout=180000)
        pg.keyboard.press("2")   # the default view is Ribbons 3D (checked by check_ribbons.py); this script covers Cluster and Risk
        n0 = pg.evaluate("mv.S.frames.length"); pg.wait_for_timeout(16000); n1 = pg.evaluate("mv.S.frames.length")
        print("live frames", n0, "->", n1, "clock", pg.inner_text("#clock"), "status", pg.inner_text("#status"))
        pg.screenshot(path=str(R / "output/live_cluster.png"))
        i = pg.evaluate("mv.S.meta.tickers.indexOf('MSFT') >= 0 ? mv.S.meta.tickers.indexOf('MSFT') : 0")
        pg.evaluate(f"mv.openDrill({i})"); pg.wait_for_timeout(1200); pg.screenshot(path=str(R / "output/live_drilldown.png"))
    else:
        pg.goto(f"http://127.0.0.1:{port}/app/index.html?data=../{data}")
        pg.wait_for_function("window.mv && mv.S.meta !== null && document.getElementById('loader').style.display === 'none'", timeout=120000)
        pg.keyboard.press("2")   # the default view is Ribbons 3D (checked by check_ribbons.py); this script covers Cluster and Risk
        print("loaded N", pg.evaluate("mv.S.N"), "T", pg.evaluate("mv.S.T"))
        k0 = pg.evaluate("mv.S.k"); pg.select_option("#speed", "60"); pg.click("#play"); pg.wait_for_timeout(3000); pg.click("#play")
        k1 = pg.evaluate("mv.S.k"); print("playback advanced", k0, "->", k1)
        pg.evaluate("mv.setStep(2160)"); pg.wait_for_timeout(1500)   # 12:30 ET
        pg.evaluate("mv.S.playing = true; S.speed = 1; updPlay()"); pg.wait_for_timeout(1800)
        pg.screenshot(path=str(R / "output/cluster_midsession.png"))
        pg.keyboard.press("v"); pg.wait_for_timeout(1500); print("view", pg.evaluate("mv.S.view"))
        pg.screenshot(path=str(R / "output/risk_view.png"))
        pg.select_option("#ax", "iv60"); pg.select_option("#ay", "skew"); pg.wait_for_timeout(1500)
        pg.screenshot(path=str(R / "output/risk_view_iv_skew.png"))
        pg.select_option("#ax", "relvol"); pg.select_option("#ay", "vov"); pg.wait_for_timeout(800)
        # lasso the upper-right quadrant of the risk view, then switch back and confirm the same selection is highlighted
        pg.mouse.move(700, 80); pg.mouse.down(); [pg.mouse.move(x, y) for x, y in ((1650, 80), (1650, 700), (700, 700), (700, 90))]; pg.mouse.up()
        print("lasso selected", pg.evaluate("mv.S.sel ? mv.S.sel.size : 0"))
        pg.keyboard.press("v"); pg.wait_for_timeout(1500); pg.screenshot(path=str(R / "output/cluster_lasso.png"))
        pg.keyboard.press("Escape")
        i = pg.evaluate("mv.S.meta.tickers.indexOf('NVDA')")
        x, y = pg.evaluate(f"[mv.pos[2*{i}], mv.pos[2*{i}+1]]")
        pg.mouse.click(x, y + 46); pg.wait_for_timeout(1500)
        print("drill", pg.evaluate("mv.S.drill"), "ticker", pg.evaluate("mv.S.drill >= 0 ? mv.S.meta.tickers[mv.S.drill] : null"))
        pg.mouse.move(x, y + 46); pg.wait_for_timeout(500)
        pg.screenshot(path=str(R / "output/drilldown.png"))
    b.close()
print("console errors/warnings:", errs if errs else "none")
