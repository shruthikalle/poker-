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
DROP_CLOSE = """({captureTerminal, detailedTrace}) => {
  const evidence = globalThis.releaseProbe = {dropNext: false, dropped: 0, sent: 0};
  let socketCount = 0;
  class ProbeSocket extends WebSocket {
    constructor(url) {
      super(url);
      if (detailedTrace) {
        this.traceAlias = ++socketCount;
        globalThis.fixtureTrace?.("socket_created", this.traceAlias);
        this.addEventListener("message", ({data}) => {
          if (JSON.parse(data).type === "pong") globalThis.fixtureTrace?.("app_pong", this.traceAlias);
        });
      }
      if (!captureTerminal) return;
      evidence.socket = this;
      this.addEventListener("message", ({data}) => {
        const {type, revision, lifecycle_revision, match_result, result, pot, stacks,
          room_release, action_history, completed_hands, match_statistics, legal_actions} = JSON.parse(data);
        if (type === "snapshot" && match_result) {
          evidence.terminalSocket = this;
          evidence.terminal = {revision, lifecycle_revision, match_result, result, pot, stacks,
            room_release, action_history, completed_hands, match_statistics, legal_actions};
        }
      });
    }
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
      if (detailedTrace && ["auth", "ping", "acknowledge_result"].includes(kind)) {
        globalThis.fixtureTrace?.("app_" + kind, this.traceAlias);
      }
      super.send(payload);
    }
    addEventListener(type, listener, options) {
      if (type !== "close") return super.addEventListener(type, listener, options);
      super.addEventListener(type, event => {
        globalThis.fixtureTrace?.("close_callback", event.code);
        if (detailedTrace) globalThis.fixtureTrace?.("socket_closed", {alias: this.traceAlias, code: event.code});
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

TRACE_INIT = """detailed => {
  globalThis.fixtureTrace = (event, value) => console.debug('ROLLOVER_TRACE ' + JSON.stringify({event, value,
    ms: performance.now(), visible: document.visibilityState}));
  document.addEventListener('visibilitychange', () => fixtureTrace('visibility', document.visibilityState));
  document.addEventListener('DOMContentLoaded', () => {
    const label = document.querySelector('#connection-label');
    if (!label) return;
    new MutationObserver(() => fixtureTrace('connection_state', label.textContent)).observe(label, {subtree: true, childList: true, characterData: true});
    if (!detailed) return;
    const release = document.querySelector('#release-room');
    new MutationObserver(() => fixtureTrace('release_enabled', !release.disabled)).observe(release, {attributes: true, attributeFilter: ['disabled']});
    let previous = performance.now();
    setInterval(() => {
      const now = performance.now();
      fixtureTrace('event_loop_sample', Math.max(0, now - previous - 5000));
      previous = now;
    }, 5000);
  });
}"""


def trace_context(context, path, seat, *, detailed):
    context.add_init_script(f"({TRACE_INIT})({json.dumps(detailed)})")
    page_alias = 0

    def bind(page):
        nonlocal page_alias
        page_alias += 1
        identity = {"seat": seat, "page": page_alias} if detailed else {"seat": seat}

        def record(message):
            if message.text.startswith("ROLLOVER_TRACE "):
                event = json.loads(message.text.split(" ", 1)[1])
                write_trace(path, "browser", **identity, **event)

        page.on("console", record)

    context.on("page", bind)


def write_trace(path, side, event, **data):
    with path.open("a", encoding="utf-8") as output:
        output.write(
            json.dumps({"side": side, "ns": monotonic_ns(), "event": event, **data})
            + "\n"
        )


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


def forfeit(a, b, base, controlled, *, stack=495):
    b.goto("about:blank")
    a.bring_to_front()
    if controlled:
        wait_text(a, "#lifecycle", "Hand paused")
        advance_server(a, base, 3)
    wait_text(a, "#result-title", "Player A wins the match by forfeit")
    expect(a.locator("#result-detail")).to_contain_text("pot remains unawarded")
    wait_text(a, "#your-stack", f"{stack} chips")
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


def recover_terminal(a, b, code):
    before = [page.evaluate("releaseProbe.terminal") for page in (a, b)]
    for frame in before:
        assert frame["room_release"]["acknowledged"] == {"A": True, "B": False}
        assert not frame["room_release"]["eligible"]
        assert frame["result"] is None and frame["pot"] == 15
        assert frame["match_statistics"]["completed"] == 1
        assert len(frame["completed_hands"]) == 1
        assert frame["legal_actions"] == []
    for page in (a, b):
        page.evaluate("""() => {
            releaseProbe.interrupted = releaseProbe.socket;
            releaseProbe.socket.close(4100);
        }""")
    for page, frame in zip((a, b), before, strict=True):
        page.wait_for_function(
            "() => releaseProbe.terminalSocket !== releaseProbe.interrupted",
            timeout=4000,
        )
        assert page.evaluate("releaseProbe.terminal") == frame
        wait_text(page, "#room-code", code)
        expect(release(page)).to_be_disabled()
    print(
        "PASS both terminal sockets recovered automatically with the same revisions,"
        " one acknowledgment, interrupted pot and settled history",
        flush=True,
    )


def run(
    first,
    second,
    *,
    retention,
    controlled,
    trace_path=None,
    interrupt_recovery=False,
    interrupt_terminal=False,
    detailed_trace=False,
    stack_percent=False,
):
    factory = (
        ("stack_history" if stack_percent else "public_history")
        if controlled
        else "room_lifecycle"
    )
    if trace_path:
        factory = "traced_room_lifecycle"

    def record(event, **data):
        write_trace(trace_path, "harness", event, **data)

    with (
        server(factory, record=record if detailed_trace else None) as base,
        first.new_context(viewport={"width": 390, "height": 844}) as ac,
        second.new_context() as bc,
    ):
        if trace_path:
            trace_context(ac, trace_path, "A", detailed=detailed_trace)
            trace_context(bc, trace_path, "B", detailed=detailed_trace)
        probe_options = json.dumps(
            {"captureTerminal": interrupt_terminal, "detailedTrace": detailed_trace}
        )
        for context in (ac, bc):
            context.add_init_script(f"({DROP_CLOSE})({probe_options})")
        a, b = ac.new_page(), bc.new_page()
        for page in (a, b):
            page.goto(base)
        codes, credentials = set(), set()
        old_page = None
        for match in range(1, 4):
            if detailed_trace:
                record("match_started", room=match - 1)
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
            interrupted_second_hand = match == 3 and interrupt_terminal
            if interrupted_second_hand:
                a.get_by_role("button", name="Fold", exact=True).click()
                for page in (a, b):
                    page.get_by_role("button", name="Ready", exact=True).click()
                wait_text(a, "#game-title", "Hand 2 · Preflop")
            forfeit(
                a, b, base, controlled, stack=485 if interrupted_second_hand else 495
            )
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
                expect(b.locator("#release-status")).to_contain_text(
                    "Opponent acknowledged"
                )
                expect(release(b)).to_be_disabled()
                if interrupt_terminal:
                    recover_terminal(a, b, code)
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
                f"PASS match {match}: fresh 495/490 + pot 15, private terminal result, explicit release",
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
    parser.add_argument(
        "--stack-percent",
        action="store_true",
        help="use the variable rules in the controlled fixture",
    )
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--trace-runtime", action="store_true")
    parser.add_argument("--interrupt-recovery", action="store_true")
    parser.add_argument("--interrupt-terminal", action="store_true")
    args = parser.parse_args()
    if args.trace_runtime and not args.trace:
        parser.error("--trace-runtime requires --trace")
    if args.interrupt_terminal and not (args.controlled_clock and args.retention):
        parser.error("--interrupt-terminal requires --controlled-clock and --retention")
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
                patch.dict(
                    environ,
                    {
                        "POKER_ROLLOVER_TRACE": str(args.trace.resolve()),
                        "POKER_ROLLOVER_TRACE_RUNTIME": str(int(args.trace_runtime)),
                    },
                )
            )
        run(
            first,
            second,
            retention=args.retention,
            controlled=args.controlled_clock,
            trace_path=args.trace,
            interrupt_recovery=args.interrupt_recovery,
            interrupt_terminal=args.interrupt_terminal,
            detailed_trace=args.trace_runtime,
            stack_percent=args.stack_percent,
        )
