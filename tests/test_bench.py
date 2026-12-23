import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "bench"))
import ask
import make_questions
import score


def test_wilson_matches_known_values():
    assert score.wilson(8, 10) == pytest.approx((0.490, 0.943), abs=0.001)


def test_paired_p():
    assert score.paired_p(0, 0) == 1.0
    assert score.paired_p(0, 6) == pytest.approx(2 / 64)


def test_unreadable_answers_count_as_wrong():
    q = {"answer": "bd"}
    assert score.grade(q, {"raw": json.dumps({"failing": ["d", "b"], "confidence": 90})}) == (True, 90)
    assert score.grade(q, {"raw": json.dumps({"failing": ["b"], "confidence": 90})}) == (False, 90)
    assert score.grade({"answer": ""}, {"raw": json.dumps({"failing": [], "confidence": 5})}) == (True, 5)
    assert score.grade(q, {"raw": "b, I think"}) == (False, None)


def test_trimmed_tests_keep_helpers_and_drop_other_tests(tmp_path):
    (tmp_path / "test_x.py").write_text(
        "import a\n\ndef helper(): return 1\n\ndef test_one(): assert 1\n\n"
        "class T:\n    def setUp(self): pass\n    def test_two(self): assert 2\n    def test_three(self): assert 3\n")
    text = make_questions.trimmed_tests(tmp_path, ["test_x.py::T::test_two[p]"])
    assert "helper" in text and "setUp" in text and "test_two" in text
    assert "test_one" not in text and "test_three" not in text


def test_prompt_marks_the_changed_line_in_place():
    q = {"path": "x.py", "function": "f", "line": 2, "before": "  a", "after": "  b",
         "source": "  a\n  a\n  a", "options": list("12345678"), "tests": "", "context": ""}
    assert "  a\n-  a\n+  b\n  a" in ask.prompt(q, "full")
    assert "+  b" not in ask.prompt(q, "no-change")
    assert "not shown" in ask.prompt(q, "file-only") and "not shown" not in ask.prompt(q, "full")


def test_functions_at_returns_only_called_functions(tmp_path):
    (tmp_path / "m.py").write_text("def a():\n    return 1\n\n@dec\ndef b():\n    return 2\n")
    text = make_questions.functions_at(tmp_path, {("m.py", 4)})
    assert "@dec" in text and "return 2" in text and "return 1" not in text


def test_compare_uses_only_shared_questions():
    full = {"q1": (True, 99), "q2": (True, 90), "q3": (False, 100), "q4": (True, 100)}
    part = {"q1": (False, 95), "q2": (True, 90), "q3": (False, None), "q5": (True, 100)}
    got = score.compare(full, part, {"q1", "q2", "q3", "q4", "q5"})
    assert (got["questions"], got["full_right"], got["file_only_right"]) == (3, 2, 1)
    assert (got["only_full"], got["only_file_only"], got["confidence_change"]) == (1, 0, -2)
