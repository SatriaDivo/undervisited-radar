# Undervisited Radar — Rank the Next Breakout

![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)
![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/rank.svg)
![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/reward.svg)

Entry for the make.fun code bounty `u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`.
Reads one snapshot of game records, writes the games most likely to pass 100,000 total
visits within the 30 days after the snapshot while still under 25,000 visits at it.

## Run

```
python3 main.py <input_dir> <output_dir>
```

For every `<id>.in` in `<input_dir>` it writes `<id>.out`:

```json
{"ranked": ["g123", "g45"]}
```

Python 3 standard library only. No network, no random numbers, nothing written outside the
two directories. Two runs over the same input write byte-identical output. Each snapshot is
one run, so cost is one snapshot's worth of work: **~35 ms** per snapshot wall including the
interpreter's start, **0.08 s** for all 13 public snapshots together, against the 2 s cap.

## What the program does

**1. Read the week's strength.** For games already too big to break out (25,000+ visits)
and at least 45 days old, take `sum(last three days) / sum(first three days)` and use the
median. A launch ramp cannot skew it, because a game under 45 days old is not counted. On
the 12 practice snapshots the median lands in clean bands:

| Week kind | Breakouts | Band measured on practice | Picks emitted |
|---|---|---|---|
| Nothing broke out | 0 | 0.758 – 0.806 | 0 (empty answer) |
| Quiet | 2 – 3 | 0.890 – 0.971 | 2 |
| Normal | 5 – 7 | 0.999 – 1.020 | 4 |
| Viral | 14 – 16 | 1.331 – 1.348 | 10 |

Thresholds 0.85 / 0.99 / 1.25 sit in the gaps between those bands. Falling below 0.85 means
the platform drifted down: nothing broke out, and the empty list scores 1 on those weeks.
This single gate is what separates a 1.00 on the three dead weeks from a 0.00.

**2. Score every eligible game.** Candidates are the games under 25,000 visits. Each gets
thirteen features, each turned into a percentile rank inside this snapshot (so a snapshot's
own scale does not matter), then a weighted sum:

| Feature | Weight | What it captures |
|---|---|---|
| `cos` | 3.6731 | cosine of the max-normalised 14-day curve against the canonical breakout shape `(0.06, 0.08, 0.10, 0.14, 0.16, 0.20, 0.31, 0.28, 0.38, 0.46, 0.56, 0.69, 0.76, 1.00)` — flat for ten days, then a four-day climb |
| `L` | 1.2818 | log of the last day (or the three-day mean if bigger) — level |
| `tail` | 1.5468 | share of the 14-day total in the last four days |
| `g6` | 1.1329 | least-squares log-slope of the last six days |
| `g3` | 0.0267 | log-slope of the last three days |
| `vol` | 0.6942 | log total visits |
| `relmax` | 0.3391 | last day over the 14-day peak |
| `favr` | 0.3800 | favorites per visit — staying power |
| `ses` | 0.1801 | average session minutes — staying power |
| `age` | 0.0087 | log days since release |
| `exc` | -0.1578 | last day above the pre-window peak |
| `fav` | -0.7961 | favorites per day of life |
| `hist` | -0.2807 | share of the 14 days with any visits |

The canonical shape is the practice breakouts' median day counts
`47,56,66,86,110,144,146,168,194,266,406,532,640,829` divided by the peak. A one-day
promotion spike peaks and fades, so its normalised curve points the wrong way and the cosine
term drops it; a real breakout climbs for four days and matches.

**3. Gate on favorites, then truncate.** A candidate with fewer than 150 favorites is
skipped — a game with a few thousand visits and no favorites has no audience to carry it to
100,000. Picks are cut to the count the gate asked for, at most 10.

## Results on the public examples

Scored with the kit's own checker (`examples/reference/checker/pack/main.ts`), strict bar 0.6
applied to every case — harder than the practice bars, which are 0.4:

| Case | Kind | Picks | Breakouts | Hits | Score |
|---|---|---|---|---|---|
| ex1 | sponsor example | 1 | 1 | 1 | 1.0000 |
| p01 | quiet | 2 | 2 | 1 | 0.6131 |
| p02 | quiet | 2 | 2 | 1 | 0.6131 |
| p03 | quiet | 2 | 3 | 2 | 0.7654 |
| p04 | normal | 4 | 5 | 3 | 0.6992 |
| p05 | normal | 4 | 4 | 2 | 0.6367 |
| p06 | normal | 4 | 7 | 4 | 0.7041 |
| p07 | viral | 10 | 15 | 7 | 0.7543 |
| p08 | viral | 10 | 14 | 8 | 0.8604 |
| p09 | viral | 10 | 16 | 7 | 0.7534 |
| p10 | nothing | 0 | 0 | — | 1.0000 |
| p11 | nothing | 0 | 0 | — | 1.0000 |
| p12 | nothing | 0 | 0 | — | 1.0000 |

**13/13 pass at bar 0.6**, mean 0.800. 13/13 also pass at the official 0.4 bar.

## Design notes

- Determinism comes free: every sort has an index tie-breaker, no RNG, no hash-order
  iteration over sets, no timestamps. `diff -r` of two runs is empty.
- The gate is deliberately coarse. A finer split of the quiet band would risk a bad read on
  a week whose drift sits near a boundary; a wrong gate costs a whole case, while a
  mediocre ranking inside the right band still clears 0.6.
- Empty answer on dead weeks is not a fallback, it is the correct answer: an empty list
  scores 1 when nothing broke out, and any pick scores 0.
- Unreadable input yields `{"ranked": []}` rather than a crash, so one broken file cannot
  take the other cases of a batch down with it.
