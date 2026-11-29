# Public action history verification

## Live reconnect comparison

Start the deterministic PDF fixture using the command in [baseline.txt](baseline.txt).
The probe sends the same five accepted commands on both revisions. The guest
skips reading intermediate snapshots, reconnects, and explicitly requests
the latest state.

```sh
uv run --locked python evidence/public-action-history/history_probe.py --expect present
```

```text
Known actions: call 5, check, bet 10, raise pays 20, call 10
Reconnect snapshot: hand 1, revision 6, turn, pot 60, street contributions 0/0
Authoritative action history: present
Recovered 10 identical events on both seats, ordered payments [('call', 5, 20), ('check', 0, 20), ('bet', 10, 30), ('raise', 20, 50), ('call', 10, 60)]
```

The original application recovered the identical latest public pot and
street but had no ordered history. This experiment uses the two actual
versions and the same workload. It makes no claim about throughput or any
other workload.

## Independent accounting and bounds

```sh
uv run --locked python -W error -m unittest discover -s tests -p test_action_history.py -v
uv run --locked python -W error -m unittest discover -s tests -p test_generation_admission.py -v
```

| Case | Expected independently of event construction |
| --- | --- |
| PDF opening | A posts 5, B posts 10, A acts, stacks 495/490, pot 15, three ordered events. |
| Call and check | A pays 5, pot 20. B checks, then the public flop appears. |
| Flop bet, raise and call | B pays 10, A pays 20, B pays 10. Pot moves 30 to 50 to 60, then both street contributions reset. |
| Fold | A pays nothing. B receives 15 and the final stacks are 495/505. |
| River call | A pays 20 even when A immediately wins the 60-chip pot with a flush over a straight. Final stacks are 530/470. A royal flush on the board splits 30/30 for final stacks 500/500. |
| Turn deadline and interruption | The scheduler contributes one automatic check or fold. An interrupted match with 15 in the pot keeps the same stacks and pot, with a match-ending event and no fabricated settlement. |
| Next hand and room | Hand 2 starts with dealer B, small blind B, big blind A, sequence 1. Twelve hand transitions in one room preserve only the current hand. Each of 25 released rooms loses its history with the room. |

Other assertions cover simultaneous and duplicate commands, conflict,
stale revision, wrong actor, illegal action, read-only recovery, replaced
sockets, retired keys, delayed old scheduler callbacks, and an injected
projection exception before commit. Wire checks compare the two seats'
public arrays and exclude hole cards, burns, undealt cards, credentials,
and internal command IDs. Browser checks inspect the history DOM, console,
and tab storage. The tests sample these boundaries with known cases.

```text
History audit: pdf 31 events, compact snapshot 953 → 4462 bytes, reconnect queue 1/32
History audit: legacy 27 events, compact snapshot 934 → 3938 bytes, reconnect queue 1/32
Rollover audit: 25 rooms; 50 distinct tokens; 1 scheduler start; peak active gameplay/lobby writers 2; sampled initial queue peak 1/32; 0 writers, replay entries, admission records or deadlines after each release
```

The byte counts are compact serialized snapshots for these fixtures. The
queues were sampled after replacement attachment and do not measure peak
queue occupancy under unrelated load. The [design](design.md) explains
the theoretical event bounds.

## Browsers

```sh
uv sync --locked --group browser
uv run --locked --group browser playwright install chromium firefox webkit
uv run --locked --group browser python evidence/public-action-history/browser_checks.py --browser chromium
uv run --locked --group browser python evidence/public-action-history/browser_checks.py --browser firefox
uv run --locked --group browser python evidence/public-action-history/browser_checks.py --browser webkit
uv run --locked --group browser python evidence/public-action-history/browser_checks.py --peer firefox
uv run --locked --group browser python evidence/public-action-history/browser_checks.py --peer webkit
```

All five pairings passed using Chromium 140.0.7339.16, Firefox 141.0, and
WebKit 26.0. They cover exact amounts, street grouping, refresh, pause and
reconnect, one automatic check, a 100-chip showdown, hand progression,
terminal forfeit and recreation, keyboard focus, a 360px layout, and an
unchanged scroll position when a new event arrives. The fixture alone
exposes a clock control for running the real scheduler deterministically.
The normal application and wheel expose no fixture clock endpoint. These
were desktop browser engines, with no physical device or screen reader run.

## Combined regressions and packaging

```sh
uv sync --locked --offline
uv run --locked python -m unittest discover -s tests -q
uv run --locked python -W error -m unittest discover -s tests -q
node --test tests/browser/client.test.mjs
uv lock --check --offline
uv pip check
uvx --offline ruff==0.15.20 check .
uvx --offline ruff==0.15.20 format --check .
git diff --check
```

The full suite passed 157 Python tests both normally and with warnings as
errors, and 17 JavaScript tests. Ruff reported all checks passed and 60
files formatted. The lock resolved 24 packages. The installed development
packages were compatible. The seeded engine simulation output matched the
committed JSON byte-for-byte across 1,000 hands and 7,951 accepted moves.

Ten earlier live HTTP and WebSocket smoke scenarios passed. The historical
gameplay smoke accepts `--with-action-history` to check the exact additive
all-fields contract on this tree while preserving its historical mode.
The 36 earlier gameplay browser scenarios passed on a sequential run,
plus the earlier known PDF showdown. The existing reliability and
restoration suites passed, including both mixed-browser matches, cached
history, pending-command refresh, retry, page suspension, keyboard and
form checks, and native Chromium 200% zoom. The complete player journey
passed in Chromium, Firefox, and WebKit. The lost-acknowledgment check
showed exactly one call in each engine's history panel.

The existing rollover suite passed three matches per run on all five
pairings with controlled fixture clocks. It retained the lost-close,
refresh, replacement, focus, and privacy assertions. It also confirmed
that both panels are empty on return to the lobby. Chromium exercised one
acknowledgment and the 60-second server eligibility boundary.

An isolated live Chromium match with the ordinary `room_lifecycle`
fixture also passed on the wall clock. After the guest reconnected and
only A acknowledged, B's release control became enabled 59.99 seconds
after the probe first observed the terminal result. The measure begins
after the server transition and does not define the precise deadline.
B released and both browsers returned to the lobby.

```sh
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --controlled-clock --retention
```

A fresh `git archive` checkout passed all 157 strict Python and 17
JavaScript tests after offline lock sync. The wheel built offline,
installed with 16 locked runtime dependencies, and imported from
`site-packages` outside the source checkout without Playwright. Its
health endpoint and seven frontend assets returned 200. The fixture
clock route returned 404 and the live history probe recovered all 10
events from the installed wheel.

## Observed failures and fixes

- The first tie fixture reused the default guest's `Ts` as a royal-board
  card. The engine rejected the deck with `deck must contain each of the 52
  standard cards once`. Using distinct hole cards restored the intended
  tied showdown and verified the 30/30 split. No poker code changed.
- The unchanged strict snapshot field assertion flagged `action_history`.
  The application test now requires exactly the prior fields plus that
  field and verifies public equality. The room-lifecycle test now captures
  room identity after the appended terminal event and separately checks
  that the terminal update preserved engine identity and revision.
- A browser assertion first allowed 5 seconds for a 6-second turn. On a
  later WebKit run an 8-second wait still observed revision 6 with 10
  entries and a running clock. Captured public frames showed no expiry
  event had arrived. The controlled-clock fixture removes the wall-time
  assumption while exercising the normal scheduler. All five reruns passed.
- The full wall-clock rollover smoke timed out in this environment during
  release eligibility or lost-close recovery. A comparison against the
  unchanged starting checkout reproduced the same lost-close lobby
  timeout in both trees. The controlled-clock mode still drops the actual
  close frame, advances the browser's existing watchdog only after both
  closes are observed, and checks empty history on return. The same
  server scheduler handles deterministic disconnect and retention inputs.
