"""Realistic mistakes that the tests must notice: name, file, right, wrong."""

PAST = "self.closed_pnl + sum(pnls) <= -limit"
CONFIRMED = "look.now - since >= CONFIRM_MS"
READ = "        except OSError:\n            return  # tried again at the next look\n"
SAVE_FIRST = "        self.save(day)\n        if not self.saved:\n            return\n"

BUGS = [
    ("locks at once instead of after 5 seconds", "limits.py", CONFIRMED, "True"),
    ("locks a moment too late", "limits.py", CONFIRMED, "look.now - since > CONFIRM_MS"),
    ("misses a loss of exactly the limit", "limits.py", PAST, "self.closed_pnl + sum(pnls) < -limit"),
    ("ignores very large losses", "limits.py", PAST, f"{PAST} and self.closed_pnl > -100_000_000"),
    ("a missing price counts as zero", "limits.py", "len(pnls) == len(self.trades) and ", ""),
    ("unlocks when the trade recovers", "limits.py", "return State(state.locked)\n", "return State(False)\n"),
    ("closes a trade that is already being closed", "limits.py", " if not trade.closing]", "]"),
    ("trusts an old look", "limits.py", " or now - last.now > MAX_AGE_MS", ""),
    (
        "will not let you close your own trade",
        "limits.py",
        "    if only_closes(position, order):\n        return True\n",
        "",
    ),
    (
        "a full disk keeps the losing trade open",
        "monitor.py",
        "        for trade in to_close(self.state, look):",
        SAVE_FIRST + "        for trade in to_close(self.state, look):",
    ),
    ("a full disk goes unnoticed", "monitor.py", "        self.saved = False\n", ""),
    ("an unreadable lock stops everything", "monitor.py", READ, READ.replace("return  #", "raise  #")),
    ("an unreadable lock is overwritten", "monitor.py", "not self.loaded and not self.state.locked", "False"),
    ("a restart forgets the lock", "monitor.py", "locked = self.disk.is_locked(day)", "locked = False"),
    (
        "the lock lasts into the next day",
        "monitor.py",
        "day, State(locked=False), False",
        "day, self.state, False",
    ),
    ("tries a failed close again at once", "monitor.py", " or now < self.retry_at.get(trade, now)", ""),
    (
        "never tries a failed close again",
        "monitor.py",
        "self.clock_ms() + RETRY_MS",
        "self.clock_ms() + 10**12",
    ),
]
