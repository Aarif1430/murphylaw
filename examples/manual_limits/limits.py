"""The decisions behind the manual loss limits. No clock, disk or broker in here.

The same decisions are proved in proof/limits.dfy. proof/matches/limits.dfy proves that this file gives the same
answers, and test_limits.py compares the two by running them.
To change what this does: first rules.md, then the proof, then this file, then run `murphylaw check`.

Money is in paise or cents, time in milliseconds.
"""

from dataclasses import dataclass

CONFIRM_MS = 5_000
MAX_AGE_MS = 5_000


@dataclass(frozen=True)
class Trade:
    id: str
    pnl: int | None  # None: its price is missing
    closing: bool = False


@dataclass(frozen=True)
class Look:
    """What the app saw at one moment."""

    now: int
    closed_pnl: int
    trades: tuple[Trade, ...]

    @property
    def priced(self) -> bool:
        return all(trade.pnl is not None for trade in self.trades)

    def past(self, limit: int) -> bool:
        pnls = [trade.pnl for trade in self.trades if trade.pnl is not None]
        return len(pnls) == len(self.trades) and self.closed_pnl + sum(pnls) <= -limit


@dataclass(frozen=True)
class State:
    locked: bool
    past_since: int | None = None


def after_look(state: State, look: Look, limit: int) -> State:
    if not look.past(limit):
        return State(state.locked)
    since = look.now if state.past_since is None else state.past_since
    return State(state.locked or look.now - since >= CONFIRM_MS, since)


def to_close(state: State, look: Look) -> list[str]:
    return [trade.id for trade in look.trades if not trade.closing] if state.locked else []


def only_closes(position: int, order: int) -> bool:
    """Buying is positive, selling is negative."""
    return -position <= order < 0 or 0 < order <= -position


def allows(
    state: State, last: Look | None, now: int, limit: int, saved: bool, position: int, order: int
) -> bool:
    if only_closes(position, order):
        return True
    if state.locked or not saved or last is None or now - last.now > MAX_AGE_MS:
        return False
    return last.priced and not last.past(limit)
