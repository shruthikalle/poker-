# Multiplayer integration contract

The application owns admission, seat credentials, transport, and match coordination. The normal app uses stack-percentage wagers; historical fixtures use the [PDF rules](rules.md) or [legacy variant](rules-reconciliation.md). The engine owns
the authoritative immutable state and transitions for a poker hand. The browser
renders the server's views and submits requests.

## Engine boundary

The engine exposes `new_game(bet_unit=10, deck=None, *, ruleset=...)`,
`legal_actions(state, player)`, and `apply_action(state, player, action)`.
`new_game` deals immediately, posts blinds, and selects A as the first actor.
It accepts a fixed full deck for fixtures. `legal_actions` returns the
affordable legal action names for that seat. `apply_action` returns
`ActionResult(accepted, state, error)`. Rejection returns the same state object.
Acceptance returns a new immutable state.

The room stores admission data and, once B joins, the initial engine state.
The room code grants admission to the vacant B seat. The server assigns A to
the creator and B to the joiner, then authenticates future commands against
the separate private token issued to that seat. Creation leaves the hand
absent. A per-app lock serializes creation, guest allocation, first-hand
initialization, and authentication reads. B's session and the engine state
are published together after initialization succeeds. Creation fixes the bet unit before the guest joins. In the normal app, the host chooses an even big blind from 2 to 20 and each stack starts at 500. PDF fixtures require a big blind of 10.

The engine settles showdown and folds. A paid showdown has
`phase="showdown"` and a zero pot. At showdown, `winner=None` means a tie.
A fold sets `phase="finished"`. `match_winner` records a terminal outcome
when the current rule prevents the next deal. Keep that distinct from the
hand winner.

`apply_action(state, player, action, *, deck=None, amount=None)` accepts the optional
deck only when the second Ready action starts a hand. The engine owns
`ready_players`, the stack-preserving deal, button rotation, and
`hand_number`. Outside the active betting phases, `legal_actions` may
return `ready` even when there is no actor. Engine errors remain plain
strings. The coordinator uses `apply_action` for betting and Ready. In `stack_percent` mode, bet and raise commands include `amount`, the chips paid now. The server advertises `wager_limits.bet` and `wager_limits.raise` as minimum and maximum payments for the acting seat. The browser offers 1–100% of the actor's current stack, rounds to the nearest chip, clamps to the legal bounds, and displays the final payment before sending it. A raise payment includes the amount owed to call. The maximum regular payment leaves each player at least one chip after matching. A draft expires when its game revision or command authority changes. `all_in` pays the current stack. An all-in that opens a street is an opener. An all-in that increases an existing wager counts toward the three-raise cap, including increases below the regular minimum. An exact or short all-in call does not count as a raise and remains available at the cap. Other actions omit `amount`.

## Implemented transport

Run one Uvicorn worker and one app instance. The process holds at most one
room. The host can cancel before gameplay activates. A terminal room stays
allocated until an eligible seat explicitly releases it or the process
exits. Separate factory calls provide isolated state for tests.

| Request | Success |
| --- | --- |
| `GET /health` | 200 with `{"status":"ok"}` |
| `GET /api/config` | 200 with the active ruleset and 500-chip table settings, or null legacy settings. |
| `GET /api/admission-context` | 200 with `{"context":"…"}` and `Cache-Control: no-store`. |
| `POST /api/rooms` with `{"bet_unit":10}` | 201 with A's admission |
| `POST /api/rooms/join` with `{"room_code":"…"}` | 200 with B's admission |

Admission fields are `room_code`, `seat`, `session_token`, `bet_unit`,
and `status`. Successful admission responses carry `Cache-Control: no-store`.
Status is `waiting` or `ready`, where `ready` means both seats are allocated
and the first hand has been initialized. The future Ready flags apply after
a hand ends. Room requests accept only their documented fields. Errors use
a fixed `detail` string with 422 for invalid input, 404 for an unknown code,
or 409 for an existing room or full room. A supplied foreign browser
origin is rejected with 403.

### Recovering admission

On explicit create or join, fetch the current context, a 32-character
lowercase hexadecimal string. To recover an ambiguous HTTP response, send
`Admission-Key: <context>.<nonce>`, where the nonce is 64 lowercase
hexadecimal characters generated from 32 cryptographically random bytes.
Keep this bearer recovery key out of URLs and logs. The context by itself
is public and confers no seat authority. A non-retrying client can send
`Admission-Context: <context>` instead. Send at most one of the two
headers. The request identity is the operation and its validated value
(numeric bet unit for create, exact case-sensitive room code for join).

Under the room lock, the server either allocates the seat and records
the original response, replays the same response and HTTP status, or
returns 409 for a key bound to a different request. Malformed or duplicate
headers receive 422. An unknown key for the current context follows
ordinary allocation rules. Both room routes and both lobby admission
routes use this validation. An exact replay through the same route
preserves its response and status. A compatible request through the other
route can recover the same seat in that route's response format.

The room retains a digest and the original successful response for each
keyed seat, up to two records. Rejections do not consume storage.
Replay does not initialize a new hand, post blinds, publish another
lobby event, or update the historical admission body. Recovering A's
admission can still report `waiting` after B joins. Authenticate on the
socket to obtain current state. Release discards both recovery records
and rotates the verifiable context under the same lock. A well-formed key
or context from a prior generation receives HTTP 409 `{"detail":"ADMISSION_EXPIRED"}`
even after the recovery records are gone. Expired requests cannot
allocate or disclose a seat. Clients retain the exact key on an ambiguous
retry and fetch a context only after a deliberate new admission request.
A context-bound request also expires after a process restart, because
the new app uses a different process secret.

For compatibility, the first allocation after process startup accepts
the old unscoped 64-character key and requests without a context. Once
the first room is released, all four routes require the current context.
An unscoped or missing context then receives `ADMISSION_EXPIRED`.
After a process restart, the startup compatibility window opens again.
An unscoped request has no generation evidence and can allocate in that
window if the process is empty. Scope admission keys to obtain fail-closed
retries across restarts. All sessions and replay contents are in memory.

The lobby routes share the same two seats and credentials.

| Request | Success |
| --- | --- |
| `POST /api/table` | 201 with `room_code`, `seat`, and `session_token`. Uses bet unit 10. |
| `POST /api/join` with `{"room_code":"…"}` | 201 with `seat` and `session_token`. |
| `GET /api/session` with `Authorization: Bearer <token>` | 200 with `seat` and `table_ready`. |

Lobby failures preserve the coded `detail` object for `TABLE_EXISTS`,
`TABLE_FULL`, `INVALID_CODE`, and `UNAUTHORIZED`. Both join routes
initialize the same engine hand and notify subscribed lobby sockets.

The WebSocket endpoint is `/ws`. Within five seconds of opening the socket,
send `{"type":"authenticate","session_token":"…"}` as the first JSON text
message. Send the token only in that frame. Invalid authentication closes
with code 1008 and no application payload. A successful handshake sends
exactly `type: "room_status"`, `seat`, `bet_unit`, and `status` for the
authenticated seat. The socket stays open after its one-time snapshot.
An additional application message closes it with code 1008.
A successfully authenticated status socket closes with code 4001 on room
retirement, as does a connected legacy lobby socket.

The lobby handshake uses `{"type":"auth","token":"…"}`. Its personalized
`lobby` message contains `your_seat`, `table_ready`, and `connected` flags
for A and B. Lobby sockets get presence and admission updates, replace an
old lobby socket on the same seat, and accept `ping` with a `pong` reply.
Other well-formed requests receive `NOT_READY`. The `room_status` mode
provides a one-time status snapshot without participating in lobby presence.
Both modes and gameplay accept same-origin local browsers and clients
that omit Origin. WebSockets cap inbound messages at 4,096 UTF-8 bytes. Valid auth
messages select their reply format. The legacy `server.main:app` launch
also keeps the lobby error response for ambiguous malformed first
messages. The `poker.server:create_app` launch closes those without a payload.

## Gameplay protocol

Use the same persistent `/ws` endpoint. Send this first as a JSON text frame
within five seconds of connecting.

```json
{"type":"auth","token":"…","protocol":"gameplay.v1"}
```

The token binds the connection to one seat. A new authenticated connection
replaces the old persistent connection for that seat. The old connection
closes with 4000. Replacement participates in the same room transaction as
commands. A command that commits first remains valid. A replacement that
commits first revokes the old connection before its next command can apply.
Old-socket teardown can remove only its own registration. A new gameplay connection
always gets a current personalized snapshot. Existing two-field `auth`
clients continue receiving lobby broadcasts. The one-time `authenticate`
status path remains available.

### Commands and acknowledgments

```json
{"type":"action","action_id":"c1","hand_id":1,"expected_revision":1,"action":"call"}
{"type":"action","action_id":"r2","hand_id":1,"expected_revision":2,"action":"raise","amount":30}
{"type":"ready","action_id":"r1","hand_id":1,"expected_revision":9}
{"type":"snapshot_request"}
{"type":"ping"}
```

These are separate frames. An action is `fold`, `check`, `call`,
`bet`, `raise`, or `all_in`. The engine determines legality and validates a bet or raise payment against its current limits. Ready
uses the same command identity, and its first accepted transition updates
only one Ready flag. The other seat's accepted Ready deals the next hand.
`action_id` is 1–64 ASCII letters, digits, underscores, or hyphens.
`hand_id` is a positive integer and `expected_revision` a nonnegative
integer, both at most 2^53−1. Booleans, additional fields, including a
seat, missing fields, an amount on a non-wager action, unsupported commands, non-object
JSON, invalid JSON, and binary frames are invalid. The application-level
message limit is 4,096 UTF-8 bytes. Uvicorn can close oversized frames at
the transport layer before application validation.

A well-formed command returns exactly these acknowledgment fields, with
`error_code` set to null for acceptance.

```json
{"type":"action_ack","hand_id":1,"action_id":"c1","outcome_revision":2,"accepted":true,"error_code":null}
```

| Error code | Meaning |
| --- | --- |
| `INVALID_MESSAGE` | A malformed or unsupported frame. Gameplay replies with `{"type":"error","code":"INVALID_MESSAGE"}`. |
| `UNAUTHORIZED` | Invalid token on persistent auth. An error precedes close 1008. |
| `NOT_READY` | Gameplay has not activated, or an existing lobby-only client sent a gameplay command. |
| `MATCH_PAUSED` | A current gameplay participant is absent. |
| `WRONG_HAND` | The command targets a different hand and has no eligible recorded outcome. |
| `STALE_REVISION` | The supplied revision is older or newer than the room revision. |
| `WRONG_TURN` | The authenticated seat cannot act on this betting turn. |
| `ILLEGAL_ACTION` | The engine rejected the requested action or Ready transition. |
| `HAND_COMPLETE` | The betting hand has settled. |
| `MATCH_COMPLETE` | The engine ended the match. |
| `REPLAY_CONFLICT` | The same replay key was used with different validated content. |

`WRONG_HAND` and `STALE_REVISION` on a new command send a current
snapshot to the caller after the acknowledgment. A rejected command does
not broadcast a transition. Ping yields `{"type":"pong"}`; a snapshot
request sends the current personalized snapshot. These reads do not
change the revision. Engine error text and raw exception details stay
on the server.

### Personalized snapshots

A waiting snapshot has `type: "snapshot"`, `status: "waiting"`,
`seat`, `bet_unit`, `revision: 0`, and the lifecycle fields below. Admission of B atomically creates
hand 1 at revision 1 and sends each gameplay socket its own view. A dealt
snapshot sets `status: "ready"` and adds:

| Fields | Meaning |
| --- | --- |
| `hand_id`, `phase`, `button`, `actor` | Engine hand number, current phase, dealer, and acting seat or null. |
| `stacks`, `contributions`, `pot`, `raise_count`, `board` | Public betting values, per-seat chip maps, and revealed board only. |
| `bet_increment` | In PDF-rule hands, 10 preflop/flop or 20 turn/river for browser action labels. Absent from historical legacy views. |
| `wager_limits` | In stack-percentage hands, minimum and maximum chip payments for currently legal bet and raise actions; null otherwise. |
| `ready_seats` | Public per-seat Ready flags for the settled hand. |
| `own_hole_cards`, `legal_actions`, `can_ready` | The recipient's cards, betting actions, and separate Ready eligibility. |
| `result`, `match_winner` | Hand result or null, and terminal match winner or null. |

Paid showdown has result kind `showdown_win` or `showdown_tie`, a winner
seat or null for tie, and `showdown_hole_cards` for both players. A fold
result is `{"kind":"fold_win","winner":"B"}` when B wins. Active hands
have null result. A null engine winner means tie only at paid showdown.
Opponent hole cards are withheld at every other phase, including folds.
The deck, undealt board, tokens, and internal objects stay on the server.
Gameplay snapshots include the following public lifecycle fields. The
existing `status` still describes admission. `lifecycle` describes the
current match or hand context.

| Fields | Meaning |
| --- | --- |
| `lifecycle` | `waiting`, `awaiting_players`, `active`, `paused`, `between_hands`, or `complete`. |
| `lifecycle_revision`, `presence` | Monotonic lifecycle version and gameplay presence booleans for A and B. Terminal presence is frozen at the outcome. |
| `turn_clock` | `status` is `running`, `paused`, or `inactive`. `acting_player` and `remaining_ms` are null when inactive. |
| `disconnect_grace` | A and B each map to null or an object with `remaining_ms`. |
| `match_result` | Null or `{"reason":"forfeit","winner":"B"}`, for example. The other reasons are `both_absent`, `engine`, and `engine_error` for a controlled invariant failure. |
| `last_automatic_action` | Null or `source: "server"`, `reason: "turn_timeout"`, `hand_id`, `seat`, and `action`. Cleared at the next hand. |

The existing `revision` advances only for committed engine transitions,
including automatic actions. `lifecycle_revision` advances for gameplay
presence changes, including pause and resume, and for match termination.
One logical lifecycle transition advances it once. Countdown samples
can differ at the same revision pair. A client displays running time
using elapsed local time since receiving the latest snapshot. A paused
time is constant. Only the server decides expiration. Legal actions
and Ready eligibility are suppressed while inactive for lack of
presence, paused, or terminal.

### Commit, replay, and delivery

The room's synchronous lock protects admission, current-socket ownership,
replay, the engine transition, revision, and enqueue order. WebSocket attach,
detach, and queue operations run on the application's event loop. No
network send or await occurs while the room lock is held. In the same
transaction the coordinator enqueues the caller's acknowledgment, then
both views built from the same committed room. A changed engine state
increments revision once. Revisions do not reset between hands.

### Public action history

Each dealt `gameplay.v1` snapshot includes `action_history`, an ordered
array identical for both seats at the same state. The surrounding `hand_id`
identifies the hand. Each entry has `seq` (one-based within that hand),
`revision` (the engine revision that was committed or observed), `street`
(`preflop`, `flop`, `turn`, or `river`), and `kind`.

| Kind | Additional fields |
| --- | --- |
| `hand_started` | `dealer` |
| `blind_posted` | `seat`, `blind` (`small` or `big`), `amount`, `pot` after posting |
| `action` | `seat`, `action` (`check`, `call`, `bet`, `raise`, `all_in`, or `fold`), `amount`, `pot`, `automatic` |
| `uncalled_refunded` | `seat`, `amount` returned, `pot` after the refund. Stack-percentage hands only. |
| `board_revealed` | `cards`, containing only the newly revealed community cards |
| `hand_settled` | `outcome` (`fold` or `showdown`), `winner` (null for a showdown tie), `pot`, `payout_a`, `payout_b` |
| `match_ended` | `reason` (`engine`, `forfeit`, `both_absent`, or `closed`), `winner` (nullable), `pot` remaining unawarded |

`amount` is the chips newly paid by that seat, including the call portion
of a raise when applicable. The action's `pot` is the balance after the
payment and before any refund or payout. In stack-percentage hands the
engine returns unmatched street chips when a fold settles the hand or
an all-in settles by showdown. The refund follows the action and precedes
any board runout events. Settlement reports the matched pot and actual
per-seat awards, excluding the refund. Checks and folds pay zero. An automatic check or
fold uses the same action entry with `automatic: true`.

A deal orders hand start, small blind, and big blind at the same
revision. A betting transition records the action before any street
reveal or settlement. A match result follows the hand settlement when
both are part of the same transition. A disconnect terminal result can
share the last engine revision while adding a new event sequence number.
History groups a fold with the street on which it occurred. Absent-player
termination can leave a pot unawarded without adding a hand settlement.

The history excludes all hole cards, including those shown to both seats
in the existing authorized showdown view. It also excludes burn cards,
unseen cards, credentials, command IDs, and internal diagnostics. Ready,
presence changes, acknowledgments, and room-release activity add no
history rows. Replay and snapshot requests recover existing history.

The current hand remains recoverable through settlement, reconnect,
socket replacement, and terminal match state. The next deal starts at
event 1 and discards the old array. Room retirement drops the room and
its history. Every snapshot carries the complete current-hand history.
The bound is 32 entries for stack-percentage hands, including one refund,
31 for PDF hands, and 27 for legacy hands. Waiting, HTTP admission, and lobby frames keep
their existing shapes. See the [bound and accounting proof](../evidence/public-action-history/design.md).

### Completed hands and match statistics

Dealt gameplay snapshots also include `completed_hands` and
`match_statistics`. Both seats receive the same values. Waiting, HTTP,
and lobby-only frames keep their existing shapes.

`completed_hands` is ordered oldest first. Each summary has `hand_id`,
`dealer`, settlement `revision` and `street`, `outcome` (`fold` or
`showdown`), `winner` (null for a tie), `automatic` (true for a timeout
fold), awarded `pot`, `payouts`, `starting_stacks`, `ending_stacks`,
`net`, and `board`. Stack-percentage summaries also contain `refunds`
by seat, including a zero for a seat that received none. Chip pairs use `A` and `B` keys. Starting stacks
are measured before blinds. Payouts are gross awards and net is ending
stack minus starting stack. Only revealed community cards are retained.

`match_statistics` contains `completed`, `wins` by seat, `ties`,
`showdowns`, `folds`, `automatic_folds`, cumulative `net` by seat,
`largest_pot` (the largest actual award, excluding refunds), `retained`,
and `evicted`. The server records a summary
with its authoritative settlement and updates statistics in the same
room transaction. Accepted retries recover the previous result. Ready,
presence, and transport-only match endings add no completed hand. An
interrupted pot does not count as a realized win or loss.

The room retains at most 50 completed summaries. Eviction never changes
cumulative statistics. Reconnect receives the full retained archive and
statistics at the current revision. New hands preserve them. Terminal
rooms keep them until explicit release. A fresh room generation starts
empty. The in-memory archive contains no historical hole cards, private
identifiers, or historical action logs.

### Command replay

The replay key is `(seat, hand_id, action_id)`. Compare the full validated
command, including its type, action and expected revision. An identical
retry returns the exact stored acknowledgment after deadline reconciliation
and before command revision checks. Accepted records survive through the
previous hand. Rejected records use a separate per-seat FIFO of 256 per hand
through the same two-hand window. A rejected ID outside that FIFO can be
submitted as new and is validated against the current hand and revision.
Conflicting reuse of any retained identifier is rejected. Wrong-hand
requests with no retained record never reach the engine. Malformed frames,
pre-deal requests, and replay conflicts do not enter either ledger.

Accepted memory is bounded by the engine. Under PDF rules, at most five
actions resolve preflop after the blinds: a call, three raises, and a call.
At most six resolve each later
street: an optional opening check, a bet, three raises, and a call. A fold
ends the hand early. Two Ready transitions give at most 25 accepted
mutations per hand across both seats. Historical legacy fixtures retain
the two-raise limit, at most four preflop actions, and at most 21 accepted mutations. Automatic actions
take an engine turn without entering a client ledger.

Each persistent connection has its own FIFO queue of 32 frames and one
writer. A stalled client cannot block a room commit or another writer.
Overflow removes its command authority and requests close 1013. A
client whose acknowledgment was interrupted can reconnect, read the
current snapshot, and retry the same ID while its hand is retained.
Queue contents stay with the old connection during replacement.
Structured cancellation ends the reader and writer together. This is
one in-memory app on one worker.

### Timing and recovery

The default turn is 30 seconds and each absent seat has an independent
20-second grace period. Durations and clock are injectable only at
app construction. A hand can be dealt before both gameplay sockets
authenticate. The first countdown starts when both are present.
A never-connected seat has no grace deadline before activation.
After activation, absence also matters between hands awaiting Ready.

Only current gameplay sockets count. Gameplay-to-gameplay replacement
transfers ownership without creating an absence. A lobby-only replacement
removes gameplay presence. A further lobby replacement preserves any
existing grace deadline. Status-only sockets never enter the registry.
A failed authentication leaves presence untouched. Writer failure and
overflow revoke gameplay presence. Old cleanup has no authority over
a replacement connection.

The coordinator samples monotonic nanoseconds after acquiring the room
lock. At or after a deadline it reconciles expiry before processing input
or a connection change. At turn expiry it queries engine legality, then
checks if legal or folds otherwise. A newly active turn gets its full
duration from the transition time. Delayed scheduler wakeups cannot
admit a late command. An expiry broadcast can precede an acknowledgment
when input itself triggers reconciliation.

Disconnect saves the exact remaining turn duration. The other seat's grace
deadline is independent. Both timely returns are necessary to resume.
The earliest remaining grace deadline governs. If both seats are still
absent at expiry the match closes without a winner. With one absent seat,
that seat forfeits and the present seat wins. Authenticated late observers
can read a terminal snapshot with their own cards. Gameplay cannot resume.

A transport terminal outcome preserves the last engine state and any
outstanding unawarded pot. An interrupted, unsettled hand creates no
hand result, payout or completed-hand summary. Cumulative settlement
statistics stay at their previous values.
Hand result, match result, and phase stay distinct. Transport terminal
messages withhold the opponent's cards.

One lifespan-owned scheduler waits for the earliest deadline or a
state-change event and is canceled on shutdown. Wakeups carry no
cached acting seat or executable callback. Each one rechecks the current
deadline under the room lock, so stale wakeups cannot act on earlier hands
or paused turns. Nanoseconds are internal. Wire time is ceiling-rounded
remaining milliseconds, without process-local timestamps. Timing tests
use a manual clock and the live smoke fixture uses shorter durations.

### Canceling an unused room

Seat A may send the exact object `{"type":"cancel_room"}` on its current
authenticated gameplay socket. Cancellation and initial gameplay activation
are serialized under the room lock. Seat B receives
`ROOM_CANCEL_FORBIDDEN`. Activation permanently bars cancellation for that
generation and a current host request then receives `ROOM_ALREADY_ACTIVATED`.
Commands from replaced or retired connections have no authority. Successful
cancellation uses the same retirement and generation fencing as completed
room release.

### Terminal room release

The current authenticated gameplay socket may send the exact object
`{"type":"acknowledge_result"}`. Each seat can acknowledge once, and
repeating it returns the same acknowledgment state. The terminal snapshot
adds `room_release` with `acknowledged` (seat booleans), `eligible` (a
server decision), and `remaining_ms` (from the original terminal
transition, ceiling-rounded, maximum 60,000). Acknowledgment changes the
lifecycle revision only and preserves the engine revision and result.

Either seat can send `{"type":"release_room"}` once both seats have
acknowledged, or at or after 60 seconds from the monotonic terminal
transition if at least one acknowledged. A waiting, active, paused, or
between-hands match returns `ROOM_NOT_TERMINAL`. A release command before
eligibility returns `RELEASE_NOT_ELIGIBLE` and a current snapshot. If
both players leave without acknowledging, the finished room stays
reserved. When a seat returns it can acknowledge and request release
under the same rule. Elapsed time never releases a room.

Retirement removes current authority and clears admission records,
command replay, saved clocks, deadlines, and connection registrations
under the room lock. Close code 4001 signals it to the retired sockets.
The current-socket check precedes deadline reconciliation for incoming
messages and cleanup. The one scheduler fences a captured wakeup by
generation before reconciling it. Network I/O runs outside the room lock.
Retirement discards the final state without creating a payout.

A gameplay handshake using a verifiably retired session in the same
process closes with 4001 and sends no room data. The HTTP session endpoint
returns its ordinary 401. Other invalid gameplay credentials use the usual
unauthorized path. A signed, process-local token format supports the
distinction without storing retired tokens. New rooms start with fresh
credentials, admission context, normal blinds, and initial hand and
revisions. Both partners approved the current rules and interrupted-pot
policy in the [joint decision record](../evidence/final-correctness-audit/requirements-verification.md#joint-review).


## Browser client

FastAPI serves the browser at `/` and only the frontend directory under
`/assets`. HTTP and WebSocket URLs are derived from the page origin.
The gameplay authentication, actions, Ready, and recovery schemas above
also serve the browser. Browser admission and WebSocket upgrade require a
matching scheme, host, and port when the Origin header is present.
Launch on `127.0.0.1` or `localhost` and use the same address throughout.
The origin check supplements authentication and is independent of the
gameplay message schemas and engine.

The browser requires an authenticated snapshot before enabling gameplay.
It discards a snapshot if either engine `revision` or
`lifecycle_revision` regresses. Each server field is monotonic within
the room. If both stay equal the arrival can refresh the clock sample.
The current WebSocket generation alone may publish state. A terminal
snapshot remains terminal for that browser session.

The history panel accepts the same authoritative snapshots as the table
and holds no separate log or persisted history. Equal snapshots retain
the same entries and scroll position. A stale snapshot cannot roll back
the displayed history, and retirement clears the panel before lobby
admission. The panel is keyboard-scrollable and timer ticks do not
announce or rerender its entries.

Before admission, the browser fetches the current context and saves the
pending operation, input, and scoped recovery key in per-tab
`sessionStorage`. Ambiguous failures retain that
record and offer a deliberate retry, including after refresh. A definitive
rejection clears it. On success the browser replaces the recovery record
with seat, room code, bet unit, token, and any unresolved wire command.
Snapshots and cards stay out of storage. Browser developer tools and
same-origin scripts can read the credentials, and a duplicated tab may
inherit them.
When replaced, the tab stops automatic reconnect attempts. A manual
reconnect is an explicit choice to reclaim that seat. **Leave table**
disconnects, saves lobby mode across refreshes, and can trigger ordinary
disconnect expiry. The room can remain reserved. **Resume table** uses the
original seat token on a new gameplay connection. It sends no admission
request. While in the lobby the tab does not reconnect, including on refresh.

Each seat's tab sends at most one unresolved mutation at a time. A success
acknowledgment waits for a snapshot at or beyond its outcome revision.
A rejection requests a snapshot and requires a deliberate new action.
If delivery is ambiguous, the client resends the exact stored payload on
a newly authenticated connection after synchronizing. Each transmission
gets one 4.5-second monotonic watchdog. Snapshots and acknowledgments
cannot move that deadline. After two automatic watchdog recoveries the
tab asks for a deliberate reconnect while retaining an ambiguous
command. It drops unresolved gameplay at terminal results and retires
commands outside server replay retention.
It never changes a pending action ID or claims a successful send committed
the engine mutation. Server replay and revision enforcement remain
authoritative.

With an authenticated connection the client sends a heartbeat after
six seconds and allows four seconds for a reply. Connection retries
back off from 250 ms to 2 seconds and stop after eleven automatic
attempts per failure sequence. The same retry policy applies while
the browser displays a retained terminal room. A reconnect needs a
fresh authenticated snapshot before acknowledgment or release is
enabled. A retirement close ends retries and clears the saved session.
Browser network and page events are
hints. They never confer authority or reclaim an explicitly replaced
seat. An authoritative invalid-session response clears the saved seat and
returns the tab to the lobby. A disconnected lobby tab discovers retirement
or invalidation the next time the player explicitly resumes.

On page hide the browser suspends its connection and disables local
authority. A history reload uses tab storage. A cached return keeps
its in-memory state and requests authority through a new authenticated
connection before it can send gameplay commands. The app uses server
disconnect reconciliation independently of browser navigation events.

Turn and grace presentation use elapsed `performance.now()` time from
the latest sampled snapshot. A paused turn retains its sampled amount.
The browser requests a fresh snapshot on visibility return and never
sends an automatic fold or forfeit. A sampled countdown may lag the
server by network transit time and browser scheduling. Without a current
authenticated snapshot, the latest view is marked last known and
actions, turn estimates, and grace clocks are suspended. Terminal views
hide the historical presence record and render the server's match result
separately from a settled hand result.

The terminal countdown requests a fresh server eligibility sample when
one acknowledgment is present and the estimate reaches zero. Only the
server sample enables the Release control. A 4.5-second response timeout
checks the same session on a new socket without resending the release.
If the first close was lost or the tab refreshed, the new handshake
detects retirement. Cancellation uses the same confirmation path. Confirmed
retirement clears only this app's tab entry and table view and restores
focus to the lobby heading. Leaving a terminal view preserves the saved seat
and does not acknowledge or release the room. A player must take a new
action to send another create or join request.

This local educational app gates cards and credentials by seat and uses
only local browser assets. It assumes a trusted machine, browser, and
same-origin code. Anyone who acquires either bearer credential can act
as the corresponding player. Loopback HTTP provides no protection
against network interception if deployed beyond its intended local
environment.
