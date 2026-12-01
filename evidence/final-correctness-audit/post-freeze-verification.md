# Post-freeze correctness audit

The original freeze was `9af5df0bedb6342d83cb363d7e62d9cbfb38dcf9`. The clean starting checkout and fetched GitHub main were `22c7f6d62d73b04c3a3c909e7164c1fa4109c94c`, tree `02d0ebbbdf1aa597b00322e05186ad14c6734d10`, with 90 reachable commits. The starting suite passed 186 Python tests both normally and with warnings as errors, plus 20 JavaScript tests. The historical browser suite timed out locating the legacy unit control. The clean-checkout audit reached normal launch and failed on the now-obsolete fixed-rules showdown title.

Git attributes the four intervening commits to Shruthik. `e01d57c` introduced variable wagers, selectable blinds, all-ins, staged board animations, and showdown highlights across the engine, transport, and browser. `1bdf3af` changed the README heading. `6fad55f` and `22c7f6d` added existing rehearsal and writeup artifacts. Those artifacts and the original release history are preserved. Deepthi's application and verification work remains in the integrated history.

## Agreed behavior

The user confirmed both partners' approval of the `stack_percent` default, the engine settlement result and separate public and archived refunds, applying the cap to all-in raises, and returning uncalled wagers on folds. The default evolves the proposal's fixed-size, no-all-in rules. The PDF and legacy variants remain regression contracts, including their historical fold accounting. Previously approved interruption preserves an unsettled pot without a payout or summary.

The [README](../../README.md) and [protocol](../../docs/protocol.md) describe the current amounts and limits. An opening all-in uses the opener slot. A wager-increasing all-in uses a raise, including a smaller increase than the regular minimum. Exact and short all-in calls continue to work at the cap. A stack that cannot post its next assigned blind while retaining a positive balance ends the match.

## Reproduced failures and corrections

| Check | Starting result | Corrected result |
| --- | --- | --- |
| Short A versus large B | Gross commitments 1,000 and ending stacks 210/790 were correct. History, the archive and largest pot counted all 1,000 as awarded, including B's returned 790 as a payout. | A submitted 95 on the last action, bringing total commitments to A 105 and B 895. The engine reports B refund 790, award 210, payouts 210/0 and ending stacks 210/790. Net is +105/−105. History and the archive use the engine settlement, and largest awarded pot is 210. |
| Opposite orientation | An assertion expected all 1,000 chips to be awarded even with an unmatched shove. | A receives an uncalled refund of 780 and wins the contested pot of 220. Ending stacks stay 1,000/0. The replacement assertion verifies each transfer independently. |
| Fourth raise | After three minimum preflop raises (payments 15, 20, 20), B could go all in and advance the count to four. | B can call or fold. The fourth raise is rejected without replacing the state. Exact and short all-in calls still settle at the cap. |
| Fold against a shove | A's uncalled shove was included in the award. | A gets a 490 refund and wins 20. Ending stacks are 510/490. Manual and automatic folds follow the same accounting and reveal no opponent cards. |
| Browser compatibility | The legacy table initially displayed stack-percentage details and used the new blind label. Historical showdown titles changed. | The legacy configuration renders the right controls and the fixed-rule title is restored when the server supplies no hand-category explanation. |
| Browser audit | A tied result could decorate cards from both players while showing one seat's chosen board subset. A wager draft could remain open across revisions when the same action stayed legal. | Each tied seat highlights its own best five. A draft is tied to its revision and expires when command authority changes. The narrow-text wager check also exercises wrapping at 200%. |

The starting regression suites did not assert the all-in payout distinction. The new oracles verify action payments, refunds, actual awards, per-seat payouts, ending stacks, net and cumulative largest pot. The suite checks unequal seats in both orientations, all streets, a large-stack winner and a tie, the exact and short all-in cap cases, prior street commitments, automatic folds, replay, concurrency, reconnect, and archive eviction.

The browser runout is CSS presentation. The authorized settlement snapshot contains all five community cards at once. Individual street events record the real transition order. Independent best-five card fixtures cover all ordinary categories, a wheel, a board-playing royal-flush tie, and equivalent straight combinations.

## Reproduce

```sh
uv run --locked python -m unittest discover -s tests -q
uv run --locked python -W error -m unittest discover -s tests -q
node --test tests/browser/client.test.mjs
uv lock --check --offline
uv pip check
uvx --offline ruff==0.15.20 check .
uvx --offline ruff==0.15.20 format --check .
git diff --check
uv run --locked --group browser python evidence/final-correctness-audit/browser_audit.py --case stack-browser
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --controlled-clock --stack-percent --retention --interrupt-recovery --interrupt-terminal
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --retention --trace-runtime --trace /tmp/poker-post-freeze-rollover.jsonl
bash evidence/final-correctness-audit/verify-package.sh HEAD
```

The wheel audit exercises the normal variable-wager app with two browser contexts, including a real 1,000-chip pre-refund pot that pays 988 and returns 12 to B, and separately exercises the PDF fixtures. The old [release evidence](final-verification.md) applies to the original freeze. The historical abnormal WebSocket closure cause remains unresolved. Keep the host awake during real-time runs. Trusted loopback remains the security boundary.
