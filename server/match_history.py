"""Bounded public settlement summaries and realized match statistics."""

from dataclasses import dataclass, replace

from poker.engine import GameState, Player

from .history import Event

RETENTION = 50
Chips = tuple[int, int]


def seat_chips(values: Chips) -> dict[str, int]:
    return {"A": values[0], "B": values[1]}


@dataclass(frozen=True)
class CompletedHand:
    hand_id: int
    dealer: Player
    revision: int
    street: str
    outcome: str
    winner: Player | None
    automatic: bool
    pot: int
    payouts: Chips
    starting_stacks: Chips
    ending_stacks: Chips
    board: tuple[str, ...]
    refunds: Chips | None = None

    @property
    def net(self) -> Chips:
        start_a, start_b = self.starting_stacks
        end_a, end_b = self.ending_stacks
        return end_a - start_a, end_b - start_b

    def wire(self) -> dict[str, object]:
        return {
            "hand_id": self.hand_id,
            "dealer": self.dealer,
            "revision": self.revision,
            "street": self.street,
            "outcome": self.outcome,
            "winner": self.winner,
            "automatic": self.automatic,
            "pot": self.pot,
            "payouts": seat_chips(self.payouts),
            "starting_stacks": seat_chips(self.starting_stacks),
            "ending_stacks": seat_chips(self.ending_stacks),
            "net": seat_chips(self.net),
            "board": list(self.board),
            **(
                {"refunds": seat_chips(self.refunds)}
                if self.refunds is not None
                else {}
            ),
        }


@dataclass(frozen=True)
class MatchArchive:
    opening: Chips | None = None
    hands: tuple[CompletedHand, ...] = ()
    wins: Chips = (0, 0)
    ties: int = 0
    showdowns: int = 0
    folds: int = 0
    automatic_folds: int = 0
    net: Chips = (0, 0)
    largest_pot: int = 0

    def deal(self, hand: GameState) -> "MatchArchive":
        # The engine exposes an already-dealt state. Add back its exact blinds.
        opening = (
            hand.stacks[0] + hand.contributions[0],
            hand.stacks[1] + hand.contributions[1],
        )
        if self.hands and opening != self.hands[-1].ending_stacks:
            raise RuntimeError("opening stacks disagree with the preceding settlement")
        return replace(self, opening=opening)

    def record(self, hand: CompletedHand) -> "MatchArchive":
        if self.hands and hand.hand_id <= self.hands[-1].hand_id:
            raise RuntimeError("completed-hand order did not advance")
        if (
            self.opening != hand.starting_stacks
            or sum(hand.net) != 0
            or sum(hand.payouts) != hand.pot
        ):
            raise RuntimeError("completed-hand accounting does not reconcile")
        return replace(
            self,
            hands=(*self.hands[-(RETENTION - 1) :], hand),
            wins=(
                self.wins[0] + (hand.winner == "A"),
                self.wins[1] + (hand.winner == "B"),
            ),
            ties=self.ties + (hand.winner is None),
            showdowns=self.showdowns + (hand.outcome == "showdown"),
            folds=self.folds + (hand.outcome == "fold"),
            automatic_folds=self.automatic_folds + hand.automatic,
            net=(self.net[0] + hand.net[0], self.net[1] + hand.net[1]),
            largest_pot=max(self.largest_pot, hand.pot),
        )

    def settle(
        self, hand: GameState, settlement: Event, *, automatic: bool
    ) -> "MatchArchive":
        fields = dict(settlement.fields)
        assert self.opening is not None and settlement.kind == "hand_settled"
        pot, a, b = (fields[key] for key in ("pot", "payout_a", "payout_b"))
        assert type(pot) is int and type(a) is int and type(b) is int
        outcome = fields["outcome"]
        assert outcome in ("fold", "showdown")
        assert hand.settlement is not None
        return self.record(
            CompletedHand(
                hand.hand_number,
                hand.button,
                settlement.revision,
                settlement.street,
                outcome,
                hand.winner,
                automatic and outcome == "fold",
                pot,
                (a, b),
                self.opening,
                hand.stacks,
                hand.board,
                hand.settlement.refunds if hand.ruleset == "stack_percent" else None,
            )
        )

    def statistics(self) -> dict[str, object]:
        completed = self.showdowns + self.folds
        retained = len(self.hands)
        return {
            "completed": completed,
            "wins": seat_chips(self.wins),
            "ties": self.ties,
            "showdowns": self.showdowns,
            "folds": self.folds,
            "automatic_folds": self.automatic_folds,
            "net": seat_chips(self.net),
            "largest_pot": self.largest_pot,
            "retained": retained,
            "evicted": completed - retained,
        }
