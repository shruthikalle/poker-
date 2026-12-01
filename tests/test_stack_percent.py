"""Variable wager behavior of the normal live table."""

import unittest

from fastapi.testclient import TestClient

from poker.engine import apply_action, legal_actions, new_game, wager_limits
from poker.server import create_app
from server.commands import COMMAND_SCHEMA


class StackPercentTests(unittest.TestCase):
    def test_every_selectable_blind_and_unsupported_values(self):
        for blind in range(2, 21, 2):
            with self.subTest(blind=blind), TestClient(create_app()) as client:
                result = client.post("/api/rooms", json={"bet_unit": blind})
                self.assertEqual(result.status_code, 201)
                guest = client.post(
                    "/api/rooms/join", json={"room_code": result.json()["room_code"]}
                )
                self.assertEqual(guest.status_code, 200)
                with client.websocket_connect("/ws") as socket:
                    socket.send_json(
                        {
                            "type": "auth",
                            "protocol": "gameplay.v1",
                            "token": result.json()["session_token"],
                        }
                    )
                    opening = socket.receive_json()
                self.assertEqual(
                    opening["contributions"], {"A": blind // 2, "B": blind}
                )
                self.assertEqual(
                    opening["stacks"], {"A": 500 - blind // 2, "B": 500 - blind}
                )
                self.assertEqual(opening["pot"], blind + blind // 2)
        with TestClient(create_app()) as client:
            for blind in (None, True, "10", -2, 0, 1, 3, 19, 21, 22, 10**9):
                with self.subTest(blind=blind):
                    self.assertEqual(
                        client.post("/api/rooms", json={"bet_unit": blind}).status_code,
                        422,
                    )

    def test_live_app_uses_variable_wagers(self):
        with TestClient(create_app()) as client:
            self.assertEqual(
                client.get("/api/config").json()["ruleset"], "stack_percent"
            )
            self.assertEqual(
                client.post("/api/rooms", json={"bet_unit": 12}).status_code, 201
            )

    def test_live_socket_sends_limits_and_commits_amount(self):
        with TestClient(create_app()) as client:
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
                    view_a, view_b = a.receive_json(), b.receive_json()
                    self.assertEqual(
                        view_a["wager_limits"]["raise"], {"min": 15, "max": 494}
                    )
                    self.assertIsNone(view_b["wager_limits"]["raise"])
                    a.send_json(
                        {
                            "type": "action",
                            "action_id": "variable-1",
                            "hand_id": 1,
                            "expected_revision": 1,
                            "action": "raise",
                            "amount": 30,
                        }
                    )
                    self.assertTrue(a.receive_json()["accepted"])
                    next_a, next_b = a.receive_json(), b.receive_json()
                    self.assertEqual(
                        (next_a["pot"], next_a["stacks"]), (45, {"A": 465, "B": 490})
                    )
                    self.assertEqual(
                        next_b["wager_limits"]["raise"], {"min": 35, "max": 489}
                    )

    def test_variable_raise_and_limits(self):
        state = new_game(ruleset="stack_percent")
        self.assertEqual(wager_limits(state, "A", "raise"), (15, 494))
        for amount in (None, 14, 495, True):
            with self.subTest(amount=amount):
                result = apply_action(state, "A", "raise", amount=amount)
                self.assertFalse(result.accepted)
                self.assertIs(result.state, state)
        raised = apply_action(state, "A", "raise", amount=30)
        self.assertTrue(raised.accepted)
        self.assertEqual((raised.state.stacks, raised.state.pot), ((465, 490), 45))
        self.assertEqual(wager_limits(raised.state, "B", "raise"), (35, 489))
        self.assertEqual(sum(raised.state.stacks) + raised.state.pot, 1000)

    def test_selected_blind_controls_minimum_and_turn_increment(self):
        state = new_game(bet_unit=12, ruleset="stack_percent")
        self.assertEqual(
            (state.stacks, state.contributions, state.pot), ((494, 488), (6, 12), 18)
        )
        self.assertEqual(wager_limits(state, "A", "raise"), (18, 493))
        state = apply_action(state, "A", "call").state
        state = apply_action(state, "B", "check").state
        self.assertEqual(wager_limits(state, "B", "bet"), (12, 487))
        state = apply_action(state, "B", "check").state
        state = apply_action(state, "A", "check").state
        self.assertEqual(state.phase, "turn")
        self.assertEqual(wager_limits(state, "B", "bet"), (24, 487))

    def test_bet_after_checks_and_minimum(self):
        state = new_game(ruleset="stack_percent")
        state = apply_action(state, "A", "call").state
        state = apply_action(state, "B", "check").state
        self.assertEqual(state.phase, "flop")
        self.assertEqual(wager_limits(state, "B", "bet"), (10, 489))
        state = apply_action(state, "B", "bet", amount=20).state
        self.assertEqual((state.pot, state.stacks), (40, (490, 470)))
        self.assertIn("raise", legal_actions(state, "A"))

    def test_transport_amount_schema(self):
        base = {
            "type": "action",
            "action_id": "raise-1",
            "hand_id": 1,
            "expected_revision": 1,
            "action": "raise",
        }
        self.assertEqual(
            COMMAND_SCHEMA.validate_python({**base, "amount": 30}).amount, 30
        )
        for amount in (0, -1, True, "30", 2**53):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                COMMAND_SCHEMA.validate_python({**base, "amount": amount})
        with self.assertRaises(ValueError):
            COMMAND_SCHEMA.validate_python({**base, "action": "call", "amount": 30})


if __name__ == "__main__":
    unittest.main()
