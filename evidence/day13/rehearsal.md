# Day 13 demo runbook and rehearsal record

The [slide draft](slides.md) has six slides and uses the actual [Chromium showdown capture](slide-showdown.png). `seat-a-showdown.png` and `seat-b-showdown.png` retain the full page for visual and privacy review. All screenshots use the committed synthetic PDF deck and contain no real credentials.

## Start a fresh local demo

Run from the repository root in one terminal:

```sh
uv sync --locked --group browser
uv run --locked uvicorn launch:pdf --factory --app-dir evidence/browser-interface --host 127.0.0.1 --port 8000 --workers 1 --ws websockets-sansio --ws-max-size 4096
```

Open `http://127.0.0.1:8000/` in two isolated browser contexts on the same computer, such as a normal Chromium window and an incognito window. A creates the room; B joins with the displayed `PDFROOM` code. Use a new server process for each clean rehearsal because this fixture allows one room at a time. The supported deployment is trusted loopback.

| Time | Presenter and demonstration | Expected observation |
| --- | --- | --- |
| 0–2 min | Both introduce the project, PDF rules and actual contribution split. | Two independent seats, virtual chips, 500 starting chips each. |
| 2–7 min | Srishruthik creates, Deepthi joins. A calls 5; B checks. B bets 10; A calls 10. B bets 20; A calls 20. B checks, then A checks. | Board grows 0/3/4/5. Pot grows 15/20/30/40/60/80, then clears. A's flush beats B's straight; stacks end 540/460. Own cards stay private until authorized showdown. Both views show one matching completed summary. |
| 7–10 min | Explain the 80-chip hand-derived oracle and show the recorded wrong-turn rejection and five mutation checks. | A and B each paid 40; payout 80 to A. Wrong-turn action did not change actor, pot, revision or histories. |
| 10–14 min | Deepthi presents atomic command commit; Srishruthik presents live private-view comparison. | One engine call and one revision on an exact retry; live snapshots expose zero opponent and undealt cards before showdown. |
| 14–17 min | Both explain the missing prior-hand summary, fix and remaining transport/deployment limits. | The historical hand-2 snapshot lacked the hand-1 summary; the current authorized snapshot restores it. |
| 17–20 min | Questions and buffer. If asked, show Ready, rotated blinds and source/evidence paths. | Hand 2 starts with B on the button, A 485, B 500, pot 15. |

## Executed technical rehearsal

The following command ran after pulling the `9af5df0` candidate; it also generated the three screenshots in this directory:

```sh
uv run --locked --group browser python evidence/pdf-rules/browser_smoke.py --capture-dir evidence/day13
```

Observed output: `PDF rules: wrong turn unchanged, private views, 80-chip showdown and 540/460 stacks, history and statistics agree, next dealer rotated`. The fixture launched two separate Chromium contexts, inspected real WebSocket frames, played the full hand and started hand 2. The screenshots were visually inspected for the shown cards, payout and layout.

The automation is a technical rehearsal. A timed, spoken 20-minute rehearsal with both partners has not been observed here and remains a joint Day 13 activity. Deepthi's slide draft is not in this repository, so the six-slide text is a proposed merge copy rather than a claim that she approved these exact words.
