"""Repository sets, cross-repo dependency graphs, layout detection (stdlib only).

- :class:`RepositorySet`: repos + links hydrated from DB rows.
- :class:`RepositoryGraph`: import edges aggregated across ``path_prefix``es.
- :class:`CrossRepoChangePlan`: change in repo A -> impacted repos via
  contract/import analysis (``packages.workspace.intel2`` + ``impact``
  when importable, careful local AST fallbacks otherwise).
- :func:`detect_layout`: ``monorepo`` | ``polyrepo`` | ``hybrid`` from
  workspace markers (``pnpm-workspace.*``, ``package.json`` workspaces,
  ``go.work``, Cargo ``[workspace]``, ``services/``/``packages/`` dirs).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

# Careful imports with fallbacks: works from repo root (``packages.*``) and
# from ``<root>/packages`` on sys.path (plain ``workspace.*``), or neither.
_intel2: Any = None
_impact: Any = None
for _mod_base in ("packages.workspace", "workspace"):
    try:
        _pkg = __import__(_mod_base + ".intel2", fromlist=["intel2"])
        _intel2 = _pkg
        try:
            _pkg2 = __import__(_mod_base + ".impact", fromlist=["impact"])
            _impact = _pkg2
        except ImportError:
            pass
        break
    except ImportError:
        continue


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    if hasattr(row, "keys"):
        try:
            return {k: row[k] for k in row.keys()}  # sqlite3.Row compatible
        except Exception:
            pass
    if hasattr(row, "__dict__"):
        return dict(row.__dict__)
    return {}


# ---------------------------------------------------------------------------
# RepositorySet
# ---------------------------------------------------------------------------

class RepositorySet:
    """Repos + links hydrated from ``repositories`` / ``repo_links`` DB rows."""

    def __init__(self, repos: list[dict[str, Any]],
                 links: list[dict[str, Any]]) -> None:
        self.repos = [dict(r) for r in repos]
        self.links = [dict(x) for x in links]

    @classmethod
    def from_rows(cls, repo_rows: list[Any], link_rows: list[Any]) -> "RepositorySet":
        return cls([_row_to_dict(r) for r in repo_rows],
                   [_row_to_dict(x) for x in link_rows])

    def empty(self) -> bool:
        return not self.repos

    def repo(self, repo_id: str) -> dict[str, Any] | None:
        for r in self.repos:
            if str(r.get("id", "")) == str(repo_id):
                return r
        return None

    def links_for_repo(self, repo_id: str) -> list[dict[str, Any]]:
        return [x for x in self.links if str(x.get("repo_id", "")) == str(repo_id)]

    def prefixes(self) -> list[str]:
        """All configured path prefixes (``""`` = whole workspace root)."""
        out = [str(x.get("path_prefix", "") or "").strip().strip("/")
               for x in self.links]
        return out or [""]

    def owner_of(self, relpath: str) -> dict[str, Any] | None:
        """Longest-prefix match of ``relpath`` to a link's repo (None if unset)."""
        rel = str(relpath).replace("\\", "/").strip("/")
        best: dict[str, Any] | None = None
        best_len = -1
        for link in self.links:
            prefix = str(link.get("path_prefix", "") or "").strip().strip("/")
            if not prefix:
                match = True
            else:
                match = rel == prefix or rel.startswith(prefix + "/")
            if match and len(prefix) > best_len:
                best = link
                best_len = len(prefix)
        if best is None:
            return None
        return self.repo(str(best.get("repo_id", "")))

    def to_dict(self) -> dict[str, Any]:
        return {"repos": self.repos, "links": self.links,
                "count": len(self.repos), "link_count": len(self.links)}


# ---------------------------------------------------------------------------
# Local import index (fallback when intel2 is unavailable)
# ---------------------------------------------------------------------------

def _ast_imports(source: str) -> set[str]:
    mods: set[str] = set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module.split(".")[0])
                mods.add(node.module.split(".")[-1])
    return mods


def _py_files(root: Path) -> list[str]:
    out: list[str] = []
    if not root.is_dir():
        return out
    for fp in sorted(root.rglob("*.py")):
        if fp.is_symlink() or not fp.is_file():
            continue
        if any(p in ("__pycache__", ".pytest_cache", ".venv", "venv",
                     "node_modules", ".git", ".genesis") for p in fp.parts):
            continue
        out.append(fp.relative_to(root).as_posix())
    return out


def _index_files(root: Path) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Return (forward_deps, stems) over python files under ``root``."""
    files = _py_files(root)
    stems: dict[str, str] = {}
    for rel in files:
        stems.setdefault(Path(rel).stem, rel)
    fwd: dict[str, set[str]] = {}
    for rel in files:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        deps = {stems[m] for m in _ast_imports(text)
                if m in stems and stems[m] != rel}
        fwd[rel] = deps
    return fwd, stems


# ---------------------------------------------------------------------------
# RepositoryGraph
# ---------------------------------------------------------------------------

class RepositoryGraph:
    """Import edges aggregated across link ``path_prefix``es.

    ``nodes`` are prefixes; ``edges`` map ``prefix -> [prefix]`` meaning "code
    under A imports code owned by B". ``file_edges`` keeps the underlying
    file-level pairs for evidence.
    """

    def __init__(self, nodes: list[str], edges: dict[str, list[str]],
                 file_edges: list[list[str]] | None = None,
                 files_by_prefix: dict[str, list[str]] | None = None) -> None:
        self.nodes = list(nodes)
        self.edges = {k: sorted(v) for k, v in edges.items()}
        self.file_edges = [list(e) for e in (file_edges or [])]
        self.files_by_prefix = {k: list(v) for k, v in (files_by_prefix or {}).items()}

    @classmethod
    def build(cls, root: str | Path, repo_set: RepositorySet) -> "RepositoryGraph":
        base = Path(root)
        prefixes = repo_set.prefixes()

        def owner_prefix(rel: str) -> str:
            best = ""
            for p in prefixes:
                if not p or rel == p or rel.startswith(p + "/"):
                    if len(p) > len(best):
                        best = p
            return best

        fwd, _stems = _index_files(base)
        edges: dict[str, set[str]] = {p: set() for p in prefixes}
        files_by_prefix: dict[str, list[str]] = {p: [] for p in prefixes}
        for rel in fwd:
            files_by_prefix.setdefault(owner_prefix(rel), []).append(rel)
        file_edges: list[list[str]] = []
        for src, deps in fwd.items():
            for dst in deps:
                file_edges.append([src, dst])
                a, b = owner_prefix(src), owner_prefix(dst)
                if a != b:
                    edges.setdefault(a, set()).add(b)
        return cls(prefixes, {k: sorted(v) for k, v in edges.items()},
                   file_edges, files_by_prefix)

    def dependents_of(self, prefix: str) -> list[str]:
        """Transitive prefixes that (in)directly depend on ``prefix``."""
        rev: dict[str, set[str]] = {n: set() for n in self.nodes}
        for src, dsts in self.edges.items():
            for d in dsts:
                rev.setdefault(d, set()).add(src)
        seen = {prefix}
        stack = [prefix]
        out: set[str] = set()
        while stack:
            cur = stack.pop()
            for dep in rev.get(cur, set()):
                if dep not in seen:
                    seen.add(dep)
                    out.add(dep)
                    stack.append(dep)
        return sorted(out)

    def to_dict(self) -> dict[str, Any]:
        return {"nodes": self.nodes, "edges": self.edges,
                "file_edges": self.file_edges[:500],
                "files_by_prefix": {k: v[:200] for k, v in self.files_by_prefix.items()}}


# ---------------------------------------------------------------------------
# CrossRepoChangePlan
# ---------------------------------------------------------------------------

def _defined_symbols(source: str) -> list[dict[str, Any]]:
    syms: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return syms
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            syms.append({"name": node.name, "line": node.lineno, "kind": "function"})
        elif isinstance(node, ast.ClassDef):
            syms.append({"name": node.name, "line": node.lineno, "kind": "class"})
    return syms


class CrossRepoChangePlan:
    """Change in repo A -> impacted repos via contract/import analysis."""

    def __init__(self, repo_set: RepositorySet, graph: RepositoryGraph,
                 root: str | Path) -> None:
        self.repo_set = repo_set
        self.graph = graph
        self.root = Path(root)

    def _affected_tests(self, changed: list[str],
                        reached: set[str]) -> list[str]:
        tests: set[str] = set()
        try:
            if _impact is not None:
                analyzer = _impact.TestImpactAnalyzer(str(self.root))
                for rel in changed:
                    try:
                        res = analyzer.analyze(rel)
                        tests.update(res.get("affected_tests", []))
                    except Exception:
                        continue
                if tests:
                    return sorted(tests)
        except Exception:
            pass
        # Convention fallback: test files sharing a stem + reached test files.
        all_files = _py_files(self.root)

        def _is_test(r: str) -> bool:
            n = Path(r).name
            return n.startswith("test_") or Path(r).stem.endswith("_test")

        for rel in list(changed) + sorted(reached):
            stem = Path(rel).stem
            for cand in all_files:
                if _is_test(cand) and stem in Path(cand).stem:
                    tests.add(cand)
        tests.update(r for r in reached if _is_test(r))
        return sorted(tests)

    def plan(self, changed_repo_id: str,
             changed_files: list[str]) -> dict[str, Any]:
        """Plan the blast radius of changing files in one repo."""
        changed = [str(f).replace("\\", "/").strip("/") for f in changed_files if str(f).strip()]
        # File-level reverse reachability across the whole root.
        fwd, _ = _index_files(self.root)
        rev: dict[str, set[str]] = {k: set() for k in fwd}
        for src, deps in fwd.items():
            for d in deps:
                rev.setdefault(d, set()).add(src)
        reached: set[str] = set()
        stack = [c for c in changed if c in rev]
        seen = set(stack)
        while stack:
            cur = stack.pop()
            for dep in rev.get(cur, set()):
                if dep not in seen:
                    seen.add(dep)
                    reached.add(dep)
                    stack.append(dep)

        # Contract notes: shared symbols (defs in changed files, callers elsewhere).
        contracts: list[dict[str, Any]] = []
        try:
            index = _intel2.index_workspace(str(self.root)) if _intel2 else None
        except Exception:
            index = None
        callers = (index.get("callers", {}) if isinstance(index, dict) else {})
        for rel in changed:
            try:
                text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            for sym in _defined_symbols(text):
                hits = [c for c in callers.get(sym["name"], [])
                        if not str(c).startswith(rel + ":")]
                if hits:
                    contracts.append({"symbol": sym["name"], "defined_in": rel,
                                      "external_callers": sorted(hits)[:20]})

        impacted: list[dict[str, Any]] = []
        by_repo: dict[str, dict[str, Any]] = {}
        for rel in sorted(reached):
            owner = self.repo_set.owner_of(rel)
            if owner is None or str(owner.get("id", "")) == str(changed_repo_id):
                continue
            rid = str(owner.get("id", ""))
            entry = by_repo.setdefault(rid, {"repo_id": rid, "repo": owner,
                                             "via_files": [], "via_contracts": []})
            entry["via_files"].append(rel)
        for entry in by_repo.values():
            entry["via_files"] = sorted(entry["via_files"])
            entry["via_contracts"] = [c for c in contracts
                                      if any(v.startswith(tuple(
                                          str(x.get("path_prefix", "") or "")
                                          for x in self.repo_set.links_for_repo(entry["repo_id"])))
                                          for v in [c["defined_in"]] + c["external_callers"])]
            impacted.append(entry)
        impacted.sort(key=lambda e: e["repo_id"])
        tests = self._affected_tests(changed, reached)
        return {"changed_repo": str(changed_repo_id), "changed_files": changed,
                "impacted": impacted,
                "impacted_repos": [e["repo_id"] for e in impacted],
                "contracts": contracts, "affected_tests": tests,
                "graph": self.graph.to_dict()}


# ---------------------------------------------------------------------------
# Layout detection
# ---------------------------------------------------------------------------

_WS_FILES = ("pnpm-workspace.yaml", "pnpm-workspace.yml", "lerna.json",
             "nx.json", "turbo.json", "go.work")
_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg", "package.json",
              "go.mod", "Cargo.toml", "pom.xml", "build.gradle",
              "composer.json", "Gemfile")
_SKIP = {".git", "__pycache__", ".pytest_cache", ".venv", "venv",
         "node_modules", ".genesis", ".hg", ".svn"}


def _child_dirs(root: Path) -> list[Path]:
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return []
    return [e for e in entries
            if e.is_dir() and not e.is_symlink() and e.name not in _SKIP
            and not e.name.startswith(".")]


def _is_repo_like(d: Path) -> bool:
    if (d / ".git").is_dir():
        return True
    try:
        names = {e.name for e in d.iterdir() if not e.is_symlink()}
    except OSError:
        return False
    return bool(names & set(_MANIFESTS))


def _workspace_markers(root: Path) -> list[str]:
    found = [f for f in _WS_FILES if (root / f).is_file()]
    pkg = root / "package.json"
    if pkg.is_file():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and data.get("workspaces"):
                found.append("package.json:workspaces")
        except (ValueError, OSError):
            pass
    cargo = root / "Cargo.toml"
    if cargo.is_file():
        try:
            if "[workspace]" in cargo.read_text(encoding="utf-8", errors="replace"):
                found.append("Cargo:workspace")
        except OSError:
            pass
    for d in ("services", "packages", "apps"):
        sub = root / d
        if sub.is_dir() and len(_child_dirs(sub)) >= 2:
            found.append(f"{d}/:{{multi}}")
    return sorted(found)


def _top_groups(root: Path) -> list[str]:
    """Service-like group dirs: services/*/ members, else repo-like children,
    else top-level python packages."""
    for container in ("services", "packages", "apps"):
        sub = root / container
        if sub.is_dir():
            members = [f"{container}/{c.name}" for c in _child_dirs(sub)]
            if len(members) >= 2:
                return members
    children = _child_dirs(root)
    repo_kids = [c.name for c in children if _is_repo_like(c)]
    if len(repo_kids) >= 2:
        return repo_kids
    py_pkgs = [c.name for c in children
               if (c / "__init__.py").is_file()
               or (c.suffix != "" and False)]
    if len(py_pkgs) >= 2:
        return py_pkgs
    return []


def _groups_share_imports(root: Path, groups: list[str]) -> bool:
    if len(groups) < 2:
        return False
    owned: dict[str, str] = {}  # top module name -> group
    for g in groups:
        gdir = root / g
        if not gdir.is_dir():
            continue
        try:
            for entry in gdir.iterdir():
                if entry.is_symlink():
                    continue
                if entry.is_dir() and (entry / "__init__.py").is_file():
                    owned.setdefault(entry.name, g)
                elif entry.is_file() and entry.suffix == ".py":
                    owned.setdefault(entry.stem, g)
        except OSError:
            continue
    if not owned:
        return False
    for g in groups:
        gdir = root / g
        if not gdir.is_dir():
            continue
        for fp in sorted(gdir.rglob("*.py")):
            if fp.is_symlink() or "__pycache__" in fp.parts:
                continue
            try:
                text = fp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for mod in _ast_imports(text):
                if mod in owned and owned[mod] != g:
                    return True
    return False


def describe_layout(root: str | Path) -> dict[str, Any]:
    """Explain the layout signals found under ``root``."""
    base = Path(root)
    markers = _workspace_markers(base)
    children = _child_dirs(base)
    git_children = sorted(c.name for c in children if (c / ".git").is_dir())
    repo_children = sorted(c.name for c in children if _is_repo_like(c))
    groups = _top_groups(base)
    shared = _groups_share_imports(base, groups)
    multi = len(groups) >= 2

    if len(git_children) >= 2:
        layout = "hybrid" if (shared or markers) else "polyrepo"
    elif len(repo_children) >= 2 and not markers and not shared:
        layout = "polyrepo"
    elif markers or (multi and shared) or (markers and multi):
        layout = "monorepo"
    elif multi or shared:
        layout = "monorepo"
    elif _is_repo_like(base):
        layout = "polyrepo"
    else:
        layout = "polyrepo"
    return {"root": str(base), "layout": layout, "markers": markers,
            "groups": groups, "git_children": git_children,
            "repo_children": repo_children, "shared_imports": shared}


def detect_layout(root: str | Path) -> str:
    """Return ``monorepo`` | ``polyrepo`` | ``hybrid`` for ``root``."""
    return str(describe_layout(root)["layout"])
