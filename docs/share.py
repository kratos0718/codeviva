"""Build share.html, the square picture for posts, from the same results and chart as the page."""

from build import HERE, chart, numbers

rows = numbers()
key = [('<circle class="full" cx="8" cy="8" r="7"/>', "Right, sees all the code"),
       ('<circle class="hidden-code" cx="8" cy="8" r="7"/>', "Right, some code hidden"),
       ('<line class="sure" x1="8" x2="8" y1="0" y2="16"/>', "How sure it said it was, code hidden")]
legend = "".join(f'<li><svg viewBox="0 0 16 16">{mark}</svg>{text}</li>' for mark, text in key)
(HERE / "share.html").write_text(f"""<!DOCTYPE html>
<meta charset="utf-8"><title>share</title>
<link href="https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@500;600&family=Newsreader:opsz,wght@6..72,400;6..72,500&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="style.css">
<style>
body {{ width: 1200px; height: 1200px; padding: 64px; }}
h1 {{ font-size: 88px; max-width: none; }}
.lead {{ font-size: 32px; margin: 28px 0 44px; max-width: 24em; }}
.legend {{ font-size: 23px; gap: 8px 32px; }}
.chart {{ margin: 0; }} .sheet {{ padding: 32px; }}
.note {{ font-size: 21px; max-width: none; }}
</style>
<h1>Hidden code,<br>same confidence.</h1>
<p class="lead">I hid part of the code from three AI models. Two got worse. None sounded much less sure.</p>
<div class="chart"><div class="sheet"><ul class="legend">{legend}</ul>
{chart(rows, "wide", 700, 130, 100)}
<p class="note">{rows[0]["full"]["total"]} questions per model, each asked twice. Answers checked by running the tests. Axis starts at 70%.</p>
</div></div>
""")
