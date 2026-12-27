# Agent instructions: MurphyLaw

People rely on `ALL PASSED` instead of reading code. **A false `ALL PASSED` is the worst bug this project can have.**

## Where things are

- `src/murphylaw/check.py`: the steps of `murphylaw check`; any failure raises `Stopped`.
- `src/murphylaw/dafny.py`: runs Dafny; refuses proofs that are failed, assumed or empty.
- `src/murphylaw/translate.py`: writes a feature's decisions, from Python to Dafny. It must refuse what it does not
  know, never guess: a wrong translation can prove something false.
- `src/murphylaw/match.py`: proves that the Python matches the proof, and that this proof says something.
- `src/murphylaw/plant.py`: puts each planted bug into a copy of the project and runs the tests that should notice.
  It must never write to the real project, and never copy what git ignores.
- `src/murphylaw/simulate.py`: tries every short order of events. Checking, not proof.
- `examples/manual_limits`: the example. Only a human edits the status line of its `rules.md`.
- `skills/murphylaw/SKILL.md`: the instructions for agents that use MurphyLaw.

## Rules

- When something cannot be concluded, stop. Never skip a step silently.
- Say **proved** only for what Dafny verified, **compared** for running Python against the proof,
  **checked** for simulation.
- Every way to cheat that you find becomes a test, in `test_check.py`, `test_plant.py`,
  `test_match.py` or `test_translate.py`.
- Numbers and output in `README.md` come from a real run. Update them when the example changes.

## Checks

```bash
uv run ruff check && uv run ruff format --check
uv run ty check
uv run pytest
uv run murphylaw check examples/manual_limits
```
