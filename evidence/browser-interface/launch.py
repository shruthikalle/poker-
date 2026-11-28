"""Local known-answer rooms for browser verification."""

from dataclasses import replace

from poker.rooms import RoomManager
from poker.server import create_app
from server.clock import SECOND
from server.fixtures import ManualClock, fixed_deck, fixed_pdf_deck


def fixture(scenario, *, turn=30 * SECOND, grace=3 * SECOND):
    return create_app(
        RoomManager(
            code_factory=lambda: "FRIEND42", deck=fixed_deck(scenario), ruleset="legacy"
        ),
        turn_duration=turn,
        grace_duration=grace,
    )


def showdown():
    return fixture("showdown")


def tie():
    return fixture("tie")


def pdf():
    return create_app(
        RoomManager(
            code_factory=lambda: "PDFROOM", deck=fixed_pdf_deck(), ruleset="pdf"
        )
    )


def timeout():
    return fixture("showdown", turn=900_000_000)


def expiry():
    return fixture("showdown", grace=650_000_000)


def room_lifecycle():
    """Use the normal PDF app with a shorter disconnect grace for live checks."""
    return create_app(grace_duration=SECOND)


def public_history():
    """Serve the real application behind a deterministic browser-test clock."""
    clock = ManualClock()
    app = create_app(
        RoomManager(deck=fixed_pdf_deck()),
        clock=clock,
        turn_duration=6 * SECOND,
        grace_duration=3 * SECOND,
    )

    @app.post("/_fixture/advance-clock/{seconds}", status_code=204)
    async def advance_clock(seconds: int) -> None:
        clock.advance_to(clock.now_ns() + seconds * SECOND)

    return app


class ShortStackRoom(RoomManager):
    """Supply a reachable terminal accounting boundary without playing earlier hands."""

    def join(self, room_code):
        with self.synchronized():
            admission = super().join(room_code)
            dealt = self.snapshot()
            assert dealt is not None and dealt.hand is not None
            self.commit_hand(dealt, replace(dealt.hand, stacks=(10, 375)))
            return admission


def short_stack():
    return create_app(
        ShortStackRoom(
            code_factory=lambda: "FRIEND42",
            deck=fixed_deck("showdown"),
            ruleset="legacy",
        )
    )
