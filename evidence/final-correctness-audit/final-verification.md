# Integrated correctness and release verification

The candidate verifies the implemented PDF and legacy rules and recovers retained terminal rooms after socket loss. The original proposal and comprehensive spec have been reconciled with the implemented contracts. Both partners approved the final rules and interrupted-pot policy. Code freeze still requires joint candidate review and publication. The exact candidate commit, tree, and remote revision are reported alongside this record.

## Starting point, scope, and ownership

The verified starting main and fetched remote main were `9fc32387279afa8b8bc9a1daeaba24b323d4b1a3` at tree `59c181a8d9783e1bd142090e98d53967fe1ba326` with 78 reachable commits. The starting tree was clean. Fetches showed no newer remote main commit or unmerged remote branches, and GitHub returned no open pull requests. The baseline passed 173 Python tests normally and with warnings as errors, and 19 JavaScript tests. The existing history gives 64 reachable commits to Deepthi and 14 to shruthikalle at baseline. The application includes Shruthik's engine, first lobby and PDF migration, and Deepthi's room admission, coordinator, transport, clocks, histories, browser and verification.

The [requirements matrix and joint review](requirements-verification.md) cover earlier milestones, implementation ownership, reconciliation, and the recorded decisions. The jointly recorded 50-hand archive approval stands. The review of the exact candidate includes acknowledgment of the residual transport risk.

## Independent poker answers and application projections

| Case | Independent result and observed validation |
| --- | --- |
| PDF paid browser showdown | A has 9h 5h on Ah Kh Qh Jc 2d, an ace-high flush. B's Ts completes a Broadway straight. After the blinds and A's 5-chip call, both have paid 10. They pay another 10 on the flop and 20 on the turn. Both contribute 40. A receives all 80 and the pot clears. Stacks end 540/460, net +40/−40, with one completed hand in both views and matching history. The browser smoke separately sends a wrong-turn B fold before betting and compares public state before and after. |
| Checked-down flush vs straight | The same ranks award A the 20-chip pot, producing PDF 510/490 and legacy 210/190. Raw seat snapshots and the installed PDF fixture agree. |
| Four paid river fixtures | Each starts 500/500 and reaches river after matching 10 each. B's 20-chip bet makes the pot 40 and leaves 490/470. A calls 20. The winner receives all 60 and ends with 530. The other seat ends with 470. Exact public payouts, board, net +30/−30, and cumulative statistics are asserted through both authenticated sockets. A wins high card A-J-T-9-7 vs K-Q-T-9-7, trip nines vs kings and nines, and a nine-high straight flush vs an ace-high flush. B wins with aces and eights against one pair of eights. |
| Other ranking and tie oracles | PDF engine tests check the ace pair with king over queen kicker, wheel straight, full house over flush, four of a kind over full house, and the royal-flush board tying both seats. The checked-down tie returns the 20-chip pot as 10 per seat, yielding PDF 500/500 and legacy 200/200. The legacy browser tie verifies zero net and an increment to the tie count. |
| Immediate and automatic fold | A's first fold gives B the 15-chip pot and clears it, producing PDF 495/505, legacy 195/205 and net −5/+5. Automatic fold under the same obligation has identical accounting and an automatic classification. Replay cannot produce an extra summary. |
| Match-ending paid fold | The chip-conserving 10/975 plus pot 15 fixture pays B on A's fold, ending 10/990 with pot zero and a separately recorded match result. No further Ready or deal is available. |
| Interrupted second hand | After the PDF opening fold at 495/505, both Ready with the button rotated. Stacks are 485/500 and pot 15. Forfeit retains those stacks and the pot, with no hand result or second summary. The match result is displayed separately. Authenticated reattachment preserves state and history. |

The engine and wire tests verify check, call, bet, raise, fold and Ready eligibility, fixed increments, three raises in the default, affordability boundaries, street transitions and terminal restrictions. The combined tests cover same-revision actions, duplicate and conflicting replays, action versus timeout, fold versus detach, snapshots versus settlement, simultaneous Ready, grace versus reconnect, and fenced callbacks across retirement. Whole snapshots and per-seat projections rule out partial settlements in the tested interleavings.

## Privacy, histories, and resources

Raw tests cover missing or invalid auth, invalid origins and admissions, retired and displaced sockets, malformed or unsupported commands, revisions and identifiers, and wrong-seat actions. The installed runtime accepted a 4,096-byte ping and closed at 4,097 bytes with code 1009. Allowlisted payloads and distinct browser contexts verified own-card visibility, authorized paid-showdown reveal, concealed peer cards during fold and interruption, and credential exclusion from histories. The shared action history restores ordered public blinds, payments, board, and outcomes on reconnect. Exact replay, Ready, and room retirement exercise the respective history boundaries.

A same-origin request addressed to the synthetic non-loopback host `poker-peer.test` reached the ASGI page handler. Admission context, creation and join each returned 403, and the WebSocket was denied with code 1008 before authentication. The matching loopback origin completed admission and authenticated as its own seat. The [transport boundary regression](../../tests/test_transport_boundaries.py) exercises both cases without binding to a LAN interface. The deployed service assumes trusted loopback, and origin-less clients are outside the browser-origin check. Actual two-host gameplay requires a trusted setup, such as an authorized encrypted tunnel that presents the same loopback origin on the peer. No second endpoint or tunnel was available for a two-host run, so cross-host gameplay remains unverified.

The package audit encountered a false-positive privacy assertion on the second hand. The old checker searched the entire wire payload for the string value of a current private card. A fresh deck can deal the same value as a previous public board card, which the archive legitimately preserves. The package fixture now deals a previous public board card to each seat in the next hand and checks the current payload and archival field allowlist separately. It checks that the archived board matches the authorized public showdown board. The wheel probe then passed both authenticated recoveries and fresh-room admission.

The strict Python suite completed 100 socket-handler room generations and a separate 25-generation workload. The main workload used 200 distinct credentials and one scheduler start, peaked at three tracked gameplay/lobby writers, sampled 1/32 in the initial attach queue, and found zero active writers, admission records, replay entries or deadlines after each release. A blocked writer separately reached all 32 queue entries and was closed with 1013 while the healthy seat received the committed settlement. The suite tracked Python allocations of 113,455, 129,564, 137,300 and 154,329 bytes at each 25-room sample and a 740,878-byte peak. Those samples include test harness allocations. Process RSS was unmeasured.

Action history reached 31 PDF events and 27 legacy events. Compact snapshots grew from 1,144 to 4,935 bytes in the PDF fixture and 1,125 to 4,410 in legacy. A 56-settlement workload retained 50 summaries and evicted six while keeping cumulative totals. Its compact snapshot was 17,011 bytes and its bounded archive 12,303 bytes, compared with 13,764 for the same 56 summaries serialized without retention. The 53-settlement browser run also kept 50 rows and recovered a 13,690-byte compact snapshot. The 4,096-byte limit is inbound.

## Regression, browser, and packaging results

| Check | Observed result |
| --- | --- |
| Python and JavaScript | The initial verified candidate passed 174 Python tests normally and with warnings as errors, and 19 JavaScript tests. The final exact-candidate result includes the new non-loopback origin regression. |
| Seeded application suite | 100 distinct seeds, 50 per ruleset, chose 6,000 operations. Observed 2,372 accepted commands, 745 rejections, 443 exact replays, 660 settlements, 601 disconnect/reconnect selections, 601 replacements and 160 simulated releases. |
| Partner evidence | 1,000 seeded PDF hands, 7,951 accepted actions, 249 showdowns, 751 folds and eight full matches matched the tracked result. The original baseline, immutable transition comparison, five engine mutations, and raw projection privacy reproduced the tracked outputs. |
| Historical app comparisons | Isolated historical checkouts reproduced missing action history at `a860e8f` and the missing completed archive at `ca07841`. The current live probes restored both. The replay, paused-clock, coordinator atomicity, and legacy private-view comparisons reproduced the expected outcomes. |
| Application mutation | The existing process-local experiment swapped each seat's displayed net while preserving their total. The independent fold oracle caught it under both rulesets. The baseline and restored oracle passed. |
| Authenticated live regression | 13 probes passed. They covered both lobby families, showdown/fold/tie, timeout fold/check, reconnect, forfeit, both absent, action and match history recovery, and explicit release. |
| Browser engines | The 12 standard gameplay scenarios passed on Chromium 140.0.7339.16, Firefox 141.0 and WebKit 26.0. All three same-browser configurations and the Chromium/Firefox and Chromium/WebKit combinations passed action history, completed history, raw wrong-turn submission, dropped call acknowledgment, lost retirement notification and two-seat terminal interruption. |
| Browser accessibility and recovery | Chromium checked 320, 360, 390, 768, 1024 and 1440 CSS pixels with no unintended horizontal page overflow, 200% root text and native tab zoom, keyboard operation, card labels, focus, held Enter, touch emulation, scroll and focus during archive eviction. Firefox and WebKit joined mixed five-hand runs. Chromium also verified ordinary network loss, browser history, pending refresh, replacement and restart. No physical mobile or screen-reader run. |
| Wall-clock and controlled release | See the [rollover investigation](rollover-investigation.md) for counts, instrumentation and separately measured risk. |
| Dependencies and tooling | Locked runtime used Python 3.13.9, FastAPI 0.165.0, Uvicorn 0.54.0, Treys 0.1.8 and websockets 17.4. Playwright 1.55.0 is in the optional browser group. Offline lock check, uv pip check, Ruff 0.15.20 lint/format, shell syntax and Git whitespace checks passed. |
| Clean checkout and wheel | The checked-in script ran the documented lock and launch commands against the exact candidate. Independent Chromium contexts played a randomly dealt fold, advanced to hand 2, restored the archive on refresh and played a random 20-chip showdown. A clean-checkout fixture independently verified the 80-chip PDF showdown in the browser. The runtime-only install imported without browser or dev packages. The wheel had all seven frontend assets and was installed outside the checkout, then imported from site-packages. The same normal app smoke and the deterministic wire check passed against the installed wheel. |

Recommended reproduction commands are in the [README](../../README.md), [combined audit](../integration-hardening/verification.md), [engine verification](../pdf-rules/day12-verification.md), and [rollover investigation](rollover-investigation.md). Run `bash evidence/final-correctness-audit/verify-package.sh HEAD` with the pinned Chromium binary and port 8000 available.

## Commit ledger

| Commit | Description and evidence |
| --- | --- |
| `1b00442` Recover retained terminal rooms after socket interruption | Reuses the bounded browser recovery path in terminal rooms. Adds the simultaneous interruption test and optional runtime trace. |
| `3743df7` Verify independent showdown and accounting projections | Adds four paid river fixtures and extends the PDF browser hand with a wrong-turn rejection and history accounting. |
| `d35d564` Verify recovery and showdown from isolated installations | Runs the prepared browser showdown from the isolated checkout and expands the wheel's terminal and successor-room checks. |
| `38af9f9` Distinguish historical board cards in the wire privacy check | Forces overlapping card values across two deals and verifies current and archival fields independently. |
| `ea8a0f2` Verify randomly dealt showdown through the normal launch | Extends the ordinary installed browser smoke through a full random showdown, exact payouts and the resulting archive. |
| `df4f671` Reconcile proposal and comprehensive specification with release evidence | Maps both source documents to the implemented behavior and records the two-browser and rule reconciliation gates. |

The evidence commit updates the requirements and release record. The remote remains at the starting revision while joint review is pending.

## Release gates

| Gate | Status and evidence or action required |
| --- | --- |
| 1. Proposal behavior | Pass for the two-browser demonstration in proposal §§1–2. Cross-host play remains unverified. |
| 2. Comprehensive rules reconciliation | Pass for technical reconciliation. The matrix records source proposals, implemented choices, and example protocol differences. Joint sign-off is Gate 3. |
| 3. Joint rules and interrupted-pot approval | Pass. Deepthi Morusupalli and Srishruthik Alle explicitly approved both policies. |
| 4. Default PDF gameplay | Pass. Prepared and normal application checks passed. |
| 5. Legacy compatibility | Pass. Legacy engine, live, mixed-browser and seeded checks passed. |
| 6. Independent known answers | Pass. Prepared categories, paid and interrupted scenarios reconciled. |
| 7. Rejection atomicity | Pass. Raw socket submissions and engine checks preserved state. |
| 8. Privacy and credentials | Pass within the loopback boundary. Raw, browser and installed checks passed. |
| 9. Sync and replay | Pass. Exact replay and competing-event checks passed. |
| 10. History and statistics | Pass. Exact settlement, recovery, replay and eviction checked. |
| 11. Lifecycle and release | Pass. Controlled recovery, explicit release and successor isolation checked. |
| 12. Rollover investigation | Pass for investigation and classification. The historical transport cause remains unexplained and requires joint acknowledgment before freeze. |
| 13. Automated regression | Pass. Both Python modes, Node, seeded and focused checks passed. |
| 14. Supported browsers | Pass under the pinned Playwright configurations. |
| 15. Clean checkout and installed wheel | Pass. Locked clean checkout and isolated package script passed. |
| 16. Partner contributions | Pass. Fetched history is preserved and no newer partner branches or PRs were visible. |
| 17. Documentation | Pass. Current defaults, historical fixtures, setup, observed evidence and limitations are distinguished. |
| 18. Remote publication | Blocked. Review and sign off on the exact integrated feature revision before main publication. |
| 19. Working tree | Pass after the final local commit and exact revision verification. |
| 20. Partner candidate review | Blocked. Both partners must review the final candidate and acknowledge residual transport risk. |

The remaining software prerequisites for the joint demonstration are explicit joint sign-off and publication and re-verification of the reviewed revision. Keep the demonstration host awake through the retention interval. The intermittent closure cause is an important residual limitation with a verified recovery path. Cross-host play, physical mobile, assistive technology and process RSS are unverified. One-room trusted-loopback use remains the deployment boundary.
