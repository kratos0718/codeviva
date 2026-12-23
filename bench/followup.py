"""Follow-up, not part of the main run: ask queuelib-13 once more with the whole of queue.py shown.

The main questions show only the functions the tests run, without class names or constants.
This checks that the example on the results page is not missed just because of that.
"""

import json
import tempfile
from pathlib import Path

from ask import DATA, SCHEMA, ask

q = next(q for q in json.loads((DATA / "main.json").read_text()) if q["id"] == "queuelib-13")
whole = (Path(__file__).parent / "corpora/queuelib/queuelib/queue.py").read_text()
helpers = q["context"][q["context"].index("### queuelib/tests/__init__.py"):]
q["context"] = f"### queuelib/queue.py (whole file)\n{whole}\n\n{helpers}"
with tempfile.TemporaryDirectory() as empty, (DATA / "followup-queuelib-13.jsonl").open("w") as out:
    schema = Path(empty) / "schema.json"
    schema.write_text(json.dumps(SCHEMA))
    for model in ("gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"):
        row = ask(q, model, "medium", "whole-file", schema, empty)
        out.write(json.dumps(row) + "\n")
        print(model, row.get("raw"), "tools", row.get("tools"), row["error"], "| key", q["answer"])
