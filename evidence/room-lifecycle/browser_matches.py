"""Play and release three PDF matches in one process with two browser profiles."""

import argparse
import json
import sys
from contextlib import ExitStack
from os import environ
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser-interface"))
from browser_smoke import server, wait_text  # noqa: E402

STORAGE = "heads-up-session-v1"
DROP_CLOSE = """() => {
  const evidence = globalThis.releaseProbe = {dropNext: false, dropped: 0, sent: 0};
  class ProbeSocket extends WebSocket {
    send(payload) {
      const kind = JSON.parse(payload).type;
      if (kind === "auth" && evidence.failNextRecovery) {
        evidence.failNextRecovery = false;
        document.documentElement.dataset.fixtureRecoveryInterrupted = 'yes';
        this.close(4100);
        return;
      }
      if (kind === "release_room") evidence.sent++;
      if (["auth", "release_room", "snapshot_request"].includes(kind)) globalThis.fixtureTrace?.("send", kind);
      super.send(payload);
    }
    addEventListener(type, listener, options) {
      if (type !== "close") return super.addEventListener(type, listener, options);
      super.addEventListener(type, event => {
        globalThis.fixtureTrace?.("close_callback", event.code);
        if (event.code === 4001 && evidence.dropNext) {
          evidence.dropNext = false;
          evidence.dropped++;
          document.documentElement.dataset.fixtureDroppedClose = String(evidence.dropped);
        } else listener(event);
      }, options);
    }
  }
  globalThis.WebSocket = ProbeSocket;
}"""

TRACE_INIT = """() => {
  globalThis.fixtureTrace = (event, value) => console.debug('ROLLOVER_TRACE ' + JSON.stringify({event, value,
    ms: performance.now(), visible: document.visibilityState}));
  document.addEventListener('visibilitychange', () => fixtureTrace('visibility', document.visibilityState));
  document.addEventListener('DOMContentLoaded', () => {
    const label = document.querySelector('#connection-label');
    new MutationObserver(() => fixtureTrace('connection_state', label.textContent)).observe(label, {subtree: true, childList: true, characterData: true});
  });
}"""


def trace_context(context, path, seat):
    context.add_init_script(f"({TRACE_INIT})()")

    def bind(page):
        def record(message):
            if message.text.startswith("ROLLOVER_TRACE "):
                event = json.loads(message.text.split(" ", 1)[1])
                with path.open("a", encoding="utf-8") as output:
                    output.write(
                        json.dumps(
                            {
                                "side": "browser",
                                "seat": seat,
                                "ns": monotonic_ns(),
                                **event,
                            }
                        )
                        + "\n"
                    )

        page.on("console", record)

    context.on("page", bind)


def open_match(a, b):
    wait_text(a, "#preview-stack", "500")
    a.get_by_role("button", name="Create room", exact=True).click()
    a.get_by_role("heading", name="Waiting for opponent").wait_for()
    code = a.locator("#room-code").inner_text()
    b.get_by_label("Room code").fill(code)
    b.get_by_role("button", name="Join room", exact=True).click()
    secrets = []
    for page, stack in ((a, 495), (b, 490)):
        wait_text(page, "#lifecycle", "Hand in play")
        wait_text(page, "#game-title", "Hand 1 · Preflop")
        wait_text(page, "#your-stack", f"{stack} chips")
        wait_text(page, "#pot", "15 chips")
        expect(page.locator("#your-cards .face")).to_have_count(2)
        expect(page.locator("#opponent-cards .face")).to_have_count(0)
        expect(page.locator("#board .face")).to_have_count(0)
        stored = page.evaluate(
            "key => JSON.parse(sessionStorage.getItem(key))", STORAGE
        )
        secrets.append(stored["session"]["session_token"])
    return code, secrets


def advance_server(page, base, seconds):
    response = page.request.post(f"{base}/_fixture/advance-clock/{seconds}")
    assert response.status == 204


def forfeit(a, b, base, controlled):
    b.goto("about:blank")
    a.bring_to_front()
    if controlled:
        wait_text(a, "#lifecycle", "Hand paused")
        advance_server(a, base, 3)
    wait_text(a, "#result-title", "Player A wins the match by forfeit")
    expect(a.locator("#result-detail")).to_contain_text("pot remains unawarded")
    wait_text(a, "#your-stack", "495 chips")
    wait_text(a, "#pot", "15 chips")
    expect(a.locator("#opponent-cards .face")).to_have_count(0)
    expect(a.locator("#turn-clock")).to_be_hidden()
    expect(release(a)).to_be_disabled()


def acknowledge(page):
    return page.get_by_role("button", name="Acknowledge result", exact=True)


def release(page):
    return page.get_by_role("button", name="Release completed room", exact=True)


def assert_lobby(page):
    page.bring_to_front()
    page.get_by_role("button", name="Create room", exact=True).wait_for(timeout=12_000)
    expect(page.locator("#title")).to_be_focused()
    expect(page.locator("#notice")).to_contain_text("room was released")
    expect(page.locator("#game")).to_be_hidden()
    expect(page.locator("#room-code")).to_have_text("")
    expect(page.locator("#result-title")).to_have_text("")
    expect(page.locator("#your-cards .face")).to_have_count(0)
    expect(page.locator("#history-scroll li")).to_have_count(0)
    assert page.evaluate("key => sessionStorage.getItem(key) === null", STORAGE)


def replace_tab(page, base, controlled):
    saved = page.evaluate("key => sessionStorage.getItem(key)", STORAGE)
    replacement = page.context.new_page()
    if controlled:
        replacement.clock.install()
    replacement.goto(base)
    replacement.evaluate(
        "([key, saved]) => sessionStorage.setItem(key, saved)", [STORAGE, saved]
    )
    replacement.reload()
    wait_text(replacement, "#result-title", "Player A wins the match by forfeit")
    wait_text(page, "#connection-label", "Session replaced")
    expect(release(page)).to_be_disabled()
    return replacement


def run(
    first, second, *, retention, controlled, trace_path=None, interrupt_recovery=False
):
    factory = "public_history" if controlled else "room_lifecycle"
    if trace_path:
        factory = "traced_room_lifecycle"
    with (
        server(factory) as base,
        first.new_context(viewport={"width": 390, "height": 844}) as ac,
        second.new_context() as bc,
    ):
        if trace_path:
            trace_context(ac, trace_path, "A")
            trace_context(bc, trace_path, "B")
        ac.add_init_script(f"({DROP_CLOSE})()")
        bc.add_init_script(f"({DROP_CLOSE})()")
        a, b = ac.new_page(), bc.new_page()
        for page in (a, b):
            page.goto(base)
        codes, credentials = set(), set()
        old_page = None
        for match in range(1, 4):
            code, tokens = open_match(a, b)
            assert (
                code not in codes
                and credentials.isdisjoint(tokens)
                and len(set(tokens)) == 2
            ), "credentials reused"
            codes.add(code)
            credentials.update(tokens)
            if old_page is not None:
                assert old_page.locator("#room-code").inner_text() != code
                expect(release(old_page)).to_be_disabled()
                old_page.reload()
                assert_lobby(old_page)
                old_page.close()
                old_page = None
            forfeit(a, b, base, controlled)
            expect(a.locator("#release-countdown")).to_contain_text("retention")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            b.goto(base)
            wait_text(b, "#result-title", "Player A wins the match by forfeit")
            expect(b.locator("#opponent-cards .face")).to_have_count(0)
            if match == 1:
                acknowledge(b).click()
                expect(a.locator("#release-status")).to_contain_text(
                    "Opponent acknowledged"
                )
                expect(release(a)).to_be_disabled()
                replacement = replace_tab(a, base, controlled)
                expect(acknowledge(a)).to_be_disabled()
                acknowledge(replacement).press("Enter")
                expect(release(replacement)).to_be_enabled()
                expect(replacement.locator("#result-title")).to_be_focused()
                expect(release(b)).to_be_enabled()
                release(replacement).press("Enter")
                old_page, a = a, replacement
            elif match == 2:
                acknowledge(a).click()
                acknowledge(b).click()
                expect(release(a)).to_be_enabled()
                a.evaluate(
                    "() => { releaseProbe.sent = 0; releaseProbe.dropNext = true; }"
                )
                if interrupt_recovery:
                    a.evaluate("() => { releaseProbe.failNextRecovery = true; }")
                b.evaluate("() => { releaseProbe.dropNext = true; }")
                release(a).click()
                expect(b.locator("html")).to_have_attribute(
                    "data-fixture-dropped-close", "1"
                )
                b.reload()
                if controlled:
                    expect(a.locator("html")).to_have_attribute(
                        "data-fixture-dropped-close", "1"
                    )
                    a.clock.fast_forward(4600)
                if interrupt_recovery:
                    expect(a.locator("html")).to_have_attribute(
                        "data-fixture-recovery-interrupted", "yes"
                    )
            else:
                acknowledge(a).click()
                expect(a.locator("#release-status")).to_contain_text("You acknowledged")
                expect(release(b)).to_be_disabled()
                if not retention:
                    acknowledge(b).click()
                b.bring_to_front()
                if retention and controlled:
                    advance_server(a, base, 60)
                    b.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                expect(release(b)).to_be_enabled(
                    timeout=65_000 if retention and not controlled else 4000
                )
                release(b).press("Enter")
            assert_lobby(a)
            assert_lobby(b)
            print(
                f"PASS match {match}: fresh hand 1, 495/490 + pot 15, private terminal result, explicit release",
                flush=True,
            )
        assert len(codes) == 3 and len(credentials) == 6
        assert a.evaluate(
            "() => { const {dropNext, dropped, sent} = releaseProbe; return {dropNext, dropped, sent}; }"
        ) == {
            "dropNext": False,
            "dropped": 1,
            "sent": 1,
        }, "release was retransmitted or the fixture did not drop its close"
        print(
            "PASS replaced tab, lost retirement signal, refresh, lobby focus, and 390px terminal layout"
        )
        if retention:
            print(
                f"PASS one-seat acknowledgment at the {'controlled' if controlled else 'real'} 60-second boundary; the other seat released"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "firefox", "webkit")
    parser.add_argument("--browser", choices=engines, default="chromium")
    parser.add_argument("--peer", choices=engines)
    parser.add_argument("--retention", action="store_true")
    parser.add_argument("--controlled-clock", action="store_true")
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--interrupt-recovery", action="store_true")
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
        if args.trace:
            if args.controlled_clock:
                parser.error("use --trace with the wall-clock fixture")
            stack.enter_context(
                patch.dict(environ, {"POKER_ROLLOVER_TRACE": str(args.trace.resolve())})
            )
        run(
            first,
            second,
            retention=args.retention,
            controlled=args.controlled_clock,
            trace_path=args.trace,
            interrupt_recovery=args.interrupt_recovery,
        )
