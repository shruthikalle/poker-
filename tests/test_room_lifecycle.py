"""Exercise room retirement with the real coordinator and a monotonic clock."""

import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from poker.rooms import AdmissionExpired, RoomManager
from poker.server import create_app
from server.clock import SECOND
from server.connections import ROOM_RETIRED_CLOSE, Connection
from server.coordinator import GameCoordinator
from server.fixtures import ManualClock
from test_coordinator import FakeSocket, action, ready


class Table:
    def __init__(self, *, ruleset="pdf"):
        self.rooms = RoomManager(code_factory=lambda: "TESTROOM", ruleset=ruleset)
        self.clock = ManualClock()
        self.game = GameCoordinator(self.rooms, clock=self.clock)

    def connect(self, admission, socket=None):
        connection = Connection(socket, gameplay=True)
        assert self.game.attach(admission.session_token, connection) == admission.seat
        return connection

    def play(self, unit=10):
        self.host = self.rooms.create(unit)
        self.guest = self.game.admit(self.rooms.join, self.host.room_code)
        self.a, self.b = self.connect(self.host), self.connect(self.guest)
        return self.rooms.snapshot()

    def complete(self):
        self.game.detach("B", self.b)
        self.clock.advance_to(self.clock.now_ns() + 20 * SECOND)
        self.game.tick()
        self.b = self.connect(self.guest)
        return self.rooms.snapshot()

    def terminal(self, *, release=False, seat="A"):
        self.game.terminal_command(
            seat, self.a if seat == "A" else self.b, release=release
        )

    def frames(self, seat="A"):
        queue = (self.a if seat == "A" else self.b).queue
        return [queue.get_nowait() for _ in range(queue.qsize())]


class PolicyTests(unittest.TestCase):
    def test_paid_engine_terminal_result_survives_acknowledgment(self):
        table = Table()
        initial = table.play()
        # Reach the existing blind boundary with a chip-conserving fixture.
        table.rooms.commit_hand(initial, replace(initial.hand, stacks=(10, 975)))
        table.game.submit("A", table.a, action("fold", 2, "fold"))
        terminal = table.frames()[-1]
        self.assertEqual(terminal["match_result"], {"reason": "engine", "winner": "B"})
        self.assertEqual(terminal["result"], {"kind": "fold_win", "winner": "B"})
        self.assertEqual(
            (terminal["stacks"], terminal["pot"]), ({"A": 10, "B": 990}, 0)
        )
        settled = table.rooms.snapshot()
        table.terminal()
        table.terminal(seat="B")
        self.assertIs(table.rooms.snapshot(), settled)
        table.terminal(release=True)
        self.assertIsNone(table.rooms.snapshot())

    def test_waiting_active_paused_and_settled_hand_cannot_release(self):
        table = Table()
        table.host = table.rooms.create(10)
        table.a = table.connect(table.host)
        table.terminal(release=True)
        self.assertEqual(table.frames()[-1]["code"], "ROOM_NOT_TERMINAL")
        table.guest = table.game.admit(table.rooms.join, table.host.room_code)
        table.b = table.connect(table.guest)
        active = table.rooms.snapshot()
        table.terminal(release=True)
        self.assertEqual(table.frames()[-1]["code"], "ROOM_NOT_TERMINAL")
        table.game.detach("B", table.b)
        table.terminal()
        self.assertEqual(table.frames()[-1]["code"], "ROOM_NOT_TERMINAL")
        self.assertIs(table.rooms.snapshot(), active)
        table.b = table.connect(table.guest)
        table.game.submit("A", table.a, action("fold", 1, "fold"))
        self.assertEqual(table.frames()[-1]["lifecycle"], "between_hands")
        table.terminal(release=True)
        self.assertEqual(table.frames()[-1]["code"], "ROOM_NOT_TERMINAL")

    def test_one_ack_uses_exact_terminal_retention_boundary(self):
        for offset in (-1, 0, 1):
            with self.subTest(offset=offset):
                table = Table()
                table.play()
                result = table.complete()
                table.clock.advance_to(30 * SECOND)
                table.terminal()
                acknowledged = table.frames()[-1]
                self.assertEqual(
                    acknowledged["room_release"],
                    {
                        "acknowledged": {"A": True, "B": False},
                        "eligible": False,
                        "remaining_ms": 50_000,
                    },
                )
                table.terminal()
                self.assertEqual(table.frames()[-1], acknowledged)
                table.clock.advance_to(80 * SECOND + offset)
                table.game.tick()
                self.assertIs(table.rooms.snapshot(), result)
                # The other seat may explicitly release after only A acknowledges.
                table.terminal(release=True, seat="B")
                if offset == -1:
                    error, view = table.frames("B")[-2:]
                    self.assertEqual(error["code"], "RELEASE_NOT_ELIGIBLE")
                    self.assertEqual(view["room_release"]["remaining_ms"], 1)
                    self.assertIs(table.rooms.snapshot(), result)
                else:
                    self.assertIsNone(table.rooms.snapshot())

    def test_both_absent_no_ack_retains_room_until_seat_returns(self):
        table = Table()
        table.play()
        table.game.detach("A", table.a)
        table.game.detach("B", table.b)
        table.clock.advance_to(100 * SECOND)
        table.game.tick()
        table.clock.advance_to(200 * SECOND)
        table.game.tick()
        self.assertIsNotNone(table.rooms.snapshot())
        table.a = table.connect(table.host)
        view = table.frames()[-1]
        self.assertEqual(
            view["match_result"], {"reason": "both_absent", "winner": None}
        )
        self.assertEqual(view["room_release"]["remaining_ms"], 0)
        table.terminal(release=True)
        self.assertEqual(table.frames()[-2]["code"], "RELEASE_NOT_ELIGIBLE")
        table.terminal()
        self.assertTrue(table.frames()[-1]["room_release"]["eligible"])
        self.assertIsNotNone(table.rooms.snapshot())
        table.terminal(release=True)
        self.assertIsNone(table.rooms.snapshot())

    def test_competing_acknowledgments_and_releases_retire_exactly_once(self):
        table = Table()
        initial = table.play()
        terminal = table.complete()
        self.assertIs(terminal.hand, initial.hand)
        self.assertEqual(terminal.revision, initial.revision)
        self.assertEqual(terminal.action_history[:-1], initial.action_history)
        self.assertEqual(terminal.action_history[-1].kind, "match_ended")

        def compete(release):
            barrier = Barrier(2)

            def send(seat):
                barrier.wait(timeout=2)
                table.terminal(seat=seat, release=release)

            with ThreadPoolExecutor(max_workers=2) as threads:
                list(threads.map(send, ("A", "B")))

        compete(False)
        self.assertEqual(
            table.frames()[-1]["room_release"]["acknowledged"], {"A": True, "B": True}
        )
        self.assertIs(table.rooms.snapshot(), terminal)
        compete(True)
        self.assertIsNone(table.rooms.snapshot())
        self.assertEqual(table.rooms.generation, 1)
        self.assertEqual((table.a.close_code, table.b.close_code), (4001, 4001))

    def test_retired_connections_and_scheduler_cannot_touch_new_room(self):
        table = Table(ruleset="legacy")
        initial = table.play()
        old_a, old_b = table.a, table.b
        old_host, old_guest = table.host, table.guest
        table.game.submit("A", old_a, action("reused", 1))
        table.complete()
        table.terminal()
        table.terminal(seat="B")
        table.terminal(release=True)
        table.game.tick(initial.generation)
        self.assertIsNone(table.rooms.snapshot())
        fresh = table.play(12)
        self.assertNotEqual(old_host.room_code, table.host.room_code)
        self.assertIsNone(table.rooms.authenticate(old_host.session_token))
        self.assertIsNone(table.rooms.authenticate(old_guest.session_token))
        self.assertTrue(table.rooms.is_retired_token(old_guest.session_token))
        self.assertEqual((fresh.hand.button, fresh.hand.actor), ("A", "A"))
        self.assertEqual((fresh.revision, fresh.hand.hand_number), (1, 1))
        self.assertEqual((fresh.hand.stacks, fresh.hand.pot), ((234, 228), 18))
        self.assertEqual(fresh.hand.board, ())
        self.assertEqual(table.game._timing.turn_deadline, 50 * SECOND)

        table.frames()
        table.clock.advance_to(50 * SECOND)
        table.game.tick(initial.generation)
        table.game.detach("A", old_a)
        table.game.reply("A", old_a, {"type": "pong"})
        table.game.snapshot("A", old_a)
        table.game.submit("A", old_a, action("reused", 1))
        table.game.submit("B", old_b, ready("old-ready", 1))
        table.game.terminal_command("A", old_a, release=True)
        self.assertIsNone(
            table.game.attach(old_guest.session_token, Connection(None, True))
        )
        self.assertIs(table.rooms.snapshot(), fresh)
        self.assertEqual(table.game._timing.presence, (True, True))
        self.assertEqual(table.frames(), [])
        self.assertFalse(table.game._accepted or table.game._rejected)
        table.game.tick(fresh.generation)
        self.assertEqual(table.rooms.snapshot().revision, 2)


class CancellationTests(unittest.TestCase):
    def test_host_retires_waiting_room_and_rejects_duplicate_and_old_credentials(self):
        table = Table()
        context = table.rooms.admission_context()
        key = f"{context}.{'a' * 64}"
        host = table.rooms.admit_once(
            key, ("create", 10), lambda: table.rooms.create(10), context=context
        )
        original = table.connect(host)
        current = table.connect(host)
        self.assertEqual(original.close_code, 4000)
        table.game.cancel_room("A", original)
        self.assertIsNotNone(table.rooms.snapshot())
        table.game.cancel_room("A", current)
        table.game.cancel_room("A", current)
        self.assertIsNone(table.rooms.snapshot())
        self.assertEqual(table.rooms.generation, 1)
        self.assertEqual(current.close_code, ROOM_RETIRED_CLOSE)
        self.assertTrue(table.rooms.is_retired_token(host.session_token))
        self.assertFalse(table.game._connections.active())
        self.assertFalse(table.rooms._admissions)
        self.assertFalse(table.game._accepted or table.game._rejected)
        self.assertIsNone(table.game._timing.next_deadline)
        with self.assertRaises(AdmissionExpired):
            table.rooms.admit_once(
                key, ("create", 10), lambda: table.rooms.create(10), context=context
            )
        fresh = table.play()
        table.game.cancel_room("A", current)
        self.assertIs(table.rooms.snapshot(), fresh)
        self.assertIsNone(table.game.attach(host.session_token, Connection(None, True)))
        self.assertNotEqual(table.host.room_code, host.room_code)
        self.assertNotEqual(table.host.session_token, host.session_token)
        self.assertEqual(
            [event.kind for event in fresh.action_history],
            ["hand_started", "blind_posted", "blind_posted"],
        )
        self.assertFalse(fresh.match_archive.hands)
        self.assertEqual(fresh.match_archive.statistics()["completed"], 0)

    def test_guest_cannot_cancel_before_activation_and_host_cannot_cancel_after(self):
        table = Table()
        table.host = table.rooms.create(10)
        table.guest = table.game.admit(table.rooms.join, table.host.room_code)
        table.b = table.connect(table.guest)
        room = table.rooms.snapshot()
        table.game.cancel_room("B", table.b)
        self.assertEqual(table.frames("B")[-1]["code"], "ROOM_CANCEL_FORBIDDEN")
        self.assertIs(table.rooms.snapshot(), room)
        table.a = table.connect(table.host)
        for lifecycle in ("active", "paused", "complete"):
            with self.subTest(lifecycle=lifecycle):
                self.assertEqual(table.frames()[-1]["lifecycle"], lifecycle)
                room = table.rooms.snapshot()
                table.game.cancel_room("A", table.a)
                self.assertEqual(table.frames()[-1]["code"], "ROOM_ALREADY_ACTIVATED")
                self.assertIs(table.rooms.snapshot(), room)
                if lifecycle == "active":
                    table.game.detach("B", table.b)
                elif lifecycle == "paused":
                    table.clock.advance_to(20 * SECOND)
                    table.game.tick()

    def test_cancellation_racing_guest_activation_has_one_serialized_outcome(self):
        for _ in range(16):
            table = Table()
            table.host = table.rooms.create(10)
            table.guest = table.game.admit(table.rooms.join, table.host.room_code)
            table.a = table.connect(table.host)
            original = table.rooms.snapshot()
            guest = Connection(None, True)
            barrier = Barrier(2)

            def activate():
                barrier.wait(timeout=2)
                return table.game.attach(table.guest.session_token, guest)

            def cancel():
                barrier.wait(timeout=2)
                table.game.cancel_room("A", table.a)

            with ThreadPoolExecutor(max_workers=2) as threads:
                attached = threads.submit(activate)
                finished = threads.submit(cancel)
                finished.result()
                seat = attached.result()
            if seat is None:
                self.assertIsNone(table.rooms.snapshot())
                self.assertEqual(table.rooms.generation, 1)
                self.assertEqual(table.a.close_code, ROOM_RETIRED_CLOSE)
                self.assertTrue(table.rooms.is_retired_token(table.guest.session_token))
            else:
                self.assertEqual(seat, "B")
                self.assertIs(table.rooms.snapshot(), original)
                self.assertEqual(table.rooms.generation, 0)
                self.assertTrue(table.game._timing.activated)
                self.assertEqual(table.frames()[-1]["code"], "ROOM_ALREADY_ACTIVATED")

    def test_wire_cancel_rejects_unverified_requests_and_retires_all_observers(self):
        with TestClient(create_app()) as client:
            host = client.post("/api/rooms", json={"bet_unit": 10}).json()
            guest = client.post(
                "/api/rooms/join", json={"room_code": host["room_code"]}
            ).json()
            with client.websocket_connect("/ws") as socket:
                socket.send_json({"type": "cancel_room"})
                with self.assertRaises(WebSocketDisconnect) as rejected:
                    socket.receive_json()
                self.assertEqual(rejected.exception.code, 1008)
            with client.websocket_connect("/ws") as socket:
                socket.send_json(
                    {"type": "auth", "token": "invalid", "protocol": "gameplay.v1"}
                )
                self.assertEqual(socket.receive_json()["code"], "UNAUTHORIZED")
            with (
                client.websocket_connect("/ws") as lobby,
                client.websocket_connect("/ws") as observer,
                client.websocket_connect("/ws") as gameplay,
            ):
                lobby.send_json({"type": "auth", "token": guest["session_token"]})
                self.assertEqual(lobby.receive_json()["type"], "lobby")
                lobby.send_json({"type": "cancel_room"})
                self.assertEqual(lobby.receive_json()["code"], "NOT_READY")
                observer.send_json(
                    {"type": "authenticate", "session_token": guest["session_token"]}
                )
                self.assertEqual(observer.receive_json()["type"], "room_status")
                gameplay.send_json(
                    {
                        "type": "auth",
                        "protocol": "gameplay.v1",
                        "token": host["session_token"],
                    }
                )
                self.assertEqual(
                    gameplay.receive_json()["lifecycle"], "awaiting_players"
                )
                self.assertEqual(lobby.receive_json()["type"], "lobby")
                gameplay.send_json({"type": "cancel_room", "seat": "B"})
                self.assertEqual(gameplay.receive_json()["code"], "INVALID_MESSAGE")
                gameplay.send_json({"type": "cancel_room"})
                for socket in (gameplay, lobby, observer):
                    with self.assertRaises(WebSocketDisconnect) as retired:
                        socket.receive_json()
                    self.assertEqual(retired.exception.code, ROOM_RETIRED_CLOSE)
            with client.websocket_connect("/ws") as old_guest:
                old_guest.send_json(
                    {
                        "type": "auth",
                        "protocol": "gameplay.v1",
                        "token": guest["session_token"],
                    }
                )
                with self.assertRaises(WebSocketDisconnect) as retired:
                    old_guest.receive_json()
                self.assertEqual(retired.exception.code, ROOM_RETIRED_CLOSE)


class CleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_replaced_writer_and_delayed_cleanup_are_isolated(self):
        table = Table()
        table.play()
        table.complete()
        slow = FakeSocket(blocked=True)
        replaced, guest = table.a, table.b
        table.a = table.connect(table.host, slow)
        blocked = asyncio.create_task(table.a.run(asyncio.Event().wait))
        await asyncio.wait_for(slow.entered.wait(), 2)
        table.game.terminal_command("A", replaced, release=False)
        table.terminal(seat="B")
        self.assertFalse(table.frames("B")[-1]["room_release"]["eligible"])
        table.terminal()
        retiring = table.a
        table.terminal(release=True)
        fresh = table.play()
        await asyncio.wait_for(blocked, 2)
        table.game.detach("A", retiring)
        table.game.detach("B", guest)
        self.assertTrue(slow.sent.empty())
        self.assertEqual(retiring.close_code, ROOM_RETIRED_CLOSE)
        self.assertIs(table.rooms.snapshot(), fresh)
        self.assertEqual(table.game._timing.presence, (True, True))
