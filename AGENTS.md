# Agent instructions: MurphyLaw

People rely on `ALL PASSED` instead of reading code. **A false `ALL PASSED` is the worst bug this project can have.**

## Where things are

- `src/murphylaw/check.py`: the steps of `murphylaw check`; any failure raises `Stopped`.
- `src/murphylaw/plant.py`: puts each planted bug into a copy of the project and runs the tests that should notice.
  It must never write to the real project, and never copy what git ignores.
- `src/murphylaw/simulate.py`: tries every short order of events. Checking, not proof.
- `examples/manual_limits`: the example. Only a human edits the status line of its `rules.md`.
- `skills/murphylaw/SKILL.md`: the instructions for agents that use MurphyLaw.

## Rules

- When something cannot be concluded, stop. Never skip a step silently.
- Say **proved** only for what Dafny verified, **compared** for Python against the proof, **checked** for simulation.
- Every way to cheat that you find becomes a test in `tests/test_check.py` or `tests/test_plant.py`.
- Numbers and output in `README.md` come from a real run. Update them when the example changes.

## Checks

```bash
uv run ruff check && uv run ruff format --check
uv run ty check
uv run pytest
uv run murphylaw check examples/manual_limits
```
