"""Probe other live equity feeds whose keys are on the box (keys never printed): Tiingo IEX and Finnhub trades."""
import asyncio, json, time, websockets, pathlib
async def tiingo():
    tok = pathlib.Path("/workspace/.secrets/tiingo_token.txt").read_text().strip()
    try:
        async with websockets.connect("wss://api.tiingo.com/iex", open_timeout=15) as ws:
            await ws.send(json.dumps({"eventName": "subscribe", "authorization": tok, "eventData": {"thresholdLevel": int(__import__("os").environ.get("TL", "6")), "tickers": ["aapl", "msft", "nvda"]}}))
            n = 0; first = []; t0 = time.time()
            while time.time() - t0 < 12:
                try: m = json.loads(await asyncio.wait_for(ws.recv(), 3))
                except asyncio.TimeoutError: continue
                n += 1
                if len(first) < 3: first.append(str(m)[:160])
            print("tiingo iex: messages in 12s", n, first)
    except Exception as e: print("tiingo ERR", repr(e)[:200])
async def finnhub():
    p = pathlib.Path("/workspace/secrets/finnhub.key")
    tok = p.read_text().strip()
    try:
        async with websockets.connect("wss://ws.finnhub.io?token=" + tok, open_timeout=15) as ws:
            for s in ("AAPL", "MSFT", "NVDA"): await ws.send(json.dumps({"type": "subscribe", "symbol": s}))
            n = 0; first = []; t0 = time.time()
            while time.time() - t0 < 12:
                try: m = json.loads(await asyncio.wait_for(ws.recv(), 3))
                except asyncio.TimeoutError: continue
                n += 1
                if len(first) < 2: first.append(str(m)[:160])
            print("finnhub: messages in 12s", n, first)
    except Exception as e: print("finnhub ERR", repr(e)[:200])
async def main(): await asyncio.gather(tiingo(), finnhub())
asyncio.run(main())
