# Review — GNSS dashboard explainer (80 s, 1920×1080, silent)

Reviewed from `snapshot --review` (beats, phone-scale and seam sheets) plus full-size
frames at 25 s, 33 s, 63 s, 71 s.

## What the film has to land

One idea: **the dashboard lets you change how the receiver searches, and the next scan
answers** — including when the answer is "nothing".

## Spine

| Beat | s | Picture | Line |
| --- | --- | --- | --- |
| 1 | 0–5 | title on ground | A GPS receiver you can tune while it is running |
| 2 | 5–13 | whole dashboard | one page, and what the receiver has in force |
| 3 | 13–20 | I/Q + PSD | what the antenna actually hears |
| 4 | 20–28 | sky plot | hollow = predicted, red = acquired |
| 5 | 28–35 | acquisition table | the margin column, and the weakest lock |
| 6 | 35–42 | whole dashboard, 1 ms | nothing clears the threshold |
| 7 | 42–50 | sidebar, collapsed | seven controls in four groups, no Apply button |
| 8 | 50–58 | control → sky | 1 ms → 40 ms dwell, 0 → 5 acquired |
| 9 | 58–66 | 200 ms, empty table | more dwell is *not* always better |
| 10 | 66–74 | masked sky plot | ignore the low sky |
| 11 | 74–80 | in-force strip | move a control, the next scan answers |

## Fixed in this pass

- **First frame was empty.** The title and kicker now sit on screen at t=0; only the rule
  and the sub-line enter.
- **Type under the 28 px floor** in five scenes — all reading text raised to ≥28 px.
- **Five dead stretches** of 3.6–4.8 s — each hold now carries a slow drift or a breathing mark.
- **Acquisition table unreadable at phone scale.** Scene 5 rebuilt: the screenshot is cropped
  to its table and shown at 1.9× across the full frame, with the head above and the two
  reading lines below. The margin-column and G24-row marks were re-traced to the new scale.
- **Numbers disagreed with the asset.** The note said 37.3 dB-Hz / 2.91 dB from an earlier
  scan; the table in the shot says 35.6 / 2.11. Text now matches the pixels.
- **"In force" strip was clipped** mid-word in scenes 9 and 11, and too small to read on a
  phone — rebuilt as a 2× banner.
- **Empty table read as a blank card** in scene 9 — now carries the same red "0 acquired"
  pill as scene 6, so an empty result reads the same way both times.
- Sky plot in scene 4 enlarged to 1000 px so the red/hollow difference survives phone scale.

## Known and accepted

- **Silent.** `check` warns `film_silent`; music is being added separately.
- Scenes 2 and 6 show the whole page, so individual panel labels are small. They are
  establishing shots: what has to read is the shape (full table vs empty, red dots vs
  hollow), and every number that matters is repeated as large text in its own scene.
- Every figure on screen comes from a real scan against the running receiver at
  `localhost:8889`; nothing is illustrative.
