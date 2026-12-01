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


def traced_room_lifecycle():
    """Record lifecycle metadata in the dedicated fixture subprocess."""
    import asyncio
    import json
    from contextlib import asynccontextmanager, suppress
    from itertools import count
    from os import environ
    from time import monotonic_ns

    from fastapi import WebSocket
    from uvicorn.protocols.websockets.websockets_sansio_impl import (
        WebSocketsSansIOProtocol,
    )

    from server.connections import Connection
    from server.coordinator import GameCoordinator

    path = environ["POKER_ROLLOVER_TRACE"]
    detailed = environ.get("POKER_ROLLOVER_TRACE_RUNTIME") == "1"
    aliases = count(1)

    def trace(event, **data):
        with open(path, "a", encoding="utf-8") as output:
            output.write(
                json.dumps(
                    {"side": "server", "ns": monotonic_ns(), "event": event, **data}
                )
                + "\n"
            )

    attach, timing, terminal = (
        GameCoordinator.attach,
        GameCoordinator._set_timing,
        GameCoordinator.terminal_command,
    )
    enqueue, close = Connection.request_close, WebSocket.close
    receive = WebSocket.receive
    keepalive_timeout = WebSocketsSansIOProtocol.keepalive_timeout

    def traced_attach(self, token, connection):
        alias = next(aliases)
        connection.websocket.scope["fixture_alias"] = alias
        seat = attach(self, token, connection)
        trace("authentication", socket=alias, room=self._rooms.generation, seat=seat)
        return seat

    def traced_timing(self, updated):
        if updated != self._timing:
            room = self._rooms.snapshot()
            trace(
                "timing",
                room=self._rooms.generation,
                revision=room.revision if room else None,
                deadline=updated.next_deadline,
                terminal=updated.terminal_at,
                acknowledgments=len(updated.acknowledged),
            )
        return timing(self, updated)

    def traced_terminal(self, seat, connection, *, release):
        before = self._rooms.generation
        terminal(self, seat, connection, release=release)
        trace(
            "release" if release else "acknowledge",
            room=before,
            seat=seat,
            retired=self._rooms.generation != before,
        )

    def traced_enqueue(self, code):
        trace(
            "close_requested",
            socket=self.websocket.scope.get("fixture_alias"),
            room=self.generation,
            code=code,
        )
        return enqueue(self, code)

    async def traced_close(self, code=1000, reason=None):
        metadata = {"socket": self.scope.get("fixture_alias"), "code": code}
        trace("close_write_attempt", **metadata)
        try:
            await close(self, code=code, reason=reason)
        except Exception as error:
            trace("close_write_failed", error=type(error).__name__, **metadata)
            raise
        trace("close_write_returned", **metadata)

    async def traced_receive(self):
        frame = await receive(self)
        if frame["type"] == "websocket.disconnect":
            trace(
                "transport_disconnect",
                socket=self.scope.get("fixture_alias"),
                code=frame["code"],
            )
        return frame

    def traced_keepalive_timeout(self):
        if detailed:
            trace("transport_keepalive_timeout", **transport_metadata(self))
        else:
            trace("transport_keepalive_timeout")
        return keepalive_timeout(self)

    def transport_metadata(transport):
        return {
            "socket": getattr(transport, "scope", {}).get("fixture_alias"),
            "pending_inbound": transport.queue.qsize(),
            "writable": transport.writable.is_set(),
        }

    app = room_lifecycle()
    if detailed:
        protocol = WebSocketsSansIOProtocol
        ping, pong, lost = (
            protocol.send_keepalive_ping,
            protocol.handle_pong,
            protocol.connection_lost,
        )
        write = Connection._write

        def traced_ping(self):
            ping(self)
            if self.pending_ping_payload is not None:
                trace("transport_ping", **transport_metadata(self))

        def traced_pong(self, frame):
            outstanding = self.pending_ping_payload is not None
            pong(self, frame)
            if outstanding and self.pending_ping_payload is None:
                trace(
                    "transport_pong",
                    rtt_ms=self.last_ping_rtt * 1000,
                    **transport_metadata(self),
                )

        def traced_lost(self, exc):
            trace(
                "transport_lost",
                error=type(exc).__name__ if exc else None,
                **transport_metadata(self),
            )
            return lost(self, exc)

        async def traced_write(self):
            def writer_event(event):
                trace(
                    event,
                    socket=self.websocket.scope.get("fixture_alias"),
                    room=self.generation,
                    pending_outbound=self.queue.qsize(),
                    closing=self.closing.is_set(),
                )

            writer_event("writer_start")
            try:
                await write(self)
            finally:
                writer_event("writer_exit")

        async def sample_loop():
            loop = asyncio.get_running_loop()
            while True:
                target = loop.time() + 5
                await asyncio.sleep(5)
                trace("event_loop_sample", delay_ms=max(0, loop.time() - target) * 1000)

        lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def traced_lifespan(app):
            async with lifespan(app):
                sampler = asyncio.create_task(sample_loop())
                trace("lifespan_start")
                try:
                    yield
                finally:
                    sampler.cancel()
                    with suppress(asyncio.CancelledError):
                        await sampler
                    trace("lifespan_end")

        app.router.lifespan_context = traced_lifespan
        protocol.send_keepalive_ping = traced_ping
        protocol.handle_pong = traced_pong
        protocol.connection_lost = traced_lost
        Connection._write = traced_write

    GameCoordinator.attach = traced_attach
    GameCoordinator._set_timing = traced_timing
    GameCoordinator.terminal_command = traced_terminal
    Connection.request_close = traced_enqueue
    WebSocket.close = traced_close
    WebSocket.receive = traced_receive
    WebSocketsSansIOProtocol.keepalive_timeout = traced_keepalive_timeout
    return app


def public_history(ruleset="pdf"):
    """Serve the real application behind a deterministic browser-test clock."""
    clock = ManualClock()
    app = create_app(
        RoomManager(deck=fixed_pdf_deck(), ruleset=ruleset),
        clock=clock,
        turn_duration=6 * SECOND,
        grace_duration=3 * SECOND,
    )

    @app.post("/_fixture/advance-clock/{seconds}", status_code=204)
    async def advance_clock(seconds: int) -> None:
        clock.advance_to(clock.now_ns() + seconds * SECOND)

    return app


def stack_history():
    return public_history("stack_percent")


def stack_tie():
    prefix = ("Jh", "Jd", "Tc", "Td", "3c", "As", "Ad", "Kc", "4c", "Qd", "5c", "2c")
    deck = prefix + tuple(card for card in fixed_pdf_deck() if card not in prefix)
    return create_app(RoomManager(deck=deck, ruleset="stack_percent"))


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
