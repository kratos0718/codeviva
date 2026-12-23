"""Step 3: turn mutants and their test results into questions.

For each mutant we know, from running it, which tests fail and which pass.
The right answer is a test that failed. The wrong answers are tests that also
run the changed function, but still passed. That way no option can be ruled
out just because it is about some other part of the code.
"""

from __future__ import annotations

import ast
import random
from collections import Counter
from pathlib import Path

from .mutate import Mutant, apply, find_mutants
from .runner import Result, Sandbox

PER_FUNCTION = 2  # at most this many questions about one function


def build(repo: Path, targets: dict[str, set[int] | None], test_cmd: str, *,
          tests: list[str] | None = None,
          questions: int = 10, max_mutants: int = 40, seed: int = 0, log=print) -> dict:
    rng = random.Random(seed)
    sources = {path: (repo / path).read_bytes().decode("utf-8") for path in targets}
    counts: Counter = Counter()
    items: list[dict] = []

    with Sandbox(repo, test_cmd, tests) as box:
        baseline = box.run()
        if baseline.status != "ok" or not baseline.passed:
            raise SystemExit(f"The tests do not run on the unchanged code ({baseline.status}).")
        always_ok = baseline.passed
        box.timeout = max(20.0, baseline.seconds * 10)
        log(f"baseline: {len(always_ok)} tests pass in {baseline.seconds:.1f}s")

        mutants: list[Mutant] = []
        for path, lines in targets.items():
            # Break the file completely. If the tests do not notice, they are
            # not using our copy of it, and every answer would be wrong.
            canary = box.run_with(path, "raise RuntimeError('codeviva canary')\n")
            if canary.status == "ok" and canary.passed >= always_ok:
                log(f"skipping {path}: the tests never load it")
                continue
            mutants += find_mutants(path, sources[path], lines)
        counts["found"] = len(mutants)
        rng.shuffle(mutants)

        users: dict[tuple[str, int], set[str]] = {}  # function -> tests that run it
        unusable: dict[tuple[str, int], str] = {}    # why a function gets no questions
        asked: Counter = Counter()
        for mutant in mutants:
            if len(items) == questions or counts["tried"] == max_mutants:
                break
            function = (mutant.path, mutant.func_start)
            if asked[function] == PER_FUNCTION:
                continue
            if function not in users:
                broken = break_function(sources[mutant.path], mutant.func_start)
                noticed = box.run_with(mutant.path, broken) if broken else Result("ok")
                users[function] = set(noticed.failed) & always_ok
                unusable[function] = ("too few tests" if noticed.status == "ok"
                                      else f"function check {noticed.status}")
                log(f"  {mutant.path} {mutant.function}(): used by {len(users[function])} tests"
                    + ("" if noticed.status == "ok" else f" ({noticed.status} without it)"))
            if len(users[function]) < 4:
                counts[unusable[function]] += 1
                continue

            counts["tried"] += 1
            outcome, result = judge(box, mutant, sources[mutant.path], always_ok)
            counts[outcome] += 1
            log(f"  {mutant.path}:{mutant.line} {mutant.kind}: {outcome}")
            if outcome != "caught":
                continue
            failed = set(result.failed) & always_ok
            wrong = sorted(users[function] - failed)
            if len(wrong) < 3:
                counts["too few wrong options"] += 1
                continue
            right = rng.choice(sorted(failed))
            options = [right, *rng.sample(wrong, 3)]
            rng.shuffle(options)
            items.append(question(mutant, sources[mutant.path], options, right, result, len(failed)))
            asked[function] += 1

    counts["questions"] = len(items)
    return {"version": 1, "repo": str(repo), "test_cmd": test_cmd, "tests": tests or [], "seed": seed,
            "counts": dict(counts), "questions": items}


def break_function(source: str, func_start: int) -> str | None:
    """Make one function raise as soon as it is called, to see which tests use it."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == func_start:
            first = node.body[0]
            if first.lineno == node.lineno:
                return None  # everything is on one line, nowhere to insert
            lines = source.split("\n")
            lines.insert(first.lineno - 1, " " * first.col_offset + "raise RuntimeError('codeviva')")
            return "\n".join(lines)
    return None


def judge(box: Sandbox, mutant: Mutant, source: str, always_ok: set[str]) -> tuple[str, Result]:
    """Run one mutant and say what happened to it."""
    changed = apply(source, mutant)
    first = box.run_with(mutant.path, changed)
    if first.status != "ok":
        return first.status, first
    failed = set(first.failed) & always_ok
    if not failed:
        return "survived", first  # no test noticed: a gap in the tests
    second = box.run_with(mutant.path, changed)
    if second.status != "ok" or set(second.failed) & always_ok != failed:
        return "flaky", first
    return "caught", first


def question(mutant, source, options, right, result, failures) -> dict:
    return {
        "path": mutant.path, "line": mutant.line, "function": mutant.function,
        "kind": mutant.kind, "func_start": mutant.func_start, "func_end": mutant.func_end,
        "before": source.split("\n")[mutant.line - 1],
        "after": apply(source, mutant).split("\n")[mutant.line - 1],
        "options": options, "answer": options.index(right),
        "failure": result.failed[right], "also_failed": failures - 1,
    }


def verify(quiz: dict, repo: Path, log=print) -> int:
    """Re-check every answer from the saved file alone. Returns how many are wrong.

    Each option is run by itself, so this does not depend on test order or on
    anything remembered from when the quiz was built.
    """
    bad = 0
    with Sandbox(repo, quiz["test_cmd"]) as box:
        for number, q in enumerate(quiz["questions"], 1):
            lines = (repo / q["path"]).read_bytes().decode("utf-8").split("\n")
            if lines[q["line"] - 1] != q["before"]:
                raise SystemExit(f"{q['path']} has changed since the quiz was made; make a new one.")
            lines[q["line"] - 1] = q["after"]
            ok = True
            for index, test in enumerate(q["options"]):
                result = box.run_with(q["path"], "\n".join(lines), [test])
                expected = {test} if index == q["answer"] else set()
                ran = set(result.failed) | result.passed
                ok &= result.status == "ok" and ran == {test} and set(result.failed) == expected
            bad += not ok
            log(f"  Q{number}: {'confirmed' if ok else 'WRONG KEY'}")
    return bad
