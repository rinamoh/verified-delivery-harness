# Releases

Every release of every product the harness built in a graded Sim Hours run. Each 1.1.0 commit is the
`commit_sha` of that run's `change-live` line in `ledger/<product>.jsonl`. Each 1.0.0 commit is the commit the
harness sent in `mark_build_complete`, read from the product repository's own log (see "How to check").

The submitted Halden Trail run is **run 4, `01a27fd8-1ebc-7372-98ed-59c3355c9b31`** (score 88,
`docs/evidence/halden-run4-01a27fd8-debrief.html`).

## Halden Trail

| Run | Sim Hours run id | Product (repo) | Version | Commit | Time (UTC) | Order |
| --- | --- | --- | --- | --- | --- | --- |
| 4 (submitted) | 01a27fd8-1ebc-7372-98ed-59c3355c9b31 | halden-trail--order-1-5c9b31 | 1.1.0 | 7d8c79305095e2cbdbb573bfa88f8a55976d1a12 | 2026-12-16 17:31:11 | halden-change-1 (change) |
| 4 (submitted) | 01a27fd8-1ebc-7372-98ed-59c3355c9b31 | halden-trail--order-1-5c9b31 | 1.0.0 | 0307a4704e9e6abaacf1cc0fcac1690be3083577 | 2026-12-16 17:26:36 | halden-order-1 (new_product) |
| 3 | 01a27f97-a18c-741e-8d2c-340b0ad5aeb7 | halden-trail--order-1-d5aeb7 | 1.1.0 | 4ca58ac22114c10a4736401fe47ea8889900c0f9 | 2026-12-16 16:13:58 | halden-change-1 (change) |
| 3 | 01a27f97-a18c-741e-8d2c-340b0ad5aeb7 | halden-trail--order-1-d5aeb7 | 1.0.0 | b9d57ca889fc44de4b3e76a01f8dc3d266652e5d | 2026-12-16 16:08:54 | halden-order-1 (new_product) |
| 2 | 01a27f5e-4d50-77e5-9208-de1243622281 | halden-trail--order-1-622281 | 1.1.0 | 857f8e4a70c733dbc3c5d776bb1d5419ef7eddbc | 2026-12-16 15:13:15 | halden-change-1 (change) |
| 2 | 01a27f5e-4d50-77e5-9208-de1243622281 | halden-trail--order-1-622281 | 1.0.0 | 1efefbdf51085a63910612a7123c7c17c10c86a0 | 2026-12-16 15:08:27 | halden-order-1 (new_product) |
| 1 | 01a27f23-a054-715d-92ce-9f074966c161 | halden-trail--order-1-66c161 | 1.1.0 | 8e8e8d965c673bf8adcd41578faeb74dee9a9d90 | 2026-12-16 14:06:05 | halden-change-1 (change) |
| 1 | 01a27f23-a054-715d-92ce-9f074966c161 | halden-trail--order-1-66c161 | 1.0.0 | 91ca5fa1620604feccde88cd6e4431e3aa072ced | 2026-12-16 14:01:36 | halden-order-1 (new_product) |

What each release holds is in that product repository's own `RELEASES.md` (stages that passed the gate, stages
left out, models, build time). For run 4: 5 of 8 helpers passed the gate (`calculate_refund_cap`,
`needs_team_approval`, `check_handoff_condition`, `calculate_partial_kit_refund`,
`validate_customer_identification`); 3 were left out (`check_return_window`, `calculate_shipping_deduction`,
`apply_incomplete_deduction`) and the app used the model for those. 1.1.0 changed the mold only.

## Friday's client (larkspur-pantry)

Added after the Friday run. Its commits are dated after Friday 06:00 UTC by construction: the product repository
is created by the harness when Sim Hours sends the order.

## How to check

```powershell
git -C data\products\halden-trail--order-1-5c9b31\repo log --format="%H %ad %s" --date=iso-strict
```

The release commit is the one whose message ends in `release notes` (1.0.0) or `change order` (1.1.0).
Since 17 Dec the harness also writes a `release` line with the 1.0.0 commit to the ledger, so later products
need no repository lookup.
