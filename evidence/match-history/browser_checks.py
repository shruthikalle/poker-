"""Exercise the match archive through real browsers, sockets, and room rollover."""

import argparse
import json
import sys
from contextlib import ExitStack
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "public-action-history"))
from browser_checks import advance_clock, button, play, seat_players  # noqa: E402
from browser_smoke import lost_ack_router, observe_wire, server, wait_text  # noqa: E402


def completed(page, count):
    wait_text(page, "#match-completed", str(count))


def archive(page):
    return page.locator("#match-hands li")


def next_hand(a, b, number):
    for page in (a, b):
        button(page, "Ready").click()
    for page in (a, b):
        wait_text(page, "#history-title", f"Action history · Hand {number}")


def compare(traces, revision):
    views = [
        next(
            frame
            for frame in reversed(trace[0])
            if frame.get("type") == "snapshot"
            and frame["revision"] == revision
            and "completed_hands" in frame
        )
        for trace in traces
    ]
    for key in ("completed_hands", "match_statistics"):
        assert views[0][key] == views[1][key], key
    first = views[0]["completed_hands"][0]
    for hidden in (
        "9h",
        "5h",
        "Ts",
        "3c",
        "2c",
        "4d",
        "6s",
        "deck",
        "burn_cards",
        "session_token",
        "action_id",
    ):
        assert json.dumps(hidden) not in json.dumps(first), "private detail in archive"


def wrong_turn_router(page, outcomes):
    """Use B's authenticated connection to bypass the disabled UI in this test."""
    submitted = False

    def route(client):
        upstream = client.connect_to_server()

        def receive(payload):
            nonlocal submitted
            frame = json.loads(payload)
            if not submitted and frame.get("lifecycle") == "active":
                assert frame["seat"] == "B" and frame["actor"] == "A"
                submitted = True
                upstream.send(
                    json.dumps(
                        {
                            "type": "action",
                            "hand_id": frame["hand_id"],
                            "expected_revision": frame["revision"],
                            "action_id": "wrong-turn-browser-audit",
                            "action": "fold",
                        }
                    )
                )
            elif frame.get("action_id") == "wrong-turn-browser-audit":
                outcomes.append(frame["error_code"])
            client.send(payload)

        upstream.on_message(receive)

    page.route_web_socket("**/ws", route)


def run(first, second, *, adversarial=False):
    with (
        server("public_history") as base,
        first.new_context(base_url=base) as ac,
        second.new_context(base_url=base) as bc,
    ):
        a, b = ac.new_page(), bc.new_page()
        traces = [observe_wire(page) for page in (a, b)]
        rejected, transmitted = [], []
        if adversarial:
            wrong_turn_router(b, rejected)
            lost_ack_router(transmitted)(a)
        for page in (a, b):
            page.goto(base)
        seat_players(a, b)
        for page in (a, b):
            expect(page.locator("#match-empty")).to_be_visible()
        if adversarial:
            expect(button(b, "Fold")).to_be_disabled()
            for page in (a, b):
                wait_text(page, "#pot", "15 chips")
            assert rejected == ["WRONG_TURN"]
        play(a, b, base)
        completed(a, 1)
        completed(b, 1)
        expect(archive(a).first).to_contain_text("You won at showdown")
        expect(archive(a).first).to_contain_text("100 chips awarded · Your net +50")
        expect(archive(b).first).to_contain_text("Opponent won at showdown")
        expect(archive(b).first).to_contain_text("Your net -50")
        button(b, "Fold").click()
        completed(a, 2)
        completed(b, 2)
        expect(archive(a).last).to_contain_text(
            "Dealer B · 15 chips awarded · Your net +5"
        )
        wait_text(a, "#match-net", "+55")
        wait_text(b, "#match-net", "-55")
        a.reload()
        completed(a, 2)
        assert archive(a).count() == 2
        next_hand(a, b, 3)
        b.goto("about:blank")
        wait_text(a, "#lifecycle", "Hand paused")
        advance_clock(a, 3)
        wait_text(a, "#result-title", "Player A wins the match by forfeit")
        b.goto(base)
        completed(b, 2)
        completed(a, 2)
        compare(
            traces,
            next(
                frame["revision"]
                for frame in reversed(traces[1][0])
                if frame.get("lifecycle") == "complete"
            ),
        )
        for trace in traces:
            assert not trace[3], "unexpected browser console messages"
        for page in (a, b):
            assert page.evaluate(
                "!sessionStorage.getItem('heads-up-session-v1').includes('completed_hands')"
            )

        key = "heads-up-session-v1"
        saved = a.evaluate("key => sessionStorage.getItem(key)", key)
        replacement = ac.new_page()
        replacement.goto(base)
        replacement.evaluate(
            "([key, saved]) => sessionStorage.setItem(key, saved)", [key, saved]
        )
        replacement.reload()
        completed(replacement, 2)
        wait_text(a, "#connection-label", "Session replaced")
        expect(a.locator("#match-history-status")).to_be_visible()
        for page in (replacement, b):
            button(page, "Acknowledge result").click()
        button(b, "Release completed room").click()
        for page in (replacement, b):
            expect(button(page, "Create room")).to_be_visible()
            expect(archive(page)).to_have_count(0)
            expect(page.locator("#match-completed")).to_have_text("")
        seat_players(replacement, b)
        completed(replacement, 0)
        completed(b, 0)
        if adversarial:
            assert transmitted[:2] and transmitted[0] == transmitted[1]
            print(
                "PASS wrong-turn rejection and unchanged pot; lost call acknowledgment replayed exactly"
            )
        print(
            "PASS fold and settled showdown, identical wire data, refresh, replacement, interrupted match, release and empty successor"
        )


def full(browser):
    with (
        server("public_history") as base,
        browser.new_context(base_url=base) as ac,
        browser.new_context(base_url=base) as bc,
    ):
        a, b = ac.new_page(), bc.new_page()
        incoming, _, _, _ = observe_wire(a)
        for page in (a, b):
            page.goto(base)
        seat_players(a, b)
        for number in range(1, 53):
            button(a if number % 2 else b, "Fold").click()
            completed(a, number)
            if number < 52:
                next_hand(a, b, number + 1)
        for page in (a, b):
            completed(page, 52)
            expect(archive(page)).to_have_count(50)
            expect(archive(page).first).to_contain_text("Hand 3 ·")
            expect(archive(page).last).to_contain_text("Hand 52 ·")
            expect(page.locator("#match-retention")).to_be_visible()
        a.reload()
        completed(a, 52)
        expect(archive(a)).to_have_count(50)
        recovered = next(
            frame
            for frame in reversed(incoming)
            if frame.get("match_statistics", {}).get("completed") == 52
        )
        packed_bytes = len(json.dumps(recovered, separators=(",", ":")))
        assert packed_bytes > 4096
        for width in (320, 360, 390, 768, 1024, 1440):
            a.set_viewport_size({"width": width, "height": 900})
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                width
            )
        a.locator("html").evaluate("node => node.style.fontSize = '200%'")
        a.set_viewport_size({"width": 390, "height": 844})
        overflow = a.evaluate("""() => [...document.querySelectorAll('body *')]
          .filter(node => node.getBoundingClientRect().right > innerWidth + 1)
          .slice(0, 8).map(node => [node.id || node.className || node.tagName,
            Math.round(node.getBoundingClientRect().right)])""")
        assert a.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            overflow
        )
        scroll = a.get_by_role("region", name="Completed hands")
        scroll.focus()
        expect(scroll).to_be_focused()
        scroll.evaluate(
            "node => node.addEventListener('scroll', () => { if (node.scrollTop > 0) node.dataset.keyboardScroll = 'yes'; })"
        )
        scroll.press("End")
        expect(scroll).to_have_attribute("data-keyboard-scroll", "yes")
        next_hand(a, b, 53)
        peer_scroll = b.get_by_role("region", name="Completed hands")
        peer_scroll.focus()
        peer_scroll.evaluate("node => { node.scrollTop = 250; }")
        button(a, "Fold").click()
        completed(b, 53)
        expect(peer_scroll).to_be_focused()
        assert peer_scroll.evaluate("node => node.scrollTop > 0")
        expect(archive(b).first).to_contain_text("Hand 4 ·")
        print(
            "PASS 53 legal settlements, 50 retained after refresh, six viewport widths, 200% text, keyboard scrolling and preserved focus on eviction"
        )
        print(
            f"Recovered browser WebSocket snapshot: {packed_bytes} compact serialized bytes"
        )


def tie(browser):
    with (
        server("tie") as base,
        browser.new_context() as ac,
        browser.new_context() as bc,
    ):
        a, b = ac.new_page(), bc.new_page()
        for page in (a, b):
            page.goto(base)
        button(a, "Create room").click()
        a.get_by_role("heading", name="Waiting for opponent").wait_for()
        b.get_by_label("Room code").fill(a.locator("#room-code").inner_text())
        button(b, "Join room").click()
        button(a, "Call · 5").click()
        for page in (b, b, a, b, a, b, a):
            button(page, "Check").click()
        for page in (a, b):
            completed(page, 1)
            expect(archive(page).first).to_contain_text("Split pot")
            expect(archive(page).first).to_contain_text("20 chips awarded · Your net 0")
            wait_text(page, "#match-ties", "1")
        print("PASS known legacy tie, split pot, zero net and tie count")


def lost_settlement(browser):
    with (
        server("public_history") as base,
        browser.new_context() as ac,
        browser.new_context() as bc,
    ):
        a, b = ac.new_page(), bc.new_page()
        transmitted = []
        lost_ack_router(transmitted)(a)
        for page in (a, b):
            page.goto(base)
        seat_players(a, b)
        button(a, "Fold").click()
        completed(b, 1)
        completed(a, 1)
        expect(button(a, "Ready")).to_be_enabled()
        assert len(transmitted) == 2 and transmitted[0] == transmitted[1]
        for page in (a, b):
            expect(archive(page)).to_have_count(1)
        print(
            "PASS dropped settlement acknowledgment, exact replay, one summary on each seat"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "firefox", "webkit")
    parser.add_argument("--browser", choices=engines, default="chromium")
    parser.add_argument("--peer", choices=engines)
    parser.add_argument("--extra", choices=("full", "tie", "lost-settlement"))
    parser.add_argument("--adversarial", action="store_true")
    args = parser.parse_args()
    with sync_playwright() as playwright, ExitStack() as stack:
        first = stack.enter_context(getattr(playwright, args.browser).launch())
        second = (
            first
            if args.peer is None
            else stack.enter_context(getattr(playwright, args.peer).launch())
        )
        print(
            f"{args.browser} {first.version}; {args.peer or args.browser} {second.version}",
            flush=True,
        )
        if args.extra == "full":
            full(first)
        elif args.extra == "tie":
            tie(first)
        elif args.extra == "lost-settlement":
            lost_settlement(first)
        else:
            run(first, second, adversarial=args.adversarial)
