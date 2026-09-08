"""Repo intelligence: predictive risk hotspots + TF-IDF semantic code search.

Risk scoring (stdlib ``ast``, no ML deps) combines cyclomatic-ish
complexity, missing test coverage, file size, and open-issue load.
Search ranks project files with TF-IDF cosine similarity over path +
content tokens. Both read the ``files`` table, so they work for any
project the factory generated.
"""

from __future__ import annotations

import ast
import math
import re
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

router = APIRouter(prefix="/api/v1/projects", tags=["intelligence"])

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")
_STOP = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "import", "return",
    "def", "class", "none", "true", "false", "self",
})


def _scoped(conn, project_id: str, user: dict) -> dict:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _complexity(source: str) -> tuple[int, int]:
    """Return (branch_points, function_count) via AST; 0,0 on parse failure."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return 0, 0
    branches = 0
    funcs = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs += 1
        elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While,
                               ast.ExceptHandler, ast.With, ast.AsyncWith,
                               ast.Assert, ast.BoolOp, ast.comprehension,
                               ast.Match, ast.Try)):
            branches += 1
    return branches, funcs


def _tokens(text: str) -> list[str]:
    toks = _TOKEN_RE.findall(text.lower().replace("/", " ").replace(".", " ").replace("-", "_"))
    return [t for t in toks if t not in _STOP]


@router.get("/{project_id}/risk")
def risk_hotspots(project_id: str, limit: int = Query(default=10, ge=1, le=50),
                  user: dict = Depends(get_current_user)):
    """Ranked defect-risk hotspots for a project (predictive, heuristic)."""
    with dbmod.get_db() as conn:
        project = _scoped(conn, project_id, user)
        org_id = str(project["org_id"])
        rows = conn.execute(
            "SELECT path, content_text, size_bytes FROM files WHERE project_id = ?", (project_id,)
        ).fetchall()
        files = [dbmod.row_to_dict(r) for r in rows]
        open_issues = conn.execute(
            "SELECT COUNT(*) AS n FROM issues WHERE project_id = ? AND status = 'open'", (project_id,)
        ).fetchone()
        issue_load = int(open_issues["n"]) if open_issues else 0

    paths = {f["path"] for f in files}
    scored = []
    for f in files:
        path = str(f["path"])
        src = str(f.get("content_text") or "")
        size = int(f.get("size_bytes") or len(src))
        branches, funcs = _complexity(src)
        base = path.rsplit("/", 1)[-1]
        stem = base.split(".")[0]
        covered = any(
            p != path and (f"test_{stem}" in p.lower() or f"{stem}_test" in p.lower() or p.lower().endswith("/tests.py"))
            for p in paths
        )
        c_score = min(1.0, branches / 25.0)
        s_score = min(1.0, size / 8000.0)
        cov_penalty = 0.0 if covered else 0.35
        score = round(100 * (0.45 * c_score + 0.25 * s_score + cov_penalty + min(0.1, issue_load * 0.01)), 1)
        factors = {"branches": branches, "functions": funcs, "size_bytes": size,
                   "has_tests": covered, "open_issues": issue_load}
        scored.append({"path": path, "score": score, "factors": factors})
    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[:limit]

    created = 0
    with dbmod.get_db() as conn:
        for h in top:
            if h["score"] < 70 or created >= 5:
                continue
            title = f"Risk hotspot: {h['path']} (score {h['score']})"
            exists = conn.execute(
                "SELECT 1 FROM issues WHERE project_id = ? AND title = ? AND status = 'open'",
                (project_id, title)).fetchone()
            if exists:
                continue
            sev = "high" if h["score"] >= 85 else "medium"
            conn.execute(
                "INSERT INTO issues(id, org_id, project_id, severity, title, body, status, source, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'open', 'risk-agent', ?)",
                (dbmod.gen_id(), org_id, project_id, sev, title,
                 f"factors={h['factors']}", dbmod.now_iso()))
            created += 1
    return {"project_id": project_id, "hotspots": top, "issues_created": created}


@router.get("/{project_id}/search")
def search_code(project_id: str, q: str = Query(default=""),
                limit: int = Query(default=5, ge=1, le=20),
                user: dict = Depends(get_current_user)):
    """TF-IDF semantic search over a project's files (answers 'where is X?')."""
    query = q.strip()
    if not query:
        raise HTTPException(status_code=422, detail={"code": "query_required", "message": "Query ?q= is required"})
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        rows = conn.execute(
            "SELECT path, content_text FROM files WHERE project_id = ?", (project_id,)
        ).fetchall()
        files = [dbmod.row_to_dict(r) for r in rows]
    if not files:
        return {"project_id": project_id, "query": query, "results": []}

    docs = [(f["path"], _tokens(f"{f['path']} {f.get('content_text') or ''}")) for f in files]
    qtoks = _tokens(query)
    if not qtoks:
        raise HTTPException(status_code=422, detail={"code": "query_required", "message": "Query has no searchable terms"})
    n = len(docs)
    df = Counter()
    for _, toks in docs:
        for t in set(toks):
            df[t] += 1
    idf = {t: math.log(1 + n / c) for t, c in df.items()}
    qtf = Counter(qtoks)
    qvec = {t: (1 + math.log(c)) * idf.get(t, math.log(1 + n)) for t, c in qtf.items()}
    qnorm = math.sqrt(sum(v * v for v in qvec.values())) or 1.0

    results = []
    by_path = {str(f["path"]): str(f.get("content_text") or "") for f in files}
    for path, toks in docs:
        tf = Counter(toks)
        dw = {t: (1 + math.log(c)) * idf.get(t, 0.0) for t, c in tf.items()}
        dot = sum(dw.get(t, 0.0) * w for t, w in qvec.items())
        dnorm = math.sqrt(sum(v * v for v in dw.values())) or 1.0
        sim = dot / (qnorm * dnorm)
        if sim <= 0:
            continue
        snippet = ""
        low = by_path[path].lower()
        for t in qtoks:
            i = low.find(t)
            if i >= 0:
                snippet = by_path[path][max(0, i - 60): i + 120].replace("\n", " ")
                break
        results.append({"path": path, "score": round(sim, 4), "snippet": snippet[:200]})
    results.sort(key=lambda r: r["score"], reverse=True)
    return {"project_id": project_id, "query": query, "results": results[:limit]}
