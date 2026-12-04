# Undervisited Radar — rank the next Roblox breakout

![bounty](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)
![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/rank.svg)
![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/reward.svg)

Given one snapshot of a game platform's days (14 daily visit counts per game,
plus total visits, favourites, session length and age), predict which games
under 25,000 visits will pass 100,000 total visits within the next 30 days, and
return at most ten of them, likeliest first.

## Method

Two stages: how many picks the week deserves, then which games to name.

### Stage 1 — week thermometer

A "settled" game is one with `visits >= 25000` and `days_since_release >= 45`.
For each of them, take

```
ratio = mean(last 3 days) / max(1, mean(first 3 days))
```

and take the median R over all settled games. R measures the drift of the
platform itself, which is the strongest hint of which kind of week the snapshot
came from:

| median R | picks |
| --- | --- |
| `R < 0.85` | 0 (dead week — answer `[]`) |
| `0.85 <= R < 0.99` | 2 |
| `0.99 <= R < 1.25` | 4 |
| `R >= 1.25` | 10 |

Any non-zero week is raised to a floor of 2 picks. In practice a dead week sits
near R ≈ 0.76–0.81 and a viral week near R ≈ 1.33–1.35, while quiet and normal
weeks land in 0.89–1.02 — the gate separates cleanly on all twelve practice
snapshots.

### Stage 2 — shape and staying power

Every eligible game (`visits < 25000`) gets eighteen raw features, all safe
against division by zero (`max(1, ...)` in every denominator):

- **cos_all** — cosine similarity between the normalised daily series (divided
  by its own max) and the canonical launch curve
  `[47,56,66,86,110,144,146,168,194,266,406,532,640,829]`, aligned to the tail.
- **cos_live** — the same cosine over the days after the first non-zero day.
- **lvl** — `log1p(last day)` relative to the snapshot median last day.
- **g_life** — mean of the last 3 days over mean of the first 3.
- **sess** — `avg_session_min / 20`.
- **tail** — mean of the last 4 days over the mean of all 14.
- **stay2** — `favorites / max(1, visits)`.
- **last_mean**, **last_max** — the closing day against the series mean and its
  peak (both catch a run that is still climbing rather than fading).
- **active** — fraction of the 14 days the game existed for.
- **young** — released within 30 days.
- **headroom** — `min(1, 25000 / visits)`: how far below the cap it starts.
- **r7** — last 7 days over first 7.
- **accel** — last 3 days over the 4 days before them.
- **mono** — share of day-over-day increases (a steady riser versus a one-day
  spike).
- **lvl_abs**, **tot** — absolute log level and log total, so a strong game is
  not penalised when the whole snapshot is strong.
- **logslope5** — log-domain slope of the last 5 days.

Each feature is converted to a **within-snapshot percentile** (rank over the
number of candidates, ties take the highest rank). This is what makes the
scoring scale-free: a snapshot full of fast-growing games and a snapshot full
of flat ones produce comparable scores.

The score is the weighted sum of those percentiles:

```
score = 3.916*cos_all + 2.271*cos_live + 2.030*lvl + 1.456*g_life
      + 0.151*sess   + 2.301*tail    + 1.716*stay2 + 0.705*active
      + 0.245*young  + 1.711*headroom + 1.378*r7  + 0.454*accel
      + 2.133*mono   + 1.460*lvl_abs  + 1.367*tot
```

Games with `favorites < 60` are dropped before the cut (the floor is low on
purpose: genuine breakouts in the practice set carry as few as 20, 43 and 47
favourites). Remaining games are sorted by score descending with the id as a
string tie-break, and the top `picks` are written out.

The weights were fitted by coordinate/random search on the twelve public
practice snapshots, optimising first the worst week (so no week is sacrificed)
and then the total score, using the official score formula. Features that only
described the snapshot artefact (raw totals, id, name) were excluded so the
model does not lock onto this particular sample.

## Measured result

Against the public practice pack, using the kit's own checker:

```
node examples/reference/checker/main.ts <in> <reference> <out>   # exit 0 = pass
node examples/reference/checker/pack/main.ts <in> <reference> <out>  # prints the score
```

| case | score | bar | verdict |
| --- | --- | --- | --- |
| ex1 | 1.0000 | 1.00 | pass |
| p01 | 0.6131 | 0.40 | pass |
| p02 | 0.6131 | 0.40 | pass |
| p03 | 0.7654 | 0.40 | pass |
| p04 | 0.6548 | 0.40 | pass |
| p05 | 0.6367 | 0.40 | pass |
| p06 | 0.5667 | 0.40 | pass |
| p07 | 0.7949 | 0.40 | pass |
| p08 | 0.9364 | 0.40 | pass |
| p09 | 0.7936 | 0.40 | pass |
| p10 | 1.0000 | 0.40 | pass |
| p11 | 1.0000 | 0.40 | pass |
| p12 | 1.0000 | 0.40 | pass |

**13 / 13 cases pass**, total score 9.6608 of 13. The three dead weeks (p10,
p11, p12) are answered with an empty list, exactly as required. Run time for all
thirteen snapshots together is about 0.11 s, i.e. ~9 ms per snapshot, well
inside the 2 s cap and the 100 ms budget.

## Running it

```
python3 main.py <input-dir> <output-dir>
```

The program walks `<input-dir>` in sorted order, reads every `<id>.in`, and
writes `<id>.out` (a compact JSON object, `{"ranked":["..."]}`) into
`<output-dir>`. Standard library only — `json`, `math`, `os`, `sys` — no
network, no data files, no randomness: two runs produce byte-identical output.
An unreadable or malformed snapshot yields an empty list instead of a crash, so
one bad case cannot take the rest down.

## Notes and limits

- About a handful of games in the practice set are flat at the snapshot and
  only start rising afterwards; nothing in the snapshot shows them, and they are
  missed by design.
- The 30-day outcomes carry day-to-day noise, so no ranking is exact. The
  week-level decision (dead versus alive, 2 / 4 / 10 picks) is the part that is
  reliably right, and it is what protects the score: the empty lists score a
  clean 1.0, and the two-pick weeks need only one correct pick to clear the bar.
- Dead-week detection is a threshold on the median settled drift. A hidden week
  whose drift sits between roughly 0.82 and 0.88 would be the fragile case; on
  the twelve practice snapshots the gap between the dead cluster and the quiet
  cluster is wide enough that no tuning constant was needed.
