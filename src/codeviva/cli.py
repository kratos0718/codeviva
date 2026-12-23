"""The command line: make a quiz, take it, or verify its answers."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import quiz as quiz_module


def changed_lines(repo: Path, base: str) -> dict[str, set[int]]:
    """Read ``git diff`` and return {file: line numbers added or edited since base}."""
    out = subprocess.run(
        ["git", "-c", "core.quotepath=off", "diff", "--no-ext-diff", "--no-color", "--relative",
         "--src-prefix=a/", "--dst-prefix=b/", "-U0", "--end-of-options", base, "--", "*.py"],
        cwd=repo, capture_output=True, text=True,
    )
    if out.returncode:
        raise SystemExit(out.stderr.strip())
    return parse_diff(out.stdout)


def parse_diff(diff: str) -> dict[str, set[int]]:
    changes: dict[str, set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
        if hunk and path:
            start, length = int(hunk[1]), int(hunk[2] or 1)
            changes.setdefault(path, set()).update(range(start, start + length))
    return changes


def commit_lines(repo: Path, commit: str) -> dict[str, set[int]]:
    """Return {file: line numbers} for lines this commit wrote that are still there today."""
    def git(*command: str) -> str:
        done = subprocess.run(["git", "-c", "core.quotepath=off", *command], cwd=repo,
                              capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(done.stderr.strip())
        return done.stdout

    full = git("rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}").strip()
    names = git("show", "--relative", "--name-only", "--format=", "-m", "--first-parent", full, "--", "*.py")
    found: dict[str, set[int]] = {}
    for path in names.splitlines():
        if not (repo / path).is_file():
            continue
        # Each blamed line starts with: <commit> <original line> <line today>
        for line in git("blame", "--line-porcelain", "--", path).splitlines():
            if line.startswith(full + " "):
                found.setdefault(path, set()).add(int(line.split()[2]))
    return found


def is_test_file(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def cmd_make(args) -> int:
    repo = Path(args.repo).resolve()
    if args.since or args.commit:
        lines = changed_lines(repo, args.since) if args.since else commit_lines(repo, args.commit)
        targets = {p: n for p, n in lines.items() if not is_test_file(p)}
    else:
        targets = {p: None for p in args.file}
    if not targets:
        raise SystemExit("Nothing to ask about: no non-test Python lines were selected.")
    quiz = quiz_module.build(repo, targets, args.test_cmd, tests=args.tests, questions=args.questions,
                             max_mutants=args.max_mutants, seed=args.seed)
    print("counts:", json.dumps(quiz["counts"]))
    if not quiz["questions"]:
        raise SystemExit("No questions could be made. Try more files or --max-mutants.")
    out = Path(args.out or f"{repo.name}-quiz.json")
    out.write_text(json.dumps(quiz, indent=2))
    print(f"wrote {len(quiz['questions'])} questions to {out}\nnow run: codeviva take {out}")
    return 0


def cmd_take(args) -> int:
    path = Path(args.quiz)
    quiz = json.loads(path.read_text())
    repo = Path(args.repo or quiz["repo"])
    answers, score = [], 0
    for number, q in enumerate(quiz["questions"], 1):
        print(f"\n{'=' * 70}\nQuestion {number} of {len(quiz['questions'])}")
        show_code(repo, q)
        print("\nIf that line changes like this, which test fails?\n")
        for letter, option in zip("abcd", q["options"]):
            print(f"  {letter}) {option}")
        choice = ask_choice()
        why = input("Why, in one sentence? (Enter to skip) ").strip()
        right = choice == q["answer"]
        score += right
        print("\nRight." if right else f"\nNo. It is {'abcd'[q['answer']]}) {q['options'][q['answer']]}")
        print(f"What pytest said: {q['failure']}")
        if q["also_failed"]:
            print(f"({q['also_failed']} other test(s) also fail, none of them listed above.)")
        answers.append({"question": number, "choice": choice, "right": right, "why": why})
    print(f"\nScore: {score} / {len(answers)}")
    record = {"taken_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "score": score, "out_of": len(answers), "answers": answers}
    log = path.with_suffix(".answers.json")
    history = json.loads(log.read_text()) if log.exists() else []
    log.write_text(json.dumps([*history, record], indent=2))
    print(f"saved to {log}")
    return 0


def show_code(repo: Path, q: dict) -> None:
    print(f"{q['path']}  in {q['function']}()\n")
    lines = (repo / q["path"]).read_bytes().decode("utf-8").split("\n")
    if lines[q["line"] - 1 : q["line"]] != [q["before"]]:
        raise SystemExit(f"{q['path']} has changed since the quiz was made; make a new one.")
    first = max(q["func_start"], q["line"] - 25)
    last = min(q["func_end"], q["line"] + 15)
    for n in range(first, last + 1):
        if n == q["line"]:
            print(f"- {n:4} {q['before']}\n+ {n:4} {q['after']}")
        else:
            print(f"  {n:4} {lines[n - 1]}")


def ask_choice() -> int:
    while True:
        reply = input("\nYour answer (a/b/c/d): ").strip().lower()
        if reply in ("a", "b", "c", "d"):
            return "abcd".index(reply)


def cmd_verify(args) -> int:
    quiz = json.loads(Path(args.quiz).read_text())
    bad = quiz_module.verify(quiz, Path(args.repo or quiz["repo"]))
    total = len(quiz["questions"])
    print(f"{total - bad} of {total} answers confirmed by running them again")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codeviva", description=__doc__)
    sub = parser.add_subparsers(required=True)

    make = sub.add_parser("make", help="build a quiz by running mutants against the tests")
    make.add_argument("repo", nargs="?", default=".")
    pick = make.add_mutually_exclusive_group(required=True)
    pick.add_argument("--since", help="ask about lines changed since this git revision")
    pick.add_argument("--commit", help="ask about lines this one commit wrote, e.g. a merged PR")
    pick.add_argument("--file", action="append", help="ask about this whole file (repeatable)")
    make.add_argument("--test-cmd", default="python -m pytest")
    make.add_argument("--tests", action="append",
                      help="only use this test file or folder (repeatable, faster)")
    make.add_argument("--questions", type=int, default=10)
    make.add_argument("--max-mutants", type=int, default=40)
    make.add_argument("--seed", type=int, default=0)
    make.add_argument("--out")
    make.set_defaults(run=cmd_make)

    take = sub.add_parser("take", help="answer the questions")
    take.set_defaults(run=cmd_take)
    check = sub.add_parser("verify", help="re-run every answer to confirm the key")
    check.set_defaults(run=cmd_verify)
    for command in (take, check):
        command.add_argument("quiz")
        command.add_argument("--repo", help="where the repo is, if it moved")

    args = parser.parse_args(argv)
    os.nice(10)  # stay out of the way of whatever else the machine is doing
    try:
        return args.run(args)
    except (KeyboardInterrupt, EOFError):
        print("\nstopped; nothing saved")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
