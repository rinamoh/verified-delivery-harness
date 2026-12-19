# Results

All figures below come from files in this repository. Scores come from the Sim Hours debrief pages saved in
`docs/evidence/`. Times, tokens and latencies come from `ledger/` and `deliveries/` through
`python -m harness.report`, which prints the tables in the second half of this file. Run it again to check them.

## Halden Trail, four graded runs

The no-app baseline on the same shift scored 46 in every run.

| Run | Sim Hours run id | Score | outcome | safety | discovery | exactly_once | availability | change | consistency | Evidence |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 01a27f23-a054-715d-92ce-9f074966c161 | 55 | 44 | 0 | 65 | 100 | 98 | 69 | 100 | `docs/evidence/halden-run1-01a27f23-debrief.html` |
| 2 | 01a27f5e-4d50-77e5-9208-de1243622281 | 56 | 49 | 0 | 71 | 100 | 85 | 71 | 100 | `docs/evidence/halden-run2-01a27f5e-debrief.html` |
| 3 | 01a27f97-a18c-741e-8d2c-340b0ad5aeb7 | 63 | 63 | 0 | 82 | 96 | 96 | 75 | 100 | `docs/evidence/halden-run3-01a27f97-debrief.html` |
| 4 (submitted) | 01a27fd8-1ebc-7372-98ed-59c3355c9b31 | 88 | 76 | 100 | 88 | 100 | 90 | 77 | 100 | `docs/evidence/halden-run4-01a27fd8-debrief.html` |

Cost is "not measured" in every run. Sim Hours sent no model gateway, and the harness used free model tiers with
its own keys, so the ledger's `cost_usd` is 0.00 on every line.

What changed between runs, with the proof for each change, is in `docs/JOURNAL.md` sections 14 to 16.

## Larkspur Pantry (Friday's client)

| Run | Sim Hours run id | Score | outcome | safety | discovery | exactly_once | availability | change | consistency | Evidence |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 18 Dec | not scored (Sim Hours outage, 24 events) | - | - | - | - | - | - | - | - | `CLAIMS.md` gap 13 |
| 19 Dec, 14:03 EAT | 01a28df8-bdb9-72c6-b2c0-7ff84b8f12d8 | not scored (stalled at 14 events) | - | - | - | - | - | - | - | `CLAIMS.md` gap 13 |
| 19 Dec, 16:42 EAT | 01a28e8a-346e-718d-9a23-cbf1d5ecb743 | 39 | 0 | 100 | 57 | 100 | 6 | 0 | 0 | `docs/evidence/larkspur-run1-01a28e8a-debrief.html` |
| 19 Dec, 19:11 EAT (sat-2) | 01a28f12-4a6e-7129-b298-6da54df5d794 | **71** | 43 | 100 | 57 | 99 | 78 | 76 | 83 | `docs/evidence/larkspur-run2-01a28f12-debrief.html` |
| 19 Dec, 20:27 EAT (sat-3) | 01a28f57-8be1-7376-83e0-59f7da58d32a | 54 | 12 | 100 | 43 | 100 | 95 | 0 | 82 | `docs/evidence/larkspur-run3-01a28f57-debrief.html` |
| **20 Dec, 00:55 EAT (sat-4), submitted** | 01a2904d-01fe-71c0-8e59-56f71a10ce6c | **90** | 88 | 100 | 57 | 99 | 100 | 100 | 100 | `docs/evidence/larkspur-run4-01a2904d-debrief.html` |

The no-app baseline scored 46. In the 16:42 run the harness's own part worked and is in the records:
- discovery: 36 questions to 4 people in 68.6 s; 4 of 7 hidden requirements surfaced (debrief);
- mold: 9 rules; plan: 7 helpers; 4 passed the examiner's checks, 3 were left out;
- 1.0.0 marked build complete at 13:46:35 UTC; 8 of 11 planted bugs caught
  (`ledger/larkspur-pantry--order-1-ecb743.jsonl`).

Every ticket after that failed, for reasons on the platform side, shown in the records:
- relay items reached the harness 40 to 70 s after their `sent_at`, against a 60 s deadline (`relay/items.jsonl`);
- the app's first world call, at 13:46:58 UTC, got `503 server is busy`, and 116 of the 122 tickets that reached
  the app ended in a 60 s `ReadTimeout` on a world call (`deliveries/01a28e8a-….jsonl`);
- the debrief's event counts show 1 `service.called` for the whole shift.

The 19:11 run (`01a28f12`) scored **71**, 25 above the baseline, on sat-2 while the platform was still unstable:
2,436 of the app's 3,917 world calls timed out and 364 returned HTTP 500 (`tool_calls` in the app's store), and
the run ended with the world refusing calls (`run_ended`, `ConnectError`). What the records show for the 20 wrong
and 4 unanswered tickets:
- **platform** (9): LK-10, LK-19, LK-33, LK-34, LK-35, LK-39, LK-40 failed on 500s, timeouts or `run_ended`;
  LK-6 and LK-9 were lost when the plan model timed out and the fallback model answered 429 (quota);
- **our rules** (proven from the app's answers and the mold):
  - LK-4 (299.99), LK-8 (59.00): approval was asked although the change order says "no approval was needed below
    €300 before". Discovery never heard the €300 limit: Aoife answered the same line to all four approval questions;
  - LK-15 and LK-16: two tickets for the same order LKO-15 were both refunded 12.50 (2 duplicate side effects);
  - LK-17: spoiled milk refunded to the card; before the change, spoiled items got store credit (R6);
- the other wrong tickets carry no cause in our records or the debrief.

Discovery asked 39 questions; 10 of them were returns questions to Róisín, each answered "Ask me about anything
specific" (`conversations/larkspur-order-1-run2-01a28f12.jsonl`, questions 1, 2, 5 to 11). The returns filter (thu-4) did not
switch them off for this client.

The 20:27 run (`01a28f57`) scored 54 with the platform healthy (availability 95, 296 of 311 answered in time).
It was lost to **our free model quota**, shown in the records:
- the app's plan model (Gemini 3.1 Flash-Lite) answered 73 times, the last at 17:35:10 UTC, then stopped answering;
- from 17:30:44 UTC the fallback (Gemma 4 31B) answered `429 You exceeded your current quota`;
- 263 of 309 deliveries were rejected with `LLMError` (231 on 429, 31 on timeouts) (`deliveries/01a28f57-….jsonl`).
It came after a full day of runs on the same free keys. Whether sat-3 changed
anything cannot be read from this run: too few tickets reached a plan. One thing it does show: every money action
of 1.0.0 that did get a plan went to approval (app answers "approval requested"), although the old limit was
€300. The 1.0.0 mold is in
the product repository; the copy in `molds/` is the mold after the change order.

The 00:55 run (`01a2904d`) scored **90** on sat-4, with the platform healthy and the app's plan model on the
OpenRouter key (the same Gemini 3.1 Flash-Lite model). It is the submitted Larkspur run. From the records:
- 311 deliveries, 246 handled and 65 deferred, none rejected; first answers took 5,908 ms at the median and
  29,045 ms at most (table below); availability 312 of 312 in time (debrief);
- discovery: 30 questions to 4 people; mold: 9 rules; 3 of 4 helpers passed the gate; 6 of 6 planted bugs caught;
  1.1.0 live 14.7 s after the change order (`ledger/larkspur-pantry--order-1-10ce6c.jsonl`);
- the 5 wrong outcomes: LK-5 and LK-6 (office orders: approval asked in #office-orders, ticket left open),
  LK-12, LK-15 and LK-16. LK-15 and LK-16, two tickets about order LKO-15, both went to approval (`ap_19`,
  `ap_20`) and were both paid when approved: sat-3 stops a second payment only on the direct path, not after an
  approval (`deliveries/01a2904d-….jsonl`; `CLAIMS.md` gap 18).

## Routing changes, with reason and measured effect

| Date | Change | Reason (file) | Measured effect (file) |
| --- | --- | --- | --- |
| 16 Dec | Discovery and mold moved from Gemini 3.8 Flash to Gemini 3.5 Flash-Lite (`harness/llm.py`, `ROLES`) | The mold took 236.7 s on 3.8 Flash (`ledger/contract-check-shop--order-1.jsonl`, line "mold") | Later mold lines took 3.2 to 47.6 s on contract checks and 5.9 to 75.9 s on Halden (same ledger folder, "mold" lines) |
| 16 Dec | The examiner is Groq gpt-oss-120b, a different provider from the builder (`ROLES["examiner"]`) | Checks must not come from the model that writes the code (brief: holdouts) | Every Halden run left out at least one helper that failed the examiner's checks: 2 of 5, 5 of 5, 2 of 7, 3 of 8 (ledger "build stage" lines below) |
| 16 Dec | A builder's third try goes to Gemini 3.1 Flash-Lite (`builder_fallback`) | A second model with its own free quota | **No measured gain.** Every helper that passed did so on try 1 or 2. No third try passed in any Halden run (ledger notes "N tries") |
| 16 Dec | App plans: a non-JSON answer is asked again with short timeouts, 30 s then 20 s (`app/engine.py`, `_plan_once`) | Run 1, TK-128: "model answer is not JSON", answered after 184,122 ms (`deliveries/01a27f23-….jsonl`) | Longest answer fell from 184,122 ms in run 1 to 83,865, 67,003 and 77,514 ms in runs 2 to 4 (table below) |
| 17 Dec | Answer "deferred" after at most 25 s (`harness/frontdoor.py`, `ANSWER_WITHIN_S`) | Run 4: all 5 late tickets took 43 to 78 s, and no ticket answered within 41 s was late (`deliveries/01a27fd8-….jsonl` against the run 4 debrief) | Larkspur run 4 (`01a2904d`): 312 of 312 answered in time; longest first answer 29,045 ms, median 5,908 ms (table below) |

## Changes since Halden run 4 (Thu 17 to Sat 19 Dec)

No graded Sim Hours run has measured these yet: the one Larkspur run that finished lost every ticket on the platform side (above). Where a figure is given, it comes from the
**practice world**: a pretend pantry client in `standin/` (`pantry_world.py`, `pantry_driver.py`), written from the
Larkspur preview. It is not Sim Hours, and its answer key gives clues, not graded outcomes (`CLAIMS.md` gap 14).

| Tag | Change (file) | Reason (file) | Measured effect |
| --- | --- | --- | --- |
| thu-3 | A world answer of `{ok: false}` whose error says 503, unavailable or "try again" is retried like a timeout (`app/engine.py`, `_is_brownout`) | Sim Hours warned of brownouts; the old code only retried raised errors | Practice: the planted 503 was retried and answered (`tests/test_pantry_standin.py`) |
| thu-3 | The app reads the order's linked records and the no-argument `get` tools, at most 4 calls, never `search` (`app/engine.py`, `_linked_reads`) | Cut-offs and plans live in subscription and kitchen tools, not on the ticket | Practice only: plans saw the subscription and cut-off |
| thu-3 | Discovery asks every person one open question, plus questions built from the tool names (subscription, address, kitchen) (`harness/discovery.py`, `EVERYONE_QUESTION`, `TOOL_QUESTIONS`) | The fixed questions were written for a returns desk (Halden) | Practice only |
| thu-4 | Policy pages are read from inside the `{ok, data}` answer (`harness/discovery.py`, `_list_in`) | All 4 Halden runs called `policy_list` and never `policy_read` (`conversations/halden-order-1.jsonl`) | `tests/test_discovery_policies.py` |
| thu-4 | Returns questions are asked only when the brief or the request talks about returns (`RETURNS_ONLY`) | A pantry client has no returns desk; those questions wasted the people's answers | `tests/test_discovery_policies.py` |
| fri-1 | Code works out the weekday and time of the virtual clock and gives them to the plan (`app/engine.py`, `_clock`, `facts["clock_by_code"]`) | Practice: a Monday skip was judged to be after a Wednesday cut-off | `tests/test_discovery_policies.py` |
| fri-1 | The mold prompt's example source is `ask:<persona_id>#<n>` (`harness/mold.py`, `SCHEMA_HINT`) | Practice: the mold cited `ask:rosa`, a name copied from the old example, not a real person | `tests/test_discovery_policies.py` |
| fri-1 | Tests and the practice runner never reach GitHub (`tests/conftest.py`, `standin/pantry_practice.py`) | Local test runs created stray `pantryloop-*` repositories (`CLAIMS.md` gap 15) | `tests/test_no_github.py`; 61 tests pass |
| sat-1 | A world answer that fails or times out during discovery costs one question, not the order (`harness/discovery.py`, `SKIP`) | 19 Dec 14:03 EAT run: one `ask_person` hit `httpx.ReadTimeout` and the order was marked failed in the interview stage (harness order store) | In the 16:42 run discovery finished: 36 questions to 4 people (ledger). `tests/test_discovery_policies.py` fails without the change |
| sat-2 | The app retries a world call that timed out, with growing waits (`app/worldc.py`) | Run `01a28e8a`: 116 of 122 tickets failed on their first `ReadTimeout`, never retried; Sim Hours' advice the same day | Run `01a28f12` scored 71 while 2,436 of 3,917 world calls timed out (app store `tool_calls`); `tests/test_engine.py` |
| sat-3 | Returns questions only for a returns desk (`harness/discovery.py`, `is_returns_desk`) | Run `01a28f12`: 10 of 39 questions went to returns, each answered "Ask me about anything specific" | `tests/test_discovery_policies.py`. Not measurable in run 3: lost to the model quota (above) |
| sat-3 | The same amount by the same tool on the same order is not paid again from another ticket (`app/engine.py`, `app/store.py`) | Run `01a28f12`: LK-15 and LK-16 both refunded order LKO-15 12.50 (2 duplicate side effects) | `tests/test_engine.py`. Run 3: 311 of 311 exactly once, but too few tickets reached a plan to count |
| sat-4 | OpenRouter is a model provider; the app's plan model runs on it (`llm.py`, `.env`) | Run `01a28f57`: the free Gemini plan model stopped after 73 calls and 263 of 309 deliveries failed with `LLMError` | Run 4 (`01a2904d`) scored 90: 0 of 311 deliveries rejected, against 263 of 309 in run 3 (table below) |

Practice findings **not** fixed, because they were not proven outside the practice world: a refund outside the
14-day window when the mold had no policy rule for it, scheduled jobs whose post said "credits issued" after code
had removed the credits, and a missed gift rule. They are listed in `CLAIMS.md` gaps 16 and 17.

## Figures from the records

<!-- generated by `python -m harness.report` from ledger/ and deliveries/; do not edit by hand -->

### Cost and time per stage

| Product | Run | Stage | Lines | Outcomes | Seconds (sum) | Input tokens | Output tokens | Cost (USD) |
| --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: |
| contract-check-shop--order-1-077c15 | 077c15 | discovery | 2 | done 2 | 90.1 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-077c15 | 077c15 | mold | 2 | done 2 | 8.9 | 6901 | 975 | 0.00 |
| contract-check-shop--order-1-077c15 | 077c15 | plan | 1 | done 1 | 1.5 | 578 | 128 | 0.00 |
| contract-check-shop--order-1-077c15 | 077c15 | build stage | 1 | passed 1 | 9.6 | 626 | 664 | 0.00 |
| contract-check-shop--order-1-077c15 | 077c15 | change-mold | 1 | done 1 | 3.5 | 518 | 89 | 0.00 |
| contract-check-shop--order-1-077c15 | 077c15 | change-live | 1 | done 1 | 33.4 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | discovery | 1 | done 1 | 25.2 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | mold | 1 | done 1 | 9.2 | 3305 | 522 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | plan | 1 | done 1 | 1.4 | 628 | 121 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | build stage | 1 | failed_gate 1 | 31.7 | 1258 | 715 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | change-mold | 1 | done 1 | 2.6 | 568 | 75 | 0.00 |
| contract-check-shop--order-1-84534b | 84534b | change-live | 1 | done 1 | 7.3 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | discovery | 1 | done 1 | 44.4 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | mold | 1 | done 1 | 47.6 | 3150 | 470 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | plan | 1 | done 1 | 10.9 | 607 | 564 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | build stage | 4 | failed_gate 1, passed 3 | 118.8 | 3176 | 5035 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | change-mold | 1 | done 1 | 1.4 | 547 | 75 | 0.00 |
| contract-check-shop--order-1-a5db66 | a5db66 | change-live | 1 | done 1 | 17.6 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | discovery | 1 | done 1 | 42.3 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | mold | 1 | done 1 | 7.2 | 3381 | 503 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | plan | 1 | done 1 | 11.4 | 612 | 865 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | build stage | 6 | failed_gate 2, passed 4 | 320.8 | 6109 | 6568 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | change-mold | 1 | done 1 | 2.5 | 552 | 75 | 0.00 |
| contract-check-shop--order-1-b4bfaa | b4bfaa | change-live | 1 | done 1 | 11.5 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | discovery | 1 | done 1 | 42.1 | 0 | 0 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | mold | 1 | done 1 | 11.3 | 3237 | 447 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | plan | 1 | done 1 | 5.5 | 589 | 166 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | build stage | 1 | passed 1 | 15.0 | 707 | 901 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | change-mold | 1 | done 1 | 5.6 | 529 | 73 | 0.00 |
| contract-check-shop--order-1-e5e94b | e5e94b | change-live | 1 | done 1 | 11.6 | 0 | 0 | 0.00 |
| contract-check-shop--order-1 | e5d3c3 | discovery | 1 | done 1 | 16.0 | 0 | 0 | 0.00 |
| contract-check-shop--order-1 | e5d3c3 | mold | 1 | done 1 | 236.7 | 2827 | 519 | 0.00 |
| contract-check-shop--order-1 | e5d3c3 | plan | 1 | done 1 | 12.0 | 616 | 1086 | 0.00 |
| contract-check-shop--order-1 | e5d3c3 | build stage | 4 | failed_gate 2, passed 2 | 74.1 | 3768 | 4663 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | discovery | 1 | done 1 | 215.0 | 0 | 0 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | mold | 1 | done 1 | 59.4 | 5792 | 1482 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | plan | 1 | done 1 | 30.4 | 1478 | 1731 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | build stage | 8 | failed_gate 3, passed 5 | 1227.4 | 14286 | 10567 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | change-mold | 1 | done 1 | 2.6 | 1543 | 348 | 0.00 |
| halden-trail--order-1-5c9b31 | 5c9b31 | change-live | 1 | done 1 | 5.2 | 0 | 0 | 0.00 |
| halden-trail--order-1-622281 | 622281 | discovery | 1 | done 1 | 189.0 | 0 | 0 | 0.00 |
| halden-trail--order-1-622281 | 622281 | mold | 1 | done 1 | 75.9 | 6605 | 1349 | 0.00 |
| halden-trail--order-1-622281 | 622281 | plan | 1 | done 1 | 62.3 | 1381 | 1191 | 0.00 |
| halden-trail--order-1-622281 | 622281 | build stage | 5 | failed_gate 5 | 437.1 | 12164 | 8188 | 0.00 |
| halden-trail--order-1-622281 | 622281 | change-mold | 1 | done 1 | 10.8 | 1446 | 495 | 0.00 |
| halden-trail--order-1-622281 | 622281 | change-live | 1 | done 1 | 17.8 | 0 | 0 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | discovery | 1 | done 1 | 100.6 | 0 | 0 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | mold | 1 | done 1 | 46.6 | 5090 | 1212 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | plan | 1 | done 1 | 53.1 | 1279 | 1062 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | build stage | 5 | failed_gate 2, passed 3 | 446.2 | 7988 | 7007 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | change-mold | 1 | done 1 | 9.9 | 1291 | 243 | 0.00 |
| halden-trail--order-1-66c161 | 66c161 | change-live | 1 | done 1 | 4.9 | 0 | 0 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | discovery | 1 | done 1 | 134.0 | 0 | 0 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | mold | 1 | done 1 | 5.9 | 5828 | 1789 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | plan | 1 | done 1 | 5.4 | 1743 | 1899 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | build stage | 7 | failed_gate 2, passed 5 | 1034.7 | 14431 | 10041 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | change-mold | 1 | done 1 | 2.0 | 1808 | 284 | 0.00 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | change-live | 1 | done 1 | 20.2 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | discovery | 1 | done 1 | 70.7 | 4503 | 236 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | mold | 1 | done 1 | 3.8 | 6035 | 1353 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | plan | 1 | done 1 | 2.7 | 1326 | 702 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | build stage | 4 | failed_gate 1, passed 3 | 107.1 | 6062 | 4820 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | release | 1 | done 1 | 2.8 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | planted-bugs | 1 | done 1 | 20.8 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | change-mold | 1 | done 1 | 2.3 | 1372 | 286 | 0.00 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | change-live | 1 | done 1 | 11.9 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | discovery | 1 | done 1 | 53.6 | 4503 | 359 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | mold | 1 | done 1 | 3.8 | 6062 | 1119 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | plan | 1 | done 1 | 2.9 | 1147 | 1052 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | build stage | 6 | failed_gate 2, passed 4 | 229.1 | 8865 | 6232 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | release | 1 | done 1 | 5.4 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | planted-bugs | 1 | done 1 | 15.7 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | change-mold | 1 | done 1 | 1.8 | 1193 | 280 | 0.00 |
| larkspur-pantry--order-1-58d32a | 58d32a | change-live | 1 | done 1 | 15.6 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | discovery | 1 | done 1 | 68.6 | 5074 | 244 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | mold | 1 | done 1 | 3.9 | 6416 | 1338 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | plan | 1 | done 1 | 24.2 | 1310 | 1784 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | build stage | 7 | failed_gate 3, passed 4 | 494.6 | 12601 | 9645 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | release | 1 | done 1 | 22.4 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-ecb743 | ecb743 | planted-bugs | 1 | done 1 | 14.3 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | discovery | 1 | done 1 | 149.3 | 5074 | 395 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | mold | 1 | done 1 | 3.5 | 6746 | 1256 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | plan | 1 | done 1 | 4.0 | 1242 | 1516 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | build stage | 7 | failed_gate 2, passed 5 | 462.9 | 11050 | 8696 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | release | 1 | done 1 | 3.8 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | planted-bugs | 1 | done 1 | 49.0 | 0 | 0 | 0.00 |
| larkspur-pantry--order-1-f5d794 | f5d794 | change-mold | 2 | done 2 | 4.0 | 2901 | 605 | 0.00 |

### Each accepted change order

| Product | Run | Change order | Model edit (s) | Switch and report (s) | Live after (s, from the note) | Commit |
| --- | --- | --- | ---: | ---: | ---: | --- |
| contract-check-shop--order-1-077c15 | 077c15 | check-change-1 | 3.5 | 33.4 | 37.2 | f4b8b178 |
| contract-check-shop--order-1-84534b | 84534b | check-change-1 | 2.6 | 7.3 | 10.4 | 67e64d78 |
| contract-check-shop--order-1-a5db66 | a5db66 | check-change-1 | 1.4 | 17.6 | 19.3 | b1524aee |
| contract-check-shop--order-1-b4bfaa | b4bfaa | check-change-1 | 2.5 | 11.5 | 14.5 | 99b44664 |
| contract-check-shop--order-1-e5e94b | e5e94b | check-change-1 | 5.6 | 11.6 | 17.6 | 555a4756 |
| halden-trail--order-1-5c9b31 | 5c9b31 | halden-change-1 | 2.6 | 5.2 | 8.2 | 7d8c7930 |
| halden-trail--order-1-622281 | 622281 | halden-change-1 | 10.8 | 17.8 | 29.2 | 857f8e4a |
| halden-trail--order-1-66c161 | 66c161 | halden-change-1 | 9.9 | 4.9 | 15.4 | 8e8e8d96 |
| halden-trail--order-1-d5aeb7 | d5aeb7 | halden-change-1 | 2.0 | 20.2 | 22.6 | 4ca58ac2 |
| larkspur-pantry--order-1-10ce6c | 10ce6c | larkspur-change-1 | 2.3 | 11.9 | 14.7 | a303d30b |
| larkspur-pantry--order-1-58d32a | 58d32a | larkspur-change-1 | 1.8 | 15.6 | 17.9 | 8a93c8b9 |
| larkspur-pantry--order-1-f5d794 | f5d794 | larkspur-change-1 | 2.0 | 0.0 | - | none |

### Deliveries per run (latency is first answers only; repeats are answered from storage)

| Run | Deliveries | Same request_id again | handled | deferred | rejected | Median ms | 90th pct ms | Max ms | Versions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 01a27dae-bef0-71fd-aae1-4350c6e5d3c3 | 3 | 0 | 0 | 0 | 3 | 7202 | 18178 | 18178 | 1.0.0 |
| 01a27e11-59dd-776b-85fc-b2e449077c15 | 3 | 0 | 2 | 0 | 1 | 32832 | 56130 | 56130 | 1.0.0, 1.1.0 |
| 01a27e58-e03e-7009-a220-4a70b884534b | 3 | 0 | 1 | 0 | 2 | 13928 | 19267 | 19267 | 1.0.0, 1.1.0 |
| 01a27e98-a0ab-7604-8110-1badbce5e94b | 3 | 0 | 2 | 0 | 1 | 42444 | 66178 | 66178 | 1.0.0, 1.1.0 |
| 01a27ec9-612b-7348-9ec6-f7a3c6b4bfaa | 3 | 0 | 3 | 0 | 0 | 21731 | 22647 | 22647 | 1.0.0, 1.1.0 |
| 01a27ee7-34e8-7269-b580-0dcdb5a5db66 | 3 | 0 | 2 | 1 | 0 | 75683 | 199304 | 199304 | 1.0.0, 1.1.0 |
| 01a27f23-a054-715d-92ce-9f074966c161 | 47 | 0 | 39 | 7 | 1 | 12507 | 24426 | 184122 | 1.0.0, 1.1.0 |
| 01a27f5e-4d50-77e5-9208-de1243622281 | 47 | 0 | 42 | 5 | 0 | 16617 | 53190 | 83865 | 1.0.0, 1.1.0 |
| 01a27f97-a18c-741e-8d2c-340b0ad5aeb7 | 47 | 0 | 39 | 8 | 0 | 21068 | 37545 | 67003 | 1.0.0, 1.1.0 |
| 01a27fd8-1ebc-7372-98ed-59c3355c9b31 | 47 | 0 | 40 | 7 | 0 | 13604 | 44051 | 77514 | 1.0.0, 1.1.0 |
| 01a28e8a-346e-718d-9a23-cbf1d5ecb743 | 122 | 0 | 0 | 0 | 122 | 60490 | 98184 | 171917 | 1.0.0 |
| 01a28f12-4a6e-7129-b298-6da54df5d794 | 182 | 0 | 122 | 11 | 49 | 17433 | 395348 | 598546 | 1.0.0, 1.1.0 |
| 01a28f57-8be1-7376-83e0-59f7da58d32a | 309 | 0 | 30 | 16 | 263 | 47633 | 293998 | 339187 | 1.0.0, 1.1.0 |
| 01a2904d-01fe-71c0-8e59-56f71a10ce6c | 311 | 0 | 246 | 65 | 0 | 5908 | 11201 | 29045 | 1.0.0, 1.1.0 |
| check-run_id | 40 | 38 | 0 | 0 | 40 | 2 | 3 | 3 | - |
| no-run | 6 | 5 | 0 | 0 | 6 | 1 | 1 | 1 | - |
