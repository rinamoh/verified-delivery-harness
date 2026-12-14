# Verified Delivery Harness (TRP2 Week 2)

A delivery harness: it takes a client's order from Sim Hours, finds out what the
client's people know, has coding agents build the app, checks it with tests the
builders cannot see, runs it, and serves its live traffic through one front door.
It implements **Factory contract v1** from the Week 2 brief.

> Status, 14 Dec 2026: the front door, the exactly-once delivery path, the
> version router (blue-green switch) and the record files are built and tested.
> Discovery questions, the mold, the stage loop with coding agents, the
> examiner's checks and the gate are next. An order currently stops after
> reading the world brief, with a clear "failed" note in `order_status`.

## Start it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q                      # all tests should pass

export SIMHOURS_REGISTRATION_SECRET=...  # shown once by Sim Hours when you register the harness
export PORT=8080
python -m harness.main                   # front door at http://127.0.0.1:8080/mcp

# public https address (free Cloudflare quick tunnel; the URL changes on every restart)
cloudflared tunnel --url http://127.0.0.1:8080
# register https://<random>.trycloudflare.com/mcp in Sim Hours -> My agents -> Harness
```

Test without Sim Hours (local stand-in for the Halden world, test tool only):

```bash
python -m standin.driver --harness http://127.0.0.1:8080/mcp --secret "$SIMHOURS_REGISTRATION_SECRET"
```

## How it fits together

```
Sim Hours ──signed MCP call──▶ front door (harness/frontdoor.py)
                                 │  SignatureMiddleware: bearer + HMAC + freshness (harness/signature.py)
                                 ├─ describe / order_status ── answers from the store
                                 ├─ submit_order ── store the order once ─▶ background pipeline (harness/orders.py)
                                 │                                           brief ▶ questions ▶ mold ▶ stages ▶ checks ▶ gate ▶ deploy
                                 └─ deliver ── claim request_id once (harness/store.py)
                                               ▶ router sends it to the live version (harness/router.py)
                                               ▶ app acts on the world with the app token
                                               ▶ answer stored, written to deliveries/ (harness/records.py)
```

| File | What it does |
|---|---|
| `harness/config.py` | Settings from environment variables (works the same on a laptop and in the Sim Hours sandbox) |
| `harness/signature.py` | Checks each call came from Sim Hours and is fresh |
| `harness/frontdoor.py` | The MCP server and its four tools; the exactly-once delivery logic |
| `harness/store.py` | SQLite: orders, products, versions, deliveries |
| `harness/router.py` | Starts app versions, health checks, blue-green switch, forwards deliveries |
| `harness/records.py` | Writes `deliveries/`, `ledger/`, `conversations/` as things happen |
| `harness/world.py` | Client for the world's MCP tools (brief, questions, services) |
| `harness/orders.py` | What happens to an order after it is accepted |
| `standin/` | **Test tool only**: our stand-in for Sim Hours and the Halden world, written from the brief |
| `tests/` | Contract, signature, exactly-once, blue-green and stand-in tests |

## Reused code and credit

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT) for the MCP server.
- [Uvicorn](https://www.uvicorn.org/), [Starlette](https://www.starlette.io/), [HTTPX](https://www.python-httpx.org/).
- Everything under `harness/`, `standin/` and `tests/` is written for this project.

## Coding harnesses and models

Not registered yet (the stage loop is next). `describe` reports them once they are.
