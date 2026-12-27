---
name: murphylaw
description: Build a Python feature whose mistakes are costly from rules a human approves - prove its decisions in Dafny, write short Python, and try every short order of things that can go wrong. Use for limits, order sizes, payments, retries, locks and similar logic; not for screens, scripts or plain data loading.
---

# MurphyLaw

The human reads one page, `rules.md`, and may read nothing else. Everything here exists to make that safe.
Needs `dafny`, and `murphylaw` in the project's development dependencies.

The order is fixed: **problem -> rules -> the human approves -> Dafny proof -> Python generated from the proof -> the
Python for production, proved and compared to give the same answers.** Write no proof and no code before the approval.

One folder per feature:

```text
rules.md  proof/<name>.dfy  proof/matches/<name>.dfy  <name>.py  monitor.py  test_<name>.py  test_monitor.py
planted_bugs.py
```

`examples/manual_limits` in the MurphyLaw repository is a complete one.

## 1. Draft the rules, then stop

Start from the problem the human describes after `/murphylaw`. If there is none, ask for it. If the feature already
exists, read its code first.

Write `rules.md` in plain English, about one page, with no code or tool names:

- **What it is for**, with one example that uses real numbers.
- **Rules**, numbered. Ask "what wrong result would upset them?" and forbid it. Include the rules that make it do its
  job: doing nothing must break one. Be exact: "for 5 seconds", "at or past".
- **What can go wrong**: restarts, lost replies, failures, missing or wrong data, a full disk, things arriving late or
  twice.
- **Questions**: each choice the request leaves open, what you suggest, and what follows from it. Never choose
  silently. Once answered, they become **Choices**.
- Last line: `Status: DRAFT, not approved`

Show it and wait. Only the human changes that line to `Status: APPROVED`. Read the line again before step 2; if they
change the rules later, they approve them again. If a rule later turns out to be wrong or
impossible, stop and ask, showing the shortest example. Never weaken a rule to make a check pass.

## 2. Prove the decisions: `proof/<name>.dfy`

Split the feature. *Decisions* are calculations on plain data; *the outside* is the clock, disk, network and tasks.
Move as much as possible into the decisions, including the order of actions, such as closing before saving.

- Decisions are functions: old state and what was seen -> new state, and -> a list of actions.
- State each rule as a lemma named after it (`Rule1`). Where time matters, state it about the whole history of
  events, of any length, not about one step. Do not just repeat the function's body as its rule.
- Above each lemma, write the rule's English. Then read the lemma alone and check that it says the same.
- Use whole numbers: paise, cents, milliseconds.
- Take nothing on trust: no `assume`, `{:axiom}`, `{:extern}` or lemma without a body. The check refuses them.
- Prove nothing from conditions that cannot all be true. Put a rule's conditions in `requires`, not before `==>` in
  `ensures`, where the check cannot see that they never hold. A proof by contradiction inside a lemma is fine.

## 3. Generate Python, then write the Python for production

`murphylaw check` verifies the proof and has Dafny write Python from it, in `proof/generated-py/`. Run it now: it stops
at the missing tests, and that is fine. The generated code is long and hard to read, so it is never shipped or edited.
It is the reference that the production code must match.

- `<name>.py`: the same decisions as short, ordinary, typed Python for production. Its docstring says: to change this,
  first `rules.md`, then the proof, then this file, then run `murphylaw check`.
  Keep to what can be translated: annotated functions, frozen dataclasses, `int`, `bool`, `str`, `X | None`, `list[X]`,
  `tuple[X, ...]`, `if`, one-loop comprehensions, `len`, `sum`, `all`, `any`, `+ - *`. A function may call only those
  above it. The check names the line of anything else.
- `monitor.py` or similar: the thin part that touches the outside. It decides as little as possible. Look for calls
  that can fail and would skip something important after them.

Then prove that `<name>.py` gives the same answers, in `proof/matches/<name>.dfy`. The check translates `<name>.py` to
`proof/generated-dfy/<name>.dfy`; read that, and include both sides:

```dafny
include "../limits.dfy"
include "../generated-dfy/limits.dfy"
function ToState(state: limits.State): State { ... }  // the same value on the other side
lemma Same_after_look(state: limits.State, look: limits.Look, limit: int)
  ensures ToState(limits.after_look(state, look, limit)) == Next(ToState(state), ToLook(look), limit)
{ ... }
```

- One `Same_` lemma for each function, method and property, with exactly its parameters and no `requires`. The check
  prints the first lines that it expects.
- The two sides must differ: a lemma that would hold whatever the Python answers is refused.
- List comprehensions become recursive functions such as `after_look_list1`. Prove a lemma about each by recursion.
- If a proof fails, first ask whether the Python really differs. Never change the rules or the proved decisions to fit.
- Code that cannot be translated and cannot be written more simply: leave this file out, and say that the Python is only
  compared, not proved.

## 4. Test both

- `test_<name>.py`: Hypothesis plays the same random histories through your Python and
  `proof/generated-py/module_.py`, and every answer must match. Use small values, realistic large ones, and values at
  and beside each limit.
- `test_monitor.py`: the real code with a pretend outside. Each item under "what can go wrong" is an `@event`; each
  rule is a `@rule` with its number. Measure facts in the pretend outside, not from the code's own state.

```python
from murphylaw import World, event, explore, rule


class Feature(World):
    async def setup(self): ...  # a fresh copy of the code and its pretend outside
    async def close_world(self): ...  # stop its tasks
    def state(self): ...  # everything that affects what happens next; too little hides bugs

    @event("a reply is lost", when=lambda world: world.waiting)
    async def lose_reply(self): ...

    @rule("3: never sent twice")
    def once(self):
        return not self.sent_twice


def test_every_order_of_events():
    report = explore(Feature, 8, max_sequences=400_000)
    assert report.complete and not report.broken, report.text()
```

Choose a depth that lets the longest chain you can think of happen, and keep the run under a minute.

## 5. Plant bugs: `planted_bugs.py`

Tests that catch nothing also pass. List at least one realistic mistake per rule, and one per thing that can go wrong,
across all the Python you ship, and in every function of `<name>.py`. The proof that it matches must refuse those too:

```python
BUGS = [
    ("closes twice", "limits.py", " if not trade.closing]", "]"),  # name, file, right, wrong
    ("ignores a refused order", "app/broker.py", "raise Refused", "return", "tests/test_broker.py"),
]
```

Include the code you changed outside the feature's folder: give the file from the project's folder, and as a fifth
part the tests that should notice. Without it, the feature's own tests run. Bugs are planted in a copy of the project
without the files git ignores (`.env`, data), so the tests may not need those.

If one is missed, fix the tests, not the list. If it truly changes nothing, replace it and say so.

## 6. Run everything until it passes

```bash
uv run murphylaw check path/to/feature
```

## 7. Report, in this order

1. Any rule you could not meet, and any question still open.
2. What is **proved** (the decisions, and that `<name>.py` matches them, if `proof/matches` has it), what is only
   **compared** and what is **checked** (the whole feature, up to N events). Never call the last two proved.
3. What nothing here covers, such as how the real outside behaves.
4. Planted bugs: how many were caught, and which were missed at first.
