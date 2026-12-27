# MurphyLaw

> Anything that can go wrong will go wrong.

**Describe a problem, approve one page of rules, and get readable Python, built from decisions that are
proved to follow them.**

MurphyLaw is for the small part of a Python project where a mistake is expensive: limits, order sizes, payments,
retries, locks. Agents write more code than anyone can review, so you review the rules instead, in plain English.

You start with the problem, in Claude Code or another coding agent:

```text
/murphylaw I trade by hand and don't want to lose more than ₹20,000 in a day. At that point, close my open trades and
stop me from opening new ones until tomorrow.
```

1. **Rules.** The agent drafts `rules.md` in plain English, with its open questions, and stops.
2. **Your approval.** You answer, correct and approve them. No code is written before that.
3. **Proof.** The agent writes the decisions in [Dafny](https://dafny.org), and proves that they follow the rules, for
   every input and any length of history.
4. **Generated Python.** Dafny turns the proved decisions into Python. It is hard to read, so it is only the reference.
5. **Python for production.** The agent writes short, readable Python. MurphyLaw translates its decisions to Dafny and
   has the agent prove that they give the same answers as the proved ones, for every input. They are also compared
   with the generated Python on thousands of random cases.
6. **What can go wrong.** The whole feature runs through every short order of restarts, lost replies, a full disk and so
   on. Then realistic mistakes are planted in a copy of the code, and the tests must notice every one.

The agent repeats steps 3 to 6 until everything passes. Then it tells you what is proved, what is only checked, and what
is not covered.

This is an early version (0.1), tried on one feature so far: the one below.

## The example: manual loss limits

You trade by hand and do not want to lose more than ₹20,000 in a day. ₹15,000 is already lost and one trade is still
open. If that trade takes the day's loss to ₹20,000, the app should close it and lock itself until tomorrow.

It sounds like one `if`. These are the questions that make it hard:

- One wrong price shows a huge loss for a moment. Do you want your trade closed?
- The app restarts just after it locked. Is it still locked?
- Closing the trade fails. Or it works, but the reply never arrives. Do you send it again?
- A price is missing, so nobody knows the loss. May you open a new trade?
- The app is locked. Can you still close a trade yourself?

[`rules.md`](examples/manual_limits/rules.md) answers them in nine rules. Two of them:

> 3\. Once locked, every open trade is closed. A trade that is already being closed is not closed again.
>
> 5\. Closing comes before saving the lock, so a full disk cannot keep a losing trade open.

### The bug that rule 5 is about

It is natural to save the lock first and then close the trades. That code looks right and passes ordinary tests. But
if the disk is full, saving fails, the closing never happens, and the trade keeps losing. The example plants this bug,
and the check finds the shortest way to it:

```text
BROKEN: 1, 3, 5, 8: a real loss past the limit is being closed
  1. the open trade falls: the day's loss is past the limit
  2. the disk fills up
  3. 6 seconds pass
  4. 6 seconds pass
```

The same search showed that rule 2 cannot always hold. If the disk is full at the moment the app locks, and the app
then restarts, nothing remembers the lock. So the rule states that exception, for a person to accept or not.

### The files

| File | What it is | Who reads it |
|---|---|---|
| `rules.md` | The rules, what can go wrong, and the choices made | **You** |
| `proof/limits.dfy` | The decisions and the rules about them, proved | The agent |
| `limits.py` | The same decisions as ordinary Python | Anyone |
| `proof/matches/limits.dfy` | The proof that `limits.py` gives the same answers | The agent |
| `monitor.py` | The part that talks to the broker, the disk and the clock | Anyone |
| `test_limits.py` | Compares `limits.py` with the proved version | The agent |
| `test_monitor.py` | A pretend broker, disk and clock, and 15 kinds of events | The agent |
| `planted_bugs.py` | 17 mistakes the tests must notice | The agent |

Two more versions are written on every check, and never shipped: `proof/generated-py` is the proof as Python, and
`proof/generated-dfy` is `limits.py` as Dafny. The app uses `limits.py`. The broker is pretend: the example cannot place
an order.

### How sure is it?

| | How | What that means |
|---|---|---|
| The decisions behind rules 1 to 7 | **Proved** | True for every input and a day of any length |
| `limits.py` | **Proved** to match | Same answers as those decisions, for every input |
| `limits.py`, again | **Compared** | Same answers when both run on 4,000 random days, beside the limits too |
| The whole feature, all nine rules | **Checked** | No rule breaks in any order of up to 8 events: 47,259 sequences |

The first row assumes that the clock never runs backwards during the day. The second relies on MurphyLaw's own
translation of `limits.py`, and on values having the types written there. That is why both versions also run side by
side: a wrong translation would show up as a different answer. What `monitor.py` does, such as closing before saving,
reading the lock after a restart and waiting before a retry, is checked, not proved.

## Try it

You need [uv](https://docs.astral.sh/uv/) and
[Dafny 4](https://dafny.org/latest/Installation) (on a Mac: `brew install dafny`). Then:

```bash
git clone https://github.com/Aarif1430/murphylaw
cd murphylaw
uv run murphylaw check examples/manual_limits
```

It takes about a minute and ends like this:

```text
1. The proof
   18 parts verified, nothing assumed
   limits.py: the same answers for every input, in all 6 of its functions
2. The Python, against the proof and against what can go wrong
   3 passed in 21.60s
3. Planted bugs
   caught  locks at once instead of after 5 seconds
   ...
   17 of 17 caught
   limits.py: the proof refuses 9 of them too
ALL PASSED
```

Then break something and run it again: change `CONFIRM_MS` to `3_000` in `limits.py`, or `RETRY_MS` to `1_000` in
`monitor.py`.

## Use it in your project

MurphyLaw is not on PyPI yet. Add it from GitHub:

```bash
uv add --dev git+https://github.com/Aarif1430/murphylaw
```

Then give your agent the [instructions](skills/murphylaw/SKILL.md). For Claude Code, run this in your project:

```bash
npx skills add Aarif1430/murphylaw -a claude-code
```

This uses the open-source [skills](https://github.com/vercel-labs/skills) installer, which needs Node.js. Without it,
copy `skills/murphylaw` into `.claude/skills/` yourself.

Then type `/murphylaw` and describe the problem, not the solution. The agent drafts `rules.md` and stops. To approve it,
change its last line to `Status: APPROVED`.

### How your Python is proved

The proof is about Dafny code, but your app runs Python. So on every check, MurphyLaw translates the Python decisions to
Dafny, and Dafny checks the agent's proof that both always give the same answers:

```text
rules.md ── proof/limits.dfy ───────── proved to follow the rules
                   ║
                   ║  proof/matches/limits.dfy: the same answers for every input
                   ║
limits.py ── proof/generated-dfy/limits.dfy ── translated on every check
```

The translator is an ordinary program with fixed rules, not AI, and it does not run your code. One translator serves
every feature; only the proof that both sides match is new each time. For example, this Python:

```python
def to_close(state: State, look: Look) -> list[str]:
    return [trade.id for trade in look.trades if not trade.closing] if state.locked else []
```

becomes this Dafny, with a small recursive function for the list:

```dafny
function to_close(state: State, look: Look): seq<string>
{
  (if state.locked then to_close_list1(look.trades) else [])
}
```

It knows a small part of Python, and stops with a line number at anything else:

| Translated | Not yet | Keep outside the decisions |
|---|---|---|
| Whole numbers, text, `None`, `bool` | Dictionaries, enums, decimals | Brokers, databases, networks |
| Frozen dataclasses, methods, properties | `for` loops, `replace`, `min`, `max` | Clocks, files, randomness |
| `if`, `and`, `or`, `not`, comparisons | Division | `async` code and threads |
| `+`, `-`, `*`, `len`, `sum`, `all`, `any` | Imports from your own files | Objects that change |
| Lists, tuples, one-loop comprehensions | | Libraries such as pandas |

It refuses rather than guesses. Division, for instance, looks the same in both languages, but `-7 // -2` is 3 in Python
and 4 in Dafny.

This proof is optional for now. Without `proof/matches/<name>.dfy`, the Python is only compared, and the check says so.

### Code in other folders

A feature often changes code elsewhere in the project. Plant bugs there too: give the file from the project's folder,
and add the tests that should notice.

```python
BUGS = [
    ("closes twice", "limits.py", " if not trade.closing]", "]"),  # in the feature's own folder
    ("ignores a refused order", "app/broker.py", "raise Refused", "return", "tests/test_broker.py"),
]
```

Every bug goes into a temporary copy of your git project, never into your own files. The copy holds what git would
commit, plus the feature's folder, so files that git ignores, such as `.env` or data, stay out. The tests must pass
there without a bug first. If one needs an ignored file, give it a pretend one.

### On pull requests

Run the check on every pull request, so that a later change cannot quietly break a rule. For GitHub, save this as
`.github/workflows/murphylaw.yml`, with your own features in the list:

```yaml
name: MurphyLaw
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        feature:
          - path/to/one_feature
          - path/to/another
    steps:
      - uses: actions/checkout@v7.0.1
      - uses: astral-sh/setup-uv@v10.4.2
      - uses: dafny-lang/setup-dafny-action@v1.9.1
        with:
          dafny-version: "4.11.0"
      - run: uv sync --locked
      - run: uv run murphylaw check ${{ matrix.feature }}
```

Each feature gets its own computer, so you wait only for the slowest. A feature can take from two to fifteen minutes
there, several times longer than on a laptop, mostly because its tests run again for every planted bug.

- **Watch your minutes.** On private repositories, GitHub limits the free ones, and this can use them up. If you need
  them for deployments, leave this workflow out and run `murphylaw check` yourself before you merge.
- **Block the merge.** A failed check only shows a red cross until you make it a
  [required check](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).
  Private repositories need a paid GitHub plan for that. Without it, wait for the result before you merge.
- **Keep it out of the deployment**, so that it does not slow one down. The run after a merge, on `main`, finds two
  changes that pass alone but fail together.
- **The computer starts empty.** It has no `.env`, keys, data or running services. If your code connects to something
  as soon as it is imported, such as Redis, start it in the workflow or give the tests a pretend one.
- **Review every change to a `rules.md` yourself.** If the rules, the proof and the code all change together, the check
  still passes.

If you add a `paths` filter to skip unrelated changes, list everything the feature imports, not only its own folder.
GitHub leaves a required check that was skipped by such a filter waiting forever, so use one or the other.

The check runs the feature's code and tests, so use it only on code you would run anyway.

## What it does not do

- **It cannot tell you that a rule is missing.** It checks what the rules say, not what you meant.
- **It does not check that the Dafny says the same as your English.** The agent translates it, and can get it wrong.
  [claimcheck](https://github.com/metareflection/claimcheck) works on exactly this problem.
  MurphyLaw refuses a proof whose conditions can never all be true, but not every rule that says too little.
- **It does not know how your real broker, database or network behaves.** The pretend one is only as good as what was
  put into it, and longer orders of events than the limit are not tried.
- **It does not enforce approval.** It only points out when `rules.md` is not marked as approved.
- **The agent chooses the planted bugs**, so they can be too easy.

It also trusts Dafny, Python and its own code to be correct, including its translation of your Python. The tests compare
that translation with the real Python on random inputs.

## Related projects

- [Nagini](https://github.com/marcoeilers/nagini): proves annotated Python directly, with far more of the language.
- [lemmafit](https://github.com/midspiral/lemmafit): agents write Dafny that becomes TypeScript, for React apps.
- [LemmaScript](https://github.com/midspiral/LemmaScript): proves annotated TypeScript directly.
- [CrossHair](https://github.com/pschanely/CrossHair): searches Python functions for inputs that break a contract.
- [Hypothesis](https://github.com/HypothesisWorks/hypothesis): random testing for Python. MurphyLaw uses it for the
  comparison.

## Licence

[MIT](LICENSE). This is not trading advice, and the example is not a finished trading tool.
