# Room exit baseline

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
