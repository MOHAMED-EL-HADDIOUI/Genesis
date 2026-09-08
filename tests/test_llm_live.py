"""Live provider path proof: real HTTP against a stub OpenAI-compatible server.

No external network: a stdlib http.server on localhost speaks the
OpenAI chat-completions shape, and OpenAIAdapter talks to it for real.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.llm.base import ChatMessage  # noqa: E402
from packages.llm.providers import OpenAIAdapter  # noqa: E402
from packages.llm.router import ModelRouter, RouteRequest  # noqa: E402


class _Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        assert body.get("model"), "model missing"
        assert self.headers.get("Authorization", "").startswith("Bearer "), "no bearer key"
        payload = {"choices": [{"message": {"content": "stub says hello"}}]}
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # silence test output
        pass


def test_openai_adapter_real_http_roundtrip():
    server = HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        adapter = OpenAIAdapter(model="stub-model", api_key="test-key")
        adapter.endpoint = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        res = adapter.chat([ChatMessage(role="user", content="hi")], max_tokens=32)
        assert res.text == "stub says hello"
        assert res.provider == "openai" and res.model == "stub-model"
        assert res.input_tokens > 0 and res.output_tokens > 0 and res.cost_usd > 0
    finally:
        server.shutdown()


def test_router_falls_back_to_local_when_provider_fails():
    from packages.llm.providers import LocalTemplateProvider

    broken = OpenAIAdapter(model="x", api_key="k")
    broken.endpoint = "http://127.0.0.1:1/unreachable"  # refused → ProviderError
    router = ModelRouter([broken, LocalTemplateProvider()])
    res = router.chat_with_fallback(
        [ChatMessage(role="user", content="hello")], RouteRequest(capability="fast"))
    assert res.provider == "local"
    assert "local-template" in res.text
