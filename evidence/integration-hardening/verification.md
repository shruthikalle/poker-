# Combined integration verification

Starting revision `4d92cfe4b6f56274640fd949771a16af1228c2f4`, tree
`96d66281c6e7c6564ae946047b21b37471473d5c`, 73 reachable commits.
The working tree was clean. Fetches showed no new partner commits. Baseline
verification passed 164 Python tests both normally and with warnings as errors
and 18 JavaScript tests. The existing 12 browser gameplay scenarios passed
in each of Chromium, Firefox and WebKit in an isolated baseline checkout.

## Application correctness

- An independently evaluated PDF and legacy fixture each gave A an ace-high
  heart flush against B's Broadway straight. Checking through after the
  opening call settled pot 20 once, with stacks 510/490 in PDF and 210/190
  in legacy. B's wrong-turn fold left pot 15, actor A and three initial
  history events. The packaged wire check repeated the PDF result. Existing
  browser checks separately covered a paid showdown with betting, split pot
  with zero net, right-sized blinds and next-hand rotation.
- Opening and pre-showdown raw frames exclude the peer's cards. Showdown
  reveals both authorized hands. Completed summaries exclude both private
  hands. Disconnect termination kept the interrupted 15 chips unawarded,
  retained the previously settled result, and exposed neither peer hand.
  Tests also cover status-only sockets, invalid or missing authentication,
  displaced connections, origin checks, scoped admissions and retired tokens.
- The real transport accepted a 4,096-byte text ping and closed a 4,097-byte
  message with 1009. Application validation rejected malformed JSON,
  unsupported operations and actions, extra keys, invalid revisions and
  invalid IDs. The other seat's revision, accounting and history held.
- Fold versus snapshots yielded whole transactions before and after revision
  2. A racing peer detach permitted either a paid fold or a paused rejection
  with the original pot. Two Ready commands at revision 2 yielded one
  acceptance, one stale acknowledgment and an identical replay; Ready at
  revision 3 opened hand 2 exactly once. An exact turn-deadline fold
  committed only the automatic settlement.
- A deterministically blocked writer reached 32 queued frames and was marked
  for close 1013. The healthy seat had already received revision 2 and the
  settled pot. The replacement recovered the same result and histories.
  Tests using ordinary local sockets and clients that skipped intermediate
  reads verified recovery of the full next snapshot as a separate case.
- The 100 seeds ran 6,000 selections across PDF and legacy, 50 seeds each.
  They recorded 2,372 accepted commands, 745 rejected commands, 443 exact
  replays, 660 settlements, 601 disconnect/reconnect selections, 601
  replacements and 160 simulated releases. Counters for other categories
  include selections that had no applicable command. Each step checked
  chip conservation, public views, settlement totals and history order.
  All seeds passed.
- The FastAPI socket-handler audit completed 100 generations, with 200
  distinct credentials, one scheduler startup, maximum three tracked
  gameplay/lobby writers, and peak sampled attach occupancy of 1/32. After
  each release, active writers, admission records, replay entries and
  deadlines measured zero. The test intentionally retains sets of generated
  code and token identities to check uniqueness. `tracemalloc` measures
  Python allocations including test harness activity. It does not measure
  process RSS. Retention testing produced a 17,011-byte full snapshot with
  50 of 56 summaries retained (12,303 bytes of archive versus 13,764 bytes
  for all 56); the cumulative count remained 56.

## Browser and fault verification

Chromium 140.0.7339.16, Firefox 141.0, and Playwright WebKit 26.0 ran in
independent contexts. Chromium/Chromium, Firefox/Firefox, WebKit/WebKit,
Chromium/Firefox and Chromium/WebKit each passed public-history checks,
completed-hand flow, wrong-turn rejection, exact replay after a dropped call
acknowledgment, and controlled interrupted room-release recovery. The standard
36 gameplay scenarios also passed. Chromium separately verified exact
settlement replay after loss of its acknowledgment, a 53-hand browser archive,
keyboard scrolling and focus, six viewport widths and 200% text. Native tab
zoom reached 200% with correct keyboard action and labels. Mixed extended
checks each played five hands with two reloads and conserved 400 legacy chips.
Browser audit runs covered held Enter, touch emulation, offline back/forward,
pending refresh, replacement and application restart.

Faults use Playwright routes, browser-side fixture wrappers and explicit
clocks. They model loss, delay and stale application delivery independently
of TCP ordering. The lost-close regression interrupted the first replacement
authentication. The browser kept the last terminal snapshot on screen, while
the new connection was no longer classified using that snapshot. This
reuses bounded reconnect logic and retains the same retired and replaced
connection policies. The fix does not explain the pre-eligibility 1006s in
[the separate wall-clock runs](rollover-results.txt).

## Experiment choices

- Seeded coordinator checks make 6,000 operations reproducible in under a
  second inside the focused test suite. The roughly one-minute wall runs
  exercise the actual scheduler and browser path. The controlled rollover
  complements both by forcing a specific missed-notification sequence.
- Blocked writers make the 32-item boundary observable without relying on
  operating-system buffer sizes. Live non-reading clients validate full
  state resynchronization. Existing bounded queues, server timing and
  archive retention were kept.
- Changing the public net projection to swap the two seats still conserved
  total chips. The exact PDF and legacy fold oracle each rejected it.
  The same oracle passed before and after the process-local mutation. No
  production code was edited for this experiment.

## Reproduce

```bash
uv run --locked python -m unittest discover -s tests -q
uv run --locked python -W error -m unittest discover -s tests -q
node --test tests/browser/client.test.mjs
uv lock --check --offline
uv pip check
uvx --offline ruff==0.15.20 check .
uvx --offline ruff==0.15.20 format --check .
git diff --check
uv run --locked python evidence/integration-hardening/mutation_probe.py

# With Playwright engines installed, repeat with each browser pairing.
uv run --locked --group browser python evidence/match-history/browser_checks.py --adversarial --browser chromium --peer firefox
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --controlled-clock --interrupt-recovery --browser chromium --peer webkit
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --retention --trace /tmp/poker-rollover.jsonl

# From the repo root with Chromium installed and port 8000 available.
bash evidence/final-correctness-audit/verify-package.sh HEAD
```

## Limits and policy status

No protocol, engine, dependency, policy or ownership changes were required.
Both partners' approval of the final rules and the interrupted-pot policy
remain pending. Keep the existing one-process in-memory model, 60-second
retention, explicit release and 50-summary archive. External deployment,
physical mobile devices, actual assistive technology, process RSS and the
cause of the intermittent transport closures remain unverified. See
[the risk matrix](risk-matrix.md) for the specific boundaries covered.
