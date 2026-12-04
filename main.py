#!/usr/bin/env python3
"""Undervisited Radar - rank the next Roblox breakout.

Usage:
    python3 main.py <input_dir> <output_dir>

Every <id>.in snapshot in <input_dir> becomes <id>.out holding
{"ranked": [game_id, ...]}: at most ten eligible games (visits < 25,000),
likeliest to pass 100,000 visits within 30 days, strongest first.

Two stages:
  1. Week thermometer. The median 3-day-tail / 3-day-head ratio over settled
     games (25,000+ visits, 45+ days old) tells the platform drift: falling
     (nothing breaks out), flat-low (quiet), flat (normal), rising (viral).
     That picks how many games to name: 0, 2, 4 or 10.
  2. Percentile ranking. Thirteen engineered features (curve shape against the
     canonical breakout arc, level, tail mass, slopes, staying power) are each
     mapped to a within-snapshot percentile and combined with fixed weights.

Standard library only, no network, deterministic.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
MAX_PICKS = 10
DAYS = 14
SETTLED_AGE = 45

# Canonical breakout arc: ~10 flat days then a 4-day explosion, max-normalised.
# Median practice day counts 47,56,66,86,110,144,146,168,194,266,406,532,640,829
# divided by the peak give this profile.
CANON = (
    0.06, 0.08, 0.10, 0.14, 0.16, 0.20, 0.31,
    0.28, 0.38, 0.46, 0.56, 0.69, 0.76, 1.00,
)

# Feature weights over percentile ranks. cos dominates: shape matters most.
WEIGHTS = {
    "cos": 3.6731,
    "L": 1.2818,
    "tail": 1.5468,
    "g6": 1.1329,
    "g3": 0.0267,
    "vol": 0.6942,
    "relmax": 0.3391,
    "favr": 0.3800,
    "ses": 0.1801,
    "age": 0.0087,
    "exc": -0.1578,
    "fav": -0.7961,
    "hist": -0.2807,
}

# Drift gate thresholds. Measured practice bands:
# nothing 0.758-0.806, quiet 0.894-0.971, normal 0.999-1.025, viral 1.331-1.351
GATE_EMPTY = 0.85
GATE_QUIET = 0.99
GATE_VIRAL = 1.25

PICKS_EMPTY = 0
PICKS_QUIET = 2
PICKS_NORMAL = 4
PICKS_VIRAL = 10

FAVORITES_FLOOR = 150
DEFAULT_DRIFT = 1.10


def daily(game):
    """14 daily counts, right-aligned and zero-padded."""
    raw = [int(x) for x in (game.get("daily_visits") or ())]
    if len(raw) > DAYS:
        raw = raw[-DAYS:]
    return [0] * (DAYS - len(raw)) + raw


def cos_sim(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def slope(days, window):
    """Least-squares slope of log1p(visits) over the trailing window."""
    seg = days[-window:]
    n = len(seg)
    if n < 2:
        return 0.0
    xs = range(n)
    ys = [math.log1p(float(v)) for v in seg]
    mx = (n - 1) / 2.0
    my = sum(ys) / float(n)
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0.0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def features(game):
    days = daily(game)
    peak = float(max(days)) or 1.0
    visits = float(game.get("visits") or 0)
    favorites = float(game.get("favorites") or 0)
    release = float(game.get("days_since_release") or 1) or 1.0
    session = float(game.get("avg_session_min") or 0.0)
    last = float(days[-1])
    mean3 = sum(days[-3:]) / 3.0
    total = float(sum(days)) or 1.0
    head = float(max(days[:10])) or 1.0
    live = float(sum(1 for v in days if v > 0)) / DAYS
    tail4 = (sum(days[-4:]) + 1.0) / (total + 1.0)
    return {
        "cos": cos_sim([v / peak for v in days], CANON),
        "L": math.log1p(max(last, mean3)),
        "tail": tail4,
        "g6": slope(days, 6),
        "g3": slope(days, 3),
        "vol": math.log1p(visits) / 8.0,
        "relmax": last / peak,
        "favr": math.log1p(1000.0 * favorites / visits) if visits > 0 else 0.0,
        "ses": session / 10.0,
        "age": math.log1p(release) / 3.0,
        "exc": math.log1p(last) - math.log1p(head),
        "fav": math.log1p(favorites / release),
        "hist": live,
    }


def percentile_ranks(rows, key):
    n = len(rows)
    if n <= 1:
        return [0.5] * n
    order = sorted(range(n), key=lambda i: (rows[i][key], i))
    out = [0.0] * n
    span = float(n - 1)
    for rank, idx in enumerate(order):
        out[idx] = rank / span
    return out


def drift(games):
    """Median tail3/head3 over settled games."""
    settled = []
    everything = []
    for game in games:
        days = daily(game)
        if sum(1 for v in days if v > 0) < DAYS:
            continue
        head = float(sum(days[:3]))
        if head <= 0.0:
            continue
        ratio = float(sum(days[-3:])) / head
        everything.append(ratio)
        if int(game.get("visits") or 0) >= ELIGIBLE_VISITS and \
                int(game.get("days_since_release") or 0) >= SETTLED_AGE:
            settled.append(ratio)
    pool = settled if len(settled) >= 10 else everything
    if not pool:
        return DEFAULT_DRIFT
    pool.sort()
    return pool[len(pool) // 2]


def wanted(d):
    if d < GATE_EMPTY:
        return PICKS_EMPTY
    if d < GATE_QUIET:
        return PICKS_QUIET
    if d < GATE_VIRAL:
        return PICKS_NORMAL
    return PICKS_VIRAL


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    eligible = [g for g in games if int(g.get("visits") or 0) < ELIGIBLE_VISITS]
    if not eligible:
        return []

    want = wanted(drift(games))
    if want <= 0:
        return []

    rows = [features(g) for g in eligible]
    cols = {key: percentile_ranks(rows, key) for key in WEIGHTS}

    scored = []
    for i in range(len(rows)):
        total = 0.0
        for key in WEIGHTS:
            total += WEIGHTS[key] * cols[key][i]
        scored.append((total, i))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))

    picks = []
    for _, idx in scored:
        if len(picks) >= want:
            break
        if int(eligible[idx].get("favorites") or 0) < FAVORITES_FLOOR:
            continue
        picks.append(str(eligible[idx]["id"]))
        if len(picks) >= MAX_PICKS:
            break

    if not picks:
        picks.append(str(eligible[scored[0][1]]["id"]))
    return picks


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    src, dst = argv[1], argv[2]
    try:
        os.makedirs(dst, exist_ok=True)
        names = sorted(os.listdir(src))
    except OSError:
        return 1

    for name in names:
        if not name.endswith(".in"):
            continue
        path = os.path.join(src, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                snapshot = json.load(handle)
            ranked = rank_snapshot(snapshot)
        except Exception:
            ranked = []
        body = json.dumps({"ranked": ranked}, separators=(",", ":"))
        with open(os.path.join(dst, name[:-3] + ".out"), "w", encoding="utf-8") as out:
            out.write(body)
            out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
