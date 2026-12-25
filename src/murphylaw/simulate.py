"""Running real code through every short sequence of events, to find an order of events that breaks a rule.

This is bounded checking, not proof: a clean run says that no sequence of up to `depth` events
breaks a rule, given the events the world offers. It works on ordinary code, async or not.

A world wraps the real code with fakes for everything outside it, and a clock it controls:

    class Shop(World):
        async def setup(self): self.stock = RealStock(1)

        @event("a customer buys")
        async def buy(self): self.stock.sell()

        @rule("never sells more than it has")
        def not_oversold(self): return self.stock.left >= 0
"""

import asyncio
import selectors
from collections.abc import Awaitable, Callable, Hashable, Sequence
from dataclasses import dataclass, field
from typing import Any

SETTLE_ROUNDS = 20
POLL_EVERY = 50


class World:
    """One fresh copy of the code under test. Every sequence starts from a new one."""

    # The events a human approved, by their text. If given, the world must offer exactly these.
    can_happen: tuple[str, ...] | None = None

    async def setup(self) -> None: ...

    async def close_world(self) -> None: ...

    def state(self) -> Hashable:
        """Everything that can affect what happens next, or None to compare nothing.

        Two sequences that lead to the same state are continued only once. Leaving something out
        here can hide a problem, so include it when unsure.
        """
        return None


@dataclass(frozen=True)
class _Event:
    text: str
    run: Callable[[Any], Awaitable[None]]
    when: Callable[[Any], bool] | None


@dataclass(frozen=True)
class _Rule:
    text: str
    holds: Callable[[Any], bool]


def event(
    text: str, *, when: Callable[[Any], bool] | None = None
) -> Callable[[Callable[[Any], Awaitable[None]]], _Event]:
    """Something that can happen. `when` says in which worlds it can."""
    return lambda run: _Event(text, run, when)


def rule(text: str) -> Callable[[Callable[[Any], bool]], _Rule]:
    """Something that must be true after every event."""
    return lambda holds: _Rule(text, holds)


@dataclass
class Report:
    depth: int
    sequences: int = 0
    states: int = 0
    complete: bool = True  # False: stopped at `max_sequences`, so nothing is claimed about the rest
    broken: dict[str, tuple[str, ...]] = field(default_factory=dict)  # rule -> a shortest sequence

    def text(self) -> str:
        """The result in words, with its limits."""
        ran = f"{self.sequences} sequences of up to {self.depth} events, {self.states} different situations"
        lines = [ran if self.complete else f"STOPPED EARLY after {ran}"]
        for name, steps in self.broken.items():
            lines += [f"BROKEN: {name}", *(f"  {number}. {step}" for number, step in enumerate(steps, 1))]
        return "\n".join([*lines] if self.broken else [*lines, "no rule was broken (checked, not proved)"])


def explore(world: Callable[[], World], depth: int, *, max_sequences: int = 100_000) -> Report:
    """Every sequence of up to `depth` events, shortest first."""
    return asyncio.run(_explore(world, depth, max_sequences), loop_factory=_quiet_loop)


class _QuietSelector(selectors.DefaultSelector):
    """Asks the system about sockets only now and then while tasks are ready to run.

    asyncio asks on every round, which took most of the time here. Fakes rarely use sockets, and
    results from threads do not come this way. When nothing is ready it waits as usual.
    """

    skipped = 0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if timeout is not None and timeout <= 0 and self.skipped < POLL_EVERY:
            self.skipped += 1
            return []
        self.skipped = 0
        return super().select(timeout)


def _quiet_loop() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop(_QuietSelector())


async def _explore(world: Callable[[], World], depth: int, max_sequences: int) -> Report:
    kind = type(world())
    events = [item for item in _members(kind, _Event) if isinstance(item, _Event)]
    rules = [item for item in _members(kind, _Rule) if isinstance(item, _Rule)]
    if not events or not rules:
        raise ValueError("a world needs at least one @event and one @rule")
    offered, approved = {item.text for item in events}, kind.can_happen
    if approved is not None and offered != set(approved):
        raise ValueError(f"the events differ from the approved list: {sorted(offered ^ set(approved))}")
    report = Report(depth)
    seen: set[Hashable] = set()
    level: list[tuple[_Event, ...]] = [()]
    for length in range(depth + 1):
        following: list[tuple[_Event, ...]] = []
        for sequence in level:
            if report.sequences >= max_sequences:
                report.complete = False
                return report
            report.sequences += 1
            state, broken, possible = await _play(world, sequence, events, rules)
            for text in broken:
                report.broken.setdefault(text, tuple(step.text for step in sequence))
            # What follows a broken rule is not interesting: the shortest way there is known.
            if broken or (state is not None and state in seen):
                continue
            seen.add(state)
            report.states += 1
            if length < depth:
                following += [(*sequence, step) for step in possible]
        level = following
    return report


async def _play(
    world: Callable[[], World], sequence: Sequence[_Event], events: Sequence[_Event], rules: Sequence[_Rule]
) -> tuple[Hashable, list[str], list[_Event]]:
    current = world()
    await current.setup()
    try:
        for step in sequence:
            if step.when is not None and not step.when(current):
                raise RuntimeError(f"not repeatable: '{step.text}' was possible before; is something random?")
            try:
                await step.run(current)
                await settle()
            except Exception as error:  # noqa: BLE001 - a crash is a finding: report how to get there
                return None, [f"no crash, but {type(error).__name__}: {error}"], []
        broken = [item.text for item in rules if not item.holds(current)]
        possible = [item for item in events if item.when is None or item.when(current)]
        return current.state(), broken, possible
    finally:
        await current.close_world()


async def settle() -> None:
    """Lets tasks the code started run until they wait for something."""
    for _ in range(SETTLE_ROUNDS):
        await asyncio.sleep(0)


def _members(kind: type, wanted: type) -> list[object]:
    names = dict.fromkeys(name for base in reversed(kind.__mro__) for name in vars(base))
    return [getattr(kind, name) for name in names if isinstance(getattr(kind, name, None), wanted)]
