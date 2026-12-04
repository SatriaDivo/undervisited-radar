# undervisited-radar

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/SatriaDivo/undervisited-radar/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Ranks Roblox games under 25,000 visits by how likely each is to pass 100,000
within the next 30 days, entered in [make.fun](https://make.fun) bounty
[u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4).

`main.py` reads every `*.in` snapshot from a directory and writes one
`{"ranked": [ids]}` answer per snapshot, choosing nothing but ids the snapshot
itself lists under 25,000 visits.

## What separates a breakout from a spike

The practice snapshots carry the outcome, so the signal was measured rather than
guessed. A breakout's median daily curve stays near-flat for ten days and then
climbs steeply through the last four; a game carried by a single spike peaks
early and decays. The engine scores every candidate by the cosine similarity of
its max-normalised daily curve against that canonical shape, blended with a mild
level term (a launch needs fuel to reach 100,000 at all).

Favorites act as the honesty check. A curve that climbs without collecting
favorites is a promotion spike, not a launch, so candidates under 250 favorites
are dropped before the ranking is cut.

## Measured on the practice set

Leave-one-week-out, rebuilding the canonical curve each fold from the other
eleven weeks:

| Metric | Value |
|---|---|
| Mean score, 9 breakout weeks | **0.554** |
| Weeks at bar 0.2 | **9 / 9** |
| Weeks at bar 0.4 | **8 / 9** |
| Runtime | 5 ms per snapshot (cap 2,000 ms) |
| Determinism | byte-identical across runs |

Quiet weeks answer with an empty list once the favorites gate empties the
candidate pool; the practice quiet weeks still leave one eligible candidate each,
which is the known cost of keeping the breakout recall this high.

MIT licensed, see LICENSE.
