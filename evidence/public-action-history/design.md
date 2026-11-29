# Public action history design

The two partners approved current-hand retention, the public event allowlist,
and an additive gameplay snapshot field. The application owns recording and
presentation. The engine and its interface supply authoritative transitions.

| Approach | Result and trade-off |
| --- | --- |
| Browser-local log | Own clicks can supply intent, but a missed message, a different client, an automatic action, or a refresh can leave a different record. |
| Infer events from outgoing snapshots | Public stacks and pot help when all snapshots arrive. A street change clears contributions, and settlement can clear the pot or credit the paying player in the same transition. Snapshot inference lacks the accepted action and actor. |
| Record accepted transitions on the server | The coordinator already has the accepted move, authenticated player, prior state, and resulting state. Staging the event batch at that point permits exact results and ordered recovery through the existing room lock. |

The selected design stores an immutable event tuple alongside the current
immutable hand. The initial deal and blinds are staged before publishing
the guest seat. The coordinator stages the next hand, history and timing
before replacing the room under its existing synchronization boundary.
Action acknowledgments and snapshots keep their existing enqueue order.
When an exception occurs in event construction, the hand, replay ledger,
and timers stay at the previous committed transition. Network sends remain
outside the lock. Seat replacement, scheduler generations, and room release
reuse the existing authority checks.

## Exact amounts and retention

A legal bet or raise leaves the other seat a response, so the acting
stack decrease gives its exact payment. A call can settle immediately.
Its payment is the highest street contribution before the call minus the
acting seat's prior contribution. Checks and folds pay zero. The event pot
is the prior pot plus that amount. Settlement payout is each seat's new
stack minus its old stack, plus that seat's payment if it was the actor.
This derives the recorded payouts from the engine transition even when the
actor wins the pot after paying. No bet size, raise cap, evaluation, split,
or blind amount is recomputed from poker rules for history.

The preflop maximum includes the small blind's initial call, the big
blind's raise option, all raises, and the final call. For PDF rules, that is
five preflop actions. Each later street can include one check, an opening
bet, three raises and a call, for six actions. This totals 23 actions.
Legacy permits two raises per street, giving four plus three times five,
or 19 actions. One hand start, two blinds, three reveals, one settlement,
and one match ending add at most eight events. The resulting limits are
31 PDF events and 27 legacy events. Both limits are reached in the
reproducible test. A separate archive or cap does not gate accepted moves.

Complete snapshots trade a few kilobytes for recovery without a second
protocol, replay cursor, or gap-fill buffer. The [measured comparisons](verification.md)
include a client that missed intermediate messages and two hands that
reach the bounds. The inbound WebSocket size limit applies to commands.
History is cleared on a new deal or room retirement. It includes newly
public board cards only, including at showdown.
