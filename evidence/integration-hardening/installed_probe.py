"""Probe the installed application on localhost with the packaged PDF deal."""

import json
import sys
from pathlib import Path

from httpx2 import Client
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "public-action-history"))
from history_probe import authenticate, receive, send, snapshot  # noqa: E402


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
    assert len(view["own_hole_cards"]) == 2
    assert all(
        json.dumps(card) not in json.dumps(view) for card in peer["own_hole_cards"]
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
            private(terminal, restored)
            private(restored, terminal)
            send(a, type="acknowledge_result")
            send(returning, type="acknowledge_result")
            receive(a, lambda frame: frame.get("room_release", {}).get("eligible"))
            send(a, type="release_room")
            for socket in (a, returning):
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
        with connect(endpoint, proxy=None, open_timeout=3) as new_socket:
            authenticate(new_socket, fresh.json())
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
        "Installed wire: wrong turn unchanged; flush wins 20; stacks 510/490; hand 2 archive recovered; release, retired context rejection, fresh admission"
    )
    print(
        "Installed wire size boundary: 4096-byte ping accepted, 4097 bytes closed with 1009"
    )


if __name__ == "__main__":
    run(int(sys.argv[1]))
