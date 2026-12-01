"""Exercise resumable exit, canceled rooms, and terminal release in real browsers."""

import argparse
from contextlib import ExitStack

from playwright.sync_api import expect, sync_playwright

from browser_matches import STORAGE, advance_server, server, wait_text

INSTRUMENT = """
globalThis.exitProbe = {attempts: 0, sockets: [], block: BLOCK, drop: false};
const OriginalSocket = globalThis.WebSocket;
globalThis.WebSocket = class extends OriginalSocket {
  constructor(url) {
    exitProbe.attempts++;
    if (exitProbe.block) throw new Error("fixture: gameplay socket unavailable");
    super(url);
    this.callbacks = {};
    exitProbe.sockets.push(this);
    super.addEventListener("message", ({data}) => {
      const frame = JSON.parse(data);
      if (frame.type === "snapshot") {
        this.snapshot = frame;
        exitProbe.snapshot = frame;
      }
    });
  }
  addEventListener(type, listener, options) {
    this.callbacks[type] = listener;
    if (type !== "close") return super.addEventListener(type, listener, options);
    super.addEventListener(type, event => {
      if (event.code === 4001 && exitProbe.drop) {
        exitProbe.drop = false;
        exitProbe.dropped = true;
        exitProbe.old = this;
      } else listener(event);
    }, options);
  }
};
"""


def setup(browser, base, stack, *, block=False, narrow=False):
    context = stack.enter_context(
        browser.new_context(viewport={"width": 390, "height": 844} if narrow else None)
    )
    page = context.new_page()
    page.add_init_script(INSTRUMENT.replace("BLOCK", str(block).lower()))
    traffic = []
    page.on(
        "request",
        lambda request: (
            traffic.append(request.url) if request.method == "POST" else None
        ),
    )
    page.goto(base)
    if narrow:
        page.evaluate("document.documentElement.style.fontSize = '200%'")
    return page, traffic


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def storage(page):
    return page.evaluate("key => JSON.parse(sessionStorage.getItem(key))", STORAGE)


def create(page):
    button(page, "Create room").press("Enter")
    expect(page.get_by_role("heading", name="Waiting for opponent")).to_be_visible()
    return storage(page)["session"]


def join(page, code):
    page.get_by_label("Room code").fill(code)
    button(page, "Join room").click()
    expect(page.locator("#room-code")).to_have_text(code)
    return storage(page)["session"]


def dialog_fits(dialog):
    assert dialog.evaluate("""node => {
      const box = node.getBoundingClientRect();
      return box.left >= 0 && box.right <= innerWidth + 1 &&
        [...node.querySelectorAll("button")].every(button => {
          const bounds = button.getBoundingClientRect();
          return bounds.left >= box.left && bounds.right <= box.right + 1;
        });
    }""")


def leave(page, *, terminal=False, check_keyboard=False):
    original = storage(page)["session"]
    button(page, "Leave table").press("Enter")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    expect(button(dialog, "Stay")).to_be_focused()
    if terminal:
        expect(dialog).to_contain_text("acknowledge the result or release")
    else:
        expect(dialog).to_contain_text("room may remain reserved")
    if check_keyboard:
        dialog_fits(dialog)
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(button(page, "Leave table")).to_be_focused()
        assert storage(page)["inLobby"] is False
        button(page, "Leave table").press("Enter")
        if page.context.browser.browser_type.name != "webkit":
            page.keyboard.press("Tab")
            expect(button(dialog, "Leave table")).to_be_focused()
        button(dialog, "Leave table").press("Enter")
    else:
        button(dialog, "Leave table").click()
    expect(button(page, "Resume table")).to_be_visible()
    expect(page.locator("#title")).to_be_focused()
    expect(button(page, "Create room")).to_be_hidden()
    expect(page.locator("#your-cards .face")).to_have_count(0)
    assert storage(page)["inLobby"] and storage(page)["session"] == original
    assert original["session_token"] not in page.locator("body").inner_text()
    attempts = page.evaluate("exitProbe.attempts")
    page.evaluate("""() => {
      window.dispatchEvent(new Event('offline'));
      window.dispatchEvent(new Event('online'));
      window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}));
    }""")
    assert page.evaluate("exitProbe.attempts") == attempts
    return original


def saved_after_reload(page, session):
    page.reload()
    expect(button(page, "Resume table")).to_be_visible()
    expect(page.locator("#reserved-seat")).to_contain_text("leave the room reserved")
    assert storage(page)["session"] == session and storage(page)["inLobby"]
    assert page.evaluate("exitProbe.attempts") == 0


def resume(page, session):
    page.evaluate("exitProbe.block = false")
    button(page, "Resume table").press("Enter")
    expect(page.locator("#connection-label")).to_have_text("Connected")
    expect(page.locator("#room-code")).to_have_text(session["room_code"])
    expect(page.locator("#game-title")).to_be_focused()
    assert storage(page)["session"] == session and not storage(page)["inLobby"]


def cancel(page, *, drop=False):
    if drop:
        page.evaluate("exitProbe.drop = true")
    button(page, "Cancel room").press("Enter")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("invalidates both seats")
    dialog_fits(dialog)
    button(dialog, "Cancel room").press("Enter")
    retired(page)
    if drop:
        assert page.evaluate("exitProbe.dropped === true")


def retired(page):
    expect(button(page, "Create room")).to_be_visible(timeout=12_000)
    expect(page.locator("#notice")).to_contain_text("room was released or canceled")
    expect(button(page, "Resume table")).to_be_hidden()
    expect(page.locator("#title")).to_be_focused()
    assert storage(page) is None


def private_preflop(page, seat):
    snapshot = page.evaluate("exitProbe.snapshot")
    expected = {"A": ["9h", "5h"], "B": ["Ts", "3c"]}
    assert snapshot["seat"] == seat and snapshot["own_hole_cards"] == expected[seat]
    assert "deck" not in snapshot and snapshot["result"] is None
    expect(page.locator("#opponent-cards .face")).to_have_count(0)


def inject_obsolete_frames(page):
    page.evaluate("""() => {
      const old = exitProbe.old;
      old.callbacks.message({data: JSON.stringify(old.snapshot)});
      old.callbacks.message({data: JSON.stringify({type: 'error', code: 'UNAUTHORIZED'})});
      old.callbacks.close({code: 4001});
    }""")


def host_waiting(browser):
    with server("stack_history") as base, ExitStack() as stack:
        a, posts = setup(browser, base, stack, narrow=True)
        host = create(a)
        assert leave(a, check_keyboard=True) == host
        saved_after_reload(a, host)
        a.evaluate("document.documentElement.style.fontSize = '200%'")
        resume(a, host)
        expect(a.get_by_role("heading", name="Waiting for opponent")).to_be_visible()
        assert len(posts) == 1 and posts[0].endswith("/api/rooms")
        cancel(a, drop=True)
        successor = create(a)
        assert successor["room_code"] != host["room_code"]
        assert successor["session_token"] != host["session_token"]
        inject_obsolete_frames(a)
        expect(a.locator("#room-code")).to_have_text(successor["room_code"])
        assert storage(a)["session"] == successor
        assert len(posts) == 2
    print(
        "waiting host: keyboard and 200% dialog, lobby refresh, seat A resume, lost cancel close, stale callbacks fenced"
    )


def forming_cancellation(browser, peer):
    with server("stack_history") as base, ExitStack() as stack:
        a, _ = setup(browser, base, stack)
        b, _ = setup(peer, base, stack, block=True)
        host = create(a)
        guest = join(b, host["room_code"])
        wait_text(a, "#lifecycle", "Table forming")
        expect(button(b, "Cancel room")).to_be_hidden()
        leave(b)
        cancel(a)
        b.evaluate("exitProbe.block = false")
        button(b, "Resume table").press("Enter")
        retired(b)
        successor = create(a)
        fresh_guest = join(b, successor["room_code"])
        wait_text(a, "#lifecycle", "Hand in play")
        assert fresh_guest["session_token"] != guest["session_token"]
        frame = a.evaluate("exitProbe.snapshot")
        assert frame["hand_id"] == 1 and frame["revision"] == 1
        assert [event["kind"] for event in frame["action_history"]] == [
            "hand_started",
            "blind_posted",
            "blind_posted",
        ]
        assert (
            frame["completed_hands"] == []
            and frame["match_statistics"]["completed"] == 0
        )
        for page, seat in ((a, "A"), (b, "B")):
            private_preflop(page, seat)
            expect(button(page, "Cancel room")).to_be_hidden()
    print(
        "forming room: host canceled with both seats admitted, retired guest recovered to lobby, successor started clean"
    )


def both_resume(browser, peer):
    with server("stack_history") as base, ExitStack() as stack:
        a, posts_a = setup(browser, base, stack)
        b, posts_b = setup(peer, base, stack, block=True)
        host = create(a)
        guest = join(b, host["room_code"])
        wait_text(a, "#lifecycle", "Table forming")
        leave(a)
        leave(b)
        saved_after_reload(a, host)
        saved_after_reload(b, guest)
        advance_server(a, base, 61)
        resume(b, guest)
        wait_text(b, "#lifecycle", "Table forming")
        assert b.evaluate("exitProbe.snapshot.disconnect_grace") == {
            "A": None,
            "B": None,
        }
        private_preflop(b, "B")
        resume(a, host)
        wait_text(a, "#lifecycle", "Hand in play")
        private_preflop(a, "A")
        leave(b)
        wait_text(a, "#lifecycle", "Hand paused")
        expect(button(a, "Cancel room")).to_be_hidden()
        resume(b, guest)
        wait_text(a, "#lifecycle", "Hand in play")
        assert len(posts_a) == 1 and len(posts_b) == 1

        for page in (a, b):
            page.get_by_role("button", name="All in").click()
        fields = [
            "match_result",
            "action_history",
            "completed_hands",
            "match_statistics",
        ]
        final = {}
        for page, seat in ((a, "A"), (b, "B")):
            expect(button(page, "Acknowledge result")).to_be_enabled()
            expect(button(page, "Release completed room")).to_be_disabled()
            final[seat] = {
                field: page.evaluate(f"exitProbe.snapshot.{field}") for field in fields
            }
            leave(page, terminal=True)
        assert final["A"] == final["B"] and final["A"]["match_result"] == {
            "reason": "engine",
            "winner": "A",
        }
        advance_server(a, base, 61)
        for page, session in ((a, host), (b, guest)):
            saved_after_reload(page, session)
            resume(page, session)
            expect(button(page, "Release completed room")).to_be_disabled()
            assert {
                field: page.evaluate(f"exitProbe.snapshot.{field}") for field in fields
            } == final[session["seat"]]
            assert page.evaluate("exitProbe.snapshot.room_release.acknowledged") == {
                "A": False,
                "B": False,
            }
        assert len(posts_a) == 1 and len(posts_b) == 1
        button(a, "Acknowledge result").click()
        expect(button(b, "Release completed room")).to_be_enabled()
        b.evaluate("exitProbe.old = exitProbe.sockets.at(-1)")
        button(b, "Release completed room").click()
        retired(a)
        retired(b)
        fresh = create(b)
        inject_obsolete_frames(b)
        assert (
            storage(b)["session"] == fresh and fresh["room_code"] != host["room_code"]
        )
    print(
        "both seats: forming and terminal refresh/resume, active pause/reconnect, exact result and history, explicit release, stale callbacks fenced"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "firefox", "webkit")
    parser.add_argument("--browser", choices=engines, default="chromium")
    parser.add_argument("--peer", choices=engines)
    args = parser.parse_args()
    with sync_playwright() as playwright, ExitStack() as stack:
        browser = stack.enter_context(getattr(playwright, args.browser).launch())
        peer = (
            stack.enter_context(getattr(playwright, args.peer).launch())
            if args.peer
            else browser
        )
        print(
            f"{args.browser} {browser.version}; {args.peer or args.browser} {peer.version}"
        )
        host_waiting(browser)
        forming_cancellation(browser, peer)
        both_resume(browser, peer)


if __name__ == "__main__":
    main()
