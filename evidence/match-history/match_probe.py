"""Compare completed-hand recovery after the next deal on a live server."""

import argparse
import sys
from pathlib import Path

from httpx2 import Client
from websockets.sync.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "public-action-history"))
from history_probe import authenticate, send, snapshot  # noqa: E402


def run(port, expected):
    address = f"127.0.0.1:{port}"
    ws_url = f"ws://{address}/ws"
    with Client(base_url=f"http://{address}", trust_env=False, timeout=5) as client:
        response = client.post("/api/rooms", json={"bet_unit": 10})
        assert response.status_code == 201
        host = response.json()
        response = client.post("/api/rooms/join", json={"room_code": host["room_code"]})
        assert response.status_code == 200
        guest = response.json()

    with connect(ws_url, proxy=None, open_timeout=3) as a:
        authenticate(a, host)
        with connect(ws_url, proxy=None, open_timeout=3) as b:
            authenticate(b, guest)
            assert snapshot(a, 1)["stacks"] == {"A": 495, "B": 490}
            send(
                a,
                type="action",
                hand_id=1,
                expected_revision=1,
                action_id="probe-fold",
                action="fold",
            )
            settled = snapshot(a, 2, "between_hands")
            payout = settled["action_history"][-1]
            assert (
                payout["kind"],
                payout["pot"],
                payout["payout_a"],
                payout["payout_b"],
            ) == ("hand_settled", 15, 0, 15)
            assert settled["stacks"] == {"A": 495, "B": 505}
            send(
                a,
                type="ready",
                hand_id=1,
                expected_revision=2,
                action_id="probe-ready-a",
            )
            snapshot(a, 3, "between_hands")
            send(
                b,
                type="ready",
                hand_id=1,
                expected_revision=3,
                action_id="probe-ready-b",
            )
            live_second = snapshot(a, 4)
            # Seat B sends Ready without reading the first hand's settlement.
        snapshot(a, 4, "paused")
        with connect(ws_url, proxy=None, open_timeout=3) as b:
            authenticate(b, guest)
            snapshot(b, 4)
            send(b, type="snapshot_request")
            recovered = snapshot(b, 4)

    assert (recovered["hand_id"], recovered["stacks"], recovered["pot"]) == (
        2,
        {"A": 485, "B": 500},
        15,
    )
    assert [event["kind"] for event in recovered["action_history"]] == [
        "hand_started",
        "blind_posted",
        "blind_posted",
    ]
    print("Hand 1: A folded; pot awarded 15, payouts A/B 0/15, ending stacks 495/505")
    print(
        "Reconnected at hand 2, revision 4; stacks 485/500, pot 15, current history has 3 deal events"
    )
    has_archive = "completed_hands" in recovered and "match_statistics" in recovered
    assert has_archive == (expected == "present")
    print(
        f"Previous summary and cumulative statistics: {'present' if has_archive else 'absent'}"
    )
    if has_archive:
        assert (
            recovered["completed_hands"]
            == live_second["completed_hands"]
            == settled["completed_hands"]
        )
        assert recovered["match_statistics"] == settled["match_statistics"]
        assert len(recovered["completed_hands"]) == 1
        assert recovered["match_statistics"]["completed"] == 1
        print("Both seats recovered one identical summary and one completed hand")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8044)
    parser.add_argument("--expect", choices=("absent", "present"), required=True)
    args = parser.parse_args()
    run(args.port, args.expect)
