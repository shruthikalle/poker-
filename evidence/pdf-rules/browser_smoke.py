"""Two isolated browsers play the PDF-rule fixture through paid showdown."""

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser-interface"))
from browser_smoke import observe_wire, server, wait_text  # noqa: E402


def play(browser, capture_dir: Path | None = None):
    with server("pdf") as base:
        with browser.new_context() as ac, browser.new_context() as bc:
            a, b = ac.new_page(), bc.new_page()
            b.add_init_script("""globalThis.WebSocket = class extends WebSocket {
                constructor(url) { super(url); globalThis.fixtureSocket = this; }
            };""")
            traffic = {"A": observe_wire(a), "B": observe_wire(b)}
            a.goto(base)
            b.goto(base)
            wait_text(a, "#preview-stack", "500")
            expect(a.locator("#bet-unit")).to_be_disabled()
            a.get_by_role("button", name="Create room").click()
            a.get_by_role("heading", name="Waiting for opponent").wait_for()
            b.get_by_label("Room code").fill(a.locator("#room-code").inner_text())
            with b.expect_websocket() as guest_connection:
                b.get_by_role("button", name="Join room").click()
            for page, stack in ((a, 495), (b, 490)):
                wait_text(page, "#lifecycle", "Hand in play")
                wait_text(page, "#your-stack", f"{stack} chips")
                wait_text(page, "#pot", "15 chips")
                expect(page.locator("#your-cards .face")).to_have_count(2)
                expect(page.locator("#opponent-cards .face")).to_have_count(0)

            guest_wire = guest_connection.value
            original = next(
                frame
                for frame in reversed(traffic["B"][0])
                if frame.get("lifecycle") == "active"
            )
            with guest_wire.expect_event(
                "framereceived",
                predicate=lambda data: json.loads(data).get("type") == "action_ack",
            ) as rejected:
                b.evaluate("""() => fixtureSocket.send(JSON.stringify({
                    type: "action", action_id: "pdf-wrong-turn", hand_id: 1,
                    expected_revision: 1, action: "fold"
                }))""")
            assert json.loads(rejected.value)["error_code"] == "WRONG_TURN"
            with guest_wire.expect_event(
                "framereceived",
                predicate=lambda data: json.loads(data).get("type") == "snapshot",
            ) as unchanged:
                b.evaluate(
                    """() => fixtureSocket.send('{"type":"snapshot_request"}')"""
                )
            restored = json.loads(unchanged.value)
            for field in (
                "revision",
                "actor",
                "pot",
                "stacks",
                "board",
                "action_history",
                "completed_hands",
                "match_statistics",
            ):
                assert restored[field] == original[field], field

            steps = (
                (a, "Call · 5", 20, 0),
                (b, "Check", 20, 3),
                (b, "Bet · 10", 30, 3),
                (a, "Call · 10", 40, 4),
                (b, "Bet · 20", 60, 4),
                (a, "Call · 20", 80, 5),
                (b, "Check", 80, 5),
                (a, "Check", 0, 5),
            )
            for page, label, pot, board_size in steps:
                button = page.get_by_role("button", name=label, exact=True)
                expect(button).to_be_enabled()
                button.click()
                for observer in (a, b):
                    wait_text(observer, "#pot", f"{pot} chips")
                    expect(observer.locator("#board .face")).to_have_count(board_size)

            for page in (a, b):
                wait_text(page, "#result-title", "Player A wins at showdown")
            wait_text(a, "#your-stack", "540 chips")
            wait_text(b, "#your-stack", "460 chips")

            for seat, (incoming, _, urls, logs) in traffic.items():
                assert urls and all(url.endswith("/ws") for url in urls)
                assert not logs, logs
                frames = [
                    frame
                    for frame in incoming
                    if frame.get("type") == "snapshot" and frame.get("hand_id") == 1
                ]
                assert frames
                settled = frames[-1]
                assert settled["result"]["winner"] == "A"
                assert settled["action_history"][-1]["kind"] == "hand_settled"
                assert settled["action_history"][-1]["pot"] == 80
                (summary,) = settled["completed_hands"]
                assert summary["starting_stacks"] == {"A": 500, "B": 500}
                assert summary["ending_stacks"] == {"A": 540, "B": 460}
                assert summary["payouts"] == {"A": 80, "B": 0}
                assert summary["net"] == {"A": 40, "B": -40}
                assert settled["match_statistics"]["net"] == summary["net"]
                assert settled["match_statistics"]["completed"] == 1
                assert {len(frame["board"]) for frame in frames} >= {0, 3, 4, 5}
                for frame in frames:
                    assert "deck" not in frame and "burn_cards" not in frame
                    assert sum(frame["stacks"].values()) + frame["pot"] == 1000
                    if frame["phase"] != "showdown":
                        hidden = ("Ts", "3c") if seat == "A" else ("9h", "5h")
                        encoded = json.dumps(frame)
                        assert all(json.dumps(card) not in encoded for card in hidden)

            if capture_dir is not None:
                capture_dir.mkdir(parents=True, exist_ok=True)
                a.screenshot(path=str(capture_dir / "slide-showdown.png"))
                a.screenshot(
                    path=str(capture_dir / "seat-a-showdown.png"), full_page=True
                )
                b.screenshot(
                    path=str(capture_dir / "seat-b-showdown.png"), full_page=True
                )

            a.get_by_role("button", name="Ready", exact=True).click()
            b.get_by_role("button", name="Ready", exact=True).click()
            for page in (a, b):
                wait_text(page, "#game-title", "Hand 2 · Preflop")
            print(
                "PDF rules: wrong turn unchanged, private views, 80-chip showdown and"
                " 540/460 stacks, history and statistics agree, next dealer rotated"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", type=Path)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            play(browser, args.capture_dir)
        finally:
            browser.close()
