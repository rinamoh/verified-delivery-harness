# Verified Delivery Harness (TRP2 Week 2)

A delivery harness: it takes a client's order from Sim Hours, finds out what the
client's people know, has coding agents build the app, checks it with tests the
builders cannot see, runs it, and serves its live traffic through one front door.
It implements **Factory contract v1** from the Week 2 brief.

> Status, 17 Dec 2026: the whole path works end to end in Sim Hours. Halden Trail was run four times, and the
> submitted run 4 scored 88 against a no-app baseline of 46 (`RESULTS.md`). On 20 Dec the same harness built
> Larkspur Pantry, a different client, and its submitted run scored 90 (run `01a2904d`, `RESULTS.md`). What is proven, and the known gaps,
> are in `CLAIMS.md`.

Read next: [DESIGN.md](DESIGN.md) (why it is built this way), [CLAIMS.md](CLAIMS.md) (what we claim and the evidence), [RESULTS.md](RESULTS.md) (scores, cost and time), [RELEASES.md](RELEASES.md) (every release), [docs/JOURNAL.md](docs/JOURNAL.md) (every step, problem and fix).

## Start it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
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
| `harness/orders.py` | What happens to an order after it is accepted: discovery, mold, build, release, change orders |
| `harness/discovery.py`, `harness/mold.py` | Questions to the client's people; the mold (the client's rules as data) |
| `harness/build.py` | Stage loop: contracts, examiner checks (separate repository), builder, gate |
| `harness/mutants.py` | Planted bugs after each release: which wrong copies of a helper its checks catch |
| `harness/llm.py` | One model client for every role (Gemini, Groq, or the Sim Hours model service) |
| `harness/github.py` | The GitHub App: product and checks repositories, issues, commits as the App's bot |
| `harness/report.py` | Prints the RESULTS.md tables from `ledger/` and `deliveries/` |
| `harness/templates/app/` | The app every product starts from: decision engine, runtime checks (`guard.py`), helpers |
| `standin/` | **Test tool only**: our stand-in for Sim Hours and the Halden world, written from the brief |
| `tests/` | Contract, signature, exactly-once, webhook, relay, blue-green and stand-in tests |

## Records

`ledger/`, `conversations/`, `deliveries/` and `webhooks/` are written as things happen, one JSON line per event.
`docs/evidence/` holds the Sim Hours run and debrief pages for each graded run. To check the figures, run
`python -m harness.report` and compare its output with `RESULTS.md`.

## Coding harnesses and models (as reported by `describe`)

- Coding harness: `vdh-stage-loop`, our own file-writing stage loop (DESIGN.md says why it is not mini-swe-agent
  or OpenCode).
- Models: Gemini 3.5 Flash-Lite (discovery, mold, builder), Gemini 3.1 Flash-Lite (builder's third try, app),
  Groq openai/gpt-oss-120b (examiner), Gemma 4 31B (app fallback). Set by role in `harness/llm.py`, and each can
  be overridden with `VDH_MODEL_<ROLE>`.

## Reused code and credit

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT) for the MCP server and client.
- [Uvicorn](https://www.uvicorn.org/), [Starlette](https://www.starlette.io/), [HTTPX](https://www.python-httpx.org/),
  [PyJWT](https://pyjwt.readthedocs.io/) and [pytest](https://pytest.org/) (the gate runs the examiner's checks with it).
- **Our own work:** everything under `harness/`, `standin/` and `tests/`, plus the Dockerfile, written for this
  project with an AI coding assistant. No code was copied from other projects. Every part is covered by the tests
  in `tests/`.

## Submission links

| Run | Product repository | Checks repository |
|---|---|---|
| Halden Trail run 4 (01a27fd8) | https://github.com/sebrina-factory/halden-trail--order-1-5c9b31 | https://github.com/sebrina-factory/halden-trail--order-1-5c9b31-checks |
| Larkspur run 4 (01a2904d) | https://github.com/sebrina-factory/larkspur-pantry--order-1-10ce6c | https://github.com/sebrina-factory/larkspur-pantry--order-1-10ce6c-checks |

Earlier runs' repositories (named in RELEASES.md) are public in the same organization.
