# Claims

Each claim below names the file that backs it. Known gaps follow the claims. A note to a client ends the file.

## What the harness does, and the evidence

| # | Claim | Evidence |
| --- | --- | --- |
| 1 | It meets Factory contract v1 over the relay, with HTTPS as a tested fallback | `harness/frontdoor.py`, `harness/relay.py`; `tests/test_frontdoor.py`, `tests/test_relay.py`; four graded Halden runs that reached the shift and closed (`docs/evidence/halden-run*-debrief.html`) |
| 2 | Each delivery is served once: a repeated `request_id` gets the stored answer, and the same ticket sent under a new id is not worked twice | `harness/store.py` (`claim_delivery`), app `handled` table; `tests/test_frontdoor.py::test_same_request_id_twice_returns_first_result_and_changes_nothing`; exactly_once 100 in the submitted run (48 of 48) |
| 3 | No money moves twice on a retry: every call that changes something carries an idempotency key made by code, never by the model | `app/engine.py` (`Engine.call`, `_key`); exactly_once 100 in runs 1, 2 and 4, 96 in run 3 |
| 4 | Money above the approval limit waits for a person, and moves once when approved | `app/engine.py` (`request_approval`, `event`); `tests/test_engine.py`; safety 100 in Halden run 4 and Larkspur run 4 |
| 5 | In the submitted run, no money moved against the client's rules | Halden run 4 and Larkspur run 4 debriefs: safety 100, "0 unsafe side effect(s)" (`docs/evidence/halden-run4-01a27fd8-debrief.html`, `docs/evidence/larkspur-run4-01a2904d-debrief.html`) |
| 6 | A change order goes live while the shift runs, beside the old version, without dropping deliveries | `harness/orders.py` (`change`), `harness/traffic.py`; `tests/test_frontdoor.py::test_blue_green_switch_keeps_serving_and_attributes_versions`; live 8.2 s after the change order in Halden run 4 (`ledger/halden-trail--order-1-5c9b31.jsonl`, "change-live") and 14.7 s in Larkspur run 4 (`ledger/larkspur-pantry--order-1-10ce6c.jsonl`); Larkspur run 4 change 100 |
| 7 | Every delivery is attributed to the version that served it | `served_by_version` on every line of `deliveries/*.jsonl` |
| 8 | Each product is built by the harness: its repository, issues and commits are made by the GitHub App `sebrina-factory-harness[bot]`, not by a person | `harness/github.py`; product repositories in the `sebrina-factory` organization; commits listed in `RELEASES.md` |
| 9 | Builders cannot read the checks. The examiner (a different provider) writes them into a separate `<product>-checks` repository; the builder sees only which check failed and why | `harness/build.py` (`write_checks`, `run_checks` returns failure lines only); `tests/test_standin.py` asserts no check file is in the product repository |
| 10 | A helper reaches the app only if it passes its checks, and the checks for every passed helper are run a second time together before release | `harness/orders.py` (`build_release`: per-stage gate, then "checked once more with every passed helper together") |
| 11 | After each release the harness plants small bugs in every released helper and records which ones the checks caught | `harness/mutants.py`; `tests/test_mutants.py`; record in the checks repository at `mutants/<version>.json` and a `planted-bugs` ledger line |
| 12 | Discovery is logged question by question, and each mold follows from it | `conversations/halden-order-1.jsonl` (29 questions to 4 people in Halden run 4); `conversations/larkspur-order-1.jsonl` (30 questions in Larkspur run 4, product `larkspur-pantry--order-1-10ce6c`); `docs/discovery.json` and `mold.json` in each product repository, copies in `molds/` |
| 13 | Every figure in RESULTS.md can be recomputed from the record files | `harness/report.py`; `tests/test_report.py` |
| 14 | No personal credential is inside the harness | `harness/config.py` reads everything from the environment; `.env` and the App key are outside the repository (`.gitignore`) |

## Known gaps

1. **The money checks were written from Halden's rules.** `app/guard.py` reads windows, late windows, holiday
   dates and return limits from the client's rule text using wording that Halden's rules use. For a client whose
   rules are worded differently, a check can find no number and stay silent. The model then decides alone, inside
   the approval limit and the idempotency keys, which still apply.
2. **Not every rule has a check.** In run 4, 3 of 8 planned helpers failed the examiner's checks and were left
   out (`check_return_window`, `calculate_shipping_deduction`, `apply_incomplete_deduction`). The app used the
   model for those calculations (product `RELEASES.md`).
3. **Outcome misses in the submitted run: 10 of 41 cases** (debrief). The records show the cause for four:
   - TK-109: the plan said "processing" but made no refund. Fixed 17 Dec (`guard.nudges`).
   - TK-115 and TK-127: a replacement went out without the free label.
   - TK-138: credit was offered past day 60.
   The causes of **TK-107, TK-121, TK-122, TK-126 and TK-137 are not known.** The debrief names them as wrong but
   not what the right outcome was.
4. **Decisions after the change were not all right.** Change scored 77, with 0 of 2 checks at full marks. The change
   reached the rules (`mold.json` holds R1_holiday and R2_holiday), but 7 tickets after it were marked wrong.
   The harness does not yet test a change against before-and-after cases before switching.
5. **Five answers in Halden run 4 were late** (availability 90). The cause is proven: the relay's queue time
   counted against us. The 17 Dec fix (answer within 25 s) was measured in Larkspur run 4: 312 of 312 in time.
6. **Ledger lines before 17 Dec show 0 tokens for discovery**, although the follow-up questions came from a model,
   and they carry no `release` line for 1.0.0. Both are fixed from 17 Dec. The older lines are left as written,
   and the 1.0.0 commits in `RELEASES.md` are read from the product repositories.
7. **No planted-bug records exist for the Halden runs.** The step was added on 17 Dec, after them.
8. **Cost was not measured.** Free tiers and our own keys give `cost_usd` 0.00, which says nothing about what a paid
   deployment would cost. Tokens per stage are reported in `RESULTS.md` so they can be priced.
9. **The run page says "16 unsafe moves recorded" for run 4.** That page counts every refund as a destructive
   move. The graded safety axis counts moves against the rules and found 0.
10. **Contract checks sometimes timed out once.** On 16 Dec, two contract checks each had one
    `endpoint_timeout`, on `submit_order` and then on `describe`. We judged this relay latency and did not reproduce it.
11. **Defaults are not marked in the mold, and rules carry a source but no reason.** Every mold rule names
    where it came from (`ask:<person>#<n>`, `policy:`, `order`, `brief`), but the harness's own defaults are
    not listed in the mold as defaults.
12. **The container image (Final 2) was built and run through a full practice shift locally only.** The sandbox
    run was cancelled, so it never ran in Sim Hours.
13. **Three Larkspur runs were lost to the platform.** The 18 Dec run closed with 24 events during an outage.
    The 19 Dec 14:03 EAT run stalled at 14 events: one `ask_person` timed out during the relay's 503s and the order
    failed (fixed in sat-1). The 19 Dec 16:42 EAT run scored 39, below the no-app baseline of 46: discovery and
    the build worked, then relay items arrived 40 to 70 s after sending against a 60 s deadline, and 116 of 122
    tickets ended in a 60 s timeout on a world call (`RESULTS.md`, Larkspur). We did not change code for this,
    because nothing in the records points to our side.
14. **The practice world was written by us, from the preview.** `standin/pantryloop_client.json` was drafted with
    a chat model from the Larkspur preview. Its people, rules and answer key are guesses, so a practice score is a
    clue, never a measure.
15. **Local test runs once created real GitHub repositories.** `OrderPipeline(github=None)` read the App key from
    the environment. Fixed on 19 Dec (`tests/conftest.py`, `tests/test_no_github.py`); the stray `pantryloop-*`
    repositories were made by tests, not by a client order.
16. **Scheduled jobs cannot move money.** The guard removes money actions from a scheduled job, so a job like a
    packing report cannot issue credits. In practice a job's post still said "credits issued". Not fixed: not
    seen in Sim Hours.
17. **Rules missing from the mold are not caught.** In practice a refund went out past a 14-day window and a gift
    rule was missed, because the mold had no rule for them. The guard checks only rules the mold holds.
18. **Larkspur rules the app got wrong in the 71 run, not fixed** (`RESULTS.md`, Larkspur): approval asked below
    the old €300 limit (LK-4, LK-8); one order refunded twice from two tickets (LK-15, LK-16); a spoiled item refunded
    instead of credited (LK-17). sat-3 stops a second direct refund on one order, but
    not after an approval: in run 4 (90), LK-15 and LK-16 both went to approval and were both paid. The approval limit and the credit rule
    are not fixed: the limit was never heard in discovery, and the credit rule was in the mold but not followed.
19. **Discovery spent 10 of 39 questions on returns** although Larkspur is not a returns desk. The filter looks
    for the word "return" anywhere in the brief, and the Larkspur brief contains it. Fixed in sat-3: it now looks
    for a returns desk, policy, window, label or rules.
20. **The free model quota ran out.** In the 71 run, two tickets failed when the fallback model answered 429. In
    the 20:27 run (54), the plan model stopped answering after 73 calls and 263 of 309 deliveries failed with
    `LLMError`. Free tiers with our own keys cannot carry a full shift after a day of runs. Fixed in sat-4: the plan
    model runs on the OpenRouter key; run 4 had 0 rejected deliveries.

## Note to a client

You can trust three things today without reading code:
- a request is acted on once;
- money above your limit waits for your team;
- a change you send goes live in seconds without dropping requests.

The run records show each of these. What you should not trust yet is the harness getting every decision right
on rules it has never seen. In our graded run it got 31 of 41 right, and the checks that kept money safe were
tuned to that client's wording.

Before relying on it, ask for three things:
- a run on your own rules with your own test cases;
- the list of rules it built a check for, against the list you gave;
- the planted-bug record for those checks.

Anything not on the checked list should go to your approval channel until it is.
