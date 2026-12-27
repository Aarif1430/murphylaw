"""limits.py must answer exactly like the version that Dafny proved and turned into Python."""

import sys
from pathlib import Path

import limits as py
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent / "proof" / "generated-py"))
import _dafny  # ty: ignore[import-not-found]
import module_ as proved  # ty: ignore[import-not-found]

D = proved.default__
text = lambda value: _dafny.SeqWithoutIsStrInference(map(_dafny.CodePoint, value))
option = lambda value: proved.Option_None() if value is None else proved.Option_Some(value)

limits = st.sampled_from([1, 20, 40_000, 2_000_000])
money = st.integers(-25, 25) | st.integers(-(10**10), 10**10)
trades = st.lists(st.tuples(st.none() | money | money | money, st.booleans()), max_size=3)
gaps = st.sampled_from([0, 1, 1000, 2500, 4999, 5000, 5001])
# Half the time the day's loss is set right at, or just beside, the limit.
near = st.none() | st.integers(-2, 2)
looks = st.lists(st.tuples(gaps, money, near, trades), max_size=8)


def both(now, closed, trades):
    ours = py.Look(now, closed, tuple(py.Trade(str(i), pnl, busy) for i, (pnl, busy) in enumerate(trades)))
    theirs = _dafny.SeqWithoutIsStrInference(
        [proved.Trade_Trade(text(str(i)), option(p), b) for i, (p, b) in enumerate(trades)]
    )
    return ours, proved.Look_Look(now, closed, theirs)


@settings(max_examples=4000, deadline=None, database=None)
@given(limits, st.booleans(), looks, gaps, st.booleans(), st.integers(-3, 3), st.integers(-4, 4))
def test_same_answers(limit, on_disk, day, later, saved, position, order):
    now, mine, right = 0, py.State(on_disk), proved.State_State(on_disk, proved.Option_None())
    last, last_right = None, proved.Option_None()
    for gap, closed, beside, open_trades in day:
        now += gap
        if beside is not None:
            closed = -limit + beside - sum(pnl or 0 for pnl, _ in open_trades)
        last, look = both(now, closed, open_trades)
        mine, right = py.after_look(mine, last, limit), D.Next(right, look, limit)
        last_right = proved.Option_Some(look)
        assert (mine.locked, option(mine.past_since)) == (right.locked, right.pastSince)
        actions = list(D.Actions(right, look))
        assert py.to_close(mine, last) == [a.id_.VerbatimString(False) for a in actions if a.is_Close]
    now += later
    assert py.allows(mine, last, now, limit, saved, position, order) == D.Allows(
        right, last_right, now, limit, saved, position, order
    )
