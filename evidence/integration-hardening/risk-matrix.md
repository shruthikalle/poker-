# Application integration risks

`server/static/js/app.mjs` submits the selected action through the authenticated
connection in `network.mjs`. `poker/server.py` parses frames and validates
commands using `server/commands.py`. Under the room lock,
`server/coordinator.py` verifies generation, socket owner, timers, replay and
revision before invoking `poker.engine`. The coordinator projects the action
history and completed hand before publishing the room revision and caching the
acknowledgment. It enqueues per-seat views assembled by `server/views.py`.
`server/connections.py` sends them outside the lock. The browser validates the
wire shape and revision pair in `state.mjs` before rendering the view.

| Boundary | Failure and required invariant | Previous coverage | Added verification | Ownership |
| --- | --- | --- | --- | --- |
| Admission and authentication | A delayed request or credential must not allocate or acquire authority in a successor room. | Scoped retries, four admission routes, restart, origin and socket tests. | 100 subsequent generations with paid hands, replacement and terminal release. Installed-client stale context probe. | Application |
| Command decode and authority | Invalid messages and out-of-turn, stale or unauthorized commands must preserve the room. | Command, auth, gameplay and replay tests. | Strict message variants and intact peer projection. Five live browser pairings submitting an out-of-turn action. Installed 4,096/4,097-byte boundary. | Application |
| Engine output and snapshot publication | Bookkeeping and payout must appear at the same gameplay revision. | Known deck, accounting, projection-error and replay races. | Two-equivalent ruleset socket workflows, exact flush-oracle payout, fold/read race and seeded invariants. | Engine owns rules and payouts. Application owns orchestration and projection. |
| Timers and lifecycle | Only one transition can settle a hand. Disconnection must preserve an interrupted pot. | Controlled clock, overlapping grace, release/admission and stale callback tests. | Exact-deadline fold, disconnect/fold race, Ready race, repeated rollover and real 60-second traces. | Application |
| Writer queue and retirement | Slow writers cannot block the other seat or carry state across generations. | Delayed writer, queue overflow and 50-replacement checks. | Settlement under saturation, close 1013 at 32 items, recovery by a replacement and archive equality. | Application |
| Reconnect and replay | Lost acknowledgment, stale frame or retired close cannot produce a second accepted action or retain old authority. | Native browser faults, generation fences, refresh and replay tests. | Exact replay across browser pairings. Targeted interrupted reauthentication regression after lost retirement close. | Application |
| Raw payload and storage | Only the active seat receives its cards before a reveal. Neither archive may contain private cards or credentials. | Raw JSON, storage, browser history and legacy/status checks. | Pre-showdown peer-card checks at each street, privacy during interruption, persisted archive rechecked through live replacement and wheel. | Application |
