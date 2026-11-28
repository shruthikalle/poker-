"""Independent poker accounting and ordering oracles for application history."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

from poker.rooms import RoomManager
from server.clock import SECOND
from server.connections import QUEUE_CAPACITY, Connection
from server.coordinator import GameCoordinator
from server.fixtures import ManualClock, fixed_deck, fixed_pdf_deck
from test_coordinator import action, ready
from test_pdf_rules import deck_for


class Hand:
    def __init__(self, ruleset="pdf", deck=None):
        self.clock = ManualClock()
        self.rooms = RoomManager(ruleset=ruleset, deck=deck or fixed_pdf_deck())
        self.game = GameCoordinator(self.rooms, clock=self.clock)
        self.deal()

    def deal(self):
        host = self.rooms.create(10)
        guest = self.game.admit(self.rooms.join, host.room_code)
        self.admissions = {"A": host, "B": guest}
        self.connections = {}
        for seat in self.admissions:
            self.connect(seat)
        self.drain()

    def connect(self, seat):
        connection = Connection(None, True)
        assert self.game.attach(self.admissions[seat].session_token, connection) == seat
        self.connections[seat] = connection
        return connection

    def drain(self):
        return {
            seat: [c.queue.get_nowait() for _ in range(c.queue.qsize())]
            for seat, c in self.connections.items()
        }

    def view(self, seat="A"):
        self.game.snapshot(seat, self.connections[seat])
        return self.drain()[seat][-1]

    def send(self, seat, command):
        self.game.submit(seat, self.connections[seat], command)
        return self.drain()[seat]

    def move(self, seat, move):
        room = self.rooms.snapshot()
        command = action(
            f"move-{room.revision}", room.revision, move, room.hand.hand_number
        )
        messages = self.send(seat, command)
        assert messages[0]["accepted"], messages[0]
        return messages[-1]["action_history"]

    def play(self, *moves):
        for seat, move in moves:
            self.move(seat, move)
        return self.view()

    def terminal(self, *absent):
        for seat in absent:
            self.game.detach(seat, self.connections[seat])
        self.clock.advance_to(self.clock.now_ns() + 20 * SECOND)
        self.game.tick()


class HistoryTests(unittest.TestCase):
    def test_deal_street_reveal_and_exact_flop_payments(self):
        hand = Hand()
        opening = hand.view()
        self.assertEqual(
            (opening["stacks"], opening["pot"], opening["actor"]),
            ({"A": 495, "B": 490}, 15, "A"),
        )
        self.assertEqual(
            opening["action_history"],
            [
                {
                    "kind": "hand_started",
                    "seq": 1,
                    "revision": 1,
                    "street": "preflop",
                    "dealer": "A",
                },
                {
                    "kind": "blind_posted",
                    "seq": 2,
                    "revision": 1,
                    "street": "preflop",
                    "seat": "A",
                    "blind": "small",
                    "amount": 5,
                    "pot": 5,
                },
                {
                    "kind": "blind_posted",
                    "seq": 3,
                    "revision": 1,
                    "street": "preflop",
                    "seat": "B",
                    "blind": "big",
                    "amount": 10,
                    "pot": 15,
                },
            ],
        )
        view = hand.play(
            ("A", "call"), ("B", "check"), ("B", "bet"), ("A", "raise"), ("B", "call")
        )
        history = view["action_history"]
        self.assertEqual(history, hand.view("B")["action_history"])
        self.assertEqual([event["seq"] for event in history], list(range(1, 11)))
        self.assertEqual(
            [
                (e["seat"], e["action"], e["amount"], e["pot"], e["street"])
                for e in history
                if e["kind"] == "action"
            ],
            [
                ("A", "call", 5, 20, "preflop"),
                ("B", "check", 0, 20, "preflop"),
                ("B", "bet", 10, 30, "flop"),
                ("A", "raise", 20, 50, "flop"),
                ("B", "call", 10, 60, "flop"),
            ],
        )
        self.assertEqual(
            history[5],
            {
                "seq": 6,
                "revision": 3,
                "kind": "board_revealed",
                "street": "flop",
                "cards": ["Ah", "Kh", "Qh"],
            },
        )
        self.assertEqual(
            history[-1],
            {
                "seq": 10,
                "revision": 6,
                "kind": "board_revealed",
                "street": "turn",
                "cards": ["Jc"],
            },
        )
        self.assertEqual(view["contributions"], {"A": 0, "B": 0})

    def test_river_call_exact_even_when_paying_player_wins_or_ties(self):
        royal_board = ("As", "Ks", "Qs", "Js", "Ts")
        for deck, winner, payouts, stacks in (
            (fixed_pdf_deck(), "A", (60, 0), {"A": 530, "B": 470}),
            (
                deck_for(royal_board, ("2c", "3d"), ("4c", "5d")),
                None,
                (30, 30),
                {"A": 500, "B": 500},
            ),
        ):
            with self.subTest(winner=winner):
                hand = Hand(deck=deck)
                view = hand.play(
                    ("A", "call"),
                    ("B", "check"),
                    ("B", "check"),
                    ("A", "check"),
                    ("B", "check"),
                    ("A", "check"),
                    ("B", "bet"),
                    ("A", "call"),
                )
                call, settlement = view["action_history"][-2:]
                self.assertEqual(
                    (call["action"], call["amount"], call["pot"], call["street"]),
                    ("call", 20, 60, "river"),
                )
                self.assertEqual(
                    (
                        settlement["kind"],
                        settlement["outcome"],
                        settlement["winner"],
                        settlement["pot"],
                        settlement["payout_a"],
                        settlement["payout_b"],
                    ),
                    ("hand_settled", "showdown", winner, 60, *payouts),
                )
                self.assertEqual((view["stacks"], view["pot"]), (stacks, 0))
                self.assertEqual(call["revision"], settlement["revision"])
                self.assertNotIn("showdown_hole_cards", settlement)
                encoded = json.dumps(view["action_history"])
                cards = hand.rooms.snapshot().hand
                for card in (
                    *cards.burn_cards,
                    *cards.hole_cards[0],
                    *cards.hole_cards[1],
                    *cards.deck,
                ):
                    self.assertNotIn(json.dumps(card), encoded)

    def test_fold_settlement_and_ready_rotation(self):
        hand = Hand()
        before = hand.play(("A", "fold"))
        fold, settlement = before["action_history"][-2:]
        self.assertEqual(
            (
                fold["amount"],
                fold["pot"],
                settlement["payout_a"],
                settlement["payout_b"],
            ),
            (0, 15, 0, 15),
        )
        self.assertEqual(
            (before["stacks"], settlement["winner"]), ({"A": 495, "B": 505}, "B")
        )
        self.assertNotIn("showdown_hole_cards", before["result"])
        hand.send("A", ready("a-ready", 2))
        self.assertEqual(hand.view()["action_history"], before["action_history"])
        hand.send("B", ready("b-ready", 3))
        second = hand.view()
        self.assertEqual(
            (second["hand_id"], second["actor"], second["revision"]), (2, "B", 4)
        )
        self.assertEqual(
            [(e.get("seat"), e.get("amount")) for e in second["action_history"]],
            [(None, None), ("B", 5), ("A", 10)],
        )

    def test_replay_rejection_read_and_replaced_socket_leave_history_unchanged(self):
        hand = Hand()
        old_a = hand.connections["A"]
        command = action("private-command", 1)
        first = hand.send("A", command)[0]
        view = hand.view()
        self.assertEqual(hand.send("A", command), [first])
        for seat, command, error in (
            ("A", action("private-command", 1, "fold"), "REPLAY_CONFLICT"),
            ("B", action("late", 1, "check"), "STALE_REVISION"),
            ("A", action("wrong-turn", 2, "fold"), "WRONG_TURN"),
            ("B", action("illegal", 2, "bet"), "ILLEGAL_ACTION"),
        ):
            self.assertEqual(hand.send(seat, command)[0]["error_code"], error)
            self.assertEqual(hand.view()["action_history"], view["action_history"])
        hand.connect("A")
        hand.game.submit("A", old_a, action("stale-socket", 2, "fold"))
        hand.game.detach("A", old_a)
        restored = hand.view()
        self.assertEqual(restored["action_history"], view["action_history"])
        self.assertNotIn("private-command", json.dumps(restored["action_history"]))

    def test_repeated_hands_keep_only_the_current_deal_and_actions(self):
        hand = Hand()
        for number in range(1, 13):
            opening = hand.view()
            self.assertEqual(opening["hand_id"], number)
            self.assertEqual(
                [event["seq"] for event in opening["action_history"]], [1, 2, 3]
            )
            finished = hand.move(opening["actor"], "fold")
            self.assertEqual(len(finished), 5)
            revision = finished[-1]["revision"]
            hand.send("A", ready("ready-a", revision, number))
            hand.send("B", ready("ready-b", revision + 1, number))
        self.assertEqual(hand.view()["hand_id"], 13)
        self.assertEqual(len(hand.view()["action_history"]), 3)

    def test_exception_during_projection_does_not_commit_or_consume_command(self):
        hand = Hand()
        before = hand.rooms.snapshot()
        command = action("retry", 1)
        with patch(
            "server.coordinator.transition_events",
            side_effect=RuntimeError("injected projection failure"),
        ):
            with self.assertRaisesRegex(RuntimeError, "injected projection failure"):
                hand.send("A", command)
        self.assertIs(hand.rooms.snapshot(), before)
        self.assertEqual(hand.game._timing.turn_deadline, 30 * SECOND)
        self.assertEqual(hand.drain(), {"A": [], "B": []})
        self.assertTrue(hand.send("A", command)[0]["accepted"])
        self.assertEqual(len(hand.view()["action_history"]), 4)

    def test_command_races_append_one_action(self):
        for identical in (True, False):
            with self.subTest(identical=identical):
                hand = Hand()
                gate = Barrier(2)

                def submit(seat, command):
                    gate.wait(timeout=2)
                    hand.game.submit(seat, hand.connections[seat], command)

                with ThreadPoolExecutor(max_workers=2) as pool:
                    a = pool.submit(submit, "A", action("first", 1))
                    b = pool.submit(
                        submit,
                        "A" if identical else "B",
                        action("first" if identical else "second", 1),
                    )
                    a.result(timeout=3)
                    b.result(timeout=3)
                history = hand.view()["action_history"]
                self.assertEqual(
                    (len(history), history[-1]["action"], history[-1]["pot"]),
                    (4, "call", 20),
                )

    def test_automatic_check_and_fold_are_once_and_ordered_at_deadline(self):
        hand = Hand()
        hand.move("A", "call")
        hand.clock.advance_to(30 * SECOND - 1)
        self.assertEqual(len(hand.view()["action_history"]), 4)
        hand.clock.advance_to(30 * SECOND)
        messages = hand.send("B", action("at-deadline", 2, "check"))
        self.assertEqual(
            [f["error_code"] for f in messages if f["type"] == "action_ack"],
            ["STALE_REVISION"],
        )
        history = hand.view()["action_history"]
        self.assertEqual(
            [(e["kind"], e.get("automatic")) for e in history[-2:]],
            [("action", True), ("board_revealed", None)],
        )
        hand.game.tick()
        self.assertEqual(hand.view()["action_history"], history)

        hand = Hand()
        hand.clock.advance_to(30 * SECOND)
        hand.game.tick()
        fold, settlement = hand.view()["action_history"][-2:]
        self.assertEqual(
            (
                fold["action"],
                fold["automatic"],
                settlement["winner"],
                settlement["pot"],
            ),
            ("fold", True, "B", 15),
        )

    def test_interruption_preserves_pot_and_release_isolates_history(self):
        for absent, reason, winner in (
            (("B",), "forfeit", "A"),
            (("A", "B"), "both_absent", None),
        ):
            with self.subTest(reason=reason):
                hand = Hand()
                old_a = hand.connections["A"]
                old = hand.admissions["A"]
                before = hand.view()
                hand.terminal(*absent)
                hand.connect("A")
                hand.connect("B")
                after = hand.view()
                self.assertEqual(after["action_history"][:-1], before["action_history"])
                self.assertEqual(
                    after["action_history"][-1],
                    {
                        "kind": "match_ended",
                        "seq": 4,
                        "revision": 1,
                        "street": "preflop",
                        "reason": reason,
                        "winner": winner,
                        "pot": 15,
                    },
                )
                self.assertEqual(
                    (after["pot"], after["stacks"], after["result"]),
                    (before["pot"], before["stacks"], None),
                )
                for seat in ("A", "B"):
                    hand.game.terminal_command(
                        seat, hand.connections[seat], release=False
                    )
                hand.game.terminal_command("A", hand.connections["A"], release=True)
                self.assertIsNone(hand.rooms.snapshot())
                hand.deal()
                hand.game.tick(0)
                hand.game.submit("A", old_a, action("old-generation", 1))
                hand.game.detach("A", old_a)
                self.assertIsNone(
                    hand.game.attach(old.session_token, Connection(None, True))
                )
                self.assertEqual(
                    hand.view()["action_history"], before["action_history"]
                )

    def test_paid_engine_match_adds_result_after_settlement(self):
        hand = Hand()
        before = hand.rooms.snapshot()
        hand.rooms.commit_hand(before, replace(before.hand, stacks=(10, 975)))
        result = hand.move("A", "fold")[-2:]
        self.assertEqual(
            [(e["kind"], e["pot"], e["winner"]) for e in result],
            [("hand_settled", 15, "B"), ("match_ended", 0, "B")],
        )

    def test_long_legal_hands_reach_the_bound_and_reconnect_delivers_full_history(self):
        for ruleset, deck, raises, bound in (
            ("pdf", fixed_pdf_deck(), 3, 31),
            ("legacy", fixed_deck("showdown"), 2, 27),
        ):
            with self.subTest(ruleset=ruleset):
                hand = Hand(ruleset, deck)
                initial_bytes = len(json.dumps(hand.view(), separators=(",", ":")))
                hand.move("A", "call")
                for index in range(raises):
                    hand.move("B" if index % 2 == 0 else "A", "raise")
                hand.move("A" if raises % 2 else "B", "call")
                for _ in range(3):
                    hand.move("B", "check")
                    hand.move("A", "bet")
                    for index in range(raises):
                        hand.move("B" if index % 2 == 0 else "A", "raise")
                    hand.move("A" if raises % 2 else "B", "call")
                hand.terminal("B")
                view = hand.view()
                history = view["action_history"]
                self.assertEqual(len(history), bound)
                replacement = hand.connect("A")
                sampled_queue = replacement.queue.qsize()
                self.assertLessEqual(sampled_queue, QUEUE_CAPACITY)
                recovered = hand.drain()["A"][-1]
                self.assertEqual(recovered["action_history"], history)
                size = len(json.dumps(recovered, separators=(",", ":")))
                print(
                    f"History audit: {ruleset} {bound} events, compact snapshot {initial_bytes} → {size} bytes, reconnect queue {sampled_queue}/{QUEUE_CAPACITY}",
                    flush=True,
                )
