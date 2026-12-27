// Hidden from the reader of rules.md: the same rules, in a form that can be proved.
const CONFIRM: int := 5000  // milliseconds
const MAX_AGE: int := 5000  // milliseconds

datatype Option<T> = None | Some(value: T)
datatype Trade = Trade(id: string, pnl: Option<int>, closing: bool)
datatype Look = Look(now: int, closedPnl: int, trades: seq<Trade>)
datatype State = State(locked: bool, pastSince: Option<int>)
datatype Action = Close(id: string) | Save(locked: bool)

// ---------- The decisions ----------
predicate Known(trades: seq<Trade>) { forall t :: t in trades ==> t.pnl.Some? }

function OpenPnl(trades: seq<Trade>): int
  requires Known(trades)
{ if |trades| == 0 then 0 else trades[0].pnl.value + OpenPnl(trades[1..]) }

predicate Past(look: Look, limit: int)
{ Known(look.trades) && look.closedPnl + OpenPnl(look.trades) <= -limit }

function Next(s: State, look: Look, limit: int): State
{
  var since := if !Past(look, limit) then None
               else if s.pastSince.Some? then s.pastSince else Some(look.now);
  State(s.locked || (since.Some? && look.now - since.value >= CONFIRM), since)
}

function Closes(trades: seq<Trade>): seq<Action>
{ if |trades| == 0 then []
  else (if trades[0].closing then [] else [Close(trades[0].id)]) + Closes(trades[1..]) }

function Actions(s: State, look: Look): seq<Action>
{ (if s.locked then Closes(look.trades) else []) + [Save(s.locked)] }

predicate OnlyCloses(position: int, order: int)
{ (order < 0 && position + order >= 0) || (order > 0 && position + order <= 0) }

predicate Allows(s: State, last: Option<Look>, now: int, limit: int, saved: bool, position: int, order: int)
{
  OnlyCloses(position, order) ||
  (!s.locked && saved && last.Some? && now - last.value.now <= MAX_AGE
   && Known(last.value.trades) && !Past(last.value, limit))
}

function After(lockedOnDisk: bool, day: seq<Look>, limit: int): State
{ if |day| == 0 then State(lockedOnDisk, None)
  else Next(After(lockedOnDisk, day[..|day|-1], limit), day[|day|-1], limit) }

// ---------- The rules, about a whole day of any length ----------
ghost predicate InOrder(day: seq<Look>)
{ forall i, j :: 0 <= i <= j < |day| ==> day[i].now <= day[j].now }

ghost predicate PastFrom(day: seq<Look>, i: int, j: int, limit: int)
  requires 0 <= i <= j < |day|
{ forall k :: i <= k <= j ==> Past(day[k], limit) }

ghost predicate FiveSecondsPast(day: seq<Look>, limit: int)
{ exists i, j :: 0 <= i <= j < |day| && PastFrom(day, i, j, limit) && day[j].now - day[i].now >= CONFIRM }

ghost predicate SinceIsRight(day: seq<Look>, since: Option<int>, limit: int)
{
  match since
  case None => |day| == 0 || !Past(day[|day|-1], limit)
  case Some(t) => exists i :: 0 <= i < |day| && PastFrom(day, i, |day|-1, limit)
                    && day[i].now == t && (i == 0 || !Past(day[i-1], limit))
}

// Rule 1: locked exactly when the loss was past the limit for 5 unbroken seconds (or it was on disk).
lemma Rule1(lockedOnDisk: bool, day: seq<Look>, limit: int)
  requires InOrder(day)
  ensures After(lockedOnDisk, day, limit).locked <==> lockedOnDisk || FiveSecondsPast(day, limit)
  ensures SinceIsRight(day, After(lockedOnDisk, day, limit).pastSince, limit)
{
  if |day| > 0 {
    var n := |day| - 1;
    var before, x := day[..n], day[n];
    Rule1(lockedOnDisk, before, limit);
    var s := After(lockedOnDisk, before, limit);
    var s' := Next(s, x, limit);
    if FiveSecondsPast(before, limit) {
      var i, j :| 0 <= i <= j < |before| && PastFrom(before, i, j, limit) && before[j].now - before[i].now >= CONFIRM;
      assert PastFrom(day, i, j, limit);
    }
    if Past(x, limit) {
      var start: int;
      if s.pastSince.Some? {
        var i :| 0 <= i < |before| && PastFrom(before, i, |before|-1, limit)
          && before[i].now == s.pastSince.value && (i == 0 || !Past(before[i-1], limit));
        start := i;
      } else { start := n; }
      assert PastFrom(day, start, n, limit);
      assert day[start].now == s'.pastSince.value;
      assert start == 0 || !Past(day[start-1], limit);
      if FiveSecondsPast(day, limit) && !FiveSecondsPast(before, limit) {
        var i, j :| 0 <= i <= j < |day| && PastFrom(day, i, j, limit) && day[j].now - day[i].now >= CONFIRM;
        if j < n { assert PastFrom(before, i, j, limit); assert false; }
        assert i >= start;
      }
    } else if FiveSecondsPast(day, limit) {
      var i, j :| 0 <= i <= j < |day| && PastFrom(day, i, j, limit) && day[j].now - day[i].now >= CONFIRM;
      assert j < n;
      assert PastFrom(before, i, j, limit);
    }
  }
}

// Rule 2: whatever comes later that day, locked stays locked, also after a restart from disk.
lemma Rule2(lockedOnDisk: bool, day: seq<Look>, later: seq<Look>, limit: int)
  requires After(lockedOnDisk, day, limit).locked
  ensures After(lockedOnDisk, day + later, limit).locked
  ensures After(true, later, limit).locked
{
  if |later| == 0 { assert day + later == day; }
  else {
    var most := later[..|later|-1];
    Rule2(lockedOnDisk, day, most, limit);
    assert (day + later)[..|day + later|-1] == day + most;
  }
}

lemma ClosesAreRight(trades: seq<Trade>)
  ensures forall t :: t in trades && !t.closing ==> Close(t.id) in Closes(trades)
  ensures forall a :: a in Closes(trades) ==> a.Close? && exists t :: t in trades && !t.closing && t.id == a.id
{ if |trades| > 0 { ClosesAreRight(trades[1..]); } }

// Rules 3, 4 and 5.
lemma Rules345(s: State, look: Look)
  ensures s.locked ==> forall t :: t in look.trades && !t.closing ==> Close(t.id) in Actions(s, look)
  ensures forall id :: Close(id) in Actions(s, look) ==>
            s.locked && exists t :: t in look.trades && !t.closing && t.id == id
  ensures var a := Actions(s, look); a[|a|-1] == Save(s.locked) && forall i :: 0 <= i < |a|-1 ==> a[i].Close?
{ ClosesAreRight(look.trades); }

// Rules 6 and 7.
lemma Rules67(s: State, last: Option<Look>, now: int, limit: int, saved: bool, position: int, order: int)
  ensures OnlyCloses(position, order) ==> Allows(s, last, now, limit, saved, position, order)
  ensures !OnlyCloses(position, order) && (s.locked || !saved || last.None? || now - last.value.now > MAX_AGE
            || !Known(last.value.trades) || Past(last.value, limit))
          ==> !Allows(s, last, now, limit, saved, position, order)
{}
