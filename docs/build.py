"""Build index.html. Every score on the page is read from bench/data/results-main.json."""

import json
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = json.loads((HERE.parent / "bench/data/results-main.json").read_text())
MODELS = [("gpt-5.6-sol", "GPT-5.6 Sol"), ("gpt-5.6-terra", "GPT-5.6 Terra"), ("gpt-5.6-luna", "GPT-5.6 Luna")]


def numbers() -> list[dict]:
    rows = []
    for model, name in MODELS:
        full, part = (RESULTS["models"][f"{model}-medium-{c}"] for c in ("full", "file-only"))
        assert full["missing"] == part["missing"] == 0, f"{model} is not finished"
        rows.append({"name": name, "full": full, "part": part, "plan": RESULTS["planned"][f"{model}-medium"]})
    return rows


def example_confidence() -> str:
    """How sure the models were on the example when shown the whole file, after checking each got test a) wrong."""
    said = []
    for row in map(json.loads, (HERE.parent / "bench/data/followup-queuelib-13.jsonl").open()):
        reply = json.loads(row["raw"])
        assert "a" not in reply["failing"]
        said.append(reply["confidence"])
    assert len(said) == len(MODELS)
    return f"{min(said)} to {max(said)}%"


def pct(share: float) -> str:
    return f"{share * 100:.0f}%"


def table(rows) -> str:
    body = "".join(
        f'<tr><th scope="row">{r["name"]}</th><td class="num">{pct(r["full"]["accuracy"])}</td>'
        f'<td class="num">{pct(r["part"]["accuracy"])}</td><td class="num">{r["part"]["mean_confidence"]:.0f}%</td></tr>'
        for r in rows)
    return (f'<table><caption>{rows[0]["full"]["total"]} questions per model, each asked twice</caption><thead><tr>'
            '<th scope="col">Model</th><th scope="col" class="num">Right, sees<br>all the code</th>'
            '<th scope="col" class="num">Right, some<br>code hidden</th>'
            '<th scope="col" class="num">How sure,<br>code hidden</th></tr></thead>'
            f"<tbody>{body}</tbody></table>")


def chart(rows, name, width, left, step) -> str:
    """One row per model: how often it was right in each condition, and how sure it said it was."""
    right, low, high = width - 30, 70, 100
    label_above = left < 100  # the narrow version puts the name over the row

    def x(value: float) -> float:
        return left + (value - low) / (high - low) * (right - left)

    height = 40 + step * len(rows)
    out = [f'<svg class="{name}" viewBox="0 0 {width} {height + 30}" role="group" aria-label="Accuracy and confidence by model">']
    for tick in range(low, high + 1, 10):
        out.append(f'<line class="grid" x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="20" y2="{height}"/>'
                   f'<text class="tick" x="{x(tick):.1f}" y="{height + 22}" text-anchor="middle">{tick}%</text>')
    for i, r in enumerate(rows):
        y = 20 + step * i + step / 2
        a, b, c = r["full"]["accuracy"] * 100, r["part"]["accuracy"] * 100, r["part"]["mean_confidence"]
        # Nearly equal scores would overlap, so the two dots sit just above and below the line.
        ya, yb = (y - 9, y + 9) if abs(x(a) - x(b)) < 18 else (y, y)
        tip = f'{r["name"]}\n{a:.0f}% right with all the code\n{b:.0f}% right with some hidden\n{c:.0f}% sure on average with some hidden'
        out.append(
            f'<rect class="hit" x="0" y="{y - step / 2 + 2:.1f}" width="{width}" height="{step - 4}" tabindex="0" role="img" '
            f'aria-label="{escape(tip.replace(chr(10), ", "))}" data-tip="{escape(tip)}"/>'
            f'<g pointer-events="none"><text x="0" y="{y - 24 if label_above else y + 5:.1f}">{r["name"]}</text>'
            f'<line class="link" x1="{x(b):.1f}" x2="{x(c):.1f}" y1="{yb}" y2="{yb}"/>'
            f'<circle class="full" cx="{x(a):.1f}" cy="{ya}" r="7"/>'
            f'<circle class="hidden-code" cx="{x(b):.1f}" cy="{yb}" r="7"/>'
            f'<line class="sure" x1="{x(c):.1f}" x2="{x(c):.1f}" y1="{y - 18}" y2="{y + 18}"/>'
            f'<text class="val" x="{x(b) - 14:.1f}" y="{yb + 5:.1f}" text-anchor="end">{b:.0f}%</text></g>')
    return "".join(out) + "</svg>"


if __name__ == "__main__":
    rows = numbers()
    page = (HERE / "template.html").read_text()
    fills = {"TABLE": table(rows), "CHART": chart(rows, "wide", 900, 150, 92) + chart(rows, "narrow", 330, 44, 96), "N": str(rows[0]["full"]["total"])}
    for r, key in zip(rows, ("SOL", "TERRA", "LUNA")):
        for part in ("full", "part"):
            s = r[part]
            fills[f"{key}_{part.upper()}"] = f'{s["right"]} of {s["total"]}'
            fills[f"{key}_{part.upper()}_SURE_WRONG"] = f'{s["very_sure_and_wrong"]} of {s["very_sure"]}'
    sure = [round(r["full"]["mean_confidence"]) for r in rows]
    fills["FULL_CONFIDENCE"] = f"{min(sure)} to {max(sure)}%"
    safe = [sum(r[part][k] for r in rows) for part in ("full", "part") for k in ("said_safe_but_breaks", "said_safe")]
    fills["SAFE_FULL"], fills["SAFE_PART"] = f"{safe[0]} of {safe[1]}", f"{safe[2]} of {safe[3]}"
    fills["P_TERRA"], fills["P_LUNA"] = (f'{r["plan"]["p"]:.2f}' for r in rows[1:])
    fills["EXAMPLE_SURE"] = example_confidence()
    for key, value in fills.items():
        page = page.replace("{{" + key + "}}", value)
    assert "{{" not in page, page[page.index("{{"):][:60]
    (HERE / "index.html").write_text(page)
    print("wrote docs/index.html")
