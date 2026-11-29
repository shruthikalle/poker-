# Match archive verification

## Live baseline and final comparison

Use the launcher in [baseline.txt](baseline.txt). Run the same probe with
`--expect absent` against `ca07841f8c3015efa11a93dff6e0e888aa358533`
and `--expect present` against the integrated feature.

```sh
uv run --locked python evidence/match-history/match_probe.py --expect present
```

```text
Hand 1: A folded; pot awarded 15, payouts A/B 0/15, ending stacks 495/505
Reconnected at hand 2, revision 4; stacks 485/500, pot 15, current history has 3 deal events
Previous summary and cumulative statistics: present
Both seats recovered one identical summary and one completed hand
```

The original run recovered hand 2 with the same stacks and pot but no
prior summary. B deliberately sent Ready without reading the settlement.
The comparison demonstrates recovery from the current authoritative
snapshot when client-local observation is incomplete.

## Accounting, privacy, and resources

```sh
uv run --locked python -W error -m unittest discover -s tests -p test_match_history.py -v
uv run --locked python -W error -m unittest discover -s tests -p test_generation_admission.py -v
```

Independent oracles check a PDF fold from 500/500 to 495/505 with payout
0/15 and net −5/+5, a 60-chip showdown with net +30/−30, and a 30/30 tie
with net zero. They also check legacy 200-chip opening stacks, rotated
blinds, next-hand opening stacks, automatic folds, and a terminal match
that leaves an unawarded pot outside the completed totals. Concurrent
identical folds produce two equal acknowledgments and one summary.

An injected projection exception leaves the immutable room, timers,
accepted replay ledger, and both queues unchanged. Actual seat snapshots
have equal public fields. Deterministic browser and Python checks exclude
historical hole cards, burns, undealt cards, tokens, and command IDs from
the archive. Browser tab storage excludes archive data. The generation
tests check retired session and admission behavior through 25 rollovers.
These are sampled privacy checks on the authorized local transport.

```text
Match archive audit: 56 legal settlements; 50 retained, 6 evicted; 31 current events; snapshot 17011 bytes, archive 12303 bytes, reconnect queue 1/32
Retention comparison: same 56 summaries, unbounded serialization 13764 bytes versus bounded archive 12303 bytes
Recovered browser WebSocket snapshot: 13690 compact serialized bytes
```

The first two measurements use the same 56 actually played settlements.
The unbounded comparison is an off-path serialization of all 56 records,
with no unbounded production archive. The live browser recovered 50 rows
after refresh. The sampled queue occupancy is one reconnect queue sample,
and no inbound WebSocket limit was raised. The rollover audit observed one
scheduler start, a peak of two active gameplay writers, and no retained
writers, admission records, replay entries, or deadlines after release.

## Browser and package checks

```sh
uv sync --locked --group browser
uv run --locked --group browser python evidence/match-history/browser_checks.py --browser chromium
uv run --locked --group browser python evidence/match-history/browser_checks.py --browser firefox
uv run --locked --group browser python evidence/match-history/browser_checks.py --browser webkit
uv run --locked --group browser python evidence/match-history/browser_checks.py --peer firefox
uv run --locked --group browser python evidence/match-history/browser_checks.py --peer webkit
uv run --locked --group browser python evidence/match-history/browser_checks.py --extra full
uv run --locked --group browser python evidence/match-history/browser_checks.py --extra tie
uv run --locked --group browser python evidence/match-history/browser_checks.py --extra lost-settlement
bash evidence/final-correctness-audit/verify-package.sh HEAD
```

Chromium 140.0.7339.16, Firefox 141.0, WebKit 26.0, and both Chromium
mixed pairings passed. The scenario covers a PDF showdown, fold, Ready,
refresh, replacement, interrupted match, release, and empty successor.
Chromium also verified the known legacy tie and the full archive through
53 settlements, six viewport widths (320, 360, 390, 768, 1024 and 1440),
200% root text, keyboard scrolling, and preserved focus during eviction.
A deliberately dropped fold acknowledgment led to one exact replay and
one summary per seat. The native Chromium zoom
audit separately passed 150% and 200%. Hardware mobile and screen-reader
testing were outside the executed checks.

The clean-checkout audit passed with the default PDF rules in both the
source installation and the installed wheel outside the checkout. It
checked all seven assets and confirmed the fold summary and completed
count survived Ready and a browser refresh. Browser dependencies were
installed separately. The runtime-only package imported without them.

## Regression and debugging results

- 164 Python tests passed normally and with warnings as errors. All 18
  JavaScript tests passed. The clean checkout independently repeated the
  strict Python and JavaScript results. Ruff lint and format, dependency,
  lock, and whitespace checks passed.
- All ten older HTTP/WebSocket smoke cases and 36 browser gameplay
  scenarios passed. The legacy gameplay driver uses `--with-match-history`
  for the two additive fields. The prior live action-history probe, PDF
  browser showdown, restoration, reliability, and native zoom checks
  passed. The seeded simulation and the four partner baseline, atomicity,
  mutation, and privacy evidence outputs regenerated byte-for-byte.
- At 390px and 200% root text the initial full-archive regression detected
  horizontal overflow. DOM bounds showed the connection label extending
  to 424px and the table community group to 489px. The shared header and
  seat label now wrap, and the table cards adapt to narrow widths. The
  regression passed after those changes. The keyboard fixture also changed
  from a CSP-blocked injected polling string to an observed scroll event.
- The full real-time Chromium rollover command below passed once on the
  unchanged starting app and once on the candidate. Both runs used the
  ordinary server clock and exercised lost close recovery and the actual
  60-second release gate. The older intermittent timeout did not reproduce
  in either run. Two passing runs cannot establish its root cause or rule
  out a recurrence. The separate Chromium `--controlled-clock --retention`
  run also passed.

```sh
uv run --locked --group browser python evidence/room-lifecycle/browser_matches.py --retention
```
