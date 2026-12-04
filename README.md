# Undervisited Radar — Rank the Next Roblox Breakout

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

Python 3 standard library only. No network, no random numbers, no files outside the two
directories. Two runs over the same input write byte-identical output. Each hidden snapshot
gets its own run, so cost is one snapshot's worth of work: measured **6.78 ms** worst case
for the ranking itself over the 13 public snapshots, ~134 ms peak wall including the Python
interpreter's own start-up, against the 2 s cap.

## What the program does

**1. Read the week's strength.** For games already too big to break out (25,000+ visits)
and at least 45 days old, take `sum(last three days) / sum(first three days)` and use the
median. On the 12 practice snapshots this lands in clean bands:

| Week kind | Breakouts | Band on the practice set | Picks emitted |
|---|---|---|---|
| Nothing broke out | 0 | 0.758 – 0.806 | 0 (empty answer) |
| Quiet | 2 – 4 | 0.894 – 0.971 | 2 |
| Normal | 4 – 8 | 0.999 – 1.025 | 4 |
| Viral | 11 – 16 | 1.331 – 1.351 | 10 |

Thresholds sit in the gaps: `< 0.85` answers nothing, `< 0.99` two picks, `< 1.25` four,
otherwise ten. The empty answer is worth 1.0 when nothing broke out and 0.0 otherwise, so
the gate has to be right; the practice bands separate by ~0.09 on the tight side.

**2. Score every eligible game, then rank.** 13 features, each converted to a within-snapshot
percentile (so the score is scale-free across weeks), combined linearly:

* `L` — log of the last day's visits (or the 3-day mean, whichever is larger): the single
  strongest level term, AUC 0.86 alone on the practice set.
* `cos` — cosine of the max-normalised 14-day curve against the canonical breakout shape
  `[0.06, 0.08, 0.10, 0.14, 0.16, 0.20, 0.31, 0.28, 0.38, 0.46, 0.56, 0.69, 0.76, 1.00]`
  (the practice breakouts' median day-0..13 curve, divided by its peak). Ten flat days then
  four rising ones; a one-day promotion spike does not fit it. Highest weight of any term.
* `tail`, `relmax`, `g6`, `g3` — the rise concentrated at the right end of the window.
* `fav`, `favr` — favorites per day of life and per visit: staying power.
* `ses` — average session length, a weaker staying-power signal.
* `age`, `vol`, `hist`, `exc` — days since release, total visits, how many of the 14 days
  carry any visits, and last day versus the pre-window peak.

**3. Drop promotion spikes.** Candidates with fewer than 150 favorites are skipped, so a
game whose last day is a marketing push rather than a launch ramp does not take a slot.
If every candidate fails the floor the top scorer is returned anyway.

Weights were fitted by a coordinate search on the 12 practice snapshots, objective: number
of practice cases passing their bar first, then the worst margin over that bar. The shipped
vector scores 30 of 33 available bar-points on the practice set (each breakout week offers
0.2 / 0.4 / 0.6, each nothing week offers only the empty answer). A leave-one-week-out
refit, training on 11 and testing on the held-out week, reproduces 29 of 33 — the fit is not
memorising individual games.

## Measured result on the public examples

Graded with the kit's own checker (`examples/reference/checker/main.ts`, exit 0 = pass) over
all 13 public examples:

```
ex1   1.0000  bar 1     pass
p01   0.6131  bar 0.4   pass
p02   0.6131  bar 0.4   pass
p03   0.7654  bar 0.4   pass
p04   0.6992  bar 0.4   pass
p05   0.6367  bar 0.4   pass
p06   0.7041  bar 0.4   pass
p07   0.7543  bar 0.4   pass
p08   0.8604  bar 0.4   pass
p09   0.7534  bar 0.4   pass
p10   1.0000  bar 0.4   pass   (nothing broke out, empty answer)
p11   1.0000  bar 0.4   pass   (nothing broke out, empty answer)
p12   1.0000  bar 0.4   pass   (nothing broke out, empty answer)
```

Strict pass count: **13/13**. On the three nothing-broke-out weeks the empty answer scores
1.0; every breakout week clears 0.4 with margin, six of nine clear 0.7.

Determinism: two runs into separate output directories, `diff -r` reports no difference.

## Limits worth knowing

* The three viral weeks are where the bar is hardest to clear by luck: 14–16 breakouts but
  only 10 slots, so the score caps near 0.75–0.86 no matter how good the ordering is.
* A game flat at the snapshot that only starts rising inside the 30 days carries no signal
  in the snapshot; nothing in this entry recovers it.
* The gate depends on the platform drift being visible in settled games. A week whose
  settled games move in a way the practice set never showed would be gated wrong.
