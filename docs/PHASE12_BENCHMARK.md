# Phase 12 score model benchmark: v1 against v2

Run 2026-12-08 on **copies** of the test databases (`D:\tmp\cf_stack`, `cf_dev_data`, `cf_bench_data`), never the real `data\`. Nothing was written back and the AI was not asked.

Both models use the owner's saved weights (v1 exactly as saved; v2 made from them × 0.85 plus payoff 0.08, dialogue 0.04, activity 0.03). Scores are recomputed for v1 too, so test projects first scored under the default weights show different v1 numbers here than in their own database.

## What this run can and cannot show

* The stored moments were scored before v2, so the AI gave them **no payoff or dialogue marks**. v2 leaves missing parts out (never zero), so on these moments the only new part is **activity**, measured from each video's stored motion curve.
* Payoff and dialogue only exist after "Pick moments again" under v2, which asks the AI. That run has not been done: it sends the transcripts to the AI provider again and is the owner's call.
* v1 remains the default. Nothing switches until the owner chooses model 2 in Settings.

## Summary

| Video | Moments | Activity measured for | Activity range | Rank changes | Top 5 the same | Largest score change |
|---|---|---|---|---|---|---|
| Gaming stream A (no motion data kept) | 19 | 0 | — | 0 | yes | 0 |
| Gaming video B | 16 | 16 | 1–7 | 4 | yes | 3 |
| Gate: facecam gaming | 7 | 7 | 7–9 | 0 | yes | 1 |
| Gate: talking head | 9 | 9 | 3–8 | 0 | yes | 2 |
| Tears of Steel (CC BY 3.0) | 9 | 9 | 6–9 | 2 | yes | 1 |
| Watch benchmark | 2 | 2 | 6–6 | 0 | yes | 0 |

Activity never moved a score by more than 3 points, and the top five was the same in every video. Gaming stream A has no motion curve kept, so activity was left out and its 19 scores are identical under both models (missing data does not distort the score).

## Where the ranking changes

* **Gaming video B**: moment 23 (2479–2512 s, activity 1, almost still) drops from 4th to 5th, and moment 24 (activity 6) rises from 5th to 4th. Likewise moment 26 (activity 1) and moment 27 (activity 4) swap 7th and 8th. Both pairs were within 2 points under v1.
* **Tears of Steel**: moments 19 and 20 swap 3rd and 4th. Both are 69–70 under v1; the swap comes from rounding and activity 6 against 7.

## Every moment

### Gaming video B

| Moment | Time (s) | Activity | v1 score | v1 rank | v2 score | v2 rank |
|---|---|---|---|---|---|---|
| 20 | 2182.1–2242.1 | 2 | 82 | 1 | 80 | 1 |
| 21 | 107.3–149.3 | 6 | 78 | 2 | 77 | 2 |
| 22 | 1059.7–1114.1 | 6 | 78 | 3 | 77 | 3 |
| 23 | 2479.7–2512.2 | 1 | 78 | 4 | 75 | 5 (moved) |
| 24 | 2310.7–2351.5 | 6 | 76 | 5 | 75 | 4 (moved) |
| 25 | 1862.2–1892.2 | 7 | 74 | 6 | 74 | 6 |
| 26 | 2520.9–2552.0 | 1 | 73 | 7 | 71 | 8 (moved) |
| 27 | 666.6–708.4 | 4 | 72 | 8 | 71 | 7 (moved) |
| 28 | 1241.6–1301.6 | 7 | 70 | 9 | 70 | 9 |
| 29 | 589.5–627.2 | 6 | 69 | 10 | 69 | 10 |
| 30 | 1452.5–1497.5 | 7 | 68 | 11 | 68 | 11 |
| 31 | 2238.0–2283.0 | 6 | 68 | 12 | 68 | 12 |
| 32 | 501.4–551.3 | 5 | 67 | 13 | 66 | 13 |
| 33 | 801.5–836.5 | 6 | 65 | 14 | 64 | 14 |
| 34 | 1514.9–1556.2 | 6 | 63 | 15 | 63 | 15 |
| 35 | 1160.5–1205.5 | 6 | 57 | 16 | 57 | 16 |

### Gate: facecam gaming

| Moment | Time (s) | Activity | v1 score | v1 rank | v2 score | v2 rank |
|---|---|---|---|---|---|---|
| 26 | 176.7–192.9 | 8 | 75 | 1 | 75 | 1 |
| 27 | 293.5–320.5 | 8 | 72 | 2 | 73 | 2 |
| 28 | 213.3–238.2 | 9 | 71 | 3 | 71 | 3 |
| 29 | 145.5–179.9 | 9 | 67 | 4 | 68 | 4 |
| 30 | 186.6–205.6 | 7 | 66 | 5 | 66 | 5 |
| 31 | 21.0–45.8 | 8 | 65 | 6 | 65 | 6 |
| 32 | 56.0–83.0 | 7 | 64 | 7 | 65 | 7 |

### Gate: talking head

| Moment | Time (s) | Activity | v1 score | v1 rank | v2 score | v2 rank |
|---|---|---|---|---|---|---|
| 8 | 383.4–408.1 | 7 | 73 | 1 | 73 | 1 |
| 9 | 346.6–362.8 | 6 | 70 | 2 | 70 | 2 |
| 10 | 22.9–42.4 | 3 | 69 | 3 | 67 | 3 |
| 11 | 191.0–215.8 | 7 | 66 | 4 | 66 | 4 |
| 12 | 274.1–298.1 | 8 | 57 | 5 | 58 | 5 |
| 13 | 299.0–327.5 | 7 | 56 | 6 | 57 | 6 |
| 14 | 50.1–74.1 | 6 | 54 | 7 | 54 | 7 |
| 15 | 533.7–566.7 | 5 | 53 | 8 | 53 | 8 |
| 16 | 411.6–435.6 | 7 | 51 | 9 | 52 | 9 |

### Tears of Steel (CC BY 3.0)

| Moment | Time (s) | Activity | v1 score | v1 rank | v2 score | v2 rank |
|---|---|---|---|---|---|---|
| 17 | 373.4–408.1 | 7 | 72 | 1 | 72 | 1 |
| 18 | 4.1–63.0 | 6 | 70 | 2 | 70 | 2 |
| 19 | 354.6–369.6 | 6 | 70 | 3 | 69 | 4 (moved) |
| 20 | 191.0–223.6 | 7 | 69 | 4 | 69 | 3 (moved) |
| 21 | 299.0–327.5 | 7 | 66 | 5 | 66 | 5 |
| 22 | 264.2–304.7 | 8 | 63 | 6 | 64 | 6 |
| 23 | 318.8–359.2 | 6 | 60 | 7 | 60 | 7 |
| 24 | 401.7–442.2 | 7 | 57 | 8 | 57 | 8 |
| 25 | 469.2–509.8 | 9 | 53 | 9 | 54 | 9 |

### Watch benchmark

| Moment | Time (s) | Activity | v1 score | v1 rank | v2 score | v2 rank |
|---|---|---|---|---|---|---|
| 1 | 14.8–42.3 | 6 | 66 | 1 | 66 | 1 |
| 2 | 57.0–90.0 | 6 | 59 | 2 | 59 | 2 |

## Reproducing it

The script (`score_bench.py`, kept outside the repository) copies the three databases, recomputes every stored moment with `moments.moment_score` under both models, takes activity from `moment_quality.activity_score` on each project's `video_signals.json`, and ranks by score, then start time.
