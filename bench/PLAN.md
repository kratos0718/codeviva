# Plan, written before the main run (2026-12-22)

**Question.** When a model cannot see all the code a change affects, does it get
more answers wrong, and does it say it is less sure?

**Test.** 89 one-line changes to real Python code. For each, the model gets 8 tests
and says which ones fail (0 to 7 of them do) and how confident it is that the list
is exactly right. The true answers come from running the tests. Each question is
asked in two conditions:

- *full*: the changed file, the tests, and every other project function those tests run
- *file-only*: the same without those other functions, and the prompt says some code is not shown

**What will be reported, whatever it shows**

1. Accuracy (the list is exactly right) in each condition, compared question by question.
2. Change in mean confidence between conditions.
3. Of the file-only answers given with 90% confidence or more, the share that are wrong.

Questions with no code in other files are left out of the comparison. Only errors
from the service are retried. An unreadable answer counts as wrong. Answers where
the model used a tool are thrown out and counted.

**What was tried before this plan**

- *Round 1*, pick the one failing test out of 4: too easy. The cheapest model got
  22 of 24, and at least one miss was the question's fault (the changed line was not marked).
- *Round 2*, the current format, without other files' code and without saying so:
  gpt-5.6-sol got 15 of 18 at 99% mean confidence.
- *Round 3*, the same with that code added: gpt-5.6-sol got 16 of 16.

Rounds 2 and 3 suggested this question. Practice questions are not in the main set.

## Changes after the plan (2026-12-23)

13 of the 89 questions left out something needed to answer them. Both problems were
found by reading wrong answers after models had answered. The questions are dropped for every model
and both conditions, whether the answer was right or wrong, which leaves 76.

1. *A helper was missing (4 questions).* toolz-04, toolz-09, simplejson-19 and
   simplejson-23. One of the tests runs a helper that was cut from the question because
   its name starts with "test". A script checked every question for this. Found after
   gpt-5.6-sol had finished.
2. *An unstated fact changes the answer (9 more).* simplejson-03, 04, 07, 08, 10, 18, 20,
   24 and 26. simplejson has an optional compiled part. The tests were run without it and
   the question did not say so. With it installed, these have a different right answer.
   Found after all three models had finished, when every score and every missed question had
   already been seen. The rule was chosen before the new scores were worked out. All
   simplejson questions were re-run with the compiled part to find these.

Right answers at each step:

| Model | All 89: full | All 89: file-only | 85: full | 85: file-only | Final 76: full | Final 76: file-only |
|---|---|---|---|---|---|---|
| gpt-5.6-sol | 83 | 82 | 81 | 80 | 73 | 72 |
| gpt-5.6-terra | 82 | 73 | 79 | 71 | 71 | 64 |
| gpt-5.6-luna | 79 | 67 | 76 | 65 | 68 | 59 |

Other unstated facts were checked less fully. For Python version and operating system, only the
changed lines were searched. Three (pyfakefs-20, 24 and 30) mention the Python version. They were
kept: the key is "none" on the 3.13 used here, and the edit makes no difference on 3.12 or 3.14.

One of the 76 questions has no code in other files, so the planned comparison uses 75.
Three models are compared, and the p-values in `data/results-main.json` are not adjusted
for that. Each version of a question was asked once per model, so run-to-run variation was not measured.

*Follow-up, 2026-12-23.* The "full" version shows functions without class names or constants. To
check the example used on the results page (queuelib-13), it was asked once more per model with the
whole of `queue.py` shown. All three still missed the same test. These answers are in
`data/followup-queuelib-13.jsonl` and are not part of any score.
