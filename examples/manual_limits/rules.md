# Manual loss limits

You trade by hand and set a limit of ₹20,000 on what you can lose in one day. ₹15,000 is already lost
and one trade is still open. If that trade takes the day's loss to ₹20,000, the app closes it and locks
itself: no new trades until tomorrow.

The app looks at the day's profit and loss once a second.

## Rules

1. The app locks when every look for 5 seconds has shown a loss at or past the limit, and for no other
   reason. The loss is that of closed and open trades together.
2. Once locked, it stays locked for the rest of that day, whatever happens, even after a restart.
   Exception: if the lock could not be saved because the disk was full, a restart can forget it.
3. Once locked, every open trade is closed. A trade that is already being closed is not closed again.
4. Nothing is closed before the app is locked, so one wrong price never closes a trade.
5. Closing comes before saving the lock, so a full disk cannot keep a losing trade open.
6. A new order is refused when the app is locked, the loss is at or past the limit, a price is missing,
   the last look is more than 5 seconds old, or the lock cannot be read or saved.
7. An order that only makes a position smaller is never refused.
8. A close that failed is tried again after 10 seconds.
9. The next day starts unlocked.

## What can go wrong

- The app restarts.
- One price is wrong, or a price is missing.
- The disk is full, or the saved lock cannot be read.
- A close fails, or it works but the reply is lost.

## Choices

- While a price is missing the loss is unknown, so the app does not lock and closes nothing. It does refuse
  new orders.

Status: DRAFT, not approved
