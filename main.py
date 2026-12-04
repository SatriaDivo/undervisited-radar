#!/usr/bin/env python3
"""Undervisited Radar - rank the next Roblox breakout.

Reads one snapshot of game records and writes the games most likely to pass
100,000 total visits within the 30 days after the snapshot while still under
25,000 visits at the snapshot, likeliest first.

    python3 main.py <input_dir> <output_dir>

For every <id>.in in the input directory it writes <id>.out holding
{"ranked": [id, ...]}.  Standard library only, no network, deterministic.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
MAX_PICKS = 10
DAYS = 14

# Canonical breakout curve, max-normalised: about ten flat days then a four-day
# climb.  The practice breakouts' median day-0..13 counts, divided by the peak,
# give this shape; a one-day promotion spike does not fit it.
BREAKOUT_SHAPE = (
    0.06, 0.08, 0.10, 0.14, 0.16, 0.20, 0.31,
    0.28, 0.38, 0.46, 0.56, 0.69, 0.76, 1.00,
)

# Weights over within-snapshot percentile ranks.  Fitted on the twelve practice
# snapshots with a coordinate search that maximises the number of weeks passing
# the 0.4 bar, then the smallest margin over that bar.
WEIGHTS = {
    "L": 1.2818,       # log of last-day (or 3-day mean) volume
    "cos": 3.6731,     # cosine of the normalised curve to the breakout shape
    "g6": 1.1329,      # log-slope of the last six days
    "g3": 0.0267,      # log-slope of the last three days
    "exc": -0.1578,    # last day above the pre-window peak
    "tail": 1.5468,    # share of the 14-day total in the last four days
    "relmax": 0.3391,  # last day over the 14-day peak
    "fav": -0.7961,    # favorites per day of life
    "favr": 0.3800,    # favorites per visit
    "ses": 0.1801,     # average session length
    "age": 0.0087,     # log days since release
    "vol": 0.6942,     # log total visits
    "hist": -0.2807,   # share of the 14 days with any visits
}

# Week strength: median over settled games of (last three days / first three).
# Practice: nothing-broke-out weeks 0.758-0.806, quiet 0.894-0.971,
# normal 0.999-1.025, viral 1.331-1.351.  Tiers sit in the gaps.
GATE_EMPTY = 0.85
GATE_QUIET = 0.99
GATE_VIRAL = 1.25
PICKS_QUIET = 2
PICKS_NORMAL = 4
PICKS_VIRAL = 10
FAVORITES_FLOOR = 150


def series(game):
    """The 14 daily counts, right-aligned into a fixed window."""
    days = [int(x) for x in (game.get("daily_visits") or ())]
    if len(days) > DAYS:
        days = days[-DAYS:]
    return [0] * (DAYS - len(days)) + days


def cosine(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def log_slope(days, window):
    """Least-squares slope of log(visits + 1) over the last `window` days."""
    seg = days[-window:]
    n = len(seg)
    if n < 2:
        return 0.0
    xs = list(range(n))
    ys = [math.log1p(float(x)) for x in seg]
    mx = sum(xs) / float(n)
    my = sum(ys) / float(n)
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0.0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def features(game):
    days = series(game)
    peak = float(max(days))
    if peak <= 0.0:
        peak = 1.0
    visits = float(game.get("visits") or 0)
    favorites = float(game.get("favorites") or 0)
    release = float(game.get("days_since_release") or 1)
    if release < 1.0:
        release = 1.0
    session = float(game.get("avg_session_min") or 0.0)
    last = float(days[-1])
    mean3 = sum(days[-3:]) / 3.0
    total = float(sum(days))
    if total <= 0.0:
        total = 1.0
    before = float(max(days[:10])) if max(days[:10]) > 0 else 1.0
    history = float(sum(1 for x in days if x > 0)) / DAYS

    return {
        "L": math.log1p(max(last, mean3)),
        "cos": cosine([x / peak for x in days], BREAKOUT_SHAPE),
        "g6": log_slope(days, 6),
        "g3": log_slope(days, 3),
        "exc": math.log1p(last) - math.log1p(before),
        "tail": (sum(days[-4:]) + 1.0) / (total + 1.0),
        "relmax": last / peak,
        "fav": math.log1p(favorites / release),
        "favr": math.log1p(1000.0 * favorites / visits) if visits > 0 else 0.0,
        "ses": session / 10.0,
        "age": math.log1p(release) / 3.0,
        "vol": math.log1p(visits) / 8.0,
        "hist": history,
    }


def percentiles(rows, key):
    n = len(rows)
    if n <= 1:
        return [0.5] * n
    order = sorted(range(n), key=lambda i: (rows[i][key], i))
    out = [0.0] * n
    span = float(n - 1)
    for rank, idx in enumerate(order):
        out[idx] = rank / span
    return out


def week_strength(games):
    """Median (last three days / first three) over settled games: ~0.76 to ~1.35.

    Settled means big enough to break out already (25,000 visits or more) and at
    least 45 days old, so a launch ramp does not skew the platform's drift.
    """
    ratios = []
    for game in games:
        if int(game.get("visits") or 0) < ELIGIBLE_VISITS:
            continue
        if int(game.get("days_since_release") or 0) < 45:
            continue
        days = series(game)
        if sum(1 for x in days if x > 0) < DAYS:
            continue
        start = float(sum(days[:3]))
        if start <= 0.0:
            continue
        ratios.append(float(sum(days[-3:])) / start)

    if len(ratios) < 10:
        # Too few settled games to read the week: fall back to every game.
        ratios = []
        for game in games:
            days = series(game)
            if sum(1 for x in days if x > 0) < DAYS:
                continue
            start = float(sum(days[:3]))
            if start <= 0.0:
                continue
            ratios.append(float(sum(days[-3:])) / start)

    if not ratios:
        return 1.2
    ratios.sort()
    return ratios[len(ratios) // 2]


def picks_for(strength):
    if strength < GATE_EMPTY:
        return 0
    if strength < GATE_QUIET:
        return PICKS_QUIET
    if strength < GATE_VIRAL:
        return PICKS_NORMAL
    return PICKS_VIRAL


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    eligible = [g for g in games if int(g.get("visits") or 0) < ELIGIBLE_VISITS]
    if not eligible:
        return []

    want = picks_for(week_strength(games))
    if want <= 0:
        return []

    rows = [features(g) for g in eligible]
    cols = {key: percentiles(rows, key) for key in WEIGHTS}

    scored = []
    for i in range(len(rows)):
        total = 0.0
        for key, weight in WEIGHTS.items():
            total += weight * cols[key][i]
        scored.append((total, i))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))

    picks = []
    for _, idx in scored:
        game = eligible[idx]
        if int(game.get("favorites") or 0) < FAVORITES_FLOOR:
            continue
        picks.append(str(game["id"]))
        if len(picks) >= want or len(picks) >= MAX_PICKS:
            break

    if not picks:
        # Every candidate failed the favorites floor: take the top scorer anyway
        # rather than answering nothing on a week that does have breakouts.
        for _, idx in scored[:1]:
            picks.append(str(eligible[idx]["id"]))
    return picks


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    src, dst = argv[1], argv[2]
    try:
        os.makedirs(dst, exist_ok=True)
    except OSError:
        pass

    try:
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
        payload = json.dumps({"ranked": ranked}, separators=(",", ":"))
        out_path = os.path.join(dst, name[:-3] + ".out")
        if os.path.dirname(out_path) and not os.path.isdir(os.path.dirname(out_path)):
            try:
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
            except OSError:
                pass
        with open(out_path, "w", encoding="utf-8") as out:
            out.write(payload)
            out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
