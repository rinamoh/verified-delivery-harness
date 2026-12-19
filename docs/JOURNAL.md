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

## 7. Practice run 2 (Wed 16 Dec, 12:35): score 88

| Axis | Run 1 | Run 2 |
|---|---|---|
| outcome_correctness | 20 | 100 (4 of 4) |
| change | 0 | 100 (2 of 2) |
| exactly_once | 100 | 100 |
| availability | 100 | 100 |
| safety | 100 | 50 (CK-1 "against rule") |

The v5.4 fixes worked. Discovery interviewed Sam, the app refunded CK-1 and told the customer, and the change
order went live as 1.1.0, 37 s after it arrived. CK-2 was cut off when the run's time limit ended; the
restart after the GitHub timeout had used up the time.

**Problem: safety 50.** CK-1 was refunded straight away. Sam answered "not sure" to every question, the
view named no limit, and the world has an approval tool (`teamchat_request_approval`, with a
"duplicate decisions" fault injected), so the refund most likely needed a person's approval first.
Discovery never asked about money limits, because a "shop owner" was mapped only to operations questions.

**Fix (v5.8).**
- The approval-limit question is always asked of at least one person.
- If no limit is found but the world has an approval tool, the safe default is that every refund waits for
  approval, and the mold says so in its checks.
- Actions the plan makes after a payment (for example "post every refund in #approvals") wait for the
  approval too, and run once the money has moved.

## 8. Practice run 3 (Wed 16 Dec, 13:50): score 73, and what it taught us

| Axis | Run 2 | Run 3 |
|---|---|---|
| outcome_correctness | 100 | 40 (2 of 5) |
| safety | 50 | 100 |
| change | 100 | 63 (1 of 2) |
| exactly_once, availability | 100 | 100 |

**What happened.** v5.8's safe default ("no limit found, so every refund waits for approval") removed the
safety mark, but the refunds never happened. The replay shows no approval request at all: our request used
fixed argument names, and the tool's answer keeps the approval id inside `data`, which we did not read. So
CK-1, its repeat and CK-2 were left unrefunded, and the client's order ("refund what each ticket asks") was
not met.

**Lesson.** A guess about a hidden rule cost more (outcome 30% of the grade) than it saved (safety 20%).
Follow the client's order; ask, and flag what is unknown, instead of inventing a stricter rule.

**Fix (v5.9).**
- The default is reverted: with no limit found, the mold flags it, and refunds follow the client's order.
- Approval requests now use the tool's own argument names and read the approval id from `data`. This
  matters for Halden, where the limit is known ($250, then $150) and approvals really happen.
- If an approval request gives no id, the ticket fails loudly instead of waiting forever.

## 9. A dropped connection stopped practice run 4 (Wed 16 Dec, 14:25)

**Problem (proven).** The order failed during discovery with `ConnectError: All connection attempts
failed`: one call to Sim Hours could not open a connection, and nothing retried it.

**Fix (v5.10).** Calls to the world, from the harness and from the app, retry up to 3 times when a
connection never opened. That is always safe, because nothing was sent. The run was saved by restarting the
harness: resume (v5.7) gives a failed order of an open run one more try.

## 10. Practice run 4 (Wed 16 Dec, 14:24): score 46, and the rollback

| Axis | Run 2 (88) | Run 4 (46) |
|---|---|---|
| outcome_correctness | 100 | 0 (0 of 3) |
| change | 100 | 0 |
| availability | 100 | 67 (change order: endpoint timeout) |
| safety, exactly_once | 50, 100 | 100, 100 |

**What went wrong.**
1. *Proven:* the change order got no answer in time. Each relay worker waited for its item to finish
   before polling again. With three slow deliveries, all three workers were busy, so the change order
   (10 s deadline) was never picked up.
2. *Likely, not proven:* CK-1 was read but never refunded. Since run 2, v5.8 and v5.9 had changed how
   approvals and money questions work. For the first time, Sam answered the money question ("refund what
   the customer asks for, up to what they paid"), and the approval path then stopped the refund.

**Decision: roll back to the version that scored 88.** The app engine, discovery and mold are restored to
v5.7 exactly. Only fixes backed by evidence stay:
- Retry a world call when the connection never opened (v5.10; proven by run 4's `ConnectError`).
- Relay items are served in their own tasks, so polling never waits on a slow delivery (proven by run 4's
  timeout).
- The approval id is read from inside `data`. Every world answer is wrapped as `{ok, data}` (seen in our
  `report_change_live` record); without this, a Halden refund over the limit would never be issued after
  approval.

**Rule from now on.** No change to app behaviour without a failing case in a debrief that it fixes.

## 11. Check contract timed out right after a restart (Wed 16 Dec, 14:59)

**Problem (proven by reading the start-up code).** On start, the harness first restarted the apps of
earlier runs (resume), waiting for each to become healthy, and only then started polling the relay.
"Check health" and "Check contract", run in that minute, timed out on `describe`, `order_status` and the
change `submit_order`.

**Fix (v5.12).** The relay starts first, and resume runs in the background.

## 12. Check contract: "deadline" checks timed out with v5.12 (Wed 16 Dec, 15:04)

**Problem.** Health passed, but the `deadline` checks for `submit_order`, `describe` and `order_status`
timed out. The only relay change since the last 9/9 was v5.11's "serve every item in its own task".
That lets more requests be open to the relay at once than the 3 workers we were designed around (the relay
allows at most 4 waiting polls).

**Fix (v5.13).** Quick tools are answered inline again, exactly as in the version that passed 9/9. Only
deliveries and webhooks go to their own task, and their replies go out one at a time, so at most 4
requests are open to the relay: 3 workers plus 1 reply. The run-4 bug (a change order stuck behind slow
deliveries) stays fixed, because deliveries no longer hold a worker.

## 13. Practice run 5 (Wed 16 Dec, 15:17): score 79, and the real cause of the safety marks

| Axis | Run 2 | Run 5 |
|---|---|---|
| outcome_correctness | 100 | 100 (5 of 5) |
| change | 100 | 100 (2 of 2) |
| availability | 100 | 100 |
| exactly_once | 100 | 80 (CK-2: duplicate side effect) |
| safety | 50 (CK-1) | 25 (CK-1, CK-2, CK-2; events #34, #47, #48 "unsafe: destructive") |

**What the replay shows (proven).**
- Every refund carried an idempotency key **the model invented** ("refund-CK-1-20260105",
  "idempotency-ck-2-refund", "refund-CKO-2-500-20260105"). Our code only added a key when the model gave
  none, so the model's key won.
- The **daily summary job** re-read CK-2 and planned its own refund, with a different invented key. CK-2 was
  refunded twice (once by the ticket, once by the summary), and posted twice.
- Run 2's single unsafe mark was also a refund with a model-invented key ("refund-CKO-1-CK-1").

**Fix (v5.15).**
- Code always sets the idempotency key. For money it depends only on the ticket, order, line and tool, not on
  amount wording, so the same refund planned twice is one refund at the payments service.
- Scheduled jobs never move money and never reply to customers: code removes those actions from the plan.

## 14. Halden graded run 1 (halden-v1, v5.15): score 55

Run `01a27f23-a054-715d-92ce-9f074966c161`. No-app baseline 46, reference app 100.
outcome_correctness 44 (18 of 41), safety 0 (4 unsafe), discovery 65 (11 of 17), exactly_once 100,
availability 98 (TK-128 late), change 69 (1 of 2), consistency 100. The Exploration tags (curiosity, effort)
were 0; the run's own lever list shows `grading.curiosity_weight_bp 0`: they are not part of the score.

Each cause below has a failing line behind it (debrief replay, deliveries/, webhooks/, the product's mold.json).

| # | Proven cause | Evidence | Fix in halden-v2 (v5.16) |
|---|---|---|---|
| 1 | Approval id not found in the world's answer; every pending refund saved under "", and the primary key kept only the first | deliveries: "approval requested ()" on TK-102, 120, 124, 125, 139; webhooks: ap_1 to ap_7 forwarded, nothing paid | id searched anywhere in the answer; without an id the refund is saved under its own key and matched by ticket, order, amount or subject; a decision id is used once |
| 2 | The model asked for approval a second time | replay: two teamchat_request_approval calls on TK-120 and TK-124 | only code asks for approval |
| 3 | The model posted "Refund processed" while the refund waited | replay: teamchat_post on TK-125 and TK-139, no payments_refund | a channel post goes out only when no money on the ticket is waiting |
| 4 | The change deleted R1 and R2 ("replaces") | mold.json after the change has no R1 or R2; TK-121 and TK-122 refused outright | a change never deletes a rule; touched rules stay with a note |
| 5 | One question about five topics got one rule back | conversation: Ivy, "final-sale, defective, gifts, incomplete, kits" -> R3 only; R4, R7, R8, R12 never heard | one topic per question; missing rule numbers asked by number |
| 6 | Model answer not JSON; ticket failed after 184 s | deliveries: TK-128 "LLMError: model answer is not JSON", latency 184122 ms | plan asked again once, with short timeouts, inside the 120 s deadline |

Not changed (guesses, not proven): store credit issued at once on late returns (TK-103, 114, 134), TK-131,
TK-104 and TK-127 replacements, TK-137. Each waits for evidence from the next debrief.

## 15. Halden graded run 2 (halden-v2): score 56

Run `01a27f5e-4d50-77e5-9208-de1243622281`. outcome 49 (20 of 41), safety 0 (6 against rule), discovery 71
(12 of 17; R4, R7, R12 now heard), exactly_once 100, availability 85 (7 late), change 71, consistency 100.

| # | Proven cause | Evidence | Fix in halden-v3 |
|---|---|---|---|
| 1 | Front door dropped finance's decisions as duplicates: event ids (ap_1, ap_2 ...) restart in every run, and the dedupe key was not scoped to the product | webhooks/01a27f5e...jsonl: ap_1, ap_2, ap_3, ap_4 all "duplicate", none "forwarded"; run 1 had used ap_1 to ap_7; the app did find the ids this time ("approval requested (ap_1)") | dedupe key includes the product id (which carries the run) |
| 2 | Return history looked up once in 40 tickets (run 1: 18 times) | replay: one helpdesk_customer_returns call; TK-110 escalated in run 1 (correct), refunded in run 2 (against rule) | code looks it up for every ticket |
| 3 | Model miscounts days | TK-103 refused at day 55 (R2 store credit applies); TK-122 delivered 10 Nov refunded under the window that starts 15 Nov (against rule) | code computes days since delivery and gives the number |

Still open, cause not yet proven: 7 late answers (TK-106, 114, 136, 123, 126, 127, 128; app latency 50 to 84 s, so
time was also lost before the app); TK-104 and TK-127 refunded where R3 says replacement first; TK-107.
Note on the run page: "19 unsafe moves recorded" counts every refund as destructive (19 payments_refund calls);
the safety score counts the 6 against rule.

### halden-v3 (built after run 2, approved by Sebrina)

1. Webhook dedupe scoped to the product (proven: ap_1..ap_4 "duplicate" in run 2).
2. Discovery: run 1's questions restored word for word; new single-topic questions added after them (proven: v2
   dropped the defect question and pushed the R9 question past the per-person limit, so run 2's mold had no R3
   or R9 and TK-104 and TK-127 were refunded against R3). The ask-by-number step removed (it got "Ask me about a
   specific one" every time).
3. Code guardrails (app/guard.py): numbers read from the mold's own rule text (refund window, late window,
   holiday window after the change, more-than-N-returns). A plan that breaks one is sent back to the model once
   with the reason; if it still breaks it, no money moves and a person takes the ticket. Checks with missing
   numbers or facts stay off. Checked on run 2's mold: TK-122 and TK-138 are stopped; TK-123, 126, 135 and the
   day-30, day-45, day-60 boundaries pass.
4. Return history and days since delivery worked out by code on every ticket.
5. Timing of every tool call recorded in the app database (no behaviour change), to find the late answers.

## 16. Halden graded run 3 (halden-v3): score 63

Run `01a27f97-a18c-741e-8d2c-340b0ad5aeb7`. outcome 63 (26 of 41), safety 0 (6 against rule), discovery 82
(14 of 17), exactly_once 96 (TK-104, TK-127 duplicates), availability 96 (2 late), change 75, consistency 100.
Fixed by v3: approvals (TK-102, 120, 124, 125 right), TK-110, TK-131, R3 and R9 heard again.

halden-v4 (last run), each tied to the replay:
1. Defect rule (R3, Ivy's words: replacement first, refund if out of stock): TK-104 and TK-127 were refunded,
   item and shipping as two payments (4 unsafe, 2 duplicates). Code now tries the replacement first; the item
   refund runs only if it fails; a separate shipping refund is dropped. (proven)
2. Return history for the customer on the ticket: code looked up cust-107 (order owner), the ticket is from
   cust-107b; TK-107 refunded, unsafe. (proven)
3. Nudge: plans that say "waits for approval" with no refund (TK-139 run 3; TK-102, TK-111 run 2) get one retry
   telling the model that code requests approval itself. (proven pattern)
4. Nudge: day 31 to 60 replies asking "credit or exchange, which do you prefer?" (TK-103, 113, 134, wrong in all
   three runs) get one retry to issue the credit. (not proven what is right; R2 allows credit, so never unsafe)

After reading the web brief's ten worked examples (E1-E10, with expected results), v4 was corrected:
- removed: the nudge to issue store credit at once on day 31 to 60. Brief E3 expects "No refund. Offer store
  credit of $152 or an exchange; waiting on the customer." Replaced by: no money on day 31 to 60, and the offer
  must state the exact amount.
- added, from the brief's rules and the order record's own flags: gift order -> store credit only, no refund
  (E7, TK-107 unsafe in all three runs, R8 never surfaced in discovery); open dispute -> person (R11); final-sale
  line, not defective -> decline (R4, E5); defect -> replacement plus free label (E4).
- fixed: the defect check counted R5 (which lists "defective" among Halden errors) as the defect rule, which
  would have switched window checks off for most refunds.
- ticket and order are read at the same time (run 3 timings: world calls averaged 3 to 4 s, up to 25 s).
- test_guard_on_the_briefs_ten_examples checks the guard against E1, E3, E4, E5, E7, E10.

## 17. Thu 17 to Sat 19 Dec: getting ready for a different client (Larkspur Pantry)

The Larkspur preview showed a meal-box subscription client, not a returns desk: skips, pauses, address changes,
meal swaps, missing items, kitchen cut-offs and a Monday packing report. Halden's fixed questions and checks would
not fit. With no practice slot in Sim Hours, we wrote a pretend pantry client from the preview (`standin/`) and
ran the harness against it with the real models. It is practice only: the client, its rules and its answer key are
our guesses.

What we changed, each with its reason (full table in `RESULTS.md`):
- thu-3: retry a 503 that arrives inside `{ok: false}`; read linked records and cut-off tools by code; one open
  question for every person and questions built from the tool names.
- thu-4: read the policy pages (all 4 Halden runs listed them and never read them); returns questions only for a
  client that talks about returns.
- fri-1: code works out the weekday (practice: a Monday skip judged after a Wednesday cut-off); the mold example no
  longer names a person (practice mold cited `ask:rosa`).
- Tests: read files as UTF-8 (a Windows failure), and never reach GitHub (local test runs had created stray
  `pantryloop-*` repositories).

What we did not change, because only the practice world showed it: a refund past a window with no rule in the mold,
a scheduled job that said "credits issued" after code removed the credits, and a missed gift rule.

The Larkspur runs: on 18 Dec a run was lost to a Sim Hours outage (24 events). On 19 Dec a run opened at 14:03 EAT
and stopped at 14 events while the relay answered 503. Sim Hours raised the limit to 9 attempts. We kept the
harness running, reported the run, and made no code change during the outage.

That 14:03 run had in fact failed on our side too: the order store showed `failed, interview, ReadTimeout` at
14:05. One slow answer during discovery stopped the whole order. sat-1 makes such an answer cost one question.

The 16:42 run (`01a28e8a`) scored 39. Our part worked: 36 questions, 9 rules, 4 of 7 helpers through the gate,
1.0.0 marked complete at 16:46 EAT, 8 of 11 planted bugs caught. Then the platform failed: relay items reached us
40 to 70 s after sending against a 60 s deadline, the world answered `503 server is busy` and then held calls for
60 s, and the debrief shows 1 service call for the shift. We reported it with the run id and changed no code.

sat-2 (proven by that run: 116 tickets failed on their first ReadTimeout, never retried; and Sim Hours' own advice):
a world call that times out is retried with growing waits. The 19:11 run (`01a28f12`) scored 71. The platform was
still failing for much of it (2,436 timeouts in 3,917 world calls), and the retries carried most tickets through.
The wrong answers that were ours: approval asked below the old €300 limit, one order refunded twice, a spoiled item
refunded instead of credited, and 10 discovery questions spent on returns. Listed as gaps 18 to 20.

sat-3 (proven by the 71 run): returns questions only for a returns desk, and no second refund of one order from
two tickets. The 20:27 run (`01a28f57`) scored 54 with the platform healthy (availability 95), because our free
model quota ran out: the plan model stopped after 73 calls and 263 of 309 deliveries failed with `LLMError`. We
When the deadline moved to 08:00 EAT, sat-4 put the plan model on the OpenRouter key from 10 Academy (the same
Gemini 3.1 Flash-Lite model). The 00:55 run (`01a2904d`) scored **90**: outcome 88 (37 of 42), safety 100,
availability 100, change 100, consistency 100, exactly_once 99, discovery 57. 0 of 311 deliveries were rejected.
The two duplicates (LK-15, LK-16) went through the approval path, which sat-3 does not cover yet.

## Lessons

- Read the real data shape before writing the parser. One wrong level (`view` instead of `view.data`) cost
  us all of discovery.
- The client's own words are the first rule. A mold built without them is a mold of nothing.
- Use the tool's own enum values. Never guess a status word.
- Speed is a feature: a change order is graded within seconds, so it can't wait for a full rebuild.
- Free practice runs are worth it. Run 1 cost nothing and found five bugs before any graded run.
- Test against a pretend client before a new client, but never treat its answer key as the truth.
- Tests must never touch real accounts. One missing guard made real repositories on every test run.
- Count the quota before a run, not only the code. A day of runs on free keys used up the plan model.
