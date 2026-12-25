"""The whole feature with a pretend broker, disk and clock: every order of up to DEPTH events."""

import asyncio
from collections.abc import Hashable

from monitor import Monitor

from murphylaw import World, event, explore, rule

DEPTH = 8
LIMIT, ALREADY_LOST, SMALL, BIG = 2_000_000, -1_500_000, -100_000, -600_000  # paise


class ManualLimits(World):
    """₹15,000 is already lost today and one trade is open."""

    # The exception in rule 2. The last test shows that it is needed.
    unsaved_lock_may_be_forgotten = True

    async def setup(self) -> None:
        self.now, self.today, self.closed_pnl = 0, 1, ALREADY_LOST
        self.trades = {"first": SMALL}
        self.replies: dict[str, asyncio.Future[None]] = {}
        self.failed_at: dict[str, int] = {}
        self.locks: dict[str, bool] = {}
        self.disk = "works"
        self.priced, self.wrong = True, False
        self.orders = self.restarts = 0
        # Facts for the rules, measured out here and not taken from the monitor.
        self.locked_today = self.ever_past = self.seen_unpriced = self.disk_failed = False
        self.seconds_ignored = 0
        self.order_after_lock = self.careless_order = self.closed_twice = self.closed_early = False
        self.refused_close = self.closed_too_soon = self.locked_new_day = False
        self.start()

    def start(self) -> None:
        self.monitor = Monitor(LIMIT, self, self, lambda: self.now)
        self.look()

    def look(self) -> None:
        self.disk_failed = False
        self.monitor.step()

    async def close_world(self) -> None:
        await self.monitor.stop()

    # The broker.
    def day(self) -> tuple[str, int, list[tuple[str, int | None]]]:
        shown = [(t, (BIG if self.wrong else pnl) if self.priced else None) for t, pnl in self.trades.items()]
        self.wrong, self.seen_unpriced = False, not self.priced
        return str(self.today), self.closed_pnl, shown

    async def close(self, trade: str) -> None:
        self.closed_twice |= trade in self.replies
        self.closed_early |= not self.ever_past
        self.closed_too_soon |= self.now - self.failed_at.get(trade, -10_000) < 10_000
        reply = self.replies[trade] = asyncio.get_running_loop().create_future()
        try:
            await reply
        finally:
            self.replies.pop(trade, None)

    # The disk.
    def is_locked(self, day: str) -> bool:
        if self.disk == "cannot be read":
            self.disk_failed = True
            raise OSError("input/output error")
        return self.locks.get(day, False)

    def save(self, day: str, locked: bool) -> None:
        if self.disk == "full":
            self.disk_failed = True
            raise OSError("no space left on device")
        self.locks[day] = locked

    def state(self) -> Hashable:
        monitor, last = self.monitor, self.monitor.last

        def age(at: int | None) -> int | None:
            return None if at is None else min(self.now - at, 20_000)

        retries = tuple((t, max(at - self.now, 0)) for t, at in monitor.retry_at.items() if t in self.trades)
        failures = tuple((t, age(at)) for t, at in self.failed_at.items() if t in self.trades)
        return (
            (tuple(self.trades.items()), self.closed_pnl, self.priced, self.wrong, self.disk, self.today),
            (self.locks.get(str(self.today)), tuple(self.replies), failures, self.orders, self.restarts),
            (monitor.state.locked, age(monitor.state.past_since), monitor.loaded, monitor.saved, retries),
            last and (age(last.now), last.priced, last.past(LIMIT)),
            (self.locked_today, self.ever_past, self.seen_unpriced, self.disk_failed, self.seconds_ignored),
        )

    # What can happen.
    @event("6 seconds pass")
    async def wait(self) -> None:
        for _ in range(6):
            self.now += 1000
            past = self.closed_pnl + sum(self.trades.values()) <= -LIMIT
            self.ever_past |= past
            self.look()
            await asyncio.sleep(0)
            self.locked_today |= self.monitor.state.locked
            resting = {trade for trade, at in self.failed_at.items() if self.now - at <= 10_000}
            ignored = past and self.priced and set(self.trades) - set(self.replies) - resting
            self.seconds_ignored = self.seconds_ignored + 1 if ignored else 0
            self.refused_close |= not self.monitor.allows(65, -65) or not self.monitor.allows(-65, 65)

    @event(
        "the open trade falls: the day's loss is past the limit",
        when=lambda w: w.trades.get("first") == SMALL,
    )
    async def fall(self) -> None:
        self.trades["first"] = BIG

    @event("the open trade recovers", when=lambda w: w.trades.get("first") == BIG)
    async def recover(self) -> None:
        self.trades["first"] = SMALL

    @event("you send a new order", when=lambda w: w.orders < 1)
    async def order(self) -> None:
        self.orders += 1
        if self.monitor.allows(0, 65):
            self.order_after_lock |= self.locked_today
            self.careless_order |= self.seen_unpriced or self.disk_failed
            self.trades["second"] = 0

    @event("a close succeeds", when=lambda w: w.replies)
    async def close_succeeds(self) -> None:
        trade, reply = next(iter(self.replies.items()))
        self.closed_pnl += self.trades.pop(trade)
        reply.set_result(None)

    @event("a close fails", when=lambda w: w.replies)
    async def close_fails(self) -> None:
        trade, reply = next(iter(self.replies.items()))
        self.failed_at[trade] = self.now
        reply.set_exception(ConnectionError("rejected"))

    @event("a close succeeds but the reply is lost", when=lambda w: w.replies)
    async def reply_lost(self) -> None:
        trade, reply = next(iter(self.replies.items()))
        self.closed_pnl += self.trades.pop(trade)
        reply.set_exception(TimeoutError())

    @event("the app restarts", when=lambda w: w.restarts < 1)
    async def restart(self) -> None:
        self.restarts += 1
        self.seconds_ignored, self.failed_at = 0, {}  # the new process gets its own time to react
        await self.monitor.stop()
        if self.unsaved_lock_may_be_forgotten:
            self.locked_today = self.locks.get(str(self.today), False)
        self.start()

    @event("one wrong price shows a big loss", when=lambda w: not w.wrong)
    async def wrong_price(self) -> None:
        self.wrong = True

    @event("a price goes missing", when=lambda w: w.priced)
    async def lose_price(self) -> None:
        self.priced = False

    @event("the price is back", when=lambda w: not w.priced)
    async def find_price(self) -> None:
        self.priced = True

    @event("the disk fills up", when=lambda w: w.disk == "works")
    async def fill_disk(self) -> None:
        self.disk = "full"

    @event("the saved lock cannot be read", when=lambda w: w.disk == "works")
    async def break_disk(self) -> None:
        self.disk = "cannot be read"

    @event("the disk works again", when=lambda w: w.disk != "works")
    async def fix_disk(self) -> None:
        self.disk = "works"

    @event("the next day starts", when=lambda w: w.today < 2 and not w.replies)
    async def next_day(self) -> None:
        self.today += 1
        self.closed_pnl, self.trades, self.failed_at = 0, {"first": SMALL}, {}
        self.ever_past = self.wrong = False
        self.seconds_ignored = 0
        self.look()
        self.locked_today = self.locked_new_day = self.monitor.state.locked

    # The rules in rules.md, by number.
    @rule("1, 3, 5, 8: a real loss past the limit is being closed")
    def is_closing(self) -> bool:
        return self.seconds_ignored < 8

    @rule("2: once locked, no new order goes out that day")
    def stays_locked(self) -> bool:
        return not self.order_after_lock

    @rule("3: the same trade is never closed twice at once")
    def closes_once(self) -> bool:
        return not self.closed_twice

    @rule("4: one wrong price never closes a trade")
    def not_early(self) -> bool:
        return not self.closed_early

    @rule("6: no new order while a price is missing or the lock cannot be read or saved")
    def careful(self) -> bool:
        return not self.careless_order

    @rule("7: an order that only closes is never refused")
    def lets_you_out(self) -> bool:
        return not self.refused_close

    @rule("8: a failed close is not tried again for 10 seconds")
    def patient(self) -> bool:
        return not self.closed_too_soon

    @rule("9: the next day starts unlocked")
    def starts_fresh(self) -> bool:
        return not self.locked_new_day


def test_every_order_of_events() -> None:
    report = explore(ManualLimits, DEPTH, max_sequences=400_000)
    print(report.text())
    assert report.complete, report.text()
    assert not report.broken, report.text()


def test_the_exception_in_rule_2_is_needed() -> None:
    class WithoutException(ManualLimits):
        unsaved_lock_may_be_forgotten = False

    report = explore(WithoutException, 7, max_sequences=400_000)
    print(report.text())
    assert list(report.broken) == ["2: once locked, no new order goes out that day"]
