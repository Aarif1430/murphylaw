# MurphyLaw

> Anything that can go wrong will go wrong.

So try all of it first. **Approve one page of rules, let the agent write the code, and check that the code follows the
rules, even when things go wrong.**

Agents write more code than anyone can review, and their unit tests cover only the cases they thought of. MurphyLaw
is for the small part of a Python project where a mistake is expensive: limits, order sizes, payments, retries, locks.
You review the rules, in plain English. One command checks the rest:

```bash
murphylaw check examples/manual_limits
```

1. **The proof.** The decisions are proved in [Dafny](https://dafny.org), for every input and any length of history.
2. **The Python.** Short, ordinary Python is compared with the proved version on thousands of random cases. Then the
   whole feature runs through every short order of things that can go wrong: restarts, lost replies, a full disk.
3. **Planted bugs.** Realistic mistakes are put into a copy of the code, one at a time,
   [anywhere in your project](#code-in-other-folders). The tests must notice every one.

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
| `monitor.py` | The part that talks to the broker, the disk and the clock | Anyone |
| `test_limits.py` | Compares `limits.py` with the proved version | The agent |
| `test_monitor.py` | A pretend broker, disk and clock, and 15 kinds of events | The agent |
| `planted_bugs.py` | 17 mistakes the tests must notice | The agent |

Dafny also writes a Python version of the proof into `proof/generated-py`. It is only used for comparison; the app
uses `limits.py`. The broker is pretend: the example cannot place an order.

### How sure is it?

| | How | What that means |
|---|---|---|
| The decisions behind rules 1 to 7 | **Proved** | True for every input and a day of any length |
| `limits.py` | **Compared** | Same answers as the proof on 4,000 random days, with values at and beside the limits |
| The whole feature, all nine rules | **Checked** | No rule breaks in any order of up to 8 events: 47,259 sequences |

Only the first row is a proof. It assumes that the clock never runs backwards during the day. What `monitor.py` does,
such as closing before saving, reading the lock after a restart and waiting before a retry, is checked, not proved.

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
2. The Python, against the proof and against what can go wrong
   3 passed in 21.39s
3. Planted bugs
   caught  locks at once instead of after 5 seconds
   ...
   17 of 17 caught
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

This uses the open-source [skills](https://github.com/vercel-labs/skills) installer, which needs Node.js. Without it, copy
`skills/murphylaw` into `.claude/skills/` yourself.

Now describe the problem, not the solution:

```text
/murphylaw I trade by hand and don't want to lose more than ₹20,000 in a day. At that point, close my open trades and
stop me from opening new ones until tomorrow.
```

What happens next:

1. **Rules.** The agent drafts `rules.md` in plain English, with its open questions, and stops.
2. **Your approval.** You answer, correct and approve them, by changing the last line to `Status: APPROVED`. No code is
   written before that.
3. **Proof.** The agent writes the decisions in Dafny, and proves that they follow your rules.
4. **Generated Python.** Dafny turns the proved decisions into Python. It is correct but hard to read, so it is only the
   reference.
5. **Python for production.** The agent writes short, readable Python, which must give the same answers as the generated
   one, and the part that talks to the outside world.
6. **Checks.** `murphylaw check` must pass, with every planted bug caught. The agent then tells you what is proved, what
   is only checked, and what is not covered.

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

Run `murphylaw check` on every pull request too, as [this repository does](.github/workflows/ci.yml), and require
your own review for changes to `rules.md`. The check runs the feature's code and tests, so use it only on code you
would run anyway.

You can also use the simulator alone, on any Python code, async or not. See
[`simulate.py`](src/murphylaw/simulate.py) and the [example](examples/manual_limits/test_monitor.py).

## What it does not do

- **It cannot tell you that a rule is missing.** It checks what the rules say, not what you meant.
- **It does not check that the Dafny says the same as your English.** The agent translates it, and can get it wrong.
  [claimcheck](https://github.com/metareflection/claimcheck) works on exactly this problem.
- **It does not know how your real broker, database or network behaves.** The pretend one is only as good as what was
  put into it, and longer orders of events than the limit are not tried.
- **It does not enforce approval.** It only points out when `rules.md` is not marked as approved.
- **The agent chooses the planted bugs**, so they can be too easy.

It also trusts Dafny, Python and its own code to be correct.

## Related projects

- [lemmafit](https://github.com/midspiral/lemmafit): agents write Dafny that becomes TypeScript, for React apps.
- [LemmaScript](https://github.com/midspiral/LemmaScript): proves annotated TypeScript directly.
- [CrossHair](https://github.com/pschanely/CrossHair): searches Python functions for inputs that break a contract.
- [Hypothesis](https://github.com/HypothesisWorks/hypothesis): random testing for Python. MurphyLaw uses it for the
  comparison.

## Licence

[MIT](LICENSE). This is not trading advice, and the example is not a finished trading tool.
