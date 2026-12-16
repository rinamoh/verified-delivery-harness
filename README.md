# Verified Delivery Harness (TRP2 Week 2)

A delivery harness: it takes a client's order from Sim Hours, finds out what the
client's people know, has coding agents build the app, checks it with tests the
builders cannot see, runs it, and serves its live traffic through one front door.
It implements **Factory contract v1** from the Week 2 brief.

> Status, 15 Dec 2026: the front door (relay and HTTPS), Standard Webhooks
> signatures, the exactly-once delivery path, webhooks to the app
> (approval.decided, refund.settled), the version traffic (blue-green switch)
> and the record files are built and tested against the tenx web brief.
> Discovery questions, the mold, the stage loop with coding agents, the
> examiner's checks and the gate are next. An order currently stops after
> reading the world brief (`view`), with a clear "failed" note in `order_status`.

Read next: [DESIGN.md](DESIGN.md) (why it is built this way), [CLAIMS.md](CLAIMS.md) (what we claim and the evidence), [docs/JOURNAL.md](docs/JOURNAL.md) (every step, problem and fix).

## Start it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q                      # all tests should pass
```

Put the settings in `.env` (never committed). Main path, **Relay** (no public address needed):

```
SIMHOURS_RELAY_URL=https://<Sim Hours host>/api/mcp/relay
SIMHOURS_RELAY_KEY=swrelay.v1....          # shown once under My agents -> Endpoints (transport Relay)
PORT=8080
```

Fallback, **HTTPS**: set `SIMHOURS_ENDPOINT_SECRET=whsec_...` instead, run a tunnel
(`cloudflared tunnel --url http://127.0.0.1:8080`) and register `https://<address>/mcp`
under My agents -> Endpoints (transport HTTPS).

Then `python -m harness.main`. With the relay on, the first real items it cannot
read are written to `relay/unknown.jsonl`, and the relay's tool list to `relay/tools.json`.

Test without Sim Hours (local stand-in for the Halden world, test tool only):

```bash
python -m standin.driver --harness http://127.0.0.1:8080/mcp --secret "$SIMHOURS_ENDPOINT_SECRET"
```

## How it fits together

```
Sim Hours ──relay item (harness/relay.py) or signed HTTPS MCP call──▶ front door (harness/frontdoor.py)
                                 │  SignatureMiddleware: Standard Webhooks signature + webhook-id dedupe (harness/signature.py)
                                 ├─ describe / order_status ── answers from the store
                                 ├─ submit_order ── store the order once ─▶ background pipeline (harness/orders.py)
                                 │                                           brief ▶ questions ▶ mold ▶ stages ▶ checks ▶ gate ▶ deploy
                                 └─ deliver ── claim request_id once (harness/store.py)
                                               ▶ traffic sends it to the live version (harness/traffic.py)
                                               ▶ app acts on the world with the app token
                                               ▶ answer stored, written to deliveries/ (harness/records.py)
Sim Hours ──approval.decided / refund.settled webhook──▶ checked, acted on once ▶ live version's POST /webhook
```

| File | What it does |
|---|---|
| `harness/config.py` | Settings from environment variables (works the same on a laptop and in the Sim Hours sandbox) |
| `harness/signature.py` | Checks each call came from Sim Hours and is fresh |
| `harness/frontdoor.py` | The MCP server and its four tools; the exactly-once delivery logic; webhooks to the app |
| `harness/relay.py` | The relay transport: polls Sim Hours for items and answers them (no public address) |
| `harness/store.py` | SQLite: orders, products, versions, deliveries, signed messages already answered |
| `harness/traffic.py` | Starts app versions, health checks, blue-green switch, forwards deliveries |
| `harness/records.py` | Writes `deliveries/`, `webhooks/`, `ledger/`, `conversations/` as things happen |
| `harness/world.py` | Client for the world's MCP tools (brief, questions, services) |
| `harness/orders.py` | What happens to an order after it is accepted |
| `standin/` | **Test tool only**: our stand-in for Sim Hours and the Halden world, written from the brief |
| `tests/` | Contract, signature, exactly-once, webhook, relay, blue-green and stand-in tests |

## Reused code and credit

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT) for the MCP server.
- [Uvicorn](https://www.uvicorn.org/), [Starlette](https://www.starlette.io/), [HTTPX](https://www.python-httpx.org/).
- Everything under `harness/`, `standin/` and `tests/` is written for this project.

## Coding harnesses and models

Not registered yet (the stage loop is next). `describe` reports them once they are.
