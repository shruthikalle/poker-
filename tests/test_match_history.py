"""Independent settlement and archive oracles at the coordinator boundary."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

from server.clock import SECOND
from server.connections import Connection
from server.fixtures import fixed_deck, fixed_pdf_deck
from test_action_history import Hand
from test_coordinator import action, ready
from test_pdf_rules import deck_for


def finish_and_deal(hand):
    current = hand.view()
    hand.move(current["actor"], "fold")
    settled = hand.view()
    for offset, seat in enumerate(("A", "B")):
        hand.send(
            seat,
            ready(f"ready-{seat}", settled["revision"] + offset, settled["hand_id"]),
        )
    return settled


class MatchHistoryTests(unittest.TestCase):
    def test_exact_fold_and_next_hand_opening_for_both_rulesets(self):
        for ruleset, initial in (("pdf", 500), ("legacy", 200)):
            with self.subTest(ruleset=ruleset):
                hand = Hand(
                    ruleset,
                    fixed_deck("showdown") if ruleset == "legacy" else fixed_pdf_deck(),
                )
                self.assertEqual(hand.view()["match_statistics"]["completed"], 0)
                first = finish_and_deal(hand)
                expected = {
                    "hand_id": 1,
                    "dealer": "A",
                    "revision": 2,
                    "street": "preflop",
                    "outcome": "fold",
                    "winner": "B",
                    "automatic": False,
                    "pot": 15,
                    "payouts": {"A": 0, "B": 15},
                    "starting_stacks": {"A": initial, "B": initial},
                    "ending_stacks": {"A": initial - 5, "B": initial + 5},
                    "net": {"A": -5, "B": 5},
                    "board": [],
                }
                self.assertEqual(first["completed_hands"], [expected])
                self.assertEqual(hand.view("B")["completed_hands"], [expected])
                self.assertEqual(
                    hand.view()["stacks"], {"A": initial - 15, "B": initial}
                )
                second = finish_and_deal(hand)
                self.assertEqual(
                    second["completed_hands"][-1]["starting_stacks"],
                    expected["ending_stacks"],
                )
                self.assertEqual(
                    second["match_statistics"],
                    {
                        "completed": 2,
                        "wins": {"A": 1, "B": 1},
                        "ties": 0,
                        "showdowns": 0,
                        "folds": 2,
                        "automatic_folds": 0,
                        "net": {"A": 0, "B": 0},
                        "largest_pot": 15,
                        "retained": 2,
                        "evicted": 0,
                    },
                )

    def test_exact_showdown_and_tie_from_public_payout_event(self):
        board = ("As", "Ks", "Qs", "Js", "Ts")
        for deck, winner, payout, net in (
            (fixed_pdf_deck(), "A", {"A": 60, "B": 0}, {"A": 30, "B": -30}),
            (
                deck_for(board, ("2c", "3d"), ("4c", "5d")),
                None,
                {"A": 30, "B": 30},
                {"A": 0, "B": 0},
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
                (summary,) = view["completed_hands"]
                self.assertEqual(
                    (
                        summary["winner"],
                        summary["outcome"],
                        summary["pot"],
                        summary["payouts"],
                        summary["net"],
                    ),
                    (winner, "showdown", 60, payout, net),
                )
                self.assertEqual(summary["board"], view["board"])
                self.assertEqual(view["match_statistics"]["ties"], int(winner is None))
                private = hand.rooms.snapshot().hand
                encoded = json.dumps(summary)
                for card in (
                    *private.hole_cards[0],
                    *private.hole_cards[1],
                    *private.burn_cards,
                    *private.deck,
                ):
                    self.assertNotIn(json.dumps(card), encoded)

    def test_automatic_fold_and_transport_termination_count_differently(self):
        hand = Hand()
        hand.clock.advance_to(30 * SECOND)
        hand.game.tick()
        before = hand.view()
        self.assertTrue(before["completed_hands"][0]["automatic"])
        self.assertEqual(before["match_statistics"]["automatic_folds"], 1)
        hand.terminal("B")
        after = hand.view()
        self.assertEqual(after["completed_hands"], before["completed_hands"])
        self.assertEqual(after["match_statistics"], before["match_statistics"])
        interrupted = Hand()
        interrupted.move("A", "call")
        interrupted.terminal("B")
        view = interrupted.view()
        self.assertEqual(view["pot"], 20)
        self.assertEqual(view["completed_hands"], [])
        self.assertEqual(view["match_statistics"]["net"], {"A": 0, "B": 0})

    def test_atomic_failure_preserves_state_timing_and_replay(self):
        hand = Hand()
        before = hand.rooms.snapshot()
        timing = hand.game._timing
        command = action("fold", 1, "fold")
        with patch(
            "server.match_history.MatchArchive.settle",
            side_effect=RuntimeError("probe"),
        ):
            with self.assertRaisesRegex(RuntimeError, "probe"):
                hand.send("A", command)
        self.assertIs(hand.rooms.snapshot(), before)
        self.assertIs(hand.game._timing, timing)
        self.assertEqual(hand.game._accepted, {})
        self.assertEqual(hand.drain(), {"A": [], "B": []})
        self.assertTrue(hand.send("A", command)[0]["accepted"])
        self.assertEqual(len(hand.view()["completed_hands"]), 1)

    def test_concurrent_replay_and_replacement_record_exactly_once(self):
        hand = Hand()
        command = action("fold", 1, "fold")
        old = hand.connections["A"]
        gate = Barrier(2)

        def submit():
            gate.wait(timeout=2)
            hand.game.submit("A", old, command)

        with ThreadPoolExecutor(max_workers=2) as threads:
            jobs = [threads.submit(submit) for _ in range(2)]
            for job in jobs:
                job.result(timeout=3)
        acks = [frame for frame in hand.drain()["A"] if frame["type"] == "action_ack"]
        self.assertEqual(len(acks), 2)
        self.assertEqual(acks[0], acks[1])
        hand.connect("A")
        hand.game.submit("A", old, action("stale", 1, "fold"))
        self.assertEqual(hand.view()["match_statistics"]["completed"], 1)

    def test_engine_terminal_includes_paid_hand_before_room_release(self):
        hand = Hand()
        initial = hand.rooms.snapshot()
        credential = hand.admissions["A"].session_token
        hand.rooms.commit_hand(initial, replace(initial.hand, stacks=(10, 975)))
        hand.move("A", "fold")
        snapshot = hand.view()
        self.assertEqual(snapshot["match_result"], {"reason": "engine", "winner": "B"})
        self.assertEqual(snapshot["match_statistics"]["completed"], 1)
        for seat in ("A", "B"):
            hand.game.terminal_command(seat, hand.connections[seat], release=False)
        hand.game.terminal_command("A", hand.connections["A"], release=True)
        self.assertIsNone(hand.rooms.snapshot())
        old = hand.connections["B"]
        hand.deal()
        hand.game.detach("B", old)
        hand.game.tick(0)
        self.assertIsNone(hand.game.attach(credential, Connection(None, True)))
        self.assertEqual(hand.view()["completed_hands"], [])
        self.assertEqual(hand.view()["match_statistics"]["completed"], 0)

    def test_naturally_played_eviction_reconnect_and_maximum_snapshot(self):
        hand = Hand()
        all_summaries = []
        for number in range(1, 56):
            settled = finish_and_deal(hand)
            all_summaries.append(settled["completed_hands"][-1])
            stats = settled["match_statistics"]
            self.assertEqual(
                (stats["completed"], stats["retained"], stats["evicted"]),
                (number, min(number, 50), max(0, number - 50)),
            )
        self.assertEqual(
            [summary["hand_id"] for summary in settled["completed_hands"]],
            list(range(6, 56)),
        )
        self.assertEqual(stats["wins"], {"A": 27, "B": 28})
        self.assertEqual(stats["net"], {"A": -5, "B": 5})
        dealer = hand.view()["button"]
        other = "A" if dealer == "B" else "B"
        hand.play(
            (dealer, "call"),
            (other, "raise"),
            (dealer, "raise"),
            (other, "raise"),
            (dealer, "call"),
        )
        for _ in range(3):
            hand.play(
                (other, "check"),
                (dealer, "bet"),
                (other, "raise"),
                (dealer, "raise"),
                (other, "raise"),
                (dealer, "call"),
            )
        hand.terminal("B")
        view = hand.view()
        self.assertEqual(len(view["action_history"]), 31)
        self.assertEqual(len(view["completed_hands"]), 50)
        self.assertEqual(view["match_statistics"]["completed"], 56)
        replacement = hand.connect("A")
        occupancy = replacement.queue.qsize()
        recovered = hand.drain()["A"][-1]
        self.assertEqual(recovered["completed_hands"], view["completed_hands"])
        size = len(json.dumps(recovered, separators=(",", ":")))
        archive_size = len(
            json.dumps(recovered["completed_hands"], separators=(",", ":"))
        )
        all_summaries.append(recovered["completed_hands"][-1])
        unbounded_size = len(json.dumps(all_summaries, separators=(",", ":")))
        print(
            f"Match archive audit: 56 legal settlements; 50 retained, 6 evicted; 31 current events; snapshot {size} bytes, archive {archive_size} bytes, reconnect queue {occupancy}/32",
            flush=True,
        )
        print(
            f"Retention comparison: same 56 summaries, unbounded serialization {unbounded_size} bytes versus bounded archive {archive_size} bytes",
            flush=True,
        )
