"""The simulator must find the shortest way to break a rule, and never claim more than it ran."""

import asyncio

import pytest

from murphylaw.simulate import World, event, explore, rule


class Exit(World):
    """The classic bug: the reply is lost, so the order is sent again."""

    remembers_unknown = False

    async def setup(self) -> None:
        self.held, self.sent, self.unknown = 1, 0, False

    def state(self) -> tuple[object, ...]:
        return self.held, self.sent, self.unknown

    @event("the exit runs", when=lambda w: w.held > 0)
    async def attempt(self) -> None:
        if not (self.remembers_unknown and self.unknown):
            self.sent += 1

    @event("the reply is lost", when=lambda w: w.sent > 0)
    async def lose(self) -> None:
        self.unknown = True

    @rule("never sends the same exit twice")
    def once(self) -> bool:
        return self.sent <= 1


class SafeExit(Exit):
    remembers_unknown = True

    @event("the exit runs", when=lambda w: (w.held > 0 and w.sent == 0) or w.unknown)
    async def attempt(self) -> None:
        if not self.unknown:
            self.sent += 1


def test_finds_the_shortest_sequence() -> None:
    report = explore(Exit, 4)
    assert report.broken == {"never sends the same exit twice": ("the exit runs", "the exit runs")}
    assert report.complete


def test_a_correct_version_passes() -> None:
    report = explore(SafeExit, 6)
    assert report.broken == {}
    assert report.states == 3


def test_stopping_early_is_reported() -> None:
    assert not explore(SafeExit, 6, max_sequences=2).complete


class Check(World):
    """Two tasks both look before either writes: only visible if real tasks really interleave."""

    async def setup(self) -> None:
        self.stock, self.tasks = 1, []

    async def close_world(self) -> None:
        for task in self.tasks:
            task.cancel()

    async def buy(self) -> None:
        if self.stock > 0:
            await asyncio.sleep(0)
            self.stock -= 1

    @event("two customers buy at once")
    async def both(self) -> None:
        self.tasks += [asyncio.create_task(self.buy()), asyncio.create_task(self.buy())]

    @rule("never sells more than it has")
    def not_oversold(self) -> bool:
        return self.stock >= 0


def test_sees_races_between_tasks() -> None:
    assert explore(Check, 1).broken == {"never sells more than it has": ("two customers buy at once",)}


def test_the_world_must_offer_exactly_the_approved_events() -> None:
    class Sly(SafeExit):
        can_happen = ("the exit runs",)  # it also loses replies, which nobody approved

    with pytest.raises(ValueError, match="the reply is lost"):
        explore(Sly, 1)


def test_code_that_uses_threads_and_sockets_still_runs() -> None:
    class Real(World):
        got = b""
        added = 0

        @event("it talks over a socket and to a thread", when=lambda w: not w.got)
        async def talk(self) -> None:
            async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
                writer.write(await reader.readexactly(2))
                writer.close()

            server = await asyncio.start_server(answer, "127.0.0.1", 0)
            reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
            writer.write(b"hi")
            self.got = await reader.readexactly(2)
            writer.close()
            server.close()
            self.added = await asyncio.to_thread(int, "3")

        @rule("both answers arrive")
        def answered(self) -> bool:
            return (self.got, self.added) in ((b"", 0), (b"hi", 3))

    report = explore(Real, 1)
    assert report.sequences == 2
    assert report.broken == {}


def test_a_crash_is_reported_with_the_way_there() -> None:
    class Fragile(SafeExit):
        @event("it divides", when=lambda w: w.sent > 0)
        async def divide(self) -> None:
            1 // 0  # noqa: B018

    (steps,) = explore(Fragile, 3).broken.values()
    assert steps == ("the exit runs", "it divides")
