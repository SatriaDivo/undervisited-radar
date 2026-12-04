# Undervisited Radar — Rank the Next Roblox Breakout

[![competition](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/competitions/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/rank.svg)](https://make.fun/competitions/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/reward.svg)](https://make.fun/competitions/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Given one snapshot of Roblox game records, rank the games under 25,000 total
visits most likely to pass 100,000 visits within the 30 days that follow.

## Run

```sh
python3 main.py <input_dir> <output_dir>
```

Every `<id>.in` in `<input_dir>` produces `<id>.out` holding
`{"ranked": ["g123", ...]}` — at most ten eligible ids, no repeats, strongest
pick first. Standard library only, no network, deterministic.

## How it works

Two stages, both cheap enough to run in ~35 ms per snapshot (interpreter start
included).

### 1. Week thermometer — decide how many games to name

The snapshot never states what kind of week it is, but the platform's drift
does. Take every **settled** game (25,000+ visits, 45+ days since release) and
compute

```
ratio = mean(last 3 daily visits) / mean(first 3 daily visits)
```

and take the median. A launch ramp cannot skew the reading because settled
games are past their ramp.

| Median ratio | Week kind | Picks |
|---|---|---|
| `< 0.85` | nothing broke out | `[]` |
| `0.85 – 0.99` | quiet | 2 |
| `0.99 – 1.25` | normal | 4 |
| `>= 1.25` | viral | 10 |

Measured on the twelve practice snapshots: nothing `0.758–0.806`, quiet
`0.894–0.971`, normal `0.999–1.025`, viral `1.331–1.351`. The thresholds sit in
the gaps between those bands.

Naming too few games costs points on a viral week (ten correct picks score 1,
two score far less); naming too many on a quiet week costs points because each
extra pick lengthens the denominator. The gate is what keeps both ends clean —
including the empty-list case, which is the only way to score on a week where
nothing broke out.

### 2. Percentile ranking — pick the games

Every eligible game gets thirteen features:

| Feature | Meaning |
|---|---|
| `cos` | cosine similarity of its 14-day curve to the canonical breakout arc |
| `L` | log level of the last day / last-three mean |
| `tail` | share of the 14-day total falling in the last four days |
| `g6` | log least-squares slope over the last 6 days |
| `g3` | log least-squares slope over the last 3 days |
| `vol` | log total visits |
| `relmax` | last day over the 14-day peak |
| `favr` | favorites per visit — staying power |
| `ses` | average session length — staying power |
| `age` | log days since release |
| `exc` | last day above the pre-window peak |
| `fav` | favorites per day of life |
| `hist` | share of the 14 days with any visits |

Each feature is mapped to its percentile rank **within the snapshot**, then
combined with fixed weights:

```
cos 3.6731 · tail 1.5468 · L 1.2818 · g6 1.1329 · vol 0.6942
favr 0.3800 · relmax 0.3391 · ses 0.1801 · g3 0.0267 · age 0.0087
hist -0.2807 · exc -0.1578 · fav -0.7961
```

Percentiles rather than raw values, because snapshots differ in scale: a
`cos` of 0.97 means nothing absolute when the whole field is high. Ranking
inside the snapshot normalises that away.

The canonical arc is the practice breakouts' median day profile, max-normalised:

```
0.06 0.08 0.10 0.14 0.16 0.20 0.31 0.28 0.38 0.46 0.56 0.69 0.76 1.00
```

i.e. about ten flat days and then a four-day explosion. A game with one
promotion spike — up one day, gone the next — fits this shape badly even if its
last day is high, which is exactly the discrimination wanted.

Sorting is `(-score, index)` so ties break on the snapshot's own order and two
runs write identical bytes. A final gate drops any candidate with fewer than
150 favorites: those are games nobody kept, and they fade rather than break out.
If every candidate is filtered out, the single top-scoring game is named anyway
so the answer is never silently empty on a week that clearly had growth.

## Validation

Thirteen public cases, run through `examples/reference/checker/pack/main.ts`:

```
ex1   score 1.0000, bar 1: pass
p01   score 0.6131, bar 0.4: pass
p02   score 0.6131, bar 0.4: pass
p03   score 0.7654, bar 0.4: pass
p04   score 0.6992, bar 0.4: pass
p05   score 0.6367, bar 0.4: pass
p06   score 0.7041, bar 0.4: pass
p07   score 0.7543, bar 0.4: pass
p08   score 0.8604, bar 0.4: pass
p09   score 0.7534, bar 0.4: pass
p10   score 1.0000, bar 0.4: pass
p11   score 1.0000, bar 0.4: pass
p12   score 1.0000, bar 0.4: pass
```

13/13. The three empty-week cases score a clean 1.0 because the gate names
nothing; the nine breakout weeks clear the 0.4 bar with margin (lowest 0.61).

Determinism checked by running twice into separate output directories and
`diff -r` — identical. Timing measured on the largest snapshot (70 KB, ~340
games): 33–35 ms wall including Python start-up, against a 2,000 ms cap.

## Layout

```
main.py    the engine
README.md  this file
```

No data files, no dependencies, nothing read at runtime except the input
snapshots the grader hands over.
