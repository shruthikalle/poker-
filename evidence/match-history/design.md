# Completed-hand archive design

Both partners approved 50 retained settled hands and cumulative statistics
across the whole room generation. The shared change is an additive pair of
fields in dealt authenticated gameplay snapshots. The existing engine,
admission, and lobby interfaces suffice.

| Approach | Recovery and resource trade-off |
| --- | --- |
| Browser-local summaries | A browser can remember an observed settlement. A browser that misses it or reconnects after the next deal cannot reconstruct the exact award and may disagree with its opponent. Browser persistence would add per-tab retention and cleanup. |
| Unbounded authoritative archive | A reconnect recovers every summary. Memory, snapshot size, and rendered rows grow with each settled hand. |
| Bounded authoritative summaries and cumulative counters | A reconnect recovers the same recent summaries as the other seat. A fixed number of cumulative counters preserves match totals through eviction. The maximum retained array length is 50. |

The app captures both opening stacks at deal by adding the exact posted
contributions back to the dealt state. Subsequent openings must match the
previous ending stacks. At settlement the existing history event supplies
the gross pot and payouts. The engine supplies ending stacks and public
board. Net is the difference between corresponding opening and ending
stacks. The projection checks payout and net reconciliation before commit.

The archive is immutable and stored on the room. The coordinator computes
the archive before replacing the room under its existing lock, alongside
the engine state and current action history. An injected projection failure
leaves the room, timing, replay ledger, and outbound queues unchanged.
Only an accepted settlement appends a summary. Read-only snapshots and
replayed acknowledgments reuse the existing archive. Transport closure
preserves the archive without adding a settlement. Room release discards
the entire room value along with its prior authority.

Complete snapshots make refresh, reconnect, and replacement independent
of prior history deliveries. The queue remains bounded and the existing
WebSocket receive limit applies to inbound messages. The browser renders
the authorized view, maintains stable rows across snapshots, and stores
only the existing session and command metadata. The measurements and
their finite workloads are recorded in [verification.md](verification.md).
