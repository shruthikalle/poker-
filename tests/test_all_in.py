"""Heads-up all-in accounting and showdown explanations."""

import unittest
from dataclasses import replace

from fastapi.testclient import TestClient

from poker.engine import apply_action, best_five, legal_actions, new_game
from poker.rooms import Room, RoomManager
from poker.server import create_app
from server.fixtures import fixed_pdf_deck
from server.history import transition_events
from server.views import player_view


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
            dict(events[-1].fields)["payout_a"] + dict(events[-1].fields)["payout_b"],
            1000,
        )

    def test_fold_to_shove_ends_without_revealing(self):
        state = new_game(ruleset="stack_percent")
        shoved = apply_action(state, "A", "all_in").state
        folded = apply_action(shoved, "B", "fold").state
        self.assertEqual(
            (folded.phase, folded.board, folded.stacks), ("finished", (), (510, 490))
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
