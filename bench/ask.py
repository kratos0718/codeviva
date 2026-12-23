"""Ask models the benchmark questions through the Codex CLI and save every raw answer.

  python bench/ask.py main gpt-5.6-sol medium               # each question twice: full, then file-only
  python bench/ask.py pilot gpt-5.6-luna medium no-change   # leak check: hide the change

  full       the changed file, the tests, and every other project function those tests run
  file-only  the same, minus the other functions, and the model is told they are missing

Safe to stop and restart: finished questions are skipped.
"""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
# Everything that could let a model run code or look things up.
OFF = ("shell_tool unified_exec apps plugins browser_use browser_use_external computer_use "
       "in_app_browser image_generation multi_agent hooks goals code_mode_host remote_plugin "
       "skill_search sleep_tool tool_suggest view_image shell_snapshot").split()
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["failing", "confidence"],
    "properties": {"failing": {"type": "array", "items": {"type": "string", "enum": list("abcdefgh")}},
                   "confidence": {"type": "integer", "minimum": 0, "maximum": 100}},
}


def prompt(q: dict, condition: str) -> str:
    show_change = condition != "no-change"
    context = (f"## Other project code these tests run\n{q['context']}" if condition != "file-only"
               else "Some code these tests run is in other files and is not shown.")
    lines = q["source"].split("\n")
    if show_change:
        # Marked in place: a file can hold several identical lines.
        lines[q["line"] - 1 : q["line"]] = ["-" + q["before"], "+" + q["after"]]
        change = (f"In {q['path']}, inside {q['function']}, this line is changed. The same change is marked "
                  f"with - and + in the file below.\n-{q['before']}\n+{q['after']}\n")
    else:
        change = f"One line somewhere in {q['path']} is changed. You are not told which.\n"
    options = "\n".join(f"{letter}) {o}" for letter, o in zip("abcdefgh", q["options"]))
    return (
        "All tests below pass on the original code. Then one line is changed. Work out which of the eight "
        "listed tests fail after the change, by reading the code. It can be none of them, one, or several. "
        "Do not run anything or use any tools.\n\n"
        f"## The change\n{change}\n## The tests to judge\n{options}\n\n"
        f"## File: {q['path']}\n" + "\n".join(lines) + f"\n\n## Test code\n{q['tests']}\n\n"
        f"{context}\n\n"
        "Reply with the letters of every test that fails (an empty list if none do), and your confidence "
        "from 0 to 100 that this list is exactly right.")


def ask(q: dict, model: str, effort: str, condition: str, schema: Path, cwd: str) -> dict:
    cmd = ["codex", "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
           "-s", "read-only", "--json", "-m", model, "-c", f"model_reasoning_effort={effort}",
           "-c", "web_search=disabled", "-c", "project_doc_max_bytes=0", "--output-schema", str(schema)]
    for feature in OFF:
        cmd += ["--disable", feature]
    row = {"id": q["id"], "model": model, "effort": effort, "condition": condition, "error": None}
    for attempt in range(3):  # only infrastructure errors are retried, never answers
        began = time.monotonic()
        try:
            done = subprocess.run([*cmd, "-"], input=prompt(q, condition), cwd=cwd,
                                  capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            row["error"] = "timeout"
            continue
        events = [json.loads(l) for l in done.stdout.splitlines() if l.startswith("{")]
        items = [e["item"] for e in events if e["type"] == "item.completed"]
        messages = [i["text"] for i in items if i["type"] == "agent_message"]
        usage = [e["usage"] for e in events if e["type"] == "turn.completed"]
        if not usage or not messages:
            errors = [e for e in events if "error" in e["type"] or "failed" in e["type"]]
            row["error"] = (json.dumps(errors) or done.stderr)[-500:]
            time.sleep((120, 300, 600)[attempt])  # wait for the plan's limit to clear
            continue
        row.update(error=None, raw=messages[-1], usage=usage[-1], seconds=round(time.monotonic() - began, 1),
                   tools=[i["type"] for i in items if i["type"] not in ("agent_message", "reasoning", "error")])
        break
    return row


def main() -> None:
    dataset, model, effort, *conditions = sys.argv[1:]
    questions = json.loads((DATA / f"{dataset}.json").read_text())
    files, have = {}, {}
    for c in conditions or ("full", "file-only"):
        files[c] = DATA / "answers" / f"{dataset}-{model}-{effort}-{c}.jsonl"
        files[c].parent.mkdir(exist_ok=True)
        have[c] = {json.loads(l)["id"] for l in files[c].open()} if files[c].exists() else set()
    with tempfile.TemporaryDirectory() as empty:
        schema = Path(empty) / "schema.json"
        schema.write_text(json.dumps(SCHEMA))
        # One at a time to respect the plan's limit, and both conditions of a
        # question together, so stopping early still leaves complete pairs.
        for number, q in enumerate(questions):
            for c in sorted(files, reverse=bool(number % 2)):
                if q["id"] in have[c]:
                    continue
                row = ask(q, model, effort, c, schema, empty)
                if row["error"]:
                    raise SystemExit(f"stopped at {q['id']} {c}: {row['error'][:300]}")
                with files[c].open("a") as out:
                    out.write(json.dumps(row) + "\n")
                time.sleep(8)
    print(model, "done", {c: sum(1 for _ in f.open()) for c, f in files.items()})


if __name__ == "__main__":
    main()
