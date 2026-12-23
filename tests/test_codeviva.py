import json
import os
import subprocess
import sys

import pytest

from codeviva import cli, quiz
from codeviva.mutate import apply, find_mutants
from codeviva.runner import Sandbox

PYTEST = f"{sys.executable} -m pytest"

SHOP = '''\
def price(total, member, coupon):
    if total >= 100:
        total = total - 10
    if member and total > 0:
        total = total - 5
    if not coupon:
        return total
    return total - 1


def countdown(n):
    steps = 0
    while n > 0:
        n -= 1
        steps += 1
    return steps
'''

TESTS = '''\
from shop import countdown, price

def test_big_order(): assert price(100, False, False) == 90
def test_small_order(): assert price(50, False, False) == 50
def test_member(): assert price(50, True, False) == 45
def test_free_member(): assert price(0, True, False) == 0
def test_coupon(): assert price(50, False, True) == 49

class TestCountdown:
    def test_three(self): assert countdown(3) == 3
'''


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP)
    (root / "test_shop.py").write_text(TESTS)
    return root


def changes(source, **kwargs):
    lines = source.split("\n")
    return {apply(source, m).split("\n")[m.line - 1].strip()
            for m in find_mutants("x.py", source, **kwargs)} - {x.strip() for x in lines}


def test_each_rule_makes_the_expected_change():
    src = ("def f(a, b):\n    if a < b and not a:\n        return True\n"
           "    for i in a:\n        continue\n    g(1)\n")
    assert changes(src) == {
        "if a <= b and not a:", "if a < b or not a:", "if a < b and (a):",
        "return None", "return False", "pass", "g(2)",
    }


def test_edit_lands_in_the_right_place_after_non_ascii_text():
    src = 'def f(a):\n    return "₹é" if a == 1 else 0\n'
    assert 'return "₹é" if a != 1 else 0' in changes(src)


def test_only_lines_limits_the_mutants():
    assert {m.line for m in find_mutants("x.py", SHOP, {2})} == {2}


def test_module_level_code_is_left_alone():
    assert find_mutants("x.py", "LIMIT = 3\n") == []


def test_parse_diff_reads_added_lines_only():
    diff = ("--- a/m.py\n+++ b/m.py\n@@ -1 +1,2 @@\n@@ -9,2 +10,0 @@\n@@ -20 +19 @@\n"
            "--- a/gone.py\n+++ /dev/null\n@@ -1,3 +0,0 @@\n")
    assert cli.parse_diff(diff) == {"m.py": {1, 2, 19}}


def test_infinite_loop_is_stopped(repo):
    with Sandbox(repo, PYTEST, timeout=3) as box:
        result = box.run_with("shop.py", SHOP.replace("n -= 1", "pass"))
        assert result.status == "timeout"
        assert box.run().status == "ok"


def test_ctrl_c_stops_the_tests(repo, monkeypatch):
    started = []
    real_wait = subprocess.Popen.wait

    def wait(self, timeout=None):
        if self not in started:
            started.append(self)
            raise KeyboardInterrupt
        return real_wait(self, timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    with Sandbox(repo, PYTEST) as box, pytest.raises(KeyboardInterrupt):
        box.run_with("shop.py", SHOP.replace("n -= 1", "pass"))
    with pytest.raises(ProcessLookupError):
        os.kill(started[0].pid, 0)


def test_broken_import_is_not_counted_as_a_caught_mutant(repo):
    with Sandbox(repo, PYTEST) as box:
        assert box.run_with("shop.py", "raise RuntimeError\n").status == "broken"


def test_break_function_only_breaks_that_function():
    broken = quiz.break_function(SHOP, 11)
    assert broken.split("\n")[10:12] == ["def countdown(n):", "    raise RuntimeError('codeviva')"]
    assert quiz.break_function("def f(): return 1\n", 1) is None


def test_quiz_end_to_end(repo):
    built = quiz.build(repo, {"shop.py": {2, 4, 6}}, PYTEST, questions=2, log=lambda *_: None)
    assert built["questions"]
    for q in built["questions"]:
        assert len(set(q["options"])) == 4
        assert q["before"] != q["after"]
        # countdown's test never runs price(), so it must not be offered.
        assert not any("test_three" in option for option in q["options"])
    assert quiz.verify(built, repo, log=lambda *_: None) == 0
    # The author's files must be untouched.
    assert (repo / "shop.py").read_text() == SHOP
    assert sorted(p.name for p in repo.iterdir()) == ["shop.py", "test_shop.py"]

    # A wrong key must be noticed, otherwise "verified" means nothing.
    built["questions"][0]["answer"] = (built["questions"][0]["answer"] + 1) % 4
    assert quiz.verify(built, repo, log=lambda *_: None) == 1


def test_file_the_tests_never_load_is_skipped(repo):
    (repo / "unused.py").write_text("def f(a):\n    return a == 1\n")
    built = quiz.build(repo, {"unused.py": None}, PYTEST, log=lambda *_: None)
    assert built["questions"] == [] and built["counts"]["found"] == 0


def test_verify_works_when_the_quiz_used_one_test_file(repo):
    built = quiz.build(repo, {"shop.py": {4}}, PYTEST, tests=["test_shop.py"], questions=1,
                       log=lambda *_: None)
    assert built["questions"]
    assert quiz.verify(built, repo, log=lambda *_: None) == 0


def test_since_uses_git_changes(repo):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run([*git, *command], cwd=repo, check=True)
    (repo / "shop.py").write_text(SHOP.replace(">= 100", ">= 200"))
    assert cli.changed_lines(repo, "HEAD") == {"shop.py": {2}}


def test_commit_finds_its_lines_after_later_edits_move_them(repo):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    versions = [SHOP, SHOP.replace(">= 100", ">= 200"), "# a new first line\n" + SHOP.replace(">= 100", ">= 200")]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    for text in versions:
        (repo / "shop.py").write_text(text)
        subprocess.run([*git, "add", "."], cwd=repo, check=True)
        subprocess.run([*git, "commit", "-qm", "x"], cwd=repo, check=True)
    assert cli.commit_lines(repo, "HEAD~1") == {"shop.py": {3}}


def test_take_scores_and_saves(repo, tmp_path, monkeypatch, capsys):
    question = {
        "path": "shop.py", "line": 2, "function": "price", "kind": "comparison",
        "func_start": 1, "func_end": 8, "before": "    if total >= 100:",
        "after": "    if total > 100:", "options": ["t1", "t2", "t3", "t4"], "answer": 1,
        "failure": "assert 100 == 90", "also_failed": 0,
    }
    file = tmp_path / "q.json"
    file.write_text(json.dumps({"repo": str(repo), "questions": [question, question]}))
    replies = iter(["b", "boundary", "x", "a", ""])
    monkeypatch.setattr("builtins.input", lambda *_: next(replies))
    monkeypatch.setattr("os.nice", lambda *_: 0)
    assert cli.main(["take", str(file)]) == 0
    assert "Score: 1 / 2" in capsys.readouterr().out
    saved = json.loads((tmp_path / "q.answers.json").read_text())
    assert saved[0]["score"] == 1 and saved[0]["answers"][0]["why"] == "boundary"
