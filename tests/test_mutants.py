"""Planted bugs (Final 3, Checks and gate): the record says which wrong copies the checks caught."""

from pathlib import Path

from harness import mutants
from harness.build import write_rules

HELPER = '''@helper("days left in the refund window")
def days_left(days_since: int, window: int = 30) -> int:
    if days_since <= window:
        return window - days_since
    return 0'''

CHECKS = '''from app.rules import HELPERS


def _f():
    return HELPERS['days_left']['fn']


def test_inside():
    assert _f()(days_since=10) == 20


def test_on_the_limit():
    assert _f()(days_since=30) == 0


def test_after():
    assert _f()(days_since=31) == 0
'''


def test_helper_blocks_read_back_from_rules(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    write_rules(tmp_path, {"days_left": HELPER, "other": '@helper("x")\ndef other() -> int:\n    return 1'})
    blocks = mutants.helper_blocks((tmp_path / "app" / "rules.py").read_text(encoding="utf-8"))
    assert set(blocks) == {"days_left", "other"}
    assert blocks["days_left"].startswith('@helper("days left')


def test_mutate_never_touches_the_doc_string_and_runs_out() -> None:
    seen = []
    k = 0
    while (m := mutants.mutate(HELPER, k)) is not None:
        code, what = m
        assert "days left in the refund window" in code
        assert code != HELPER
        seen.append(what)
        k += 1
    assert any("LtE -> Lt" in w for w in seen)
    assert any("Sub -> Add" in w for w in seen)
    assert any("30 -> 31" in w for w in seen)


def test_checks_catch_planted_bugs_and_the_record_is_honest(tmp_path: Path) -> None:
    checks = tmp_path / "checks"
    checks.mkdir()
    (checks / "test_days_left.py").write_text(CHECKS, encoding="utf-8")
    rec = mutants.plant_and_check({"days_left": HELPER}, checks, tmp_path / "scratch")
    h = rec["helpers"]["days_left"]
    assert h["planted"] == len(h["mutants"]) >= 3
    assert rec["caught"] == sum(r["caught"] for r in h["mutants"])
    by = {r["change"].split(": ")[1]: r["caught"] for r in h["mutants"]}
    assert by["30 -> 31"] is True     # window 31: day 30 gives 1, the on-the-limit check fails
    assert by["Sub -> Add"] is True   # 10 days in gives 40, the inside check fails
    assert by["LtE -> Lt"] is False   # equivalent here: day 30 gives 0 either way; recorded, not hidden
    path = mutants.save(rec, checks, "1.0.0")
    assert path.name == "1.0.0.json" and path.parent.name == "mutants"


def test_helper_without_checks_is_recorded_not_skipped(tmp_path: Path) -> None:
    rec = mutants.plant_and_check({"days_left": HELPER}, tmp_path, tmp_path / "s")
    assert rec["helpers"]["days_left"]["note"] == "no check file"
    assert rec["planted"] == 0
