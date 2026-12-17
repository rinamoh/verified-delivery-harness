"""RESULTS.md figures come from the record files only."""
import json

from harness import report


def test_figures_follow_from_the_files(tmp_path, monkeypatch, capsys):
    (tmp_path / "ledger").mkdir()
    (tmp_path / "deliveries").mkdir()
    rows = [
        {"stage": "stage:a", "run_id": "run-abcdef", "outcome": "passed", "seconds": 2.0, "input_tokens": 10,
         "output_tokens": 5, "cost_usd": 0.0},
        {"stage": "stage:b", "run_id": "run-abcdef", "outcome": "failed_gate", "seconds": 3.0, "input_tokens": 1,
         "output_tokens": 1, "cost_usd": 0.0},
        {"stage": "change-mold", "run_id": "run-abcdef", "order_id": "c1", "seconds": 1.5},
        {"stage": "change-live", "run_id": "run-abcdef", "order_id": "c1", "seconds": 4.0, "commit_sha": "abcdef1234",
         "note": "1.1.0 live 6.1s after the change order"},
    ]
    (tmp_path / "ledger" / "p1.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    d = [{"latency_ms": 100, "status": "handled", "served_by_version": "1.0.0"},
         {"latency_ms": 300, "status": "deferred", "served_by_version": "1.1.0"},
         {"latency_ms": 5, "status": "handled", "served_by_version": "1.1.0", "repeat": True}]
    (tmp_path / "deliveries" / "run-abcdef.jsonl").write_text("\n".join(json.dumps(r) for r in d))
    monkeypatch.setenv("VDH_RECORDS_DIR", str(tmp_path))
    report.main()
    out = capsys.readouterr().out
    assert "| p1 | abcdef | build stage | 2 | failed_gate 1, passed 1 | 5.0 | 11 | 6 | 0.00 |" in out
    assert "| p1 | abcdef | c1 | 1.5 | 4.0 | 6.1 | abcdef12 |" in out
    assert "| run-abcdef | 3 | 1 | 2 | 1 | 0 | 200 | 300 | 300 | 1.0.0, 1.1.0 |" in out
