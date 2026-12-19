# Design: the Verified Delivery Harness

This file describes how the harness is built and why. Decisions were made with Sebrina and are dated. The full
history, with the debrief line behind each fix, is in `docs/JOURNAL.md`.

## The front door (`harness/frontdoor.py`, `harness/relay.py`)

- **Transport.** The harness runs on a laptop with no public address, so it connects out to Sim Hours through the
  relay. Three workers poll `endpoint_inbox_next`, acknowledge each item, and serve it in its own task. HTTPS
  with Standard Webhooks signatures is built and tested as a fallback (`harness/signature.py`).
- **Exactly once.** `deliver` claims each `request_id` in SQLite before any work. A repeat gets the stored
  answer. A copy that arrives while the first is still running waits for that first one.
- **Answer in time (17 Dec).** If the app has not finished within 25 s, the front door answers `deferred` and the
  work continues once in the background. Halden run 4 showed that the relay's queue time counts against the
  deadline: every ticket answered after 50 s was late.
- **Webhooks.** `approval.decided` and `refund.settled` are deduplicated on webhook id and on event id, scoped to
  the product. Sim Hours reuses ids such as `ap_1` across runs, and run 2 lost its approvals because the scope
  was global.

## Discovery and the mold (`harness/discovery.py`, `harness/mold.py`)

- **Discovery.** It reads the brief (`view`) and the policy pages, asks each person a fixed set of questions, then
  asks a model for follow-ups where answers left a gap (at most 12). Every question and answer goes to
  `conversations/<order>.jsonl`.
- **Questions fit the client (19 Dec).** Policy pages are read from inside the world's `{ok, data}` answer
  (`_list_in`). Every person gets one open question. Questions are added from the tool names, for example
  subscription, address or kitchen tools, each to the person whose role fits. Returns questions are asked only when
  the brief or the request talks about a returns desk, policy, window, label or rules (`is_returns_desk`,
  `RETURNS_ONLY`). A slow answer costs one question, never the order (sat-1).
- **The mold.** A model writes the mold: the client's rules as `{id, when, then, source}`, the approval limit and
  channel, hand-off cases and scheduled jobs. Each rule names its source: `ask:<person>#<question number>`,
  `policy:<page> <id>`, `order` or `brief`. Doubts go to `open_questions`. Values the harness picks itself
  (for example the 25 s answer limit) live in code, not in the mold. Marking them in the mold is a known gap
  (`CLAIMS.md`).
- **Where molds and conversations live.** Each mold is committed as `mold.json` (and `MOLD.md`) in its product
  repository, next to `docs/discovery.json`. A copy of each graded run's mold is kept in this repository under
  `molds/<product>.json`. Every discovery question and answer is in `conversations/<order>.jsonl`; an earlier
  run of the same order is kept as `conversations/<order>-run<n>-<run id>.jsonl`. Runs that share one file are
  told apart by `product_id` on every line (its last 6 characters are the end of the Sim Hours run id).

## Stages, routing and why (`harness/build.py`, `harness/llm.py`)

| Role | Model | Why |
| --- | --- | --- |
| discovery, mold, builder | Gemini 3.5 Flash-Lite | Fast enough for the build phase. 3.8 Flash took 236.7 s for one mold (16 Dec) |
| builder, third try | Gemini 3.1 Flash-Lite | A second free quota |
| examiner | Groq gpt-oss-120b | A different provider from the builder, so the checks are independent |
| app at run time | Gemini 3.1 Flash-Lite, falling back to Gemma 4 31B | Fast and cheap for one plan per ticket |
| app at run time, from 19 Dec 21:30 EAT | Gemini 3.1 Flash-Lite through OpenRouter (`openrouter:google/gemini-3.1-flash-lite`), falling back to Groq gpt-oss-120b | The same model on a paid key: the free Gemini quota ran out in Larkspur run 3. Set in `.env` (`VDH_MODEL_APP`, `VDH_MODEL_APP_FALLBACK`), no code path changes |

All models run on free tiers with our own keys. A role set to `simhours:<model>` uses the Sim Hours model service
instead, for a sandbox. The build path works like this:
1. A model turns the mold into up to 8 small helper contracts.
2. For each contract, the examiner writes pytest checks and the builder writes the function, with up to 3 tries.
   The builder sees only the failing lines.
3. Each stage gets its own GitHub issue and commit, and its own ledger line.

## Where the checks live, and the gate

- **Separate repository.** The examiner's checks go to `<product>-checks`, a separate repository the builder never
  reads. The product repository holds no test files, and `tests/test_standin.py` asserts this.
- **The gate.** A helper enters `app/rules.py` only if its checks pass. Before release, the checks for every
  passed helper run once more with all helpers together.
- **Planted bugs (17 Dec, `harness/mutants.py`).** After each release, the harness makes small wrong copies of
  every released helper, for example `<=` to `<` or 30 to 31. It runs that helper's checks on each copy and
  records which ones were caught, in `mutants/<version>.json` in the checks repository and in the ledger.
- **Runtime checks in the app (`app/guard.py`).** These sit on top of the gate.
  - Code computes days since delivery and the customer's return history.
  - A plan that breaks a rule (refund past the window, a gift, final sale, an open dispute, too many returns) goes
    back to the model once. If it still breaks the rule, code removes the money and hands the ticket to a person.
  - A plan whose words say money moves but which has no money action is sent back once.
  - Customer text is passed as untrusted data.
- **Facts by code before the plan (19 Dec, `app/engine.py`).**
  - Code reads the order's linked records through `get` tools whose arguments it already has, plus `get` tools
    with no arguments (for example cut-offs), at most 4 calls, never `search`.
  - Code works out the date, weekday and time of the virtual clock (`clock_by_code`), so cut-off rules do not
    depend on the model's arithmetic.
  - A world answer of `{ok: false}` that says 503 or "try again" is retried like a timeout, up to 4 times with
    doubling waits.
  - A world call that times out or is dropped is retried the same way (sat-2). Writes carry our idempotency key,
    so a retried write happens once.
  - The same amount, by the same money tool, on the same order is not paid again from a second ticket (sat-3).

## Deployment and the traffic channel (`harness/traffic.py`)

- **Versions.** Each version of a product runs as its own process with its own port. The traffic channel forwards
  each delivery to the live version and records `served_by_version`.
- **Switching.** A new version starts beside the old one and goes live only after its `/health` answers with its
  version number. The old version drains its in-flight work before it stops.
- **Restarts.** App data, such as pending approvals and handled tickets, is one SQLite file shared by all versions,
  so a switch loses nothing.

## How a change goes live (`harness/orders.py`, `change`)

1. **Hold.** Tickets that arrive during the change wait, at most 60 s, so the new version answers them.
2. **Rule, word for word.** Code adds the client's words as a rule at once, and reads a dollar limit such as
   "$150" into the approval limit.
3. **Model edits.** A model has 25 s to write precise rule edits. Old rules are never deleted, and a touched rule
   keeps a note to follow the change where the two differ. Run 1 lost its late-return rule when a change deleted it.
4. **Release.** The new mold is committed as version x.(y+1).0, started beside the old version, switched live and
   reported with `report_change_live` and its commit.

The tested helpers are not rebuilt for a change. A known gap is that the change is not yet tested against
before-and-after cases before the switch (`CLAIMS.md`).

## Records (Final 3 evidence)

| Folder | One line per |
| --- | --- |
| `conversations/` | question |
| `ledger/` | stage, with model, tokens, seconds, outcome, commit and issue; since 17 Dec also `release` and `planted-bugs` |
| `deliveries/` | delivery, with request id, version, status and latency |
| `webhooks/` | event |

`python -m harness.report` turns these into the tables in `RESULTS.md`.

## People in the loop

Agents write and check the code, and no person reviews it. A person still approves every refund above the
client's limit, and every case the rules hand off (injury, legal threat, dispute, repeated returns) goes to a
person. Those are the decisions a wrong answer cannot take back.
