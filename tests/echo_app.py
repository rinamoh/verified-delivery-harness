"""A tiny stand-in app for traffic tests. NOT a product. It answers the app contract
(/health, /deliver, /webhook), counts how many times each request_id reached it, and can be slowed down."""
import asyncio, json, os, sys
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
import uvicorn

VERSION = os.environ.get("APP_VERSION", "v0")
DELAY = float(os.environ.get("ECHO_DELAY_S", "0"))
COUNT_FILE = Path(os.environ.get("ECHO_COUNT_FILE", "/tmp/echo_counts.jsonl"))

async def health(request):
    return JSONResponse({"ok": True, "version": VERSION})

async def deliver(request):
    d = await request.json()
    with COUNT_FILE.open("a") as f:
        f.write(json.dumps({"request_id": d["request_id"], "version": VERSION}) + "\n")
    await asyncio.sleep(DELAY)
    return JSONResponse({"status": "handled", "summary": f"echo {d['request_id']} by {VERSION}"})

async def webhook(request):
    e = await request.json()
    with COUNT_FILE.open("a") as f:
        f.write(json.dumps({"event": e.get("type"), "data": e.get("data"), "version": VERSION}) + "\n")
    return JSONResponse({"ok": True})

app = Starlette(routes=[Route("/health", health), Route("/deliver", deliver, methods=["POST"]),
                        Route("/webhook", webhook, methods=["POST"])])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
