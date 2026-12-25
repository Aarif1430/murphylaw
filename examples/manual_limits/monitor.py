"""Runs the decisions in limits.py with a real broker, disk and clock. Simulated in test_monitor.py, not proved."""

import asyncio
from collections.abc import Callable, Sequence
from typing import Protocol

from limits import Look, State, Trade, after_look, allows, to_close

RETRY_MS = 10_000


class Broker(Protocol):
    def day(self) -> tuple[str, int, Sequence[tuple[str, int | None]]]:
        """Today's date, the closed trades' profit or loss, and each open trade with its own (None: no price)."""
        ...

    async def close(self, trade: str) -> None:
        """Raises when the trade may still be open."""
        ...


class Disk(Protocol):
    """Both raise OSError when they cannot do it."""

    def is_locked(self, day: str) -> bool: ...

    def save(self, day: str, locked: bool) -> None: ...


class Monitor:
    def __init__(self, limit: int, broker: Broker, disk: Disk, clock_ms: Callable[[], int]) -> None:
        self.limit, self.broker, self.disk, self.clock_ms = limit, broker, disk, clock_ms
        self.day: str | None = None
        self.state = State(locked=False)
        self.last: Look | None = None
        self.loaded = self.saved = False
        self.running: dict[str, asyncio.Task[None]] = {}
        self.retry_at: dict[str, int] = {}

    def allows(self, position: int, order: int) -> bool:
        """Whether an order may go out. Buying is positive, selling is negative."""
        return allows(self.state, self.last, self.clock_ms(), self.limit, self.saved, position, order)

    def step(self) -> None:
        """One look at the day. Call it every second, from a running event loop."""
        day, closed_pnl, open_trades = self.broker.day()
        now = self.clock_ms()
        if day != self.day:
            self.day, self.state, self.loaded = day, State(locked=False), False
        self.load(day)
        look = Look(
            now, closed_pnl, tuple(Trade(id, pnl, self.is_closing(id, now)) for id, pnl in open_trades)
        )
        self.state, self.last = after_look(self.state, look, self.limit), look
        for trade in to_close(self.state, look):
            self.running[trade] = asyncio.create_task(self.close(trade))
        self.save(day)

    def load(self, day: str) -> None:
        if self.loaded:
            return
        try:
            locked = self.disk.is_locked(day)
        except OSError:
            return  # tried again at the next look
        self.loaded = True
        if locked:
            self.state = State(True, self.state.past_since)

    def save(self, day: str) -> None:
        """Until it has worked, `allows` refuses new orders."""
        self.saved = False
        if not self.loaded and not self.state.locked:
            return  # there may be a lock on disk that could not be read: do not overwrite it
        try:
            self.disk.save(day, self.state.locked)
        except OSError:
            return
        self.saved = True

    def is_closing(self, trade: str, now: int) -> bool:
        task = self.running.get(trade)
        return (task is not None and not task.done()) or now < self.retry_at.get(trade, now)

    async def close(self, trade: str) -> None:
        try:
            await self.broker.close(trade)
        except Exception:  # noqa: BLE001 - whatever went wrong, the trade may still be open
            self.retry_at[trade] = self.clock_ms() + RETRY_MS

    async def stop(self) -> None:
        for task in self.running.values():
            task.cancel()
        await asyncio.gather(*self.running.values(), return_exceptions=True)
