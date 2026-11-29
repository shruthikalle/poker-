# Day 11: mutations, privacy decision, and browser check

## Mutation checks

Run `uv run --locked python evidence/pdf-rules/day11_mutations.py`. The tracked [result](day11-mutation-results.json) reports five caught mutations: reversed winner comparison, removed actor guard, omitted pot credit, skipped board burn, and 10 instead of 20 on the turn. Each independent oracle passes on production and fails on its corresponding temporary in-memory engine module. The runner fails if any mutation survives. No mutated source is written to the repository.

These targeted cases test selected failure modes. They do not measure comprehensive mutation coverage or prove correctness for every hand.

## Decision 2: private snapshots

Question: could the browser safely receive the full engine state and hide opponent cards locally? The controlled raw-state candidate contains B's two hole cards, 48 unrevealed cards, and a `deck` field. The production per-seat serializer sends each authenticated seat only its own cards and public values. Run `uv run --locked python evidence/pdf-rules/day11_privacy.py`. The tracked [result](day11-privacy-results.json) counts forbidden values in actual WebSocket snapshots for both seats; all counts are zero. Keep explicit per-seat serialization. The comparison uses only synthetic fixture cards and tokens; it does not install raw-state broadcasting in the server.

The PDF two-browser fixture `browser_smoke.py` independently checks the packet stream before showdown and the paid hand in two isolated browser contexts. Day 12 reruns it against the pulled application.

## Debugging record

The pulled [room lifecycle verification](../room-lifecycle/verification.md#observed-debugging-results) records a real development failure: a draft signed token exceeded the existing 43-character credential contract, its unchanged regression failed, and the 32-byte packed representation restored compatibility. It also records a browser fixture failure and repair. The mutation exercise above is deliberately separate from that historical debugging record.
