"""PERF (B6a): generous bounds over scripts/bench.py — no strict claims."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "apps" / "api")):
    if p not in sys.path:
        sys.path.insert(0, p)

import scripts.bench as bench  # noqa: E402


def test_perf_workflow_12_tasks_bounded():
    res = bench.bench_workflow()
    assert res["completed"] == 12, res
    assert res["seconds"] < 60, res


def test_perf_queue_claim_bounded():
    res = bench.bench_queue_claim(100)
    assert res["claims"] == 100, res
    assert res["seconds"] < 60, res


def test_perf_index_bounded():
    res = bench.bench_index()
    assert res["files"] >= 1, res
    assert res["seconds"] < 60, res


def test_perf_search_p50_bounded():
    res = bench.bench_search(20)
    assert res["queries"] == 20, res
    assert res["p50_s"] < 2, res


def test_perf_fixture_tests_bounded():
    res = bench.bench_tests()
    assert res["returncode"] == 0, res
    assert res["passed"] >= 1, res
    assert res["seconds"] < 120, res
