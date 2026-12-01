# Room exit recovery verification

The local checkout, fetched `origin/main`, and starting point of
`fix/room-exit-recovery` were commit
`9e4687eda143929d419b05b3a64b088a3847d481`, tree
`a203e3d71451f87b3ff3976ac6ccb09b16e459da`. The working tree was clean
and the fetched branches contained no commits outside the frozen revision's
history.

A clean checkout with Python 3.13.9 and the locked browser and development
dependencies passed 195 Python tests in each run, with and without
warnings treated as errors, and 20 JavaScript tests with Node 26.7.0.
Lockfile and dependency validation, Ruff lint, and Ruff format passed.

```sh
uv sync --offline --locked --group browser
uv run --offline --locked --group browser python -m unittest discover -s tests -q
uv run --offline --locked --group browser python -W error -m unittest discover -s tests -q
node --test tests/browser/client.test.mjs
```

## Browser reproduction

Chromium 140.0.7339.16, Firefox 141.0, and WebKit 26.0 each reproduced
all three outcomes against a fresh loopback application. Use two isolated
browser contexts on the stack-percentage app and a new server process for
each case. Confirm **Leave table**, reload the affected tabs, advance the
injected monotonic clock by 61 seconds, then try to create or join from the
first tab. Keep the original admission responses in test memory only so the
last check can authenticate with the original seat and read the lifecycle
from the gameplay socket.

| Starting state | Post-exit result |
| --- | --- |
| Host creates a room and leaves before a guest joins. | Saved host seat gone. Create returned 409. Joining with the original room code returned 200 and allocated seat B. The original seat A token still authenticated while the room was waiting. |
| Both players join, but the guest's browser WebSocket constructor is blocked before navigation. Both leave. | Both saved seats gone. Create and join returned 409. Both original tokens still authenticated as their own seats. The lifecycle was `awaiting_players` and neither seat had a grace deadline. |
| Two all-ins settle a known non-tie first hand and end the match. Both players leave before either acknowledges. | Both saved seats gone. Create and join returned 409. Both original tokens still authenticated. At 61 seconds, remaining retention was zero, both acknowledgments were false, and a release request returned `RELEASE_NOT_ELIGIBLE`. |

The approved terminal release policy explains the last server result. The
browser defect is losing the credentials that let either player return and
use that policy.

## Approved correction

On November 30, 2026, Deepthi Morusupalli and Srishruthik Alle each approved
resumable lobby exit and authenticated host cancellation. The tab preserves
its own seat across lobby refreshes and clears it on authoritative retirement
or invalidation. The current host can cancel only before gameplay has ever
activated. Cancellation uses the same locked, generation-safe retirement as
terminal release. Active disconnect, forfeits, terminal acknowledgment and
release, interrupted pots, and poker settlement retain their existing rules.
This policy approval precedes review of the exact corrected revision.

## Corrected workflows

| Baseline failure | Corrected behavior |
| --- | --- |
| A leaves before B joins and loses the host seat. | A refreshes in the lobby with no gameplay socket, resumes the same seat, and can cancel the unused room. |
| Both seats leave before gameplay activates and both lose access. | Both save their own seats across refreshes. B can resume first while the hand is still forming and A can resume to activate it. In a separate run, A cancels after both admissions and B's retired token takes the browser to the lobby on Resume. The successor starts with fresh credentials, hand 1 and empty match statistics. |
| Both terminal seats leave without acknowledging and lose their route to release. | Both resume the same result, action history, archive and statistics without sending admission requests. After 61 seconds, release still needs an acknowledgment. A acknowledges explicitly and B releases explicitly. |

The new transport and coordinator cases exercise guest and unauthenticated
requests, wrong command shape, replaced and retired sockets, duplicate
cancellation, and the race with initial activation. Only the host can
cancel a room that never activated. Retiring the room revokes observation
and gameplay authority, rejects the old admission context, and clears
replay records, connection registrations and deadlines.

## Executed verification

The following checks ran from a clean checkout of implementation commit
`760540f39ffb6cf506cb87784923ce5a63adfc7f`, tree
`3551cd18f754604ca9ed518e64402989b63c18b2`. The follow-up evidence commit
changes this record only.

- Python 3.13.9 passed 199 tests ordinarily and 199 with warnings as errors.
  Node 26.7.0 passed 22 tests. The Python suite includes all three rulesets,
  both 6,000-operation seeded audits, replay and concurrency checks, and the
  100-room cleanup run. That run observed one scheduler start and zero
  writers, admissions, replay entries or deadlines after each release.
- The PDF simulation passed 1,000 hands. The independent stack-percentage
  oracle passed 3,000 hands across all ten blind settings. The exact
  32-event browser history boundary, live privacy, atomic rejection, five
  PDF mutations and the swapped-net mutation check also passed.
- The exit scenarios passed in Chromium/Chromium, Firefox/Chromium and
  WebKit/Chromium. They covered keyboard dialog operation, focus, a 390px
  viewport at 200% text, lobby refresh without automatic reconnection,
  active pause and return, lost cancellation notification, and stale
  callbacks after cancellation and release. All 36 existing browser smoke
  scenarios and the Chromium reliability and mixed-engine wager checks passed.
- Three matches rolled over in one process in both controlled and real
  time. The real-time one-acknowledgment release completed 61.033 seconds
  after the third terminal transition. The controlled run interrupted both
  terminal sockets and the first retirement recovery authentication.
- Ruff, formatting, lockfile and installed-dependency checks and Git
  whitespace checks passed. The wheel contained all seven frontend assets.
  An isolated runtime install served the browser app from outside the
  checkout. The installed app resumed the original host seat, canceled
  its unused room, and admitted a successor.

```sh
uv run --locked --group browser python evidence/room-lifecycle/browser_exit.py
uv run --locked --group browser python evidence/room-lifecycle/browser_exit.py --browser firefox --peer chromium
uv run --locked --group browser python evidence/room-lifecycle/browser_exit.py --browser webkit --peer chromium
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --retention
bash evidence/final-correctness-audit/verify-package.sh HEAD
```

A disconnected tab learns of retirement or invalidation on explicit
Resume. Closing the tab or restarting the process still loses the
corresponding local or in-memory state. The real-time run observed no
abnormal WebSocket close. The historical intermittent close cause remains
unresolved.

## Commit ledger

- `9e4687e` was the jointly approved starting freeze.
- `de8aaca` records the baseline exit reproduction and corrects fixed-blind
  wording for the historical PDF ruleset.
- `760540f` implements and exercises resumable exit, unused-room
  cancellation and retirement recovery.
- The follow-up evidence commit records the executed verification. Exact
  candidate approval and publication authorization are pending.
