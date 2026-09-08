"""Debt-detector precision: no self-matches, no method-def false positives."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.prodops import debt as debtmod


def _run(src):
    out = debtmod.detect([{"path": "mod.py", "content": src}])
    return out["backlog"]


def test_detector_ignores_own_vocabulary():
    src = 'DETAIL = "debt marker (task tag)"\n'
    assert [b for b in _run(src) if b["kind"] == "arch"] == []


def test_real_task_tag_still_flagged():
    src = "# TODO: refactor this\nx = 1\n"
    hits = [b for b in _run(src) if b["kind"] == "arch"]
    assert len(hits) == 1


def test_method_definition_exec_not_flagged():
    src = "class T:\n    def exec(self, agent, cmd):\n        return self.exec(agent, cmd)\n"
    assert [b for b in _run(src) if b["kind"] == "secdebt"] == []


def test_bare_eval_still_flagged():
    src = "result = eval(user_input)\n"
    hits = [b for b in _run(src) if b["kind"] == "secdebt"]
    assert len(hits) == 1 and "dynamic" in hits[0]["detail"]


def test_comment_mention_not_flagged():
    src = "# Skip method definitions/calls (def exec(, self.exec()).\nimport os\n"
    assert [b for b in _run(src) if b["kind"] == "secdebt"] == []


def test_regex_definition_not_flagged():
    src = 'tag_re = re.compile(r"(?i)\\b(TODO|FIXME)\\b")\n'
    assert [b for b in _run(src) if b["kind"] == "arch"] == []


def test_slash_pair_vocabulary_not_flagged():
    src = '"""Rules: TODO/FIXME markers are low severity."""\n'
    assert [b for b in _run(src) if b["kind"] == "arch"] == []


def test_quoted_keyword_vocab_not_flagged():
    src = 'RULES = [{"rule": "todo-note", "severity": "low"}]\nKEYWORDS = ("hack", "todo")\n'
    assert [b for b in _run(src) if b["kind"] == "arch"] == []


def test_quoted_real_todo_without_vocab_context_flagged():
    src = 'msg = "TODO: fix the retry delay"\n'
    assert len([b for b in _run(src) if b["kind"] == "arch"]) == 1
