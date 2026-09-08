"""CHAOS (B6a): deterministic fault injection, localhost-only, tmp_path DBs."""
import json
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from packages.llm.base import ChatMessage, ChatResult, LLMProvider  # noqa: E402
from packages.llm.providers import LocalTemplateProvider  # noqa: E402
from packages.llm.router import ModelRouter, RouteRequest  # noqa: E402
from packages.llm import schemas as _llmschemas  # noqa: E402
from packages.llm.schemas import validate_or_retry  # noqa: E402
from packages.shared.errors import ProviderError  # noqa: E402
from packages.workflow.engine import WorkflowEngine  # noqa: E402
from packages.workspace import sandbox2 as sbx  # noqa: E402

PY = sys.executable


# (a) LLM timeout -> ProviderError -> router falls back to local -------------
class _SlowHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        time.sleep(3)
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


class SlowAdapter(LLMProvider):
    name = "slow"
    model = "slow-1"

    def __init__(self, url):
        self.url = url

    @property
    def capabilities(self):
        return {"fast"}

    @property
    def cost_per_1k_tokens(self):
        return 0.0

    def chat(self, messages, *, max_tokens=1024):
        import urllib.request

        req = urllib.request.Request(
            self.url, data=json.dumps({}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=1):
                pass
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"slow provider timed out: {exc}") from exc
        raise ProviderError("slow provider unexpectedly answered")


def test_chaos_llm_timeout_falls_back_to_local():
    srv = HTTPServer(("127.0.0.1", 0), _SlowHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True)
    t.start()
    try:
        router = ModelRouter([SlowAdapter(f"http://127.0.0.1:{port}/"),
                              LocalTemplateProvider()])
        with __import__("pytest").raises(ProviderError):
            SlowAdapter(f"http://127.0.0.1:{port}/").chat(
                [ChatMessage(role="user", content="hi")])
        res = router.chat_with_fallback(
            [ChatMessage(role="user", content="hello")],
            RouteRequest(capability="fast", prefer=["slow"]))
        assert res.provider == "local", res
    finally:
        srv.shutdown()
        t.join(timeout=10)


# (b) worker crash: flaky handler -> RETRYING -> COMPLETED -------------------
def test_chaos_worker_crash_retry_then_complete(tmp_path):
    dbf = str(tmp_path / "chaos_b.db")
    calls = {"n": 0}

    def flaky(task):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("boom")
        return {"ok": True}

    eng = WorkflowEngine(db=dbf, handler=flaky)
    wf = eng.create("p", "o", {"tasks": [{"id": "t1", "max_attempts": 5}]})
    wid = wf["id"]
    r1 = eng.start(wid)
    assert r1["tasks"][0]["status"] == "RETRYING", r1["tasks"][0]
    r2 = eng.resume(wid)
    assert r2["tasks"][0]["status"] == "RETRYING", r2["tasks"][0]
    r3 = eng.resume(wid)
    last = r3["tasks"][0]
    assert last["status"] == "COMPLETED", last
    assert int(last["attempt"]) >= 2 and calls["n"] == 3


def test_chaos_worker_always_fail_dlq(tmp_path):
    dbf = str(tmp_path / "chaos_dlq.db")
    eng = WorkflowEngine(db=dbf, handler=lambda t: 1 / 0)
    wf = eng.create("p", "o", {"tasks": [{"id": "t1", "max_attempts": 1}]})
    out = eng.start(wf["id"])
    assert out["tasks"][0]["status"] == "FAILED"
    dlq = eng.dlq(wf["id"])
    assert len(dlq) >= 1 and dlq[0]["id"] == "t1"


# (c) corrupted agent output: invalid first, valid retry ----------------------
def test_chaos_corrupted_agent_output_retries():
    seen = {"n": 0}

    def llm_fn(attempt, errors):
        seen["n"] += 1
        assert errors, "retry must carry validation errors"
        return {"summary": "ok", "cases": ["c1"]}

    obj, attempts = validate_or_retry({}, _llmschemas.TestPlan, llm_fn,
                                       max_retries=2)
    assert attempts == 2, attempts
    assert isinstance(obj, _llmschemas.TestPlan) and obj.cases == ["c1"]
    assert seen["n"] == 1


# (d) sandbox timeout: kill + reap, second run works --------------------------
def test_chaos_sandbox_timeout_reaps(tmp_path):
    slow = sbx.run([PY, "-c", "import time; time.sleep(30)"],
                   cwd=str(tmp_path), timeout_s=2)
    assert slow["timed_out"] is True and slow["returncode"] == 124
    fast = sbx.run([PY, "-c", "print('alive')"], cwd=str(tmp_path),
                   timeout_s=30)
    assert fast["returncode"] == 0 and "alive" in fast["stdout"]


# (e) DB reconnect: file DB survives handle close + resume --------------------
def test_chaos_db_reconnect_resume(tmp_path):
    dbf = str(tmp_path / "chaos_resume.db")
    eng1 = WorkflowEngine(db=dbf,
                          handler=lambda t: {"n": t["attempt"]})
    wf = eng1.create("p", "o", {"tasks": [
        {"id": "a"}, {"id": "b", "deps": ["a"]}]})
    wid = wf["id"]
    del eng1  # drop all handles; file persists
    eng2 = WorkflowEngine(db=dbf, handler=lambda t: {"ok": True})
    out = eng2.resume(wid)
    assert out["status"] == "COMPLETED", out["status"]
    conn = sqlite3.connect(dbf)
    try:
        n = conn.execute("SELECT COUNT(*) FROM wf_tasks WHERE status='COMPLETED'"
                         " AND workflow_id=?", (wid,)).fetchone()[0]
    finally:
        conn.close()
    assert int(n) == 2
