"""Heads-up all-in accounting and showdown explanations."""

import unittest
from dataclasses import replace

from fastapi.testclient import TestClient

from poker.engine import apply_action, best_five, legal_actions, new_game
from poker.rooms import Room, RoomManager
from poker.server import create_app
from server.fixtures import fixed_pdf_deck
from server.history import transition_events
from server.match_history import MatchArchive
from server.views import player_view
from test_action_history import Hand
from test_coordinator import action, ready
from test_pdf_rules import deck_for


class AllInTests(unittest.TestCase):
    def test_equal_stacks_run_out_and_explain_flush(self):
        state = new_game(deck=fixed_pdf_deck(), ruleset="stack_percent")
        self.assertIn("all_in", legal_actions(state, "A"))
        shoved = apply_action(state, "A", "all_in").state
        self.assertEqual((shoved.pot, shoved.stacks), (510, (0, 490)))
        self.assertEqual(shoved.actor, "B")
        settled = apply_action(shoved, "B", "call").state
        self.assertEqual(
            (settled.phase, len(settled.board), settled.pot), ("showdown", 5, 0)
        )
        self.assertEqual((settled.winner, settled.stacks), ("A", (1000, 0)))
        self.assertEqual(
            best_five(settled, "A"), ("Flush", ("9h", "5h", "Ah", "Kh", "Qh"))
        )
        view = player_view(Room("private", 10, "token-a", "token-b", settled), "B", 3)
        self.assertEqual(
            view["result"]["best_hands"]["A"],
            {"category": "Flush", "cards": ["9h", "5h", "Ah", "Kh", "Qh"]},
        )
        events = transition_events(shoved, settled, 3, "B", "call", automatic=False)
        self.assertEqual(
            [event.street for event in events if event.kind == "board_revealed"],
            ["flop", "turn", "river"],
        )
        self.assertEqual(events[-1].street, "river")

    def test_unmatched_shove_refunds_excess_and_preserves_chips(self):
        state = replace(
            new_game(deck=fixed_pdf_deck(), ruleset="stack_percent"), stacks=(885, 100)
        )
        shoved = apply_action(state, "A", "all_in").state
        self.assertEqual((shoved.stacks, shoved.pot), ((0, 100), 900))
        self.assertIn("all_in", legal_actions(shoved, "B"))
        settled = apply_action(shoved, "B", "all_in").state
        self.assertEqual(
            (settled.phase, settled.winner, settled.stacks, settled.pot),
            ("showdown", "A", (1000, 0), 0),
        )
        self.assertEqual(sum(settled.stacks), 1000)
        events = transition_events(shoved, settled, 3, "B", "all_in", automatic=False)
        self.assertEqual(
            dict(events[1].fields), {"seat": "A", "amount": 780, "pot": 220}
        )
        self.assertEqual(
            dict(events[-1].fields),
            {
                "outcome": "showdown",
                "winner": "A",
                "pot": 220,
                "payout_a": 220,
                "payout_b": 0,
            },
        )

    def test_fold_to_shove_ends_without_revealing(self):
        state = new_game(ruleset="stack_percent")
        shoved = apply_action(state, "A", "all_in").state
        folded = apply_action(shoved, "B", "fold").state
        self.assertEqual(
            (folded.phase, folded.board, folded.stacks), ("finished", (), (510, 490))
        )
        self.assertEqual(
            (
                folded.settlement.pot,
                folded.settlement.payouts,
                folded.settlement.refunds,
            ),
            (20, (20, 0), (490, 0)),
        )

    def test_short_all_in_call_runs_out_and_refunds_bettor(self):
        state = replace(
            new_game(deck=fixed_pdf_deck(), ruleset="stack_percent"),
            stacks=(100, 885),
        )
        state = apply_action(state, "A", "call").state
        shoved = apply_action(state, "B", "all_in").state
        self.assertNotIn("call", legal_actions(shoved, "A"))
        self.assertIn("all_in", legal_actions(shoved, "A"))
        settled = apply_action(shoved, "A", "all_in").state
        self.assertEqual(
            (settled.phase, settled.winner, settled.stacks),
            ("showdown", "A", (210, 790)),
        )
        history = transition_events(shoved, settled, 4, "A", "all_in", automatic=False)
        self.assertEqual(dict(history[0].fields)["pot"], 1000)
        self.assertEqual(dict(history[0].fields)["amount"], 95)
        self.assertEqual(
            dict(history[1].fields), {"seat": "B", "amount": 790, "pot": 210}
        )
        archive = MatchArchive(opening=(105, 895)).settle(
            settled, history[-1], automatic=False
        )
        summary = archive.hands[0].wire()
        self.assertEqual(summary["payouts"], {"A": 210, "B": 0})
        self.assertEqual(summary["refunds"], {"A": 0, "B": 790})
        self.assertEqual(summary["net"], {"A": 105, "B": -105})
        self.assertEqual((summary["pot"], archive.largest_pot), (210, 210))

    def test_raise_cap_rejects_increase_but_permits_short_all_in_call(self):
        state = new_game(ruleset="stack_percent")
        for seat, payment in (("A", 15), ("B", 20), ("A", 20)):
            state = self.accepted(state, seat, "raise", amount=payment)
        self.assertEqual(state.raise_count, 3)
        self.assertEqual(legal_actions(state, "B"), {"call", "fold"})
        rejected = apply_action(state, "B", "all_in")
        self.assertFalse(rejected.accepted)
        self.assertIs(rejected.state, state)

        equal = new_game(ruleset="stack_percent")
        equal = self.accepted(equal, "A", "raise", amount=15)
        equal = self.accepted(equal, "B", "raise", amount=20)
        equal = self.accepted(equal, "A", "all_in")
        self.assertEqual(equal.raise_count, 3)
        self.assertEqual(legal_actions(equal, "B"), {"all_in", "call", "fold"})
        self.assertEqual(self.accepted(equal, "B", "all_in").settlement.refunds, (0, 0))

        short = replace(new_game(ruleset="stack_percent"), stacks=(100, 885))
        short = self.accepted(short, "A", "call")
        short = self.accepted(short, "B", "raise", amount=10)
        short = self.accepted(short, "A", "raise", amount=20)
        short = self.accepted(short, "B", "all_in")
        self.assertEqual(short.raise_count, 3)
        self.assertEqual(legal_actions(short, "A"), {"all_in", "fold"})
        settled = self.accepted(short, "A", "all_in")
        self.assertEqual(settled.settlement.refunds, (0, 790))

    def test_all_in_increase_below_regular_minimum_still_counts_as_a_raise(self):
        state = replace(new_game(ruleset="stack_percent"), stacks=(21, 964))
        state = self.accepted(state, "A", "call")
        state = self.accepted(state, "B", "raise", amount=10)
        self.assertNotIn("raise", legal_actions(state, "A"))
        state = self.accepted(state, "A", "all_in")
        self.assertEqual((state.raise_count, state.contributions), (2, (26, 20)))
        settled = self.accepted(state, "B", "call")
        self.assertEqual(
            (settled.settlement.pot, settled.settlement.refunds), (52, (0, 0))
        )

    def test_unequal_runouts_across_streets_and_both_orientations(self):
        tie_deck = deck_for(("As", "Ks", "Qs", "Js", "Ts"), ("2c", "3d"), ("4c", "5d"))
        for street, bettor, deck, initial, winner, payouts, refunds, final in (
            (
                "flop",
                "B",
                fixed_pdf_deck(),
                (105, 895),
                "A",
                (210, 0),
                (0, 790),
                (210, 790),
            ),
            (
                "turn",
                "A",
                fixed_pdf_deck(),
                (895, 105),
                "A",
                (210, 0),
                (790, 0),
                (1000, 0),
            ),
            (
                "river",
                "B",
                tie_deck,
                (105, 895),
                None,
                (105, 105),
                (0, 790),
                (105, 895),
            ),
        ):
            with self.subTest(street=street, bettor=bettor):
                opening = new_game(ruleset="stack_percent", deck=deck)
                state = replace(opening, stacks=(initial[0] - 5, initial[1] - 10))
                state = self.accepted(state, "A", "call")
                state = self.accepted(state, "B", "check")
                if street != "flop":
                    state = self.accepted(state, "B", "bet", amount=20)
                    state = self.accepted(state, "A", "call")
                if street == "river":
                    state = self.accepted(state, "B", "check")
                    state = self.accepted(state, "A", "check")
                if bettor == "A":
                    state = self.accepted(state, "B", "check")
                state = self.accepted(state, bettor, "all_in")
                self.assertEqual((state.phase, state.raise_count), (street, 0))
                settled = self.accepted(state, "B" if bettor == "A" else "A", "all_in")
                self.assertEqual((settled.winner, settled.stacks), (winner, final))
                self.assertEqual(
                    (
                        settled.settlement.pot,
                        settled.settlement.payouts,
                        settled.settlement.refunds,
                    ),
                    (210, payouts, refunds),
                )

    def test_fold_and_automatic_fold_against_shove_recover_one_summary(self):
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                hand = Hand("stack_percent")
                hand.move("A", "all_in")
                command = action("fold", 2, "fold")
                if automatic:
                    hand.clock.advance_to(30_000_000_000)
                    hand.game.tick()
                    hand.drain()
                else:
                    ack = hand.send("B", command)[0]
                    self.assertTrue(ack["accepted"])
                    self.assertEqual(hand.send("B", command)[0], ack)
                settled = hand.view()
                (summary,) = settled["completed_hands"]
                self.assertEqual(summary["pot"], 20)
                self.assertEqual(summary["refunds"], {"A": 490, "B": 0})
                self.assertEqual(summary["payouts"], {"A": 20, "B": 0})
                self.assertEqual(summary["net"], {"A": 10, "B": -10})
                self.assertIs(summary["automatic"], automatic)
                self.assertEqual(settled["match_statistics"]["largest_pot"], 20)
                self.assertEqual(settled["match_statistics"]["completed"], 1)
                self.assertNotIn("showdown_hole_cards", settled["result"])
                hand.game.detach("A", hand.connections["A"])
                hand.connect("A")
                restored = hand.view()
                for key in ("completed_hands", "match_statistics", "action_history"):
                    self.assertEqual(restored[key], settled[key])

    def test_stack_percent_archive_evicts_refunded_folds_without_losing_stats(self):
        hand = Hand("stack_percent")
        for number in range(1, 52):
            hand.move(hand.view()["actor"], "fold")
            if number < 51:
                for seat in ("A", "B"):
                    revision = hand.rooms.snapshot().revision
                    self.assertTrue(
                        hand.send(
                            seat, ready(f"ready-{number}-{seat}", revision, number)
                        )[0]["accepted"]
                    )
        hand.connect("B")
        restored = hand.view("B")
        self.assertEqual(
            [entry["hand_id"] for entry in restored["completed_hands"]],
            list(range(2, 52)),
        )
        for summary in restored["completed_hands"]:
            self.assertEqual(summary["pot"], 10)
            self.assertEqual(sum(summary["refunds"].values()), 5)
        stats = restored["match_statistics"]
        self.assertEqual(
            (
                stats["completed"],
                stats["retained"],
                stats["evicted"],
                stats["largest_pot"],
            ),
            (51, 50, 1, 10),
        )
        self.assertEqual(stats["net"], {"A": -5, "B": 5})

    def accepted(self, state, seat, move, **kwargs):
        result = apply_action(state, seat, move, **kwargs)
        self.assertTrue(result.accepted, result.error)
        return result.state

    def test_explanations_use_independently_ranked_five_cards(self):
        examples = (
            ("High Card", "2c 5d 7h 9s Tc", "As Jd", "Kh Qd", "As Jd Tc 9s 7h"),
            ("Pair", "As 7d 4c 2h 9s", "Ac Kd", "Ad Qd", "Ac As Kd 9s 7d"),
            ("Two Pair", "As 8d 8c 5h 2s", "Ac 6c", "Kd Qd", "Ac As 8d 8c 6c"),
            ("Three of a Kind", "9c 9d Ks 7h 2c", "9s 4d", "Kd Ah", "9s 9c 9d Ks 7h"),
            ("Straight", "Ah Kh Qh Jc 2d", "Ts 3c", "9h 5h", "Ah Kh Qh Jc Ts"),
            ("Flush", "Ah Kh Qh Jc 2d", "9h 5h", "Ts 3c", "Ah Kh Qh 9h 5h"),
            ("Full House", "Ah Ad 7h 7c 2h", "As Kc", "Kh Qh", "Ah Ad As 7h 7c"),
            ("Four of a Kind", "9c 9d 9h 2s 2d", "9s Ac", "2c Kd", "9c 9d 9h 9s Ac"),
            ("Straight Flush", "5h 6h 7h Kh 2c", "8h 9h", "Ah 3h", "5h 6h 7h 8h 9h"),
            ("Straight", "Ac 2d 3h 4s 9c", "5d Kh", "Ad Qh", "Ac 2d 3h 4s 5d"),
            ("Royal Flush", "As Ks Qs Js Ts", "2c 3d", "4c 5d", "As Ks Qs Js Ts"),
        )
        for category, board, a, b, expected in examples:
            with self.subTest(category=category, board=board):
                state = new_game(
                    ruleset="stack_percent",
                    deck=deck_for(
                        tuple(board.split()), tuple(a.split()), tuple(b.split())
                    ),
                )
                state = self.accepted(state, "A", "all_in")
                state = self.accepted(state, "B", "call")
                name, cards = best_five(state, "A")
                self.assertEqual((name, set(cards)), (category, set(expected.split())))
                if category == "Royal Flush":
                    self.assertIsNone(state.winner)
                    self.assertEqual(set(best_five(state, "B")[1]), set(board.split()))
        board = ("As", "Kc", "Qd", "Jc", "2s")
        state = new_game(
            ruleset="stack_percent",
            deck=deck_for(board, ("Th", "Td"), ("Ts", "5c")),
        )
        state = self.accepted(state, "A", "all_in")
        state = self.accepted(state, "B", "call")
        self.assertIsNone(state.winner)
        category, cards = best_five(state, "A")
        self.assertEqual(category, "Straight")
        self.assertIn(set(cards), [set(board[:4]) | {ten} for ten in ("Th", "Td")])

    def test_live_all_in_result_and_public_board_history(self):
        manager = RoomManager(deck=fixed_pdf_deck(), ruleset="stack_percent")
        with TestClient(create_app(manager)) as client:
            host = client.post("/api/rooms", json={"bet_unit": 10}).json()
            guest = client.post(
                "/api/rooms/join", json={"room_code": host["room_code"]}
            ).json()
            with client.websocket_connect("/ws") as a:
                a.send_json(
                    {
                        "type": "auth",
                        "token": host["session_token"],
                        "protocol": "gameplay.v1",
                    }
                )
                a.receive_json()
                with client.websocket_connect("/ws") as b:
                    b.send_json(
                        {
                            "type": "auth",
                            "token": guest["session_token"],
                            "protocol": "gameplay.v1",
                        }
                    )
                    a.receive_json(), b.receive_json()
                    a.send_json(
                        {
                            "type": "action",
                            "action_id": "shove",
                            "hand_id": 1,
                            "expected_revision": 1,
                            "action": "all_in",
                        }
                    )
                    self.assertTrue(a.receive_json()["accepted"])
                    a.receive_json(), b.receive_json()
                    b.send_json(
                        {
                            "type": "action",
                            "action_id": "match",
                            "hand_id": 1,
                            "expected_revision": 2,
                            "action": "call",
                        }
                    )
                    self.assertTrue(b.receive_json()["accepted"])
                    for view in (a.receive_json(), b.receive_json()):
                        self.assertEqual(
                            view["result"]["best_hands"]["A"]["category"], "Flush"
                        )
                        self.assertEqual(view["result"]["winner"], "A")
                        self.assertEqual(view["completed_hands"][0]["pot"], 1000)
                        self.assertEqual(
                            [
                                event["street"]
                                for event in view["action_history"]
                                if event["kind"] == "board_revealed"
                            ],
                            ["flop", "turn", "river"],
                        )


if __name__ == "__main__":
    unittest.main()
