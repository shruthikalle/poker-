# Day 10: baseline, transition decision, and session recovery

## True baseline

Run `uv run --locked python evidence/pdf-rules/day10_baseline.py`. The tracked [result](day10-baseline-results.json) checks the real initial commit `c29badee2f21e6542c67a176304460b14cea13b6`: it contains only `README.md`, so no engine hand could be run there. This is a missing capability, not a claimed behavioral failure. The current PDF engine creates an A/B 495/490 hand with pot 15. The script asserts those values independently of the engine output.

## Decision 1: rejected transitions

Question: should an invalid raise partially update live state before rejection? The production engine validates legal actions and returns an immutable original state on rejection. A controlled incremental alternative in `day10_atomicity.py` deducts chips first, then discovers the cap. This alternative is an isolated experiment; it was never production code or a historical bug.

Prediction: after three preflop raises, B's fourth raise is rejected with every state field unchanged. The controlled incremental alternative will leave a partial deduction. Run `uv run --locked python evidence/pdf-rules/day10_atomicity.py`. The tracked [result](day10-atomicity-results.json) records production `accepted=false, state_unchanged=true`; the alternative has a −20-chip partial stack change. Keep the immutable validate-before-commit transition. The raise-cap regression in `tests/test_pdf_rules.py` and the full-state assertion in the script protect this choice.

## Session recovery and concurrency

Deepthi's pulled room lifecycle work already covers disconnect, reconnect, terminal retention, explicit release, and generation-scoped admission. I reran `test_room_lifecycle.py` (7 tests) and `test_generation_admission.py` (3 tests), both passing with warnings as errors. The latter audited 25 room rollovers and reported zero retained writers, replay entries, admission records, or deadlines after each release. [Her verification record](../room-lifecycle/verification.md) contains browser pairings and live release observations. Day 9's PDF coordinator tests cover concurrent same-revision actions; Day 12 reruns the complete suite.

These checks are bounded local process tests. They do not establish crash persistence or distributed server behavior.
