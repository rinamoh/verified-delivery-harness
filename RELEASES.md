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

## Friday's client (Larkspur Pantry)

The submitted Larkspur run is **`01a2904d-01fe-71c0-8e59-56f71a10ce6c`** (score 90,
`docs/evidence/larkspur-run4-01a2904d-debrief.html`).

| Run | Sim Hours run id | Product (repo) | Version | Commit | Time (UTC) | Order |
| --- | --- | --- | --- | --- | --- | --- |
| **20 Dec, 00:55 EAT (submitted)** | 01a2904d-01fe-71c0-8e59-56f71a10ce6c | larkspur-pantry--order-1-10ce6c | 1.1.0 | a303d30baef550254f581f9966faab8d50b8396a | 2026-12-19 22:14:39 | larkspur-change-1 (change) |
| **20 Dec, 00:55 EAT (submitted)** | 01a2904d-01fe-71c0-8e59-56f71a10ce6c | larkspur-pantry--order-1-10ce6c | 1.0.0 | befc50045b50ef3f51d5cdfd2cec031a42d3e40a | 2026-12-19 21:57:20 | larkspur-order-1 (new_product) |
| 19 Dec, 20:27 EAT | 01a28f57-8be1-7376-83e0-59f7da58d32a | larkspur-pantry--order-1-58d32a | 1.1.0 | 8a93c8b917ea4b1a7b802f177e6bb62054e1f329 | 2026-12-19 17:47:13 | larkspur-change-1 (change) |
| 19 Dec, 20:27 EAT | 01a28f57-8be1-7376-83e0-59f7da58d32a | larkspur-pantry--order-1-58d32a | 1.0.0 | b2df71964186f44d77e484bfecdc2b449bde168f | 2026-12-19 17:29:47 | larkspur-order-1 (new_product) |
| 19 Dec, 19:11 EAT | 01a28f12-4a6e-7129-b298-6da54df5d794 | larkspur-pantry--order-1-f5d794 | 1.0.0 | d02f357a8829246f24fa365a61ed26883a457cdb | 2026-12-19 16:16:16 | larkspur-order-1 (new_product) |
| 19 Dec, 16:42 EAT | 01a28e8a-346e-718d-9a23-cbf1d5ecb743 | larkspur-pantry--order-1-ecb743 | 1.0.0 | 53bc12ddad107ef6826aafb7a88a21229780e5d4 | 2026-12-19 13:46:35 | larkspur-order-1 (new_product) |

In the submitted run, 3 of 4 helpers passed the gate (`check_allergen_swap`, `is_before_cutoff`,
`requires_office_approval`); `check_spoiled_action` was left out after 3 tries. 1.1.0 went live 14.7 s after the
change order. Product repository log: 1.0.0 is `befc500` ("1.0.0: release notes"), 1.1.0 is `a303d30`
("1.1.0: change order larkspur-change-1").

In the 20:27 run, 1.1.0 went live 17.9 s after the change order (`change-live` line, ledger). 4 of 6 helpers
passed the gate. In the 19:11 run, 1.1.0 went live for the change order (tickets after it were served by 1.1.0, app store
`handled.version`), but the ledger has no `change-live` line for it: the run ended while the world was refusing
calls. Its commit is in `data/products/larkspur-pantry--order-1-f5d794/repo` (`git log`). 5 of 7 helpers passed the gate.

For the 16:42 run: read from the `release` line of `ledger/larkspur-pantry--order-1-ecb743.jsonl`. 4 of 7 helpers passed the gate
(`is_thursday_cutoff_met`, `is_saturday_cutoff_met`, `can_swap_meal`, `get_missing_item_refund_amount`); 3 were
left out (`is_tuesday_cutoff_met`, `determine_spoiled_item_action`, `requires_office_approval`). No 1.1.0: the change
order timed out on the platform side with every other ticket (`RESULTS.md`, Larkspur).

## How to check

```powershell
git -C data\products\halden-trail--order-1-5c9b31\repo log --format="%H %ad %s" --date=iso-strict
```

The release commit is the one whose message ends in `release notes` (1.0.0) or `change order` (1.1.0).
Since 17 Dec the harness also writes a `release` line with the 1.0.0 commit to the ledger, so later products
need no repository lookup.
