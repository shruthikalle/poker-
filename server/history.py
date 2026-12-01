"""Project committed poker transitions to ordered, public hand events."""

from dataclasses import dataclass

from poker.engine import GameState, Player

from .timers import MatchResult

PublicValue = str | int | bool | None | tuple[str, ...]


@dataclass(frozen=True)
class Event:
    kind: str
    revision: int
    street: str
    fields: tuple[tuple[str, PublicValue], ...]

    def wire(self, sequence: int) -> dict[str, object]:
        return {
            "seq": sequence,
            "revision": self.revision,
            "street": self.street,
            "kind": self.kind,
            **{
                key: list(value) if isinstance(value, tuple) else value
                for key, value in self.fields
            },
        }


History = tuple[Event, ...]


def _event(kind: str, revision: int, street: str, **fields: PublicValue) -> Event:
    return Event(kind, revision, street, tuple(fields.items()))


def deal_events(hand: GameState, revision: int) -> History:
    small, big = ("A", "B") if hand.button == "A" else ("B", "A")
    small_amount, big_amount = (
        hand.contributions if small == "A" else hand.contributions[::-1]
    )
    return (
        _event("hand_started", revision, "preflop", dealer=hand.button),
        _event(
            "blind_posted",
            revision,
            "preflop",
            seat=small,
            blind="small",
            amount=small_amount,
            pot=small_amount,
        ),
        _event(
            "blind_posted",
            revision,
            "preflop",
            seat=big,
            blind="big",
            amount=big_amount,
            pot=hand.pot,
        ),
    )


def transition_events(
    before: GameState,
    after: GameState,
    revision: int,
    seat: Player,
    action: str,
    *,
    automatic: bool,
) -> History:
    if before.hand_number != after.hand_number:
        return deal_events(after, revision)
    if action == "ready":
        return ()

    index = 0 if seat == "A" else 1
    amount = 0
    if action == "call":
        # Call can settle immediately. The prior street balances give the
        # exact payment even when contributions and pot are reset.
        amount = max(before.contributions) - before.contributions[index]
    elif action == "all_in":
        amount = before.stacks[index]
    elif action in ("bet", "raise"):
        # These actions leave a response pending, so no payout is mixed in.
        amount = before.stacks[index] - after.stacks[index]
    pot = before.pot + amount
    events = [
        _event(
            "action",
            revision,
            before.phase,
            seat=seat,
            action=action,
            amount=amount,
            pot=pot,
            automatic=automatic,
        )
    ]
    settlement = after.settlement
    if settlement is not None:
        for recipient, refund in zip(("A", "B"), settlement.refunds, strict=True):
            if refund:
                events.append(
                    _event(
                        "uncalled_refunded",
                        revision,
                        before.phase,
                        seat=recipient,
                        amount=refund,
                        pot=settlement.pot,
                    )
                )
    for street, start, end in (("flop", 0, 3), ("turn", 3, 4), ("river", 4, 5)):
        if len(before.board) < end <= len(after.board):
            events.append(
                _event("board_revealed", revision, street, cards=after.board[start:end])
            )
    if after.phase in ("finished", "showdown"):
        assert settlement is not None
        assert settlement.pot + sum(settlement.refunds) == pot
        events.append(
            _event(
                "hand_settled",
                revision,
                "river" if after.phase == "showdown" else before.phase,
                outcome="showdown" if after.phase == "showdown" else "fold",
                winner=after.winner,
                pot=settlement.pot,
                payout_a=settlement.payouts[0],
                payout_b=settlement.payouts[1],
            )
        )
    return tuple(events)


def match_event(
    history: History, hand: GameState, revision: int, result: MatchResult
) -> Event:
    return _event(
        "match_ended",
        revision,
        history[-1].street,
        reason="closed" if result.reason == "engine_error" else result.reason,
        winner=result.winner,
        pot=hand.pot,
    )
