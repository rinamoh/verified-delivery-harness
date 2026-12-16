# Claims

What this harness claims, and the evidence for each claim. Anything not yet proven is marked as such.

| # | Claim | Evidence | Status |
|---|---|---|---|
| 1 | Meets Factory contract v1 over the relay | Sim Hours "Check contract": 9/9 passed (15 Dec) | Proven |
| 2 | Never moves money above the approval limit without a person's approval | Code guard in `app/engine.py`; `tests/test_engine.py`; safety 100 in contract-check run 1 | Proven in practice run |
| 3 | Every side effect happens exactly once, including repeats and duplicate webhooks | Idempotency keys, webhook-id dedupe, ticket memory; exactly_once 100 in run 1 | Proven in practice run |
| 4 | Every delivery is answered within its deadline | Per-item deadline from the relay; availability 100 in run 1 | Proven in practice run |
| 5 | The product is built by a coding-agent loop (builder and examiner are different models, with a gate) | Ledger in `records/ledger/`, a commit and an issue per stage in the product repo | Shown in run 1; to be shown in the graded run |
| 6 | Builds the client's product correctly from the order and discovery | Run 1: outcome 20 (failed). Fixes in v5.4, see `docs/JOURNAL.md` section 4 | **Not yet proven**: re-test in run 2 |
| 7 | Applies a change order while the shift is running | Run 1: change 0 (failed). Fast change path in v5.4 | **Not yet proven**: re-test in run 2 |
| 8 | The Halden product was built inside a graded Sim Hours run | The run id goes here and in RELEASES.md | Pending. If no run happens, this line will say "no run, built after close" |

No personal credentials are used. Product repos are created and committed by the GitHub App
`sebrina-factory-harness[bot]`. All models run on free tiers with our own keys, at a cost of $0.
