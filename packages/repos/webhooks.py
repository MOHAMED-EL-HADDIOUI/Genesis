"""Webhook intake: signature verification, event normalization, job building.

Supported providers: ``github`` (HMAC-SHA256 ``X-Hub-Signature-256``),
``gitlab`` (``X-Gitlab-Token`` shared-secret compare), ``bitbucket``
(HMAC-SHA256 ``X-Hub-Signature``). Normalized event types: ``push`` |
``pr`` | ``issue`` | ``release`` | ``deployment`` | ``failure``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any

EVENT_TYPES = ("push", "pr", "issue", "release", "deployment", "failure", "unknown")
PIPELINE_STAGES = ["analyze", "test", "scan", "review", "post"]


def _headers_lower(headers: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (headers or {}).items():
        out[str(k).strip().lower()] = str(v)
    return out


def _payload_bytes(payload: Any) -> bytes:
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def verify_signature(provider: str, secret: str | None, payload: Any,
                     headers: dict[str, Any] | None = None) -> bool:
    """Verify a vendor webhook signature. ``False`` when unverifiable."""
    if not secret:
        return False
    raw = _payload_bytes(payload)
    h = _headers_lower(headers)
    name = str(provider or "").strip().lower()
    if name == "github":
        sig = h.get("x-hub-signature-256", "")
        if sig.startswith("sha256="):
            expected = "sha256=" + hmac.new(secret.encode(), raw,
                                            hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, expected)
        legacy = h.get("x-hub-signature", "")
        if legacy.startswith("sha1="):
            expected = "sha1=" + hmac.new(secret.encode(), raw,
                                          hashlib.sha1).hexdigest()
            return hmac.compare_digest(legacy, expected)
        return False
    if name == "gitlab":
        return hmac.compare_digest(h.get("x-gitlab-token", ""), str(secret))
    if name == "bitbucket":
        sig = h.get("x-hub-signature", "")
        digest = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        for cand in (f"sha256={digest}", digest):
            if sig and hmac.compare_digest(sig, cand):
                return True
        return False
    return False


def _as_dict(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8", errors="replace")
    if isinstance(payload, str):
        try:
            data = json.loads(payload)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}
    return {}


def _failed(text: str) -> bool:
    t = str(text or "").lower()
    return any(k in t for k in ("fail", "error", "cancel", "unsuccessful",
                                "timed_out", "action_required"))


def normalize_event(provider: str, headers: dict[str, Any] | None,
                    payload: Any) -> dict[str, Any]:
    """Normalize a vendor event to ``{type, repo, ref, sender, ...}``."""
    name = str(provider or "").strip().lower()
    h = _headers_lower(headers)
    p = _as_dict(payload)
    event: dict[str, Any] = {"type": "unknown", "repo": "", "ref": "",
                             "sender": "", "provider": name, "action": ""}
    if name == "github":
        kind = h.get("x-github-event", str(p.get("_event", "")))
        repo = p.get("repository") or {}
        event["repo"] = str(repo.get("full_name", ""))
        event["sender"] = str((p.get("sender") or {}).get("login", ""))
        if kind == "push":
            event.update(type="push", ref=str(p.get("ref", "")),
                         sha=str(p.get("after", "")))
        elif kind == "pull_request":
            event.update(type="pr", ref=str((p.get("pull_request") or {}).get("head", {}).get("ref", "")),
                         number=(p.get("pull_request") or {}).get("number"),
                         action=str(p.get("action", "")))
        elif kind == "issues":
            event.update(type="issue", number=(p.get("issue") or {}).get("number"),
                         action=str(p.get("action", "")))
        elif kind == "release":
            event.update(type="release", ref=str((p.get("release") or {}).get("tag_name", "")),
                         action=str(p.get("action", "")))
        elif kind in ("deployment", "deployment_status"):
            event.update(type="deployment",
                         ref=str((p.get("deployment") or {}).get("ref", "")))
        elif kind in ("check_run", "check_suite", "workflow_run"):
            concl = str((p.get("check_run") or {}).get("conclusion", "") or
                        (p.get("workflow_run") or {}).get("conclusion", "") or
                        p.get("action", ""))
            event.update(type="failure" if _failed(concl) else "push")
        event["action"] = str(p.get("action", event.get("action", "")))
    elif name == "gitlab":
        kind = str(p.get("object_kind", "") or p.get("event_name", ""))
        proj = p.get("project") or {}
        event["repo"] = str(proj.get("path_with_namespace", ""))
        event["sender"] = str(p.get("user_username", "") or
                              (p.get("user") or {}).get("username", ""))
        if kind == "push":
            event.update(type="push", ref=str(p.get("ref", "")),
                         sha=str(p.get("after", "")))
        elif kind == "merge_request":
            attrs = p.get("object_attributes") or {}
            event.update(type="pr", ref=str(attrs.get("source_branch", "")),
                         number=attrs.get("iid"), action=str(attrs.get("action", "")))
        elif kind == "issue":
            attrs = p.get("object_attributes") or {}
            event.update(type="issue", number=attrs.get("iid"),
                         action=str(attrs.get("action", "")))
        elif kind == "release":
            event.update(type="release", ref=str(p.get("tag", "")))
        elif kind == "deployment":
            event.update(type="deployment",
                         ref=str((p.get("deployment") or {}).get("ref", "")))
        elif kind == "pipeline":
            attrs = p.get("object_attributes") or {}
            status = str(attrs.get("status", ""))
            event.update(type="failure" if _failed(status) else "push",
                         ref=str(attrs.get("ref", "")))
    elif name == "bitbucket":
        kind = h.get("x-event-key", str(p.get("_event", "")))
        repo = p.get("repository") or {}
        event["repo"] = str(repo.get("full_name", ""))
        event["sender"] = str((p.get("actor") or {}).get("nickname", ""))
        if kind == "repo:push":
            changes = ((p.get("push") or {}).get("changes") or [{}])[0]
            new = changes.get("new") or {}
            event.update(type="push", ref=str(new.get("name", "")),
                         sha=str((new.get("target") or {}).get("hash", "")))
        elif kind.startswith("pullrequest"):
            pr = p.get("pullrequest") or {}
            event.update(type="pr", number=pr.get("id"),
                         ref=str(((pr.get("source") or {}).get("branch") or {}).get("name", "")))
        elif kind.startswith("issue"):
            event.update(type="issue", number=(p.get("issue") or {}).get("id"))
        elif kind.startswith("deployment"):
            event.update(type="deployment")
        elif "build" in kind or "status" in kind:
            commit = p.get("commit_statuses") or p.get("commit") or {}
            state = str(commit.get("state", kind))
            event.update(type="failure" if _failed(state) else "push")
        event["action"] = kind
    event["type"] = event["type"] if event["type"] in EVENT_TYPES else "unknown"
    return event


def build_job(event: dict[str, Any]) -> dict[str, Any]:
    """Build a pipeline job descriptor: analyze -> test -> scan -> review -> post."""
    repo = str(event.get("repo", ""))
    ref = str(event.get("ref", ""))
    etype = str(event.get("type", "unknown"))
    steps = [
        {"stage": "analyze", "name": "index-change",
         "detail": f"intel2/impact analysis of {ref or 'default branch'}"},
        {"stage": "test", "name": "run-affected-tests",
         "detail": "minimal test set from impact graph; full suite on failure"},
        {"stage": "scan", "name": "security-scan",
         "detail": "scanner + secret inventory over changed files"},
        {"stage": "review", "name": "reviewbot",
         "detail": "rule-based file:line comments posted to the PR"},
        {"stage": "post", "name": "post-status",
         "detail": "report checks + comment summary back to the provider"},
    ]
    if etype == "issue":
        steps[1]["detail"] = "repro triage only; no test run for issue events"
    elif etype == "release":
        steps[1]["detail"] = "release verification suite"
    elif etype == "failure":
        steps[0]["detail"] = "failure intake: failing stage + logs first"
    return {"job_id": uuid.uuid4().hex[:12], "event": etype, "repo": repo,
            "ref": ref, "sender": str(event.get("sender", "")),
            "stages": list(PIPELINE_STAGES), "steps": steps,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def handle_event(provider: str, headers: dict[str, Any] | None, payload: Any,
                 secret: str | None = None) -> dict[str, Any]:
    """Verify (when ``secret`` given) + normalize + build the pipeline job."""
    verified = verify_signature(provider, secret, payload, headers) if secret else False
    event = normalize_event(provider, headers, payload)
    job = build_job(event)
    summary = (f"{event['type']} event for {event['repo'] or 'unknown repo'}"
               f" ({event['ref'] or 'no ref'}) -> job {job['job_id']} "
               f"stages={'/'.join(job['stages'])}")
    return {"verified": verified, "event": event, "job": job,
            "findings": {"summary": summary, "stages": job["stages"],
                         "repo": event["repo"], "ref": event["ref"]}}
