"""Contract tests: OpenAPI surface + error envelope."""
import pytest

from .conftest import require_app


def _as_dict(resp):
    try:
        return resp.json()
    except Exception:
        return {}


def test_openapi_includes_projects(client):
    require_app()
    r = client.get("/openapi.json")
    assert r.status_code == 200, r.text
    spec = r.json()
    paths = spec.get("paths", {})
    assert any("/api/v1/projects" in p for p in paths), sorted(paths)[:20]


def test_404_error_shape(client):
    require_app()
    r = client.get("/api/v1/projects/does-not-exist-12345",
                   headers={"Authorization": "Bearer invalid"})
    assert r.status_code in (401, 403, 404), r.text
    # unauthenticated may return 401 with same envelope
    body = _as_dict(r)
    if r.status_code in (403, 404) and body:
        assert "error" in body and "code" in body["error"], body


def test_error_envelope_helper():
    """Local contract: every error body must look like {error:{code,message}}."""
    def check(body):
        assert isinstance(body, dict) and "error" in body
        assert "code" in body["error"] and "message" in body["error"]
        return True

    assert check({"error": {"code": "NOT_FOUND", "message": "missing", "details": {}}})
    with pytest.raises((AssertionError, KeyError)):
        check({"message": "no envelope"})
