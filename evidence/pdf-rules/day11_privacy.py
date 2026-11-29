"""Compare raw PDF engine state with actual per-seat WebSocket snapshots."""

import json
from dataclasses import asdict

from fastapi.testclient import TestClient

from poker.rooms import RoomManager
from poker.server import create_app
from server.fixtures import fixed_pdf_deck


def exposed(
    payload: object, cards: tuple[str, ...], hidden: tuple[str, ...]
) -> dict[str, object]:
    wire = json.dumps(payload, sort_keys=True)
    return {
        "opponent_cards": [card for card in cards if json.dumps(card) in wire],
        "unrevealed_cards": sum(json.dumps(card) in wire for card in hidden),
        "contains_deck_field": '"deck"' in wire,
        "contains_other_token": any(
            token in wire for token in ("synthetic-a-token", "synthetic-b-token")
        ),
    }


def main() -> None:
    tokens = iter(("synthetic-a-token", "synthetic-b-token"))
    rooms = RoomManager(
        ruleset="pdf", token_factory=tokens.__next__, deck=fixed_pdf_deck()
    )
    with TestClient(create_app(rooms)) as client:
        host = client.post("/api/rooms", json={"bet_unit": 10}).json()
        guest = client.post(
            "/api/rooms/join", json={"room_code": host["room_code"]}
        ).json()
        hand = rooms.snapshot().hand
        raw = asdict(hand)
        with client.websocket_connect("/ws") as a:
            a.send_json(
                {
                    "type": "auth",
                    "token": host["session_token"],
                    "protocol": "gameplay.v1",
                }
            )
            a.receive_json()  # Waiting for the other gameplay socket.
            with client.websocket_connect("/ws") as b:
                b.send_json(
                    {
                        "type": "auth",
                        "token": guest["session_token"],
                        "protocol": "gameplay.v1",
                    }
                )
                seat_a = a.receive_json()
                seat_b = b.receive_json()
                assert seat_a["lifecycle"] == seat_b["lifecycle"] == "active"
                assert seat_a["stacks"] == seat_b["stacks"] == {"A": 495, "B": 490}
                raw_report = exposed(raw, hand.hole_cards[1], hand.deck)
                a_report = exposed(seat_a, hand.hole_cards[1], hand.deck)
                b_report = exposed(seat_b, hand.hole_cards[0], hand.deck)
                assert (
                    raw_report["opponent_cards"] and raw_report["contains_deck_field"]
                )
                assert raw_report["unrevealed_cards"] == len(hand.deck)
                assert not any(a_report.values()) and not any(b_report.values())
                print(
                    json.dumps(
                        {
                            "scenario": "PDF first hand, before the flop",
                            "controlled_raw_engine_state": raw_report,
                            "live_seat_a_snapshot": a_report,
                            "live_seat_b_snapshot": b_report,
                            "decision": "keep explicit per-seat serialization",
                        },
                        indent=2,
                    )
                )


if __name__ == "__main__":
    main()
