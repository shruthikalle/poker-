"""Probe the installed application on localhost with the packaged PDF deal."""

import json
import sys
from pathlib import Path

from httpx2 import Client
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "public-action-history"))
from history_probe import authenticate, receive, send, snapshot  # noqa: E402

HAND_FIELDS = {
    "type",
    "status",
    "seat",
    "bet_unit",
    "revision",
    "lifecycle",
    "lifecycle_revision",
    "presence",
    "turn_clock",
    "disconnect_grace",
    "match_result",
    "last_automatic_action",
    "action_history",
    "completed_hands",
    "match_statistics",
    "hand_id",
    "phase",
    "button",
    "actor",
    "stacks",
    "contributions",
    "pot",
    "board",
    "raise_count",
    "ready_seats",
    "own_hole_cards",
    "legal_actions",
    "can_ready",
    "result",
    "match_winner",
    "bet_increment",
}
SUMMARY_FIELDS = {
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


def move(socket, revision, action):
    send(
        socket,
        type="action",
        hand_id=1,
        expected_revision=revision,
        action_id=f"audit-{revision}-{action}",
        action=action,
    )


def private(view, peer):
    terminal_fields = {"room_release"} if view["lifecycle"] == "complete" else set()
    assert set(view) == HAND_FIELDS | terminal_fields
    assert len(view["own_hole_cards"]) == 2
    # A card from a previous public board can be dealt privately in this hand.
    summaries = view["completed_hands"]
    assert all(set(summary) == SUMMARY_FIELDS for summary in summaries)
    current = {key: value for key, value in view.items() if key != "completed_hands"}
    assert all(
        json.dumps(card) not in json.dumps(current) for card in peer["own_hole_cards"]
    )


def run(port):
    address = f"127.0.0.1:{port}"
    endpoint = f"ws://{address}/ws"
    with (
        Client(base_url=f"http://{address}", trust_env=False, timeout=5) as client,
        connect(endpoint, proxy=None, open_timeout=3) as a,
        connect(endpoint, proxy=None, open_timeout=3) as b,
    ):
        context = client.get("/api/admission-context").json()["context"]
        headers = {"Admission-Context": context}
        created = client.post("/api/rooms", json={"bet_unit": 10}, headers=headers)
        assert created.status_code == 201
        host = created.json()
        joined = client.post(
            "/api/rooms/join", json={"room_code": host["room_code"]}, headers=headers
        )
        assert joined.status_code == 200
        guest = joined.json()
        authenticate(a, host)
        authenticate(b, guest)
        starts = [snapshot(socket, 1) for socket in (a, b)]
        for frame, peer, seat in zip(starts, reversed(starts), ("A", "B")):
            assert (frame["seat"], frame["actor"], frame["pot"]) == (seat, "A", 15)
            private(frame, peer)
        move(b, 1, "fold")
        assert (
            receive(b, lambda f: f["type"] == "action_ack")["error_code"]
            == "WRONG_TURN"
        )
        send(a, type="snapshot_request")
        opening = snapshot(a, 1)
        assert (opening["actor"], opening["pot"], len(opening["action_history"])) == (
            "A",
            15,
            3,
        )
        for revision, (socket, action) in enumerate(
            [(a, "call"), (b, "check"), (b, "check"), (a, "check")]
            + [(b, "check"), (a, "check")] * 2,
            start=1,
        ):
            move(socket, revision, action)
            lifecycle = "between_hands" if revision == 8 else "active"
            views = [snapshot(sock, revision + 1, lifecycle) for sock in (a, b)]
            if revision < 8:
                private(views[0], views[1])
                private(views[1], views[0])
        for view in views:
            assert view["result"]["kind"] == "showdown_win"
            assert view["result"]["winner"] == "A"
            assert view["result"]["showdown_hole_cards"] == {
                start["seat"]: start["own_hole_cards"] for start in starts
            }
            assert view["stacks"] == {"A": 510, "B": 490}
            assert view["completed_hands"][0]["payouts"] == {"A": 20, "B": 0}
            assert view["completed_hands"][0]["board"] == view["board"]
            assert view["match_statistics"]["completed"] == 1

        for index, socket in enumerate((a, b), start=9):
            send(
                socket,
                type="ready",
                hand_id=1,
                expected_revision=index,
                action_id=f"ready-{index}",
            )
            snapshot(a, index + 1, "between_hands" if index == 9 else "active")
        b.close()
        terminal = snapshot(a, 11, "complete")
        assert terminal["pot"] == 15 and terminal["result"] is None
        assert terminal["match_statistics"] == views[0]["match_statistics"]
        with connect(endpoint, proxy=None, open_timeout=3) as returning:
            authenticate(returning, guest)
            restored = snapshot(returning, 11, "complete")
            assert restored["completed_hands"] == views[0]["completed_hands"]
            previous_board = set(restored["completed_hands"][0]["board"])
            for view in (terminal, restored):
                assert previous_board.intersection(view["own_hole_cards"])
            private(terminal, restored)
            private(restored, terminal)
            send(a, type="acknowledge_result")
            retained = receive(
                a,
                lambda frame: (
                    frame.get("room_release", {}).get("acknowledged", {}).get("A")
                ),
            )
            assert not retained["room_release"]["eligible"]
            a.close()
        with (
            connect(endpoint, proxy=None, open_timeout=3) as recovered_a,
            connect(endpoint, proxy=None, open_timeout=3) as recovered_b,
        ):
            for socket, admission in ((recovered_a, host), (recovered_b, guest)):
                authenticate(socket, admission)
                recovered = snapshot(socket, 11, "complete")
                for field in (
                    "revision",
                    "lifecycle_revision",
                    "match_result",
                    "result",
                    "pot",
                    "stacks",
                    "action_history",
                    "completed_hands",
                    "match_statistics",
                ):
                    assert recovered[field] == retained[field], field
                assert recovered["room_release"]["acknowledged"] == {
                    "A": True,
                    "B": False,
                }
                assert not recovered["room_release"]["eligible"]
            send(recovered_b, type="acknowledge_result")
            receive(
                recovered_a, lambda frame: frame.get("room_release", {}).get("eligible")
            )
            send(recovered_a, type="release_room")
            for socket in (recovered_a, recovered_b):
                try:
                    while True:
                        socket.recv(timeout=5)
                except ConnectionClosed as closed:
                    assert closed.rcvd is not None and closed.rcvd.code == 4001

        fresh_context = client.get("/api/admission-context").json()["context"]
        assert fresh_context != context
        assert client.post(
            "/api/rooms", json={"bet_unit": 10}, headers=headers
        ).json() == {"detail": "ADMISSION_EXPIRED"}
        fresh = client.post(
            "/api/rooms",
            json={"bet_unit": 10},
            headers={"Admission-Context": fresh_context},
        )
        assert fresh.status_code == 201
        assert fresh.json()["session_token"] != host["session_token"]
        fresh_guest = client.post(
            "/api/rooms/join",
            json={"room_code": fresh.json()["room_code"]},
            headers={"Admission-Context": fresh_context},
        )
        assert fresh_guest.status_code == 200
        assert fresh_guest.json()["session_token"] != guest["session_token"]
        with (
            connect(endpoint, proxy=None, open_timeout=3) as new_socket,
            connect(endpoint, proxy=None, open_timeout=3) as new_peer,
        ):
            authenticate(new_socket, fresh.json())
            authenticate(new_peer, fresh_guest.json())
            for socket in (new_socket, new_peer):
                opening = snapshot(socket, 1)
                assert opening["stacks"] == {"A": 495, "B": 490}
                assert opening["completed_hands"] == []
                assert opening["match_statistics"]["completed"] == 0
            message = '{"type":"ping"}'
            new_socket.send(message.ljust(4096))
            assert receive(new_socket, lambda frame: frame["type"] == "pong") == {
                "type": "pong"
            }
            new_socket.send(message.ljust(4097))
            try:
                new_socket.recv(timeout=5)
            except ConnectionClosed as closed:
                assert closed.rcvd is not None and closed.rcvd.code == 1009
            else:
                raise AssertionError("expected transport close at 4097 bytes")
    print(
        "Installed wire: wrong turn unchanged; flush wins 20; stacks 510/490;"
        " both terminal seats recovered with history and acknowledgment;"
        " explicit release, retired context rejected, new room and empty archive"
    )
    print(
        "Installed wire size boundary: 4096-byte ping accepted, 4097 bytes closed with 1009"
    )


if __name__ == "__main__":
    run(int(sys.argv[1]))
