"""Review synchronized poker history in two live, independent browser sessions."""

import argparse
import json
import sys
from contextlib import ExitStack
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser-interface"))
from browser_smoke import observe_wire, server, wait_text  # noqa: E402


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def rows(page):
    return page.locator("#history-scroll li")


def agree(a, b, count):
    for seat, page in (("A", a), ("B", b)):
        try:
            expect(rows(page)).to_have_count(count)
        except AssertionError:
            print(
                f"Seat {seat}: {page.locator('#connection-label').text_content()}, {page.locator('#lifecycle').text_content()}, clock {page.locator('#turn-clock').text_content()}, rows {rows(page).count()}",
                flush=True,
            )
            raise
    entries = rows(a).all_text_contents()
    assert entries == rows(b).all_text_contents(), "public histories differ"
    return entries


def seat_players(a, b):
    button(a, "Create room").click()
    a.get_by_role("heading", name="Waiting for opponent").wait_for()
    b.get_by_label("Room code").fill(a.locator("#room-code").inner_text())
    button(b, "Join room").click()
    for page in (a, b):
        wait_text(page, "#history-title", "Action history · Hand 1")
        wait_text(page, "#lifecycle", "Hand in play")
    opening = agree(a, b, 3)
    assert "5 chips paid" in opening[1] and "10 chips paid" in opening[2]
    assert opening[0] == "Player A started as dealer"


def advance_clock(page, seconds):
    changed = page.request.post(f"/_fixture/advance-clock/{seconds}")
    assert changed.status == 204


def play(a, b, base):
    for page, label, count in (
        (a, "Call · 5", 4),
        (b, "Check", 6),
        (b, "Bet · 10", 7),
        (a, "Raise · 20", 8),
        (b, "Call · 10", 10),
    ):
        button(page, label).click()
        current = agree(a, b, count)
    assert "Player A raised · 20 chips paid · Pot 50" in current
    assert "Flop revealed · Ace of hearts, King of hearts, Queen of hearts" in current
    assert "Turn revealed · Jack of clubs" in current

    a.reload()
    assert agree(a, b, 10) == current
    b.goto("about:blank")
    wait_text(a, "#lifecycle", "Hand paused")
    expect(rows(a)).to_have_count(10)
    b.goto(base)
    wait_text(a, "#lifecycle", "Hand in play")
    assert agree(a, b, 10) == current

    history = a.get_by_role("region", name="Hand events")
    history.focus()
    expect(history).to_be_focused()
    history.press("Home")
    assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert history.evaluate("node => node.scrollHeight > node.clientHeight")
    before = history.evaluate("node => {node.scrollTop = 40; return node.scrollTop;}")
    assert before > 0
    a.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    advance_clock(a, 6)
    automatic = agree(a, b, 11)
    assert sum("automatic" in row for row in automatic) == 1
    assert automatic[-1] == "Player B checked (automatic) · Pot 60"
    assert history.evaluate("node => node.scrollTop") == before
    expect(history).to_be_focused()

    button(a, "Check").click()
    agree(a, b, 13)
    button(b, "Bet · 20").click()
    agree(a, b, 14)
    button(a, "Call · 20").click()
    final = agree(a, b, 16)
    assert final[-2] == "Player A called · 20 chips paid · Pot 100"
    assert (
        final[-1]
        == "Player A won at showdown · 100 chips awarded · Player A +100 · Player B +0"
    )
    wait_text(a, "#your-stack", "550 chips")
    wait_text(b, "#your-stack", "450 chips")
    for page in (a, b):
        button(page, "Ready").click()
    for page in (a, b):
        wait_text(page, "#history-title", "Action history · Hand 2")
    assert agree(a, b, 3)[0] == "Player B started as dealer"


def verify_privacy(page, trace):
    incoming, _, urls, logs = trace
    assert urls and all(url.endswith("/ws") for url in urls)
    assert not logs, "unexpected browser console or page error"
    histories = [
        frame["action_history"]
        for frame in incoming
        if frame.get("hand_id") == 1 and "action_history" in frame
    ]
    assert histories
    encoded = json.dumps(histories)
    for value in (
        "9h",
        "5h",
        "Ts",
        "3c",
        "2c",
        "4d",
        "6s",
        "session_token",
        "action_id",
        "burn_cards",
        "deck",
    ):
        assert json.dumps(value) not in encoded, "private value in public events"
    dom = rows(page).all_text_contents()
    assert all("Face-down" not in row for row in dom)
    assert page.evaluate(
        "!('snapshot' in JSON.parse(sessionStorage.getItem('heads-up-session-v1'))) && !sessionStorage.getItem('heads-up-session-v1').includes('action_history')"
    )


def release_and_recreate(a, b, base):
    button(b, "Call · 5").click()
    agree(a, b, 4)
    b.goto("about:blank")
    wait_text(a, "#lifecycle", "Hand paused")
    advance_clock(a, 3)
    expect(a.locator("#result-title")).to_have_text(
        "Player A wins the match by forfeit", timeout=7000
    )
    expect(rows(a).last).to_contain_text("20 chips remain unawarded")
    b.goto(base)
    terminal = agree(a, b, 5)
    assert not any("awarded ·" in row for row in terminal)
    for page in (a, b):
        button(page, "Acknowledge result").click()
    button(a, "Release completed room").click()
    for page in (a, b):
        expect(button(page, "Create room")).to_be_visible()
        expect(rows(page)).to_have_count(0)
        expect(page.locator("#title")).to_be_focused()
    seat_players(a, b)
    assert agree(a, b, 3)[0] == "Player A started as dealer"


def run(first, second):
    with (
        server("public_history") as base,
        first.new_context(base_url=base, viewport={"width": 360, "height": 800}) as ac,
        second.new_context(base_url=base) as bc,
    ):
        a, b = ac.new_page(), bc.new_page()
        traces = [(page, observe_wire(page)) for page in (a, b)]
        for page in (a, b):
            page.goto(base)
        seat_players(a, b)
        play(a, b, base)
        for page, trace in traces:
            verify_privacy(page, trace)
        release_and_recreate(a, b, base)
        print(
            "PASS identical histories, exact payments, street order, refresh, pause/resume, one automatic check, settlement, hand and room reset"
        )
        print(
            "PASS public wire and storage checks, keyboard focus, 360px layout, and scroll preserved when a new event arrived"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "firefox", "webkit")
    parser.add_argument("--browser", choices=engines, default="chromium")
    parser.add_argument("--peer", choices=engines)
    options = parser.parse_args()
    with sync_playwright() as playwright, ExitStack() as stack:
        first = stack.enter_context(getattr(playwright, options.browser).launch())
        second = (
            first
            if options.peer is None
            else stack.enter_context(getattr(playwright, options.peer).launch())
        )
        print(
            f"{options.browser} {first.version}; {options.peer or options.browser} {second.version}",
            flush=True,
        )
        run(first, second)
