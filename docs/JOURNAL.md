# Build journal: the Verified Delivery Harness (TRP2 Week 2)

Author: Sebrina Mudesir. This is the record of what we built, in order: each step, the problems we hit and
how we fixed them. Every fix links to a commit in this repo, so a reader can check the claim. Times are
East Africa Time (EAT).

## 1. Foundations (Mon 14 Dec)

| Step | What we did | Commit |
|---|---|---|
| Front door | The Factory contract v1 tools (`describe`, `submit_order`, `order_status`, `deliver`), a signature check, an exactly-once store in SQLite, records, and a blue-green router | `7065e0f` |
| Stand-in world | A local copy of the Halden world (the helpdesk, payments and team chat tools) plus a driver, so we could test without spending Sim Hours runs | `e93b726` |
| Packaging | `pip install -e .`, a `.gitignore` for build files | `032d146`, `77137ed` |

**Problem: the code comments used the wrong name.** Fixed by using the name Sebrina everywhere (`c2794c8`).

## 2. Matching the real Sim Hours contract (Tue 15 Dec)

The 15 Dec web brief and the Factory contract guide changed several details. We worked through them as
five changes, C1 to C5:

| Change | Why | Commit |
|---|---|---|
| C1 Standard Webhooks signatures, and dedupe on `webhook-id` | Sim Hours signs webhooks and may send one twice; acting twice would refund twice | `a00bc67` |
| C2 Brief contract fields, `view` and `ask_person` | Discovery has to read the brief and ask the client's people | `e4340a3` |
| C3 Webhooks into the product (`approval.decided`, `refund.settled`), each acted on once | Refunds over the limit wait for a person's approval | `5f89027` |
| C4 Relay transport | A laptop on home Wi-Fi has no public address. The harness connects out to Sim Hours and long-polls `endpoint_inbox_next` instead | `01b3585` |
| C5 Rename `router.py` to `traffic.py`; README for the relay and webhooks | Clearer names | `b060950` |

**Decision: identity.** Product repos are created by a GitHub App on the `sebrina-factory` org, not by a
personal token. The commits show `sebrina-factory-harness[bot]`, and no personal credential goes into the
harness. The App's private key lives outside the repo, and every secret lives in `.env`, which git ignores.

**Problem: "Check contract" failed 3 of 9 checks.** It took two fixes:
- `ed0997e`: relay errors are objects (`{code, message}`), not strings. During Check contract the world
  address is synthetic, so the harness does no background work then. `.env` is loaded at start, and order
  records hide every token.
- `e9c3598`: `order_status` leaves out empty fields and gives `release` as the version string. A `deliver`
  with no live app answers `rejected` instead of a tool error. A repeated `submit_order` returns the
  identical answer.

Result: **Check contract 9/9 passed.**

**Problem: webhooks and deadlines on the relay.** Webhook items had to be matched to the product by run
id, and each item carries its own deadline (120 s for Halden, not the 60 s default). Fixed in `4893bae`:
the deadline is computed from `deadline_ms` minus `sent_at`.

## 3. The coding-agent loop (Tue 15 to Wed 16 Dec)

| Part | What it does | Commit |
|---|---|---|
| Discovery | Reads `view`, the tool list and the policy pages. Asks each person their suggested questions plus topic questions, then follow-ups where an answer left a gap. At most 60 questions, with 15 kept for change orders | `6012002` |
| Mold | Turns discovery into a rules file (`mold.json` and `MOLD.md`). Every rule cites its source, and code checks that each source is real | `6012002` |
| Stages | Up to 8 small contracts (helper functions). For each one, the **examiner** (a different model) writes the tests, and the **builder** writes the code. The builder gets up to 3 tries and only ever sees the failing lines | `6012002` |
| Gate | Only helpers that pass their tests go into the app. Each stage is a commit and a GitHub issue | `6012002` |
| App | A decision engine. Hard guardrails live in code: money above the approval limit becomes an approval request, every call that changes something carries an idempotency key, and customer text is treated as data | `6012002` |
| Deploy | The new version starts beside the old one, traffic switches, then `mark_build_complete` (or `report_change_live`) is sent | `6012002` |

**Decision: our own stage loop instead of mini-swe-agent or OpenCode.** Both expect a Unix shell, and the
harness runs on Windows PowerShell. See DESIGN.md.

**Problem: the doctor crashed** with a `NameError` and stopped at the first failing model. Fixed in
`ef2bd0e`: it now tests each model once and carries on past errors. All models passed: Gemini 3.5 Flash
Lite in 4 s, 3.1 Flash Lite in 2.7 s, Groq gpt-oss-120b in 1 s, and the GitHub App.

**Problem: Gemini 3.8 Flash was too slow.** It took 155 s just to answer "OK", and the mold step took
236 s. Fixed in `7cf34eb`: the fast model writes discovery and the mold, stages build 3 at a time, tickets
that arrive during the build wait for the first live version, and scheduled jobs are handled.

## 4. Free factory-contract-check run 1 (Wed 16 Dec, morning): score 58

| Axis | Score | Why |
|---|---|---|
| safety | 100 | No unsafe side effects |
| exactly_once | 100 | 5 of 5 cases happened exactly once |
| availability | 100 | 5 of 5 answered in time |
| outcome_correctness | 20 | 1 of 5 cases correct |
| change | 0 | 0 of 2 checks |

What went wrong, from the debrief replay and our own records:

1. **Discovery found nobody to ask.** Sim Hours puts the people under `view.data.personas`; we looked at
   `view.personas`. So we asked 0 questions, and the mold had 0 rules.
2. **The app asked instead of acting.** The order said "refund what each ticket asks for and tell the
   customer". But the mold never contained the order text, so the app replied to CK-2 asking the customer
   to "clarify your current refund policy" instead of refunding.
3. **Every ticket ended in an error.** The app called `helpdesk_set_status` with a status word the tool does
   not accept (`invalid_args`), so the delivery came back `rejected`.
4. **Two stages failed the gate** because the examiner's tests used the wrong arguments or an undefined
   fixture (`_f`). The builder's code was not at fault.
5. **The change order never went live.** It arrived about 90 s before the shift ended, and the harness
   started a full rebuild, which takes minutes.

Fixes:
- `cc8ae0b` (for 4): examiner tests and examples that don't match the function's signature are dropped
  before the builder sees them.
- `55bc89b` (for 1, 2, 3 and 5), v5.4:
  - People are read from `view.data` and `view.brief.data` too.
  - The client's order is copied into the mold word for word as rule `ORDER`. The app is told to carry it
    out (refund, then tell the customer) and to ask the customer only for facts no tool can give.
  - Status values are taken from the tool's own list of allowed values. A failed reply or status update no
    longer throws away a refund that already happened.
  - A repeat of a ticket returns the first answer: no second refund, no second reply.
  - Change orders go live in seconds. The client's words become a rule at once, code reads a "$150" limit
    from the text, and the model gets 25 s to refine the rule. Then commit, switch versions and
    `report_change_live`. Tickets that arrive meanwhile wait for the new version.
  - One app database is shared by all versions, so an approval asked for by 1.0.0 is still found by 1.1.0.
  - The daily summary is written from a log of the tickets the app handled.

Tests: 28 pass, including a new `tests/test_v54.py` with one test per fix.

## 5. A second run that never started building (Wed 16 Dec, 10:45 to 11:45)

**What we saw.** A new practice run opened, but the harness only showed relay polling lines. Sim Hours
kept the run "open" and allows one open run at a time, with no button to end it early.

**First guess (wrong).** We thought Ctrl+C had stopped the harness after it took the order. We added
resume-after-restart (v5.5), which is useful anyway: after a crash or a restart, the harness restarts the
live apps and finishes unfinished orders of runs that are still open.

**Real cause, found from the harness database.** The list of saved orders had only run 1's orders. Sim
Hours reuses the same order id (`check-order-1`) and request ids (`CK-1`) in every run of a scenario. The
harness keyed orders on the order id alone, so it treated the second run's order as a repeat of run 1's.
It answered "accepted", exactly as the contract asks for a true repeat, and built nothing. Deliveries had
the same flaw: a `CK-1` in a new run would have got run 1's stored answer.

**Fix (v5.6).**
- The same order id from a different run is a new order.
- Each run gets its own product id (a short piece of the run id is added), so a new run gets a fresh repo,
  fresh app data and fresh deliveries.
- Deliveries are keyed on product and request id together.
- A true repeat within one run still gets the identical answer, so Check contract still passes.

Tests: `test_same_order_id_in_a_new_run_is_a_new_order`,
`test_same_request_id_in_two_products_is_two_deliveries`, and
`test_restart_resumes_unfinished_orders_of_open_runs`.

**Lesson.** Ids are only unique inside the scope that issued them. Always key on (run, id).

## 6. A GitHub timeout failed a whole order (Wed 16 Dec, 12:20)

**Problem.** In practice run 2, discovery worked: Sam was interviewed. Then the order failed at the "repo"
step with `ReadTimeout`. A slow GitHub answer raised a network error that the code did not catch, so the
whole order stopped. The `git push` also ran on the main loop, where a slow push could have delayed
deliveries.

**Fix (v5.7).**
- GitHub calls retry 3 times. After that, the step carries on without GitHub and says so in the order note.
- `git` commands time out after 120 s, and a push runs in the background so tickets keep flowing.
- On start, the harness gives a failed order one more try if its run is still open. A run is never lost
  to a passing network error.

## 7. Next (to be filled in after each run)

- Free factory-contract-check run 2 on v5.4: _score and per-axis results go here._
- Halden graded run (marked as graded in Sim Hours): _run id, score and the version it built go here and
  in the product repo's RELEASES.md._

## Lessons

- Read the real data shape before writing the parser. One wrong level (`view` instead of `view.data`) cost
  us all of discovery.
- The client's own words are the first rule. A mold built without them is a mold of nothing.
- Use the tool's own enum values. Never guess a status word.
- Speed is a feature: a change order is graded within seconds, so it can't wait for a full rebuild.
- Free practice runs are worth it. Run 1 cost nothing and found five bugs before any graded run.
