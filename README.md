# codeviva

A viva on your own code. It asks what would break if a line changed, and the
answers come from **running your tests**, not from an LLM.

A real question it made (test paths shortened):

```
- 72                     if self._inside_finally(n, parents) or self._inside_reraising_catchall(n, parents):
+ 72                     if self._inside_finally(n, parents) and self._inside_reraising_catchall(n, parents):

If that line changes like this, which test fails?

  a) test_ch014_flags_unguarded_acquire_release_pair
  b) test_ch014_ignores_release_in_reraising_baseexception_handler
  c) test_ch014_ignores_acquire_with_no_release_at_all
  d) test_ch014_ignores_with_statement
```

## Why

It is now easy to ship code you cannot explain. Tools that quiz you on a pull
request already exist ([pr-quiz](https://github.com/dkamm/pr-quiz),
[commit_comprehension_gate](https://github.com/islandbytesio/commit_comprehension_gate)).
Their READMEs describe an LLM writing the questions, and mention no step that
checks the answers by running the code. codeviva needs no model and no API key,
and every answer can be checked again with one command.

## Use

```bash
git clone https://github.com/kratos0718/codeviva && cd codeviva
pip install -e .
codeviva make path/to/repo --commit abc123     # one commit, e.g. a merged PR
codeviva make path/to/repo --since main        # everything changed since main
codeviva make path/to/repo --file src/thing.py # one whole file
codeviva take   repo-quiz.json
codeviva verify repo-quiz.json
```

The project must use pytest. If it has its own environment, pass
`--test-cmd "path/to/venv/bin/python -m pytest"`. For a large test suite, add
`--tests path/to/test_file.py` to use only the relevant tests.

## How it works

1. **Mutate** (`mutate.py`). Parse the file and list small changes to the lines
   you picked: `<` to `<=`, `and` to `or`, drop a `not`, `return x` to `return None`.
2. **Run** (`runner.py`). Copy the project to a temporary folder, make one change
   there, run the tests, and record which fail. Your real files are never edited.
3. **Ask** (`quiz.py`). The right answer is a test that failed. The wrong answers
   are tests that also run the changed function but still pass.

A change is thrown away if no test notices it, if it hangs, if the tests cannot
start, or if two runs disagree. A function that fewer than four tests use gets no
questions, because there would not be enough believable wrong options. `verify` rebuilds each change from the saved quiz
and runs all four options one at a time.

## Measured so far

| Code | Possible changes | Skipped, too few tests | Tried | Caught by tests | Questions | Confirmed by `verify` |
|---|---|---|---|---|---|---|
| codehound, last 15 commits | 78 | 50 | 12 | 11 | 10 | 10 |
| pyfakefs #1343 | 20 | 0 | 8 | 5 | 3 | 3 |
| pyfakefs #1344 | 9 | 0 | 4 | 4 | 4 | 4 |

It stops once it has enough questions or reaches the limit you set, and asks at
most two per function, so not every possible change is tried.

## Benchmark: does a model notice when it can't see all the code?

**[See the results page](https://kratos0718.github.io/codeviva/)**

`bench/` uses the same idea to test AI models. One line changes in a real Python
project, and the model names which of 8 tests now fail and how sure it is. The answer
key comes from running the tests. Each question is asked twice: once with every project
function the tests run, and once with the functions from other files left out, which the
model is told.

| Model | Right, all the code | Right, some code hidden | Average confidence, hidden |
|---|---|---|---|
| gpt-5.6-sol | 73 of 76 (96%) | 72 of 76 (95%) | 99% |
| gpt-5.6-terra | 71 of 76 (93%) | 64 of 76 (84%) | 98% |
| gpt-5.6-luna | 68 of 76 (89%) | 59 of 76 (78%) | 97% |

Two of the three got worse, and average confidence barely moved. The test is small. On the
75 questions that had code to hide, the paired p-values are 1.00, 0.04 and 0.02. Neither
drop passes a strict correction for testing three models.

When a model said no test would fail, it was almost always right: wrong 0 of 66 times with
all the code and 2 of 64 with some hidden. Most mistakes were about which tests fail.

- Run at medium reasoning effort through the Codex CLI, with tools turned off, on
  22 and 23 December 2026.
- 13 of the original 89 questions were dropped because they left out something needed
  to answer them. [PLAN.md](bench/PLAN.md) has the plan written before the main run,
  every dropped question, and the scores before and after.
- "All the code" means functions. Class names, constants and class-level values in other
  files are not shown. Each version was asked once per model. The questions do not say that the tests ran on macOS with Python 3.13.
- These are public projects, so the models may have seen the original code in training.
- Predicting which tests a change breaks is an older idea. See
  [Seshat](https://arxiv.org/abs/2104.10865) and [MutationBERT](https://arxiv.org/abs/2309.02389).

```bash
python bench/score.py main                   # score the saved answers again
python bench/ask.py main gpt-5.6-sol medium  # ask a model (needs the Codex CLI)
python docs/build.py                         # rebuild the results page
```

The questions include code from other projects under their own licences:
[THIRD_PARTY.md](bench/THIRD_PARTY.md).

## Limits of the quiz

- Test names can give hints, so a good score is not proof of understanding.
- It does not stop cheating. An AI could take the quiz for you.
- It only asks about what the tests check. Untested code produces no questions.
- It runs the project's tests, so only use it on code you trust.
- After an answer it shows only the first line of the failure. Open the failing
  test to see the full reason.
- Python and pytest only. Tested on macOS.

## Licence

MIT, except the third-party code in `bench/data/`.
