# Heads-Up Live Poker

A local two-player Texas Hold'em game using virtual chips. The server owns the deck, rules, clocks, and game state. Each authenticated browser receives only its own private view.

## Table rules

The normal application uses the jointly approved stack-percentage rules. Both players start with 500 chips. Choose an even big blind from 2 to 20. The small blind is half that value. Bets and raises use a 1–100% slider based on the player's current stack. The browser rounds to the nearest chip and clamps the total payment to the legal range. The payment includes any amount owed and leaves each player at least one chip after matching. The minimum increment is one big blind preflop and on the flop, then two big blinds on the turn and river.

At most three raises follow an opener, including the preflop big blind as opener. Any all-in that increases the wager counts as a raise once a wager is open, even if the increase falls below the regular minimum. Exact and short all-in calls are allowed at the cap. Uncalled chips are returned before a fold award or an all-in showdown. The [original PDF rules](docs/rules.md) remain available as `ruleset="pdf"` for fixtures and historical evidence.

The previous 200-chip configurable variant remains in the engine as `legacy` for historical fixtures and regression tests. It is documented in [legacy rule history](docs/rules-reconciliation.md); it is not the normal application rule set. Existing evidence files describing 195/190 opening stacks document that historical variant.

## Run the application

Use Python 3.13 and [uv](https://docs.astral.sh/uv/) from a clean checkout:

```sh
uv sync --locked --no-dev
uv run --locked --no-dev uvicorn poker.server:create_app --factory --host 127.0.0.1 --port 8000 --workers 1 --ws websockets-sansio --ws-max-size 4096
```

Open http://127.0.0.1:8000/ in two independent browser contexts. Choose the big blind, create a room, share its code, and join from the second context. On your turn, choose Fold, Check, Call, or All in directly. Bet and Raise open a slider for a percentage of your current stack; drag it and confirm the displayed chip amount. Cards animate as they are dealt and revealed. At showdown, the winner brightens, the hand category appears, and the best five cards are highlighted. Both players choose **Ready** after a settled hand. Refreshing the same tab can restore its seat during the reconnect grace period.

**Leave table** returns you to the lobby and disconnects your seat. It can start a disconnect grace period in a live match. The same tab keeps its saved seat across refreshes. Choose **Resume table** to return to the original seat. Leaving can keep the room reserved. The host can explicitly **Cancel room** to free the room and invalidate both seats before gameplay first starts.

After a match ends, use **Acknowledge result**. The browser can reconnect during retention and recover your acknowledgment and match history. With both seats acknowledged, either can select **Release completed room** immediately. With one acknowledgment, either seat can release 60 seconds after the match ended. A completed room stays reserved until a player explicitly releases it. After release, the browsers return to the lobby, where players can explicitly create or join a fresh room.

The **Action history** panel shows the current hand's blinds, betting actions, public cards, and results in order. It shows the chips paid by each action and labels server timeouts. Both seats recover the same history on refresh or reconnect. The next deal starts a fresh history.

**Match history** retains the latest 50 settled hands and shows cumulative wins, ties, net chips, and the largest awarded pot. Uncalled chips are listed separately from awarded chips. Net chips are the difference between the ending and starting stacks. The archive stays available through reconnect and clears when the room is released.

## Architecture

- [Engine](poker/engine.py): immutable state, legal actions, betting, burns, showdown, and payout. `ruleset="stack_percent"` selects variable wagers; `pdf` and `legacy` retain older fixtures.
- [Room manager](poker/rooms.py): admission, private bearer tokens, room revisions, and first-hand initialization. The normal app creates a stack-percentage room.
- [Transport](poker/server.py), [coordinator](server/coordinator.py), and [views](server/views.py): authenticated WebSocket commands, deadline reconciliation, personalized snapshots, and replay protection. The [protocol](docs/protocol.md) describes message formats.
- [Browser](server/static/): two-seat interface with a wager slider and server-authoritative legal limits.

The first repository commit is `c29badee2f21e6542c67a176304460b14cea13b6`; the first engine commit is `34aa241`. Srishruthik originally directed the engine and initial lobby work. Deepthi implemented the gameplay coordinator, transport, timing, browser, and extensive verification. The repository history records actual contributions; the PDF's proposed ownership split does not retroactively reassign completed code. Both partners own final integration and explanation.

The [locked package metadata](pyproject.toml) pins Treys 0.1.8 for hand evaluation and Playwright 1.55.0 for optional browser checks. The application uses FastAPI, Uvicorn, and native JavaScript modules; the PDF describes the target rules and schedule, while the repository history records the actual implementation.

## Verify

```sh
uv sync --locked
uv run --locked python -W error -m unittest discover -s tests -q
node --test tests/browser/client.test.mjs
uvx --offline ruff==0.15.20 check .
uvx --offline ruff==0.15.20 format --check .
```

For the deterministic PDF-rule browser hand, install Playwright Chromium and run:

```sh
uv sync --locked --group browser
uv run --locked --group browser playwright install chromium
uv run --locked --group browser python evidence/pdf-rules/browser_smoke.py
```

That fixture independently checks two browser seats, private cards, board progression, 1,000-chip conservation, a 540/460 paid showdown, and the rotated next hand. [PDF-rule tests](tests/test_pdf_rules.py) also check fixed stacks, three raises, 10/20 increments, burn cards, opponent coverage, and the next-blind boundary. Earlier [known-answer cases](docs/verification.md) and [evidence](evidence/submission-readiness/evidence-manifest.md) are retained as historical checks for the legacy variant.

The [room lifecycle checks](evidence/room-lifecycle/verification.md) reproduce terminal retention, three consecutive browser matches in one process, and generation-scoped admission recovery across 25 rollovers.

The [public action history verification](evidence/public-action-history/verification.md) includes the live reconnect comparison, independently calculated payment and settlement checks, and browser verification.

The [match history verification](evidence/match-history/verification.md) covers exact payouts, retention beyond 50 hands, cross-browser recovery, and the installed wheel.

The [combined integration audit](evidence/integration-hardening/verification.md) records the 100-room stress test, cross-browser fault checks, and the remaining wall-clock rollover issue.

The [final verification record](evidence/final-correctness-audit/final-verification.md) covers the integrated candidate, terminal recovery and release gates.

The [PDF Day 9 simulation](evidence/pdf-rules/day9-notes.md) records 1,000 seeded hands. [Day 10 evidence](evidence/pdf-rules/day10-notes.md) covers the true baseline, rejected-action transition decision, and session recovery. [Day 11 evidence](evidence/pdf-rules/day11-notes.md) covers mutation checks and live private snapshots. [Day 12 verification](evidence/pdf-rules/day12-verification.md) records the final regression, browser run, and clean-checkout package audit.

## Limits

The app runs one in-memory room per process on trusted loopback. Restarting the process loses the room and sessions. A disconnected hand retains its unawarded pot if the match ends during the interruption; this transport policy is separate from poker-hand settlement. No real money, side pots, spectators, or persistent account service are supported.
