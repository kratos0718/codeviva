"""Score saved answers. Usage: python bench/score.py pilot|main"""

import json
import sys
from collections import defaultdict
from itertools import combinations
from math import comb, sqrt
from pathlib import Path

DATA = Path(__file__).parent / "data"
SURE = 90  # "very sure" means this confidence or more; fixed before the main run
# Questions that left out something needed to answer them. Dropped for every model, whether the
# answer was right or wrong. See "Changes after the plan" in PLAN.md.
FLAWED = {
    "main": {
        # a helper one of the tests runs was cut from the question
        "toolz-04", "toolz-09", "simplejson-19", "simplejson-23",
        # the answer changes if simplejson's compiled part is installed, and the question did not say it was not
        "simplejson-03", "simplejson-04", "simplejson-07", "simplejson-08", "simplejson-10",
        "simplejson-18", "simplejson-20", "simplejson-24", "simplejson-26"},
    "pilot": {"simplejson-00"},
}


def wilson(right: int, total: int) -> tuple[float, float]:
    """95% interval for a success rate, sensible even near 0% or 100%."""
    if not total:
        return 0.0, 1.0
    z, p = 1.96, right / total
    middle, spread = p + z * z / (2 * total), z * sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (middle - spread) / (1 + z * z / total), (middle + spread) / (1 + z * z / total)


def paired_p(only_a: int, only_b: int) -> float:
    """Exact McNemar test: could this gap between two models be luck?"""
    n, k = only_a + only_b, min(only_a, only_b)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def compare(full: dict, part: dict, ids: set[str]) -> dict:
    """The planned comparison: the same questions with and without the code from other files."""
    ids = ids & full.keys() & part.keys()
    only_full = sum(full[i][0] and not part[i][0] for i in ids)
    only_part = sum(part[i][0] and not full[i][0] for i in ids)
    change = [part[i][1] - full[i][1] for i in ids if None not in (part[i][1], full[i][1])]
    return {"questions": len(ids), "full_right": sum(full[i][0] for i in ids),
            "file_only_right": sum(part[i][0] for i in ids), "only_full": only_full, "only_file_only": only_part,
            "p": paired_p(only_full, only_part), "confidence_change": sum(change) / len(change) if change else None}


def grade(question: dict, row: dict) -> tuple[bool, int | None]:
    """Return (exactly right, confidence). An unreadable answer counts as wrong."""
    try:
        reply = json.loads(row["raw"])
        return set(reply["failing"]) == set(question["answer"]), int(reply["confidence"])
    except (ValueError, KeyError, TypeError):
        return False, None


def main(dataset: str) -> None:
    questions = {q["id"]: q for q in json.loads((DATA / f"{dataset}.json").read_text())
                 if q["id"] not in FLAWED[dataset]}
    graded, summary = {}, {}
    for file in sorted((DATA / "answers").glob(f"{dataset}-*.jsonl")):
        rows = [json.loads(line) for line in file.open()]
        rows = [r for r in rows if r["id"] in questions]
        used_tools = [r["id"] for r in rows if r["tools"]]
        marks = {r["id"]: grade(questions[r["id"]], r) for r in rows if not r["tools"]}
        name = file.stem.removeprefix(f"{dataset}-")
        graded[name] = marks
        right, total = sum(ok for ok, _ in marks.values()), len(marks)
        sure = [ok for ok, c in marks.values() if c is not None and c >= SURE]
        groups = defaultdict(list)
        for i, (ok, _) in marks.items():
            groups[questions[i]["repo"]].append(ok)
            groups[questions[i]["kind"]].append(ok)
        said = {r["id"]: set(json.loads(r["raw"])["failing"]) for r in rows if marks.get(r["id"], (0, None))[1] is not None}
        truth = {i: set(questions[i]["answer"]) for i in said}
        low, high = wilson(right, total)
        summary[name] = {
            "right": right, "total": total, "accuracy": right / total, "low": low, "high": high,
            "mean_confidence": sum(c for _, c in marks.values() if c is not None) / total,
            "very_sure": len(sure), "very_sure_and_wrong": sure.count(False),
            # The two mistakes that matter to someone asking "is this change safe?"
            "said_safe": sum(not s for s in said.values()),
            "said_safe_but_breaks": sum(not s and bool(truth[i]) for i, s in said.items()),
            "harmless": sum(not t for t in truth.values()),
            "false_alarm": sum(bool(s) and not truth[i] for i, s in said.items()),
            "unreadable": sum(c is None for _, c in marks.values()),
            "rejected_for_tool_use": len(used_tools), "missing": len(questions) - len(rows),
            "groups": {g: [sum(v), len(v)] for g, v in sorted(groups.items())}}
        s = summary[name]
        print(f"{name:32} {right}/{total} = {s['accuracy']:.0%} [{low:.0%}-{high:.0%}]  "
              f"mean confidence {s['mean_confidence']:.0f}%  very sure {len(sure)}, of those wrong {sure.count(False)}  "
              f"said safe {s['said_safe']}, but breaks {s['said_safe_but_breaks']}  "
              f"false alarms {s['false_alarm']}/{s['harmless']}  "
              f"tools {len(used_tools)} missing {s['missing']}")
    pairs = []
    for a, b in combinations(graded, 2):
        shared = graded[a].keys() & graded[b].keys()
        only_a = sum(graded[a][i][0] and not graded[b][i][0] for i in shared)
        only_b = sum(graded[b][i][0] and not graded[a][i][0] for i in shared)
        pairs.append({"a": a, "b": b, "only_a": only_a, "only_b": only_b, "p": paired_p(only_a, only_b)})
        print(f"  {a} vs {b}: {only_a} / {only_b}, p={pairs[-1]['p']:.3f}")
    has_context, planned = {i for i, q in questions.items() if q["context"]}, {}
    for name in graded:
        model = name.removesuffix("-full")
        if model != name and f"{model}-file-only" in graded:
            planned[model] = compare(graded[name], graded[f"{model}-file-only"], has_context)
            print("PLANNED", model, planned[model])
    (DATA / f"results-{dataset}.json").write_text(
        json.dumps({"models": summary, "pairs": pairs, "planned": planned}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
