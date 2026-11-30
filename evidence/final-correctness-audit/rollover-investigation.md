# Terminal room rollover investigation

Day 12 recorded three timeouts in eight candidate runs with initial tracing. All three retired the first two rooms. Both browsers observed close code 1006 during the third room before the eligibility gate, at approximately 43.4, 45.1 and 54.4 seconds after the terminal transition. No third-room release had been sent. The other Day 12 configurations had different code or instrumentation and are recorded separately in the [historical rollover results](../integration-hardening/rollover-results.txt).

## Reproduction and recovery

The browser retained the last terminal snapshot but classified any socket loss from that state as offline without scheduling a retry. The fixture settled hand 1, dealt hand 2, interrupted it by disconnect forfeit, restored both authenticated seats, and acknowledged from A only. Deliberately closing both current sockets with fixture close code 4100 left the original Chromium implementation waiting until the 4,000 ms recovery assertion expired. The two preceding scenarios had passed. This isolates the browser behavior after a connection loss. The fixture does not recreate the historical 1006 or establish why those transports closed.

The application now uses the existing bounded retry sequence for a retained terminal room. Both replacement connections require a fresh authenticated snapshot before the browser enables terminal controls. The retry cap and backoff, command replay limits, socket replacement and authoritative retirement signals still apply. The server still owns terminal state and the 60-second gate. This change mitigates transient transport losses.

The controlled regression passed in Chromium 140.0.7339.16, Firefox 141.0 and WebKit 26.0, including Chromium/Firefox and Chromium/WebKit. Both seats recovered the same room code and authoritative engine and lifecycle revisions, one acknowledgment, the unawarded 15-chip pot, one previous completed summary, and unchanged cumulative statistics. Release remained unavailable before the gate. After advancing the server clock to 60 seconds, B released the retained room and both returned to the lobby. The same matrix ran the distinct Day 12 lost-retirement-close and first-reauthentication interruption.

## Transport and measurements

Python 3.13.9 ran locked Uvicorn 0.54.0 with the `websockets-sansio` backend and websockets 17.4. The documented startup fixes a single worker and 4,096-byte inbound messages. Source inspection of the installed backend shows a native 20-second ping interval, 20-second pong timeout, 32-item ingress queue setting, and a timeout path that attempts a 1011 close before closing the TCP transport. The browser also uses a 6-second application heartbeat interval and 4-second pong wait. The five-second Uvicorn HTTP keep-alive default applies to HTTP, while native WebSocket ping/pong has its own configuration. The experiments kept the production settings. The fixture shortens disconnect grace so it can create terminal matches quickly.

The [runtime trace](rollover-runtime.jsonl) records monotonic server and harness timestamps, browser callback time and visibility, room and socket aliases, authentication and lifecycle changes, ASGI disconnects, transport loss, native and application pings and pongs, writer start and exit, sampled queue lengths, release eligibility, and retirement close requests and delivery. It includes process readiness and teardown and five-second event-loop samples. Browser monotonic callback times are local to a document and harness timestamps measure event receipt. Writer queue sizes are boundary samples.

In the separately instrumented attempt, room 3 reached release at +60.134 seconds. The trace contains five native ping/pong pairs and nineteen application ping/pong pairs in that terminal window. No timeout hook or unexpected close fired in that interval. The maximum sampled server delay was 1.198 ms and the maximum browser delay sample was 1.6 ms. Eligibility became visible in both contexts at roughly +60.1 seconds. Writer starts sampled one frame and exits sampled zero. The harness observed orderly lifespan shutdown after explicit retirement. These observations apply to a passing attempt, so they do not rule out event-loop delays, network or process interruption, browser context scheduling, or keepalive failures in the earlier incidents.

## Wall-clock attempt ledger

One baseline run with the existing trace passed. Its third release occurred
at +60.118 seconds. The initial ten serial candidate attempts used the same
Chromium revision and basic trace. The optional runtime trace stayed off.
The fixture logging was expanded behind that flag after attempt 2, and the
application code stayed the same throughout the candidate series. Attempts
1–7 passed. Attempts 8–10 timed out on the Release control in room 3.
All three reached one acknowledgment, and none sent a third-room release.

The host power log shows clamshell or maintenance sleep within each failed
attempt. The test jobs ended at power-log wake transitions. The harness's
65-second expectation expired while the server clock had advanced only
13.4 to 19.4 seconds since terminal. The remaining server-clock retention
explains why Release was still disabled when the harness stopped. The
[terminal-window traces](rollover-sleep.jsonl) preserve those events.

| Initial attempt | Job wall duration | 1006 callbacks relative to terminal | Last successful recovery | End of server trace |
| --- | --- | --- | --- | --- |
| 8 | 955 s | Both at +6.38 s | Both connected in room 3 at +6.62 s | Teardown at +13.45 s |
| 9 | 166 s | Both at +12.93 s and again at +14.57 s | Both connected at +14.84 s | Teardown at +19.43 s |
| 10 | 365 s | None recorded before teardown | Original terminal sockets present | Teardown at +14.66 s |

In attempts 8 and 9 the server received ASGI disconnect code 1005 on the
old sockets, then accepted both replacement authentications. No keepalive
timeout hook fired. The later close events at teardown used 1001 in all
three attempts. Host sleep is directly recorded for this batch. The
records support a sleep-associated timeout mechanism and demonstrate
automatic recovery after multiple actual 1006 callbacks. There is
insufficient evidence to attribute the earlier Day 12 failures to sleep,
or to isolate the native cause of the four closed transports in attempt 9.

The three serial reruns used `caffeinate -i` for the test process while the
host was awake. All passed, with third-room releases at +60.178, +60.148
and +60.148 seconds. No unexpected third-room closes were recorded in those
runs. Across the basic-trace candidate attempts there were ten complete
passes and three sleep-affected timeouts. The different runtime-traced
configuration passed its one additional attempt. These samples establish
the recovery behavior and real gate timing under the observed conditions.
They leave the long-run frequency of spontaneous transport loss unresolved.

## Reproduce

```sh
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py \
  --controlled-clock --retention --interrupt-terminal --interrupt-recovery
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py \
  --retention --trace /tmp/poker-rollover.jsonl
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py \
  --retention --trace /tmp/poker-rollover-runtime.jsonl --trace-runtime
```

Use fresh trace files for each attempt. To reproduce the failing control, copy the current fixture script and its two helper files under `evidence/browser-interface/` into an isolated worktree of `9fc3238`. Keep that revision's application modules. Use `--browser firefox`, `--browser webkit`, `--peer firefox` and `--peer webkit` to run the other pairings.
