"""Genesis micro-benchmarks (B6a): importable functions + __main__ table.

Each ``bench_*`` returns a plain dict with seconds + domain counts.
Bounds are asserted in ``tests/test_perf.py`` (generous, no strict claims).
Stdlib only.
"""

from __future__ import annotations

import math
import re
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "apps" / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

FIX_MONO = ROOT / "fixtures" / "monorepo"
FIX_API = ROOT / "fixtures" / "simple-rest-api"


def bench_workflow(n_tasks: int = 12) -> dict:
    """B1 engine: synthetic DAG (levels of 4) create + start latency."""
    from packages.workflow.engine import WorkflowEngine

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    eng = WorkflowEngine(db=conn, handler=lambda t: {"ok": True})
    per_level = 4
    levels = math.ceil(n_tasks / per_level)
    tasks, prev = [], []
    tid = 0
    for lv in range(levels):
        cur = []
        for _ in range(per_level):
            if tid >= n_tasks:
                break
            tid += 1
            name = f"t{tid}"
            tasks.append({"id": name, "agent": "bench", "title": name,
                          "deps": list(prev)})
            cur.append(name)
        prev = cur
    t0 = time.perf_counter()
    wf = eng.create("bench-proj", "bench-org", {"tasks": tasks})
    out = eng.start(wf["id"])
    dt = time.perf_counter() - t0
    done = sum(1 for t in out["tasks"] if t["status"] == "COMPLETED")
    return {"tasks": n_tasks, "completed": done, "seconds": round(dt, 3)}


def bench_queue_claim(n: int = 100) -> dict:
    """Enqueue n, then claim+ack one-by-one; reports per-claim ms."""
    from packages.workflow.queue import SqliteQueue

    q = SqliteQueue()
    for i in range(n):
        q.enqueue({"agent": "bench", "project": "p", "payload": {"i": i}})
    lat = []
    for _ in range(n):
        t0 = time.perf_counter()
        got = q.claim(worker_id="w", limit=1)
        lat.append((time.perf_counter() - t0) * 1000.0)
        assert len(got) == 1
        q.ack(got[0]["id"], {"ok": True})
    lat.sort()
    return {"claims": n, "p50_ms": round(lat[n // 2], 3),
            "p95_ms": round(lat[int(n * 0.95) - 1], 3),
            "seconds": round(sum(lat) / 1000.0, 3)}


def _corpus(root: Path) -> list[tuple[str, list[str]]]:
    docs = []
    for fp in sorted(root.rglob("*.py")):
        if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts:
            continue
        try:
            toks = re.findall(r"[a-zA-Z_]{3,}", fp.read_text(
                encoding="utf-8", errors="replace").lower())
        except OSError:
            continue
        docs.append((fp.name, toks))
    return docs


def bench_index(root: str | Path | None = None) -> dict:
    """intel2.index_workspace over fixtures/monorepo."""
    from packages.workspace import intel2 as intel

    target = Path(root) if root else FIX_MONO
    t0 = time.perf_counter()
    idx = intel.index_workspace(target)
    dt = time.perf_counter() - t0
    return {"files": len(idx["imports"]), "symbols": len(idx["symbols"]),
            "seconds": round(dt, 3)}


def bench_search(n_queries: int = 20, root: str | Path | None = None) -> dict:
    """Hand-rolled TF-IDF ranked search, 20 queries, p50 latency."""
    target = Path(root) if root else FIX_MONO
    docs = _corpus(target) or [("empty.py", ["empty", "module", "test"])]
    df: Counter = Counter()
    tf_list = []
    for _, toks in docs:
        tf = Counter(toks)
        tf_list.append(tf)
        for t in tf:
            df[t] += 1
    n_docs = len(docs)
    idf = {t: math.log(1 + n_docs / (1 + c)) for t, c in df.items()}
    vocab = sorted(df)
    queries = [(vocab[i % len(vocab)] + " " + vocab[(i * 3 + 1) % len(vocab)])
               for i in range(n_queries)]

    def _score(q: str) -> list[int]:
        qt = q.split()
        ranked = []
        for di, tf in enumerate(tf_list):
            s = sum(tf.get(t, 0) * idf.get(t, 0.0) for t in qt)
            if s > 0:
                ranked.append((s, di))
        ranked.sort(reverse=True)
        return [di for _, di in ranked[:5]]

    lat = []
    hits = 0
    for q in queries:
        t0 = time.perf_counter()
        hits += len(_score(q))
        lat.append((time.perf_counter() - t0) * 1000.0)
    lat.sort()
    return {"queries": n_queries, "docs": n_docs, "hits": hits,
            "p50_ms": round(lat[len(lat) // 2], 3),
            "p50_s": round(lat[len(lat) // 2] / 1000.0, 4),
            "seconds": round(sum(lat) / 1000.0, 3)}


def bench_tests(root: str | Path | None = None) -> dict:
    """Wall time of `pytest -q` on fixtures/simple-rest-api."""
    target = Path(root) if root else FIX_API
    t0 = time.perf_counter()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"],
                          cwd=str(target), capture_output=True,
                          text=True, timeout=120)
    dt = time.perf_counter() - t0
    out = proc.stdout + proc.stderr
    m = re.search(r"(\d+) passed", out)
    return {"returncode": proc.returncode,
            "passed": int(m.group(1)) if m else 0,
            "seconds": round(dt, 3)}


def main() -> int:
    results = [
        ("workflow (12-task DAG)", bench_workflow(), "tasks/completed"),
        ("queue_claim (100)", bench_queue_claim(), "claims"),
        ("index (monorepo)", bench_index(), "files/symbols"),
        ("search (TF-IDF 20q)", bench_search(), "queries/docs"),
        ("tests (simple-rest-api)", bench_tests(), "passed"),
    ]
    print("| bench | seconds | detail |")
    print("|---|---|---|")
    for name, res, _ in results:
        extra = ", ".join(f"{k}={v}" for k, v in res.items() if k != "seconds")
        print(f"| {name} | {res['seconds']}s | {extra} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
