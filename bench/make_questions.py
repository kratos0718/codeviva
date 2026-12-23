"""Build benchmark questions: run many mutants per repo, then pick from the results.

  python bench/make_questions.py run toolz      # run mutants, save every outcome
  python bench/make_questions.py pick           # turn outcomes into pilot + main sets
  python bench/make_questions.py context toolz  # trace the other code those tests run
  python bench/make_questions.py finish         # attach it, drop questions that are too long
  python bench/make_questions.py verify toolz   # re-check that repo's answers in isolation

No model is involved, and questions are never chosen by how a model did on them.
"""

import ast
import json
import random
import sys
from collections import Counter
from pathlib import Path

from codeviva import quiz
from codeviva.mutate import apply, find_mutants
from codeviva.runner import Sandbox

HERE = Path(__file__).parent
DATA = HERE / "data"
DEV = Path.home() / "Developer"
CONDA = "/opt/anaconda3/bin/python -m pytest"
NX = ("bridges boundary chains core covering cuts dominating euler graphical "
      "richclub tournament chordal").split()

REPOS = {
    "toolz": {"path": HERE / "corpora/toolz", "cmd": CONDA, "tests": ["toolz/tests"],
              "files": [f"toolz/{f}.py" for f in ("dicttoolz", "functoolz", "itertoolz", "recipes",
                                                   "sandbox/core", "sandbox/parallel")]},
    "queuelib": {"path": HERE / "corpora/queuelib", "cmd": CONDA, "tests": ["queuelib/tests"],
                 "files": [f"queuelib/{f}.py" for f in ("pqueue", "queue", "rrqueue")]},
    "simplejson": {"path": HERE / "corpora/simplejson", "cmd": CONDA, "tests": ["simplejson/tests"],
                   "files": [f"simplejson/{f}.py" for f in ("__init__", "decoder", "encoder", "errors",
                                                             "scanner", "ordered_dict")]},
    "networkx": {"path": HERE / "corpora/networkx", "cmd": CONDA,
                 "tests": [f"networkx/algorithms/tests/test_{f}.py" for f in NX],
                 "files": [f"networkx/algorithms/{f}.py" for f in NX]},
    "codehound": {"path": DEV / "oss/codehound", "cmd": f"{sys.executable} -m pytest", "tests": ["tests"],
                  "files": None},
    "pyfakefs": {"path": DEV / "oss/difftest/pyfakefs",
                 "cmd": f"{DEV}/oss/difftest/.venv/bin/python -m pytest",
                 "tests": ["pyfakefs/tests/fake_os_test.py", "pyfakefs/tests/fake_open_test.py"],
                 "files": [f"pyfakefs/{f}.py" for f in ("fake_file", "fake_io", "fake_open", "fake_os",
                                                         "fake_path", "helpers")]},
}
OPTIONS, LETTERS = 8, "abcdefgh"
WANTED = 24          # usable mutants per repo
PER_FILE, PER_FUNCTION, MAX_TRIED = 8, 2, 70
PILOT_PER_REPO = 3
MAX_PROMPT_CHARS = 160_000  # about 40k tokens


def run(name: str) -> None:
    spec, rng = REPOS[name], random.Random(0)
    files = spec["files"] or sorted(
        str(p.relative_to(spec["path"])) for p in (spec["path"] / "src/codehound").rglob("*.py"))
    sources = {f: (spec["path"] / f).read_text() for f in files}
    done, per_file, per_function, users = [], Counter(), Counter(), {}

    with Sandbox(spec["path"], spec["cmd"], spec["tests"]) as box:
        base = box.run()
        assert base.status == "ok" and base.passed, base.status
        box.timeout = max(20.0, base.seconds * 10)
        mutants = [m for f in files for m in find_mutants(f, sources[f])]
        rng.shuffle(mutants)
        tried = usable = 0
        for m in mutants:
            function = (m.path, m.func_start)
            if usable == WANTED or tried == MAX_TRIED:
                break
            if per_file[m.path] == PER_FILE or per_function[function] == PER_FUNCTION:
                continue
            if function not in users:
                broken = quiz.break_function(sources[m.path], m.func_start)
                probe = box.run_with(m.path, broken) if broken else None
                users[function] = set(probe.failed) & base.passed if probe else set()
            if len(users[function]) < 4:
                continue
            tried += 1
            outcome, result = quiz.judge(box, m, sources[m.path], base.passed)
            failed = sorted(set(result.failed) & base.passed)
            ran_but_passed = sorted(users[function] - set(failed)) if outcome in ("caught", "survived") else []
            is_usable = outcome == "caught" and len(ran_but_passed) >= 3
            usable += is_usable
            per_file[m.path] += is_usable
            per_function[function] += is_usable
            src = sources[m.path]
            done.append({"repo": name, "path": m.path, "line": m.line, "function": m.function,
                         "kind": m.kind, "before": src.split("\n")[m.line - 1],
                         "after": apply(src, m).split("\n")[m.line - 1], "outcome": outcome,
                         "failed": failed, "ran_but_passed": ran_but_passed})
    (DATA / f"mutants/{name}.jsonl").write_text("".join(json.dumps(d) + "\n" for d in done))
    print(name, f"baseline {len(base.passed)} tests {base.seconds:.1f}s, tried {tried}, usable {usable}",
          dict(Counter(d["outcome"] for d in done)))


def trimmed_tests(repo: Path, options: list[str]) -> str:
    """The option tests' files with every other test cut out, so fixtures and helpers stay."""
    wanted: dict[str, set[str]] = {}
    for option in options:
        file, *_, name = option.split("::")
        wanted.setdefault(file, set()).add(name.split("[")[0])
    parts = []
    for file, names in sorted(wanted.items()):
        text = (repo / file).read_text()
        lines, drop = text.split("\n"), set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test") and node.name not in names:
                    first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                    drop.update(range(first, node.end_lineno + 1))
        parts.append(f"### {file} (other tests removed)\n" +
                     "\n".join(l for n, l in enumerate(lines, 1) if n not in drop))
    return "\n\n".join(parts)


def pick() -> None:
    """Each question: one changed line, 8 tests that run that code, which of them fail (0 to 7)?"""
    rng, pilot, main, skipped = random.Random(0), [], [], Counter()
    for name, spec in REPOS.items():
        rows = [json.loads(l) for l in (DATA / f"mutants/{name}.jsonl").open()]
        rng.shuffle(rows)
        made, per_file, per_function = [], Counter(), Counter()
        for row in rows:
            failed, passed = row["failed"], row["ran_but_passed"]
            fewest, most = max(1, OPTIONS - len(passed)), min(7, len(failed))
            if row["outcome"] == "survived":
                fewest = most = 0
            if row["outcome"] not in ("caught", "survived") or fewest > most or len(passed) < OPTIONS - most:
                skipped["not enough tests"] += 1
                continue
            function = (row["path"], row["function"])
            if per_file[row["path"]] == PER_FILE or per_function[function] == PER_FUNCTION:
                skipped["enough from that code"] += 1
                continue
            breaks = rng.sample(failed, rng.randint(fewest, most))
            options = breaks + rng.sample(passed, OPTIONS - len(breaks))
            rng.shuffle(options)
            per_file[row["path"]] += 1
            per_function[function] += 1
            made.append({**{k: row[k] for k in ("repo", "path", "line", "function", "kind", "before", "after")},
                         "id": f"{name}-{len(made):02}", "options": options,
                         "answer": "".join(l for l, o in zip(LETTERS, options) if o in breaks),
                         "source": (spec["path"] / row["path"]).read_text(),
                         "tests": trimmed_tests(spec["path"], options)})
        pilot += made[:PILOT_PER_REPO]
        main += made[PILOT_PER_REPO:]
    (DATA / "pilot.json").write_text(json.dumps(pilot, indent=1))
    (DATA / "main.json").write_text(json.dumps(main, indent=1))
    print("pilot", len(pilot), "main", len(main), dict(Counter(q["repo"] for q in main)), "skipped", dict(skipped))
    print("how many tests fail:", sorted(Counter(len(q["answer"]) for q in main).items()))


# Dropped into the sandbox as a pytest plugin: lists every project function the tests call.
TRACER = """
import json, os, sys, pytest
ROOT, seen, real = os.path.realpath(os.getcwd()) + os.sep, set(), {}
def note(frame, event, arg):
    if event == "call":
        code = frame.f_code
        file = real.get(code.co_filename) or real.setdefault(code.co_filename, os.path.realpath(code.co_filename))
        if file.startswith(ROOT) and code.co_name != "<module>":
            seen.add((file[len(ROOT):], code.co_firstlineno))
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    sys.setprofile(note)
    yield
    sys.setprofile(None)
def pytest_sessionfinish(session):
    with open("viva_calls.json", "w") as out:
        json.dump(sorted(seen), out)
"""


def context(name: str) -> None:
    """Save the code from other files that each question's tests run, so nothing needed is hidden."""
    spec, found = REPOS[name], {}
    with Sandbox(spec["path"], f"{spec['cmd']} -p viva_trace") as box:
        (box.root / "viva_trace.py").write_text(TRACER)
        for q in (q for f in ("pilot", "main") for q in json.loads((DATA / f"{f}.json").read_text())):
            if q["repo"] != name:
                continue
            lines = q["source"].split("\n")
            lines[q["line"] - 1] = q["after"]
            calls: set[tuple[str, int]] = set()
            for text in (q["source"], "\n".join(lines)):
                result = box.run_with(q["path"], text, q["options"])
                assert result.status == "ok", (q["id"], result.status)
                calls |= {tuple(c) for c in json.loads((box.root / "viva_calls.json").read_text())}
            assert any(file == q["path"] for file, _ in calls), f"trace missed the changed file: {q['id']}"
            shown = {q["path"], *(o.split("::")[0] for o in q["options"])}
            found[q["id"]] = functions_at(spec["path"], {c for c in calls if c[0] not in shown})
    (DATA / f"context-{name}.json").write_text(json.dumps(found, indent=1))
    print(name, "traced", len(found))


def finish() -> None:
    """Attach the traced code and drop questions too long to ask."""
    extra = {k: v for name in REPOS for k, v in json.loads((DATA / f"context-{name}.json").read_text()).items()}
    for f in ("pilot", "main"):
        questions = json.loads((DATA / f"{f}.json").read_text())
        for q in questions:
            q["context"] = extra[q["id"]]
        kept = [q for q in questions if len(q["source"]) + len(q["tests"]) + len(q["context"]) <= MAX_PROMPT_CHARS]
        (DATA / f"{f}.json").write_text(json.dumps(kept, indent=1))
        print(f, "kept", len(kept), "too long", len(questions) - len(kept), dict(Counter(q["repo"] for q in kept)),
              "none fail:", sum(not q["answer"] for q in kept))


def functions_at(repo: Path, calls: set[tuple[str, int]]) -> str:
    """Source of the functions starting at these (file, line) spots."""
    parts = []
    for file in sorted({f for f, _ in calls}):
        if not (repo / file).is_file():
            continue
        text = (repo / file).read_text()
        lines, spans, docs = text.split("\n"), [], set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                if ast.get_docstring(node) and len(node.body) > 1:  # long docs only cost space
                    docs.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
                if (file, first) in calls:
                    spans.append((first, node.end_lineno))
        spans = [s for s in sorted(spans) if not any(o != s and o[0] <= s[0] and s[1] <= o[1] for o in spans)]
        if spans:
            parts.append(f"### {file} (only the functions these tests run)\n" +
                         "\n\n".join("\n".join(lines[n - 1] for n in range(a, b + 1) if n not in docs) for a, b in spans))
    return "\n\n".join(parts)


def verify(name: str) -> None:
    """Re-run each question's failing tests and passing tests in two separate fresh runs."""
    questions = [q for f in ("pilot", "main") for q in json.loads((DATA / f"{f}.json").read_text())
                 if q["repo"] == name]
    bad = 0
    with Sandbox(REPOS[name]["path"], REPOS[name]["cmd"]) as box:
        for q in questions:
            lines = q["source"].split("\n")
            assert lines[q["line"] - 1] == q["before"], q["id"]
            lines[q["line"] - 1] = q["after"]
            breaks = {o for l, o in zip(LETTERS, q["options"]) if l in q["answer"]}
            ok = True
            for group, should_fail in ((breaks, True), (set(q["options"]) - breaks, False)):
                if group:
                    result = box.run_with(q["path"], "\n".join(lines), sorted(group))
                    ok &= (set(result.failed), result.passed) == ((group, set()) if should_fail else (set(), group))
            bad += not ok
            if not ok:
                print("WRONG KEY", q["id"])
    print(f"{name}: {len(questions) - bad} of {len(questions)} confirmed")


if __name__ == "__main__":
    {"run": run, "pick": pick, "context": context, "finish": finish, "verify": verify}[sys.argv[1]](*sys.argv[2:])
