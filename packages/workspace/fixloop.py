"""Evidence-first autonomous repair loop (stdlib only).

:class:`FixLoop` repeatedly runs a failing command, classifies the output,
generates a patch with small strategy functions, applies it under size
guards, re-tests (targeted, then full regression), and runs a security scan
before accepting. Every decision carries an evidence bundle
(command/stderr/files/patch/validation). Gives up with ``BLOCKED`` plus a
diagnosis after ``max_attempts`` (or when no strategy can produce a patch).
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

_MUTATIONS: list[tuple[str, str]] = [
    (r"\+ 1\b", ""),   # off-by-one: `return s + 1` -> `return s`
    (r"- 1\b", ""),    # off-by-one the other way
    (r"<=", "<"),      # fence-post comparisons
    (r">=", ">"),
]

_MAX_VARIANTS = 16


def _resolve(workspace: Any, context: dict[str, Any]) -> tuple[Any, str]:
    if hasattr(workspace, "run") and hasattr(workspace, "source_dir"):
        pid = str(context.get("project_id") or getattr(workspace, "project_id", "") or "")
        if not pid:
            raise ValueError("FixLoop.repair needs context['project_id']")
        return workspace, pid
    raise ValueError("workspace must be a WorkspaceManager (pass project_id in context)")


def _rel_py_files(src: Path) -> list[str]:
    out = []
    for fp in sorted(src.rglob("*.py")):
        if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts:
            continue
        out.append(fp.relative_to(src).as_posix())
    return out


def _test_files(src: Path) -> list[str]:
    return [r for r in _rel_py_files(src)
            if Path(r).name.startswith("test_") or Path(r).stem.endswith("_test")]


def _failing_test_files(output: str, known: list[str]) -> list[str]:
    found: list[str] = []
    for m in re.finditer(r"FAILED\s+([^\s:]+::[^\s]+)", output):
        f = m.group(1).split("::")[0].strip()
        if f in known and f not in found:
            found.append(f)
    for m in re.finditer(r"_{2,}\s+(test_\w+)\s+_{2,}", output):
        name = m.group(1) + ".py"
        for k in known:
            if k.endswith(name) and k not in found:
                found.append(k)
    return found or list(known)


def _imports_of_test(src: Path, test_rel: str) -> set[str]:
    try:
        text = (src / test_rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    mods: set[str] = set()
    for m in re.finditer(r"^\s*from\s+([\w.]+)\s+import\s+", text, re.MULTILINE):
        mods.add(m.group(1).split(".")[0])
        mods.add(m.group(1).split(".")[-1])
    for m in re.finditer(r"^\s*import\s+([\w.,\s]+)", text, re.MULTILINE):
        for part in m.group(1).split(","):
            mods.add(part.strip().split(".")[0])
    return mods


def _syntax_strategy(manager: Any, pid: str) -> tuple[str | None, str]:
    """Locate a SyntaxError via py_compile; fix the trivial ':' case."""
    from packages.workspace.patch import make_patch
    src = Path(manager.source_dir(pid))
    broken: tuple[str, int, str] | None = None
    for rel in _rel_py_files(src):
        res = manager.run(pid, [sys.executable, "-m", "py_compile", rel], timeout=30)
        if res["returncode"] != 0:
            m = re.search(r'File "([^"]+)", line (\d+)', res["stderr"])
            if m:
                broken = (rel, int(m.group(2)), res["stderr"])
                break
    if broken is None:
        return None, "no syntax error located via py_compile"
    rel, lineno, err = broken
    text = manager.read(pid, rel)
    lines = text.splitlines()
    if not (1 <= lineno <= len(lines)):
        return None, f"syntax error line {lineno} out of range in {rel}"
    if "expected ':'" in err:
        fixed = lines[lineno - 1].rstrip() + ":"
        new_lines = list(lines)
        new_lines[lineno - 1] = fixed
        new_text = "\n".join(new_lines) + ("\n" if text.endswith("\n") else "")
        manager.write_file(pid, rel, new_text)
        check = manager.run(pid, [sys.executable, "-m", "py_compile", rel], timeout=30)
        if check["returncode"] == 0:
            return make_patch(text, new_text, rel)["diff"], f"added missing ':' in {rel}:{lineno}"
        manager.write_file(pid, rel, text)
        return None, f"colon fix did not compile in {rel}:{lineno}"
    return None, f"no automatic fix for syntax error in {rel}:{lineno}"


def _test_strategy(manager: Any, pid: str, failing_cmd: Any,
                   output: str, budget_s: int) -> tuple[str | None, str]:
    """Minimize (re-run the failing test file) then try single-line mutations."""
    from packages.workspace.patch import make_patch
    src = Path(manager.source_dir(pid))
    tests = _test_files(src)
    if not tests:
        return None, "no test files found for test strategy"
    targets = _failing_test_files(output, tests)
    targeted = [sys.executable, "-m", "pytest", "-q"] + targets[:2]
    candidates = [r for r in _rel_py_files(src) if r not in tests]
    preferred: list[str] = []
    rest: list[str] = []
    wanted: set[str] = set()
    for t in targets:
        wanted |= _imports_of_test(src, t)
    for r in candidates:
        stem = Path(r).stem
        (preferred if stem in wanted else rest).append(r)
    ordered = preferred + rest
    tried = 0
    for rel in ordered:
        orig = manager.read(pid, rel)
        lines = orig.splitlines()
        for idx, line in enumerate(lines):
            for pat, repl in _MUTATIONS:
                if not re.search(pat, line):
                    continue
                tried += 1
                if tried > _MAX_VARIANTS:
                    return None, f"mutation budget exhausted ({_MAX_VARIANTS} variants)"
                variant = list(lines)
                variant[idx] = re.sub(pat, repl, line, count=1)
                new_text = "\n".join(variant) + ("\n" if orig.endswith("\n") else "")
                manager.write_file(pid, rel, new_text)
                check = manager.run(pid, targeted, timeout=min(60, max(10, budget_s // 3)))
                if check["returncode"] == 0:
                    diff = make_patch(orig, new_text, rel)["diff"]
                    manager.write_file(pid, rel, orig)  # let apply_patch own the mutation
                    return diff, f"mutation fixed {rel}:{idx + 1} ({pat!r} -> {repl!r})"
                manager.write_file(pid, rel, orig)
    return None, "no single-line mutation repaired the failing tests"


def _dependency_note(stderr: str) -> str | None:
    m = re.search(r"No module named '([^']+)'", stderr)
    if m:
        return (f"missing dependency '{m.group(1)}': pin it in requirements "
                f"(no code patch attempted)")
    if "ImportError" in stderr:
        return "unresolvable import: pin/add the dependency (no code patch attempted)"
    return None


def _security_scan(manager: Any, pid: str) -> dict[str, Any]:
    try:
        try:
            from packages.security import scanner as _sec
        except ImportError:
            from security import scanner as _sec  # type: ignore
        root = str(manager.source_dir(pid))
        findings = list(_sec.scan_source(root)) + list(_sec.secret_scan(root))
        crit = sum(1 for f in findings if f.get("severity") == "critical")
        return {"findings": len(findings), "critical": crit,
                "items": findings[:20]}
    except Exception as exc:
        return {"findings": 0, "critical": 0, "items": [],
                "note": f"scanner unavailable: {exc}"[:200]}


class FixLoop:
    """Bounded repair loop. ``repair`` returns fixed/BLOCKED + evidence."""

    def __init__(self, max_attempts: int = 5, timeout_s: int = 30) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.timeout_s = max(5, int(timeout_s))

    def repair(self, workspace: Any, failing_cmd: list[str] | str,
               context: dict[str, Any] | None = None,
               budget_s: int = 120) -> dict[str, Any]:
        ctx = dict(context or {})
        manager, pid = _resolve(workspace, ctx)
        from packages.workspace.classify import build_evidence, classify_error
        from packages.workspace.patch import apply_patch

        phase = str(ctx.get("phase") or "test")
        task = str(ctx.get("task") or "repair")
        agent = str(ctx.get("agent") or "backend-agent")
        regression_cmd = ctx.get("regression_cmd") or failing_cmd
        cmd_list = list(failing_cmd) if isinstance(failing_cmd, (list, tuple)) else str(failing_cmd)

        started = time.monotonic()
        steps: list[dict[str, Any]] = []
        patches: list[str] = []
        last_err, last_code = "", 1
        last_cls = {"category": "UNKNOWN", "agent": "backend-agent", "phase": phase}
        validation: dict[str, Any] = {}

        def remaining() -> float:
            return float(budget_s) - (time.monotonic() - started)

        for attempt in range(1, self.max_attempts + 1):
            if remaining() < 5:
                diagnosis = f"repair budget exhausted ({budget_s}s)"
                return self._blocked(steps, patches, last_err, last_code, last_cls,
                                     cmd_list, phase, validation, attempt - 1, diagnosis)
            res = manager.run(pid, cmd_list,
                              timeout=min(self.timeout_s, max(5, int(remaining()))))
            out = (res.get("stdout") or "") + "\n" + (res.get("stderr") or "")
            step: dict[str, Any] = {"attempt": attempt, "returncode": res.get("returncode"),
                                    "timed_out": res.get("timed_out"),
                                    "stdout": (res.get("stdout") or "")[-2000:],
                                    "stderr": (res.get("stderr") or "")[-4000:]}
            steps.append(step)
            rc = res.get("returncode")
            rc = 1 if rc is None else int(rc)
            if rc == 0:
                # Targeted retest passed -> full regression -> security scan -> accept.
                if list(regression_cmd) != list(cmd_list):
                    if remaining() < 5:
                        diagnosis = f"repair budget exhausted ({budget_s}s) before regression"
                        return self._blocked(steps, patches, last_err, last_code, last_cls,
                                             cmd_list, phase, validation, attempt, diagnosis)
                    reg = manager.run(pid, list(regression_cmd),
                                      timeout=min(self.timeout_s, max(5, int(remaining()))))
                else:
                    reg = res
                validation = {"target_passed": True,
                              "regression_returncode": reg.get("returncode"),
                              "regression_tail": ((reg.get("stdout") or "") +
                                                  (reg.get("stderr") or ""))[-2000:]}
                reg_code = reg.get("returncode")
                reg_code = 1 if reg_code is None else int(reg_code)
                if reg_code != 0:
                    last_err = str(reg.get("stderr") or "")
                    last_code = reg_code
                    last_cls = classify_error(last_err, last_code, phase)
                    step["regression_failed"] = True
                    continue
                scan = _security_scan(manager, pid)
                validation["security"] = {"findings": scan["findings"],
                                          "critical": scan["critical"]}
                evidence = build_evidence(cmd_list, last_err, last_code, phase,
                                          files=self._changed(manager, pid),
                                          patch=patches[-1] if patches else "",
                                          validation=validation)
                evidence["attempts_log"] = steps
                evidence["patches"] = patches
                evidence["security_items"] = scan["items"][:10]
                return {"fixed": True, "status": "fixed", "attempts": attempt,
                        "evidence": evidence}
            # Failure -> classify (on combined output: pytest reports to stdout) -> strategy patch.
            last_err = out
            last_code = rc
            last_cls = classify_error(last_err, last_code, phase)
            step["classification"] = last_cls
            patch_text, note = self._generate(manager, pid, cmd_list, out,
                                              last_err, last_cls, remaining())
            step["strategy_note"] = note
            if not patch_text:
                return self._blocked(steps, patches, last_err, last_code, last_cls,
                                     cmd_list, phase, validation, attempt, note)
            ap = apply_patch(manager, patch_text, agent=agent, task=task,
                             reason=f"attempt {attempt}: {note}"[:500], project_id=pid)
            if ap.get("approval_required"):
                return self._blocked(steps, patches, last_err, last_code, last_cls,
                                     cmd_list, phase, validation, attempt,
                                     f"patch needs approval: {ap.get('error')}",
                                     needs_approval=True)
            if not ap.get("ok"):
                return self._blocked(steps, patches, last_err, last_code, last_cls,
                                     cmd_list, phase, validation, attempt,
                                     f"patch apply failed: {ap.get('error')}")
            patches.append(patch_text)
            step["patch_applied"] = ap.get("files")

        diagnosis = f"max attempts exhausted ({self.max_attempts}); last: {last_cls['category']}"
        return self._blocked(steps, patches, last_err, last_code, last_cls,
                             cmd_list, phase, validation, self.max_attempts, diagnosis)

    def _generate(self, manager: Any, pid: str, failing_cmd: Any, output: str,
                  stderr: str, cls: dict[str, str], budget_left: float) -> tuple[str | None, str]:
        if cls["category"] == "SYNTAX" or "SyntaxError" in stderr:
            patch, note = _syntax_strategy(manager, pid)
            if patch:
                return patch, "syntax: " + note
            syntax_note = note
        else:
            syntax_note = ""
        if cls["category"] in ("TEST", "RUNTIME", "TYPE", "UNKNOWN", "SYNTAX") or \
                _test_files(Path(manager.source_dir(pid))):
            patch, note = _test_strategy(manager, pid, failing_cmd, output, int(budget_left))
            if patch:
                return patch, "test: " + note
            test_note = note
        else:
            test_note = ""
        dep = _dependency_note(stderr)
        if dep:
            return None, "dependency: " + dep
        parts = [p for p in [syntax_note, test_note] if p]
        return None, "; ".join(parts) or f"no strategy for {cls['category']}"

    @staticmethod
    def _changed(manager: Any, pid: str) -> list[str]:
        try:
            return list(manager.diff(pid).get("files_changed", []))
        except Exception:
            return []

    @staticmethod
    def _blocked(steps: list[dict[str, Any]], patches: list[str], stderr: str,
                 code: int, cls: dict[str, str], cmd: Any, phase: str,
                 validation: dict[str, Any], attempts: int, diagnosis: str,
                 needs_approval: bool = False) -> dict[str, Any]:
        from packages.workspace.classify import build_evidence
        evidence = build_evidence(cmd, stderr, code, phase,
                                  patch=patches[-1] if patches else "",
                                  validation=validation)
        evidence["attempts_log"] = steps
        evidence["patches"] = patches
        out: dict[str, Any] = {"fixed": False, "status": "BLOCKED",
                               "attempts": attempts, "evidence": evidence,
                               "diagnosis": diagnosis}
        if needs_approval:
            out["needs_approval"] = True
        return out
