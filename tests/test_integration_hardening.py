"""Cross-feature application invariants, with no external network targets."""

import asyncio
import json
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from random import Random
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from poker.rooms import RoomManager
from poker.server import create_app
from server.clock import SECOND
from server.connections import QUEUE_CAPACITY, Connection
from server.fixtures import fixed_deck, fixed_pdf_deck
from test_action_history import Hand
from test_coordinator import FakeSocket, action, ready
from test_pdf_rules import deck_for

PRIVATE_VIEW = {"seat", "own_hole_cards", "legal_actions", "can_ready"}
SUMMARY_KEYS = {
    "hand_id",
    "dealer",
    "revision",
    "street",
    "outcome",
    "winner",
    "automatic",
    "pot",
    "payouts",
    "starting_stacks",
    "ending_stacks",
    "net",
    "board",
}


def projection(frame):
    return {key: value for key, value in frame.items() if key not in PRIVATE_VIEW}


def accounting(view, total):
    assert sum(view["stacks"].values()) + view["pot"] == total
    assert min(*view["stacks"].values(), view["pot"]) >= 0
    stats = view["match_statistics"]
    assert stats["completed"] == sum(stats["wins"].values()) + stats["ties"]
    assert stats["completed"] == stats["showdowns"] + stats["folds"]
    assert stats["automatic_folds"] <= stats["folds"]
    assert sum(stats["net"].values()) == 0
    hands = view["completed_hands"]
    assert stats["retained"] == len(hands) == min(50, stats["completed"])
    assert stats["evicted"] + len(hands) == stats["completed"]
    assert [hand["hand_id"] for hand in hands] == list(
        range(stats["evicted"] + 1, stats["completed"] + 1)
    )
    for hand in hands:
        assert set(hand) == SUMMARY_KEYS
        assert hand["pot"] == sum(hand["payouts"].values())
        assert sum(hand["net"].values()) == 0
        assert all(
            hand["ending_stacks"][seat]
            == hand["starting_stacks"][seat] + hand["net"][seat]
            for seat in ("A", "B")
        )
    events = view["action_history"]
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))


def read(socket, *, revision, lifecycle=None):
    for _ in range(12):
        frame = socket.receive_json()
        if (
            frame.get("type") == "snapshot"
            and frame["revision"] == revision
            and (lifecycle is None or lifecycle == frame["lifecycle"])
        ):
            return frame
    raise AssertionError("expected snapshot outside first 12 frames")


class BackpressureTests(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_writer_does_not_hide_settlement_from_replacement(self):
        hand = Hand()
        a = hand.connections["A"]
        blocked = FakeSocket(blocked=True)
        b = Connection(blocked, gameplay=True)
        token = hand.admissions["B"].session_token
        self.assertEqual(hand.game.attach(token, b), "B")
        writer = asyncio.create_task(b.run(asyncio.Event().wait))
        try:
            await asyncio.wait_for(blocked.entered.wait(), 2)
            hand.game.submit("A", a, action("fold-under-backpressure", 1, "fold"))
            self.assertTrue(a.queue.get_nowait()["accepted"])
            settled = a.queue.get_nowait()
            self.assertEqual(settled["revision"], 2)
            self.assertEqual(
                settled["completed_hands"][0]["payouts"], {"A": 0, "B": 15}
            )
            for _ in range(QUEUE_CAPACITY + 1):
                hand.game.snapshot("B", b)
            self.assertEqual((b.queue.qsize(), b.close_code), (QUEUE_CAPACITY, 1013))
            await asyncio.wait_for(writer, 2)
            restored = hand.connect("B")
            hand.game.detach("B", b)
            latest = restored.queue.get_nowait()
            self.assertGreater(
                latest.pop("lifecycle_revision"), settled.pop("lifecycle_revision")
            )
            self.assertEqual(projection(latest), projection(settled))
            self.assertFalse(restored.closing.is_set())
        finally:
            if not writer.done():
                b.request_close(1000)
            await asyncio.wait_for(writer, 2)


class CombinedTransportTests(unittest.TestCase):
    def test_paid_river_call_projects_independent_showdown_answers(self):
        cases = (
            # A plays A-J-T-9-7 high against B's K-Q-T-9-7.
            (("2c", "5d", "7h", "9s", "Tc"), ("As", "Jd"), ("Kh", "Qd"), "A"),
            # B pairs aces as well as the board's eights.
            (("As", "8d", "8c", "5h", "2s"), ("Kd", "Qd"), ("Ac", "6c"), "B"),
            # A's trip nines beat B's kings and nines.
            (("9c", "9d", "Ks", "7h", "2c"), ("9s", "4d"), ("Kd", "Ah"), "A"),
            # A's 5h–9h straight flush beats B's ace-high flush.
            (("5h", "6h", "7h", "Kh", "2c"), ("8h", "9h"), ("Ah", "3h"), "A"),
        )
        for board, cards_a, cards_b, winner in cases:
            with (
                self.subTest(board=board, winner=winner),
                TestClient(
                    create_app(RoomManager(deck=deck_for(board, cards_a, cards_b)))
                ) as client,
            ):
                host = client.post("/api/rooms", json={"bet_unit": 10}).json()
                guest = client.post(
                    "/api/rooms/join", json={"room_code": host["room_code"]}
                ).json()
                with (
                    client.websocket_connect("/ws") as a,
                    client.websocket_connect("/ws") as b,
                ):
                    for sock, info in ((a, host), (b, guest)):
                        sock.send_json(
                            {
                                "type": "auth",
                                "protocol": "gameplay.v1",
                                "token": info["session_token"],
                            }
                        )
                    opening = [
                        read(sock, revision=1, lifecycle="active") for sock in (a, b)
                    ]
                    self.assertEqual(opening[0]["stacks"], {"A": 495, "B": 490})
                    self.assertEqual(opening[0]["pot"], 15)
                    steps = (
                        (a, "call"),
                        (b, "check"),
                        (b, "check"),
                        (a, "check"),
                        (b, "check"),
                        (a, "check"),
                        (b, "bet"),
                        (a, "call"),
                    )
                    for revision, (sock, move) in enumerate(steps, 1):
                        sock.send_json(
                            action(f"river-{revision}", revision, move).model_dump()
                        )
                        self.assertTrue(sock.receive_json()["accepted"])
                        frames = [read(peer, revision=revision + 1) for peer in (a, b)]
                        self.assertEqual(projection(frames[0]), projection(frames[1]))
                        accounting(frames[0], 1000)
                        if revision == 7:
                            self.assertEqual(frames[0]["stacks"], {"A": 490, "B": 470})
                            self.assertEqual(frames[0]["pot"], 40)

                    view = frames[0]
                    ending = {
                        seat: 530 if seat == winner else 470 for seat in ("A", "B")
                    }
                    payouts = {seat: 60 if seat == winner else 0 for seat in ("A", "B")}
                    net = {seat: ending[seat] - 500 for seat in ("A", "B")}
                    self.assertEqual((view["pot"], view["stacks"]), (0, ending))
                    self.assertEqual(
                        view["result"],
                        {
                            "kind": "showdown_win",
                            "winner": winner,
                            "showdown_hole_cards": {
                                "A": list(cards_a),
                                "B": list(cards_b),
                            },
                        },
                    )
                    self.assertEqual(
                        view["completed_hands"],
                        [
                            {
                                "hand_id": 1,
                                "dealer": "A",
                                "revision": 9,
                                "street": "river",
                                "outcome": "showdown",
                                "winner": winner,
                                "automatic": False,
                                "pot": 60,
                                "payouts": payouts,
                                "starting_stacks": {"A": 500, "B": 500},
                                "ending_stacks": ending,
                                "net": net,
                                "board": list(board),
                            }
                        ],
                    )
                    statistics = view["match_statistics"]
                    self.assertEqual(
                        (
                            statistics["completed"],
                            statistics["net"],
                            statistics["largest_pot"],
                        ),
                        (1, net, 60),
                    )

    def test_wrong_turn_then_known_showdown_and_recovery_in_both_rulesets(self):
        for rules, deck, total, expected in (
            ("pdf", fixed_pdf_deck(), 1000, {"A": 510, "B": 490}),
            ("legacy", fixed_deck("showdown"), 400, {"A": 210, "B": 190}),
        ):
            with (
                self.subTest(rules=rules),
                TestClient(create_app(RoomManager(ruleset=rules, deck=deck))) as client,
            ):
                a_info = client.post("/api/rooms", json={"bet_unit": 10}).json()
                b_info = client.post(
                    "/api/rooms/join", json={"room_code": a_info["room_code"]}
                ).json()
                with (
                    client.websocket_connect("/ws") as a,
                    client.websocket_connect("/ws") as b,
                ):
                    for sock, info in ((a, a_info), (b, b_info)):
                        sock.send_json(
                            {
                                "type": "auth",
                                "protocol": "gameplay.v1",
                                "token": info["session_token"],
                            }
                        )
                    opening = [
                        read(sock, revision=1, lifecycle="active") for sock in (a, b)
                    ]
                    self.assertEqual(projection(opening[0]), projection(opening[1]))
                    b.send_json(action("wrong-turn", 1, "fold").model_dump())
                    self.assertEqual(b.receive_json()["error_code"], "WRONG_TURN")
                    for sock, original in zip((a, b), opening):
                        sock.send_json({"type": "snapshot_request"})
                        fresh = read(sock, revision=1)
                        self.assertEqual(
                            (fresh["pot"], fresh["actor"], fresh["action_history"]),
                            (15, "A", original["action_history"]),
                        )

                    steps = (
                        (a, "call"),
                        (b, "check"),
                        (b, "check"),
                        (a, "check"),
                        (b, "check"),
                        (a, "check"),
                        (b, "check"),
                        (a, "check"),
                    )
                    for revision, (sock, move) in enumerate(steps, 1):
                        sock.send_json(
                            action(f"move-{revision}", revision, move).model_dump()
                        )
                        self.assertTrue(sock.receive_json()["accepted"])
                        frames = [read(peer, revision=revision + 1) for peer in (a, b)]
                        self.assertEqual(projection(frames[0]), projection(frames[1]))
                        for seat, frame in enumerate(frames):
                            accounting(frame, total)
                            if frame["phase"] != "showdown":
                                opponent = opening[1 - seat]["own_hole_cards"]
                                for hidden in opponent:
                                    self.assertNotIn(
                                        json.dumps(hidden), json.dumps(frame)
                                    )
                    self.assertEqual(frames[0]["stacks"], expected)
                    summary = frames[0]["completed_hands"][0]
                    self.assertEqual(
                        (summary["winner"], summary["pot"], summary["payouts"]),
                        ("A", 20, {"A": 20, "B": 0}),
                    )
                    for hidden in (
                        *opening[0]["own_hole_cards"],
                        *opening[1]["own_hole_cards"],
                    ):
                        self.assertNotIn(json.dumps(hidden), json.dumps(summary))
                    a.send_json(ready("a-ready", 9).model_dump())
                    self.assertTrue(a.receive_json()["accepted"])
                    read(a, revision=10)
                    b.send_json(ready("b-ready", 10).model_dump())
                    self.assertEqual(read(a, revision=11)["button"], "B")
                with client.websocket_connect("/ws") as returning:
                    returning.send_json(
                        {
                            "type": "auth",
                            "protocol": "gameplay.v1",
                            "token": b_info["session_token"],
                        }
                    )
                    recovered = read(returning, revision=11)
                    self.assertEqual(recovered["completed_hands"], [summary])
                    self.assertEqual(recovered["match_statistics"]["completed"], 1)

    def test_schema_rejections_preserve_public_state_and_other_seat(self):
        with TestClient(create_app()) as client:
            host = client.post("/api/rooms", json={"bet_unit": 10}).json()
            guest = client.post(
                "/api/rooms/join", json={"room_code": host["room_code"]}
            ).json()
            with (
                client.websocket_connect("/ws") as a,
                client.websocket_connect("/ws") as b,
            ):
                for sock, info in ((a, host), (b, guest)):
                    sock.send_json(
                        {
                            "type": "auth",
                            "protocol": "gameplay.v1",
                            "token": info["session_token"],
                        }
                    )
                opening = read(b, revision=1, lifecycle="active")
                read(a, revision=1, lifecycle="active")
                valid = action("fold", 1, "fold").model_dump()
                for message in (
                    {**valid, "type": "invalid"},
                    {**valid, "action": "invalid"},
                    {**valid, "action_id": "x" * 65},
                    {**valid, "expected_revision": -1},
                    {**valid, "expected_revision": True},
                    {**valid, "pot": 300},
                    {key: value for key, value in valid.items() if key != "hand_id"},
                ):
                    a.send_json(message)
                    self.assertEqual(
                        a.receive_json(), {"type": "error", "code": "INVALID_MESSAGE"}
                    )
                a.send_text("{")
                self.assertEqual(a.receive_json()["code"], "INVALID_MESSAGE")
                a.send_text('{"type":"ping"}' + " " * (4096 - len('{"type":"ping"}')))
                self.assertEqual(a.receive_json(), {"type": "pong"})
                b.send_json({"type": "snapshot_request"})
                recovered = read(b, revision=1)
                for key in (
                    "pot",
                    "actor",
                    "stacks",
                    "action_history",
                    "match_statistics",
                    "completed_hands",
                ):
                    self.assertEqual(recovered[key], opening[key], key)


def compete(first, second):
    gate = Barrier(2)

    def launch(operation):
        gate.wait(timeout=2)
        return operation()

    with ThreadPoolExecutor(max_workers=2) as threads:
        calls = [threads.submit(launch, operation) for operation in (first, second)]
        return [call.result(timeout=3) for call in calls]


class CompetingTransitionTests(unittest.TestCase):
    def test_concurrent_read_and_settlement_observe_whole_transactions(self):
        hand = Hand()

        def settle():
            hand.game.submit("A", hand.connections["A"], action("fold", 1, "fold"))

        def observe():
            for _ in range(8):
                hand.game.snapshot("B", hand.connections["B"])

        compete(settle, observe)
        frames = hand.drain()["B"]
        revisions = [frame["revision"] for frame in frames]
        self.assertEqual(revisions, sorted(revisions))
        self.assertIn(2, revisions)
        for frame in frames:
            expected = frame["revision"] - 1
            self.assertEqual(frame["match_statistics"]["completed"], expected)
            self.assertEqual(len(frame["completed_hands"]), expected)
            self.assertEqual(
                sum(e["kind"] == "hand_settled" for e in frame["action_history"]),
                expected,
            )
        print(f"Concurrent fold/snapshots: observed revisions {revisions}", flush=True)

    def test_fold_racing_with_peer_disconnect_is_wholly_settled_or_paused(self):
        hand = Hand()
        a, b = (hand.connections[seat] for seat in ("A", "B"))
        compete(
            lambda: hand.game.submit("A", a, action("fold", 1, "fold")),
            lambda: hand.game.detach("B", b),
        )
        [ack] = [frame for frame in hand.drain()["A"] if frame["type"] == "action_ack"]
        view = hand.view()
        if ack["accepted"]:
            self.assertEqual((view["revision"], view["pot"]), (2, 0))
            self.assertEqual(view["match_statistics"]["completed"], 1)
            self.assertEqual(view["completed_hands"][0]["payouts"], {"A": 0, "B": 15})
        else:
            self.assertEqual(ack["error_code"], "MATCH_PAUSED")
            self.assertEqual((view["revision"], view["pot"]), (1, 15))
            self.assertEqual(view["completed_hands"], [])
        self.assertFalse(view["presence"]["B"])
        print(f"Concurrent fold/disconnect: accepted={ack['accepted']}", flush=True)

    def test_competing_ready_and_exact_replay_deal_only_once(self):
        hand = Hand()
        hand.move("A", "fold")
        a, b = (hand.connections[seat] for seat in ("A", "B"))
        compete(
            lambda: hand.game.submit("A", a, ready("ready-A", 2)),
            lambda: hand.game.submit("B", b, ready("ready-B", 2)),
        )
        acknowledgments = {
            seat: next(frame for frame in frames if frame["type"] == "action_ack")
            for seat, frames in hand.drain().items()
        }
        accepted = [seat for seat, ack in acknowledgments.items() if ack["accepted"]]
        [first] = accepted
        second = "B" if first == "A" else "A"
        self.assertEqual(acknowledgments[second]["error_code"], "STALE_REVISION")
        self.assertEqual(
            hand.send(first, ready(f"ready-{first}", 2))[0], acknowledgments[first]
        )
        self.assertTrue(hand.send(second, ready("ready-refresh", 3))[0]["accepted"])
        view = hand.view()
        self.assertEqual(
            (view["revision"], view["hand_id"], view["button"]), (4, 2, "B")
        )
        self.assertEqual(view["match_statistics"]["completed"], 1)
        print(f"Concurrent Ready: {first} won revision 2; one next hand", flush=True)

    def test_exact_timeout_and_late_player_fold_count_once(self):
        hand = Hand()
        hand.clock.advance_to(30 * SECOND)
        messages = hand.send("A", action("late-fold", 1, "fold"))
        ack = next(frame for frame in messages if frame["type"] == "action_ack")
        self.assertEqual(ack["error_code"], "STALE_REVISION")
        before = hand.view()
        self.assertEqual(before["match_statistics"]["automatic_folds"], 1)
        hand.game.tick()
        self.assertEqual(hand.view()["completed_hands"], before["completed_hands"])


def play_seed(seed):
    rng = Random(seed)
    rules = "pdf" if seed % 2 == 0 else "legacy"
    total = 1000 if rules == "pdf" else 400
    hand = Hand(rules)
    count = Counter()
    trace = []
    previous = None
    settlements = 0
    for step in range(60):
        view = hand.view()
        try:
            accounting(view, total)
            assert projection(view) == projection(hand.view("B"))
            assert view["match_statistics"]["completed"] == settlements
            current = hand.rooms.snapshot()
            actor = view["actor"]
            if view["lifecycle"] == "complete":
                for seat in ("A", "B"):
                    hand.game.terminal_command(
                        seat, hand.connections[seat], release=False
                    )
                retired = hand.connections["A"]
                hand.game.terminal_command("A", retired, release=True)
                hand.deal()
                hand.game.detach("A", retired)
                hand.game.tick(current.generation)
                previous, settlements = None, 0
                op = "rollover"
            else:
                op = rng.choice(
                    (
                        "move",
                        "move",
                        "move",
                        "late",
                        "wrong",
                        "snapshot",
                        "replay",
                        "replace",
                        "disconnect",
                        "timeout",
                    )
                )
                if op == "move" and actor is None:
                    for seat in ("A", "B"):
                        next_room = hand.rooms.snapshot()
                        ack = hand.send(
                            seat,
                            ready(
                                f"ready-{step}-{seat}",
                                next_room.revision,
                                view["hand_id"],
                            ),
                        )[0]
                        assert ack["accepted"]
                        count["accepted_commands"] += 1
                    op = "ready"
                elif op == "move":
                    peer_view = view if actor == "A" else hand.view("B")
                    move = rng.choice(peer_view["legal_actions"])
                    command = action(
                        f"move-{step}", current.revision, move, view["hand_id"]
                    )
                    ack = hand.send(actor, command)[0]
                    assert (
                        ack["accepted"]
                        and hand.rooms.snapshot().revision == current.revision + 1
                    )
                    previous = actor, command, ack
                    count["accepted_commands"] += 1
                elif op in ("late", "wrong") and actor is not None:
                    seat = actor if op == "late" else ("B" if actor == "A" else "A")
                    revision = current.revision - (op == "late")
                    ack = hand.send(
                        seat, action(f"{op}-{step}", revision, "fold", view["hand_id"])
                    )[0]
                    assert ack["error_code"] == (
                        "STALE_REVISION" if op == "late" else "WRONG_TURN"
                    )
                    assert hand.rooms.snapshot() is current
                    count["rejected_commands"] += 1
                elif (
                    op == "replay"
                    and previous
                    and previous[1].hand_id >= view["hand_id"] - 1
                ):
                    seat, command, ack = previous
                    assert hand.send(seat, command)[0] == ack
                    assert hand.rooms.snapshot() is current
                    count["confirmed_replays"] += 1
                elif op == "replace":
                    seat = rng.choice(("A", "B"))
                    old = hand.connections[seat]
                    hand.connect(seat)
                    hand.game.detach(seat, old)
                    assert hand.rooms.snapshot() is current
                elif op == "disconnect":
                    seat = rng.choice(("A", "B"))
                    if rng.randrange(4) == 0:
                        hand.terminal(seat)
                    else:
                        hand.game.detach(seat, hand.connections[seat])
                    hand.connect(seat)
                elif op == "timeout" and actor is not None:
                    hand.clock.advance_to(hand.clock.now_ns() + 30 * SECOND)
                    hand.game.tick()
                successor = hand.rooms.snapshot().hand
                if current.hand.phase not in (
                    "showdown",
                    "finished",
                ) and successor.phase in ("showdown", "finished"):
                    settlements += 1
                    count["settled"] += 1
            trace.append((step, current.revision, op))
            count[op] += 1
        except (AssertionError, RuntimeError) as error:
            raise AssertionError(
                f"{rules} seed {seed}, step {step}, prior operations {trace}"
            ) from error
    accounting(hand.view(), total)
    assert hand.view()["match_statistics"]["completed"] == settlements, (
        rules,
        seed,
        trace,
    )
    return count


class SeededIntegrationTests(unittest.TestCase):
    def test_100_bounded_application_sequences(self):
        totals = Counter()
        for seed in range(100):
            with (
                self.subTest(seed=seed),
                patch("poker.engine.SystemRandom", return_value=Random(seed ^ 0x51)),
            ):
                totals.update(play_seed(seed))
        print(
            f"Seeded application audit: 100 seeds, 50 per ruleset, 6000 operations, categories {dict(sorted(totals.items()))}",
            flush=True,
        )
