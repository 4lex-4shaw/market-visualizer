import asyncio, json, websockets, time, sys
KEY = [l.split("=",1)[1].strip().strip('"') for l in open("/home/box/secrets/massive.env") if l.startswith("MASSIVE_API_KEY=")][0]
async def probe(url, sub):
    try:
        async with websockets.connect(url, open_timeout=15) as ws:
            msgs = [json.loads(await asyncio.wait_for(ws.recv(), 10))]
            await ws.send(json.dumps({"action": "auth", "params": KEY}))
            msgs.append(json.loads(await asyncio.wait_for(ws.recv(), 10)))
            await ws.send(json.dumps({"action": "subscribe", "params": sub}))
            t0 = time.time(); n = 0; sample = []
            while time.time() - t0 < 12:
                try: m = json.loads(await asyncio.wait_for(ws.recv(), 3))
                except asyncio.TimeoutError: continue
                for e in m:
                    n += 1
                    if len(sample) < 3: sample.append(e)
            print(url, "|", [x for x in msgs], "| events in 12s:", n, "| sample:", sample)
    except Exception as e: print(url, "ERR", repr(e)[:200])
async def main():
    for u in ["wss://socket.massive.com/stocks", "wss://delayed.massive.com/stocks", "wss://socket.polygon.io/stocks"]:
        await probe(u, "A.AAPL,A.MSFT,A.NVDA")
asyncio.run(main())
