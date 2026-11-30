# Day 13 six-slide draft

This is the reviewable content draft for the final six-slide PDF. The demo code candidate is `9af5df0`. Update the exact SHA and merge Deepthi's own slide wording before the Day 14 export. The six sections below are six slides in total.

## 1. Heads-Up Live Poker

**On slide**

Two people play fixed-limit Texas Hold'em in separate browsers at one private virtual-chip table. The server controls the deck, turns, payouts, and each player's private view.

Srishruthik Alle (SA59576) and Deepthi Morusupalli (dam6639)

CS 378 Agentic Software Engineering

[Repository](https://github.com/shruthikalle/poker-) · Demo code `9af5df0`

![Actual PDF-rule showdown captured in Chromium](slide-showdown.png)

**Speaker note:** The image is a real browser capture from the committed [PDF fixture](../pdf-rules/browser_smoke.py) using synthetic cards. A's hearts beat B's straight; the 80-chip pot pays A, leaving 540/460. This is virtual money.

## 2. Contributions and starting point

**On slide**

| Contributor | Work evidenced in Git |
| --- | --- |
| Srishruthik | Immutable engine, betting and settlement, initial lobby, PDF-rule migration, seeded simulation and rule/privacy experiments |
| Deepthi | Room admission, WebSocket coordinator, per-seat views, clocks, browser, histories, room release and integration verification |
| Joint | Rule and interrupted-pot approval, integration, demo and final limitations |

True starting commit: `c29bade` contained only a README. Treys 0.1.8 ranks hands; our engine handles poker transitions. FastAPI 0.165.0 provides the server framework. Codex assisted with implementation and checks; the commit history records contributor direction.

**Speaker note:** The PDF's original ownership split was a plan; the [contribution inventory](../submission-readiness/contribution-inventory.md) and [joint review](../final-correctness-audit/requirements-verification.md#joint-review) describe the actual source history. The [dependency lock](../../uv.lock) fixes library versions. The starting commit had no executable poker engine; the [baseline check](../pdf-rules/day10-baseline-results.json) reports missing capability rather than a fabricated test failure.

## 3. Atomic command commit

**On slide**

Two retries of the same action reached the server at revision 1.

| Design | Engine calls | Revision increments |
| --- | ---: | ---: |
| Controlled split-check model | 2 | 2 |
| Production room lock and replay | 1 | 1 |

The retried seat receives the original acknowledgment; chips move once and both seats see one committed revision. An invalid fourth PDF raise also returns the original immutable state unchanged.

**Speaker note:** Deepthi implemented the coordinator and recorded the [split-check comparison](../deepthi-day-2/decision-coordination-results.txt). Srishruthik implemented the immutable engine and recorded the [fourth-raise experiment](../pdf-rules/day10-atomicity-results.json). The split-check model is a controlled alternative, never deployed as production. In the normal app the room lock covers revision recheck, engine transition and commit; an exact action ID replay returns the previous result before stale-version rejection.

## 4. Private views over WebSocket

**On slide**

| Payload in the PDF first hand | Opponent cards visible | Undealt cards visible |
| --- | ---: | ---: |
| Controlled raw engine state | 2 | 48 |
| Live snapshot to A | 0 | 0 |
| Live snapshot to B | 0 | 0 |

The server constructs a separate allowlisted snapshot for each authenticated seat. Hiding cards in the browser would still send them over the wire.

**Speaker note:** Srishruthik ran the [PDF privacy comparison](../pdf-rules/day11-privacy-results.json) against live sockets; Deepthi implemented the [per-seat serializer](../../server/views.py). The browser fixture inspects actual packets before showdown, rejects a wrong-turn action, and confirms public pot and revisions stay synchronized. The raw candidate is an isolated comparison, not a server mode.

## 5. Completed-hand recovery bug

**On slide**

After hand 1 settled, a seat skipped its result and reconnected during hand 2. At `ca07841`, the old snapshot had the current deal but no completed-hand summary.

**Diagnosis:** a client that missed the settlement had no authoritative prior-hand record.

**Fix:** store a bounded summary on the room during settlement and include it in each authorized snapshot.

**Result:** both seats recovered the same summary; repeated action IDs did not add another.

**Speaker note:** The [historical probe](../match-history/baseline.txt) shows hand 2 at 485/500 with pot 15 but no previous summary. The same [final probe](../match-history/verification.md#live-baseline-and-final-comparison) reports one summary after reconnection. Deepthi implemented the [room archive](../../server/match_history.py) with 50 retained summaries and cumulative counters; the [tests](../../tests/test_match_history.py) cover settlement, replay and privacy. This is a real missing behavior in a historical version, not the Day 11 mutation exercise.

## 6. Verified scope and remaining work

**On slide**

- PDF rules: 500 chips each, 5/10 blinds, 10/20 increments, three raises; no all-ins or side pots.
- Verified: private two-browser paid hand, 1,000 seeded hands, reconnect and release, clean installed wheel.
- Supported deployment: one in-memory room on trusted loopback. Restart loses the room. Cross-host play and physical-device accessibility remain unverified.
- Next: joint review of the exact candidate and the remaining transport uncertainty, then pin the final SHA and export the six-slide PDF.

**Speaker note:** The [Day 12 verification](../pdf-rules/day12-verification.md) and [integrated final audit](../final-correctness-audit/final-verification.md) support the checked behavior. The [rollover investigation](../final-correctness-audit/rollover-investigation.md) records sleep-associated timeout cases and a successful recovery path, but does not establish the cause of earlier spontaneous closes. The final PDF and submission are Day 14 tasks, after both partners review the exact revision.
