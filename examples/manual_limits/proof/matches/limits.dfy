// limits.py gives the same answers as the proved decisions, for every input.
// `murphylaw check` writes ../generated-dfy/limits.dfy from limits.py.
include "../limits.dfy"
include "../generated-dfy/limits.dfy"

// ---------- The same values on both sides ----------
function ToOption<T>(value: limits.Option<T>): Option<T> { if value.None? then None else Some(value.value) }
function ToTrade(trade: limits.Trade): Trade { Trade(trade.id, ToOption(trade.pnl), trade.closing) }
function ToTrades(trades: seq<limits.Trade>): seq<Trade>
{ if |trades| == 0 then [] else [ToTrade(trades[0])] + ToTrades(trades[1..]) }
function ToLook(look: limits.Look): Look { Look(look.now, look.closed_pnl, ToTrades(look.trades)) }
function ToState(state: limits.State): State { State(state.locked, ToOption(state.past_since)) }
function ToLast(last: limits.Option<limits.Look>): Option<Look>
{ if last.None? then None else Some(ToLook(last.value)) }

// The trades that a list of actions closes, in order.
function Closed(actions: seq<Action>): seq<string>
{ if |actions| == 0 then [] else (if actions[0].Close? then [actions[0].id] else []) + Closed(actions[1..]) }

// ---------- The same answers ----------
lemma Same_Look_priced(self: limits.Look)
  ensures limits.Look_priced(self) == Known(ToLook(self).trades)
{ SamePriced(self.trades); }

lemma SamePriced(trades: seq<limits.Trade>)
  ensures (forall trade :: trade in trades ==> trade.pnl.Some?) <==> Known(ToTrades(trades))
{ if |trades| > 0 { SamePriced(trades[1..]); assert trades == [trades[0]] + trades[1..]; } }

lemma SamePnls(trades: seq<limits.Trade>)
  ensures var pnls := limits.Look_past_list1(trades);
    |pnls| <= |trades| && (|pnls| == |trades| <==> Known(ToTrades(trades)))
    && (Known(ToTrades(trades)) ==> limits.Sum(pnls) == OpenPnl(ToTrades(trades)))
{ if |trades| > 0 { SamePnls(trades[1..]); } }

lemma Same_Look_past(self: limits.Look, limit: int)
  ensures limits.Look_past(self, limit) == Past(ToLook(self), limit)
{ SamePnls(self.trades); }

lemma Same_after_look(state: limits.State, look: limits.Look, limit: int)
  ensures ToState(limits.after_look(state, look, limit)) == Next(ToState(state), ToLook(look), limit)
{ Same_Look_past(look, limit); }

lemma SameCloses(trades: seq<limits.Trade>, locked: bool)
  ensures Closed(Closes(ToTrades(trades)) + [Save(locked)]) == limits.to_close_list1(trades)
{
  if |trades| > 0 {
    SameCloses(trades[1..], locked);
    var rest := Closes(ToTrades(trades)[1..]) + [Save(locked)];
    if trades[0].closing { assert Closes(ToTrades(trades)) + [Save(locked)] == rest; }
    else { assert Closes(ToTrades(trades)) + [Save(locked)] == [Close(trades[0].id)] + rest; }
  }
}

lemma Same_to_close(state: limits.State, look: limits.Look)
  ensures limits.to_close(state, look) == Closed(Actions(ToState(state), ToLook(look)))
{ if state.locked { SameCloses(look.trades, true); } }

lemma Same_only_closes(position: int, order: int)
  ensures limits.only_closes(position, order) == OnlyCloses(position, order)
{}

lemma Same_allows(state: limits.State, last: limits.Option<limits.Look>, now: int, limit: int, saved: bool,
                  position: int, order: int)
  ensures limits.allows(state, last, now, limit, saved, position, order)
       == Allows(ToState(state), ToLast(last), now, limit, saved, position, order)
{ if last.Some? { Same_Look_priced(last.value); Same_Look_past(last.value, limit); } }
