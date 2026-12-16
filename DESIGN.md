# Design: the Verified Delivery Harness

This file covers the choices and the reasons behind them. Decisions were made with Sebrina and are dated.

## Transport: relay first, HTTPS as fallback (15 Dec)

The harness runs on a laptop with no public address. The relay lets it connect out to Sim Hours, so no tunnel is needed. HTTPS with Standard Webhooks signatures is implemented too, and both are tested. Only Sim Hours calls the front door. Over HTTPS, every call must carry a valid signature. Over the relay, the relay key proves the connection. There is no chat surface.

## Identity: a GitHub App on the `sebrina-factory` org (15 Dec)

The harness creates one repo per product, plus a separate private `<product>-checks` repo for the examiner. It opens an issue for each stage and commits as the App's bot user. The App's private key lives outside the repo. No personal credential is inside the harness.

## Builder: our own stage loop instead of mini-swe-agent or OpenCode (16 Dec)

The T4 plan was to compare mini-swe-agent with OpenCode. Both drive a Unix shell for their tool calls, and the harness runs on Windows. So the builder is a small file-writing loop: the model writes one function, the harness runs the examiner's checks, and the failure messages (never the test code) go back to the model, for up to 3 tries. This loop is named `vdh-stage-loop` in `describe` and in the ledger.

## Separation of builder and examiner

The examiner is a different model from a different provider (Groq gpt-oss-120b). Its checks go to a repo the builder never sees. The builder only learns which check failed and why. A function goes into the app only if every check passes. That's the gate.

## The app: a decision engine with hard guardrails in code

For each ticket, the app gathers facts in code and asks the model for one structured plan. It runs only the parts of the plan that code allows:
- **Approval limit:** money above the mold's limit becomes an approval request. The money moves only after `approval.decided` says approved, and only once.
- **Idempotency keys:** every call that changes something gets a key made from the ticket, the tool and its arguments. Sim Hours' retries and duplicates therefore change nothing.
- **Untrusted text:** customer text is marked as untrusted in the prompt, and the plan is checked, never trusted.
- **Brownouts:** 503s are retried with back-off.
- **Arithmetic:** the model must use the tested helper functions (`app/rules.py`) for every calculation.

## Models (decision T5, 15 Dec; free tiers, our own keys)

| Role | Model | Fallback |
|---|---|---|
| discovery, mold | Gemini 3.8 Flash | Gemini 3.5 Flash Lite |
| builder | Gemini 3.5 Flash Lite | Gemini 3.1 Flash Lite |
| examiner | Groq openai/gpt-oss-120b | Gemini 3.1 Flash Lite |
| app at run time | Gemini 3.1 Flash Lite | Gemma 4 31B |

## Records (Final 3 evidence)

- `conversations/<order>.jsonl`: every question and answer.
- `ledger/<product>.jsonl`: every stage, with model, tokens, time, outcome, commit and issue.
- `deliveries/<run>.jsonl` and `webhooks/<run>.jsonl`: every delivery and event, with the version that served it.
- `orders/<order>.json`: what Sim Hours sent, with tokens hidden.

## Change orders (v5.4)

A change order goes live in seconds, not minutes. The client's words become a rule at once (source
`change:<order>`), code reads a "$150"-style approval limit from the text, and the model gets 25 seconds to
turn the text into precise rule edits. The new mold is committed, the new version starts beside the old
one, traffic switches, and then `report_change_live` is sent. The tested helpers are not rebuilt. Tickets
that arrive while a change is being applied wait for it (at most 60 s), so they follow the new rules.
Why: in contract-check run 1 the shift ended about 90 seconds after the change order, while a full
rebuild takes minutes.
