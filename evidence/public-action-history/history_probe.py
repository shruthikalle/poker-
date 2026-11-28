"""Observe public hand history after a client misses intermediate snapshots."""

import argparse
import json
from time import monotonic

from httpx2 import Client
from websockets.sync.client import connect


def send(socket, **frame):
    socket.send(json.dumps(frame))


def receive(socket, predicate):
    deadline = monotonic() + 5
    while (remaining := deadline - monotonic()) > 0:
        frame = json.loads(socket.recv(timeout=remaining))
        if predicate(frame):
            return frame
    raise AssertionError("expected frame was not received")


def snapshot(socket, revision, lifecycle="active"):
    return receive(
        socket,
        lambda frame: (
            frame.get("type") == "snapshot"
            and frame["revision"] == revision
            and frame["lifecycle"] == lifecycle
        ),
    )


def authenticate(socket, admission):
    send(socket, type="auth", protocol="gameplay.v1", token=admission["session_token"])


def run(port, expected):
    address = f"127.0.0.1:{port}"
    ws_url = f"ws://{address}/ws"
    with Client(base_url=f"http://{address}", trust_env=False, timeout=5) as client:
        created = client.post("/api/rooms", json={"bet_unit": 10})
        assert created.status_code == 201, created.status_code
        host = created.json()
        joined = client.post("/api/rooms/join", json={"room_code": host["room_code"]})
        assert joined.status_code == 200, joined.status_code
        guest = joined.json()

    with connect(ws_url, proxy=None, open_timeout=3) as a:
        authenticate(a, host)
        with connect(ws_url, proxy=None, open_timeout=3) as b:
            authenticate(b, guest)
            initial = snapshot(a, 1)
            assert (initial["stacks"], initial["pot"]) == ({"A": 495, "B": 490}, 15)
            steps = (
                (a, "call", 20),
                (b, "check", 20),
                (b, "bet", 30),
                (a, "raise", 50),
                (b, "call", 60),
            )
            for revision, (socket, move, pot) in enumerate(steps, start=1):
                send(
                    socket,
                    type="action",
                    action_id=f"probe-{revision}",
                    expected_revision=revision,
                    hand_id=1,
                    action=move,
                )
                after = snapshot(a, revision + 1)
                assert after["pot"] == pot
            # B sends legal actions but deliberately never drains its intermediate stream.
        snapshot(a, 6, "paused")
        with connect(ws_url, proxy=None, open_timeout=3) as returning:
            authenticate(returning, guest)
            receive(returning, lambda frame: frame.get("lifecycle") == "active")
            send(returning, type="snapshot_request")
            recovered = snapshot(returning, 6)
        assert (recovered["phase"], recovered["pot"], recovered["contributions"]) == (
            "turn",
            60,
            {"A": 0, "B": 0},
        )
        assert recovered["board"] == ["Ah", "Kh", "Qh", "Jc"]
        print("Known actions: call 5, check, bet 10, raise pays 20, call 10")
        print(
            "Reconnect snapshot: hand 1, revision 6, turn, pot 60, street contributions 0/0"
        )
        has_history = "action_history" in recovered
        assert has_history == (expected == "present"), "unexpected history contract"
        print(f"Authoritative action history: {'present' if has_history else 'absent'}")
        if has_history:
            history = recovered["action_history"]
            assert history == after["action_history"]
            assert [event["seq"] for event in history] == list(range(1, 11))
            assert [event["kind"] for event in history] == [
                "hand_started",
                "blind_posted",
                "blind_posted",
                "action",
                "action",
                "board_revealed",
                "action",
                "action",
                "action",
                "board_revealed",
            ]
            paid = [
                (event["action"], event["amount"], event["pot"])
                for event in history
                if event["kind"] == "action"
            ]
            assert paid == [
                ("call", 5, 20),
                ("check", 0, 20),
                ("bet", 10, 30),
                ("raise", 20, 50),
                ("call", 10, 60),
            ]
            assert [
                event["cards"] for event in history if event["kind"] == "board_revealed"
            ] == [["Ah", "Kh", "Qh"], ["Jc"]]
            print(
                f"Recovered {len(history)} identical events on both seats, ordered payments {paid}"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8044)
    parser.add_argument("--expect", choices=("absent", "present"), required=True)
    args = parser.parse_args()
    run(args.port, args.expect)
