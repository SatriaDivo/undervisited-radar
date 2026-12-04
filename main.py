#!/usr/bin/env python3
"""Undervisited Radar.

Reads one snapshot of game records, writes the games most likely to break out
(reach 100,000 total visits within the 30 days after the snapshot) while still
under 25,000 visits at the snapshot, likeliest first.

    python3 main.py <input_dir> <output_dir>

Writes <id>.out for every <id>.in as {"ranked": [id, ...]}.  Standard library
only, deterministic, no network.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
MAX_PICKS = 10
DAYS = 14

# Median daily curve of the practice breakouts, max-normalised: ten flat days,
# then a steep four-day climb.  Matching this shape is the strongest single
# signal, because a one-day promotion spike keeps climbing for one day only.
BREAKOUT_SHAPE = (
    0.06, 0.08, 0.10, 0.14, 0.16, 0.20, 0.31,
    0.28, 0.38, 0.46, 0.56, 0.69, 0.76, 1.00,
)

# Linear weights over within-snapshot percentile ranks.
WEIGHTS = {
    "d13": 0.20,
    "cos_tp": 1.30,
    "sl10": 1.55,
    "sl7": -0.70,
    "sl5": -0.20,
    "m3": -0.30,
    "m7": 0.20,
    "m14": 0.35,
    "rel": 0.70,
    "grow": 0.75,
    "burst": -0.26,
    "tail": 0.46,
    "sess": 0.25,
    "fav": 0.14,
    "visits": -0.24,
    "dsr": 0.45,
}

# Week shape: settled games (big, released a while ago) show the platform's
# drift without a launch spike distorting it.  A hard decline means a quiet
# week and a short answer; a strong rise means a viral week and a long one.
SHAPE_QUIET = 0.90
SHAPE_HOT = 1.40
SHAPE_VIRAL = 1.70
QUIET_MAX = 1.19

PICKS_QUIET = 2
PICKS_NORMAL = 6
PICKS_VIRAL = 10
FAVORITES_FLOOR = 100


def log1p_pos(x):
    return math.log(1.0 + (x if x > 0.0 else 0.0))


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
    start = max(0, len(days) - window)
    xs = []
    ys = []
    for i in range(start, len(days)):
        if days[i] > 0:
            xs.append(float(i))
            ys.append(math.log(days[i] + 1.0))
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0.0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def features(game, mean_last):
    days = series(game)
    visits = int(game.get("visits") or 0)
    favorites = int(game.get("favorites") or 0)
    peak = max(days)
    norm = [x / peak for x in days] if peak > 0 else [0.0] * DAYS

    total = sum(days)
    last3 = sum(days[-3:])
    before3 = sum(days[-8:-3])

    return {
        "d13": float(days[-1]),
        "m3": last3 / 3.0,
        "m7": sum(days[-7:]) / 7.0,
        "m14": total / float(DAYS),
        "cos_tp": cosine(norm, BREAKOUT_SHAPE),
        "sl5": log_slope(days, 5),
        "sl7": log_slope(days, 7),
        "sl10": log_slope(days, 10),
        "rel": log1p_pos(float(days[-1])) - log1p_pos(mean_last),
        "grow": (last3 + 1.0) / (before3 + 1.0),
        "burst": days[-1] / float(max(days[:11]) + 1),
        "tail": (sum(days[-4:]) + 1.0) / (total + 1.0),
        "sess": float(game.get("avg_session_min") or 0.0),
        "fav": float(favorites),
        "visits": float(visits),
        "dsr": float(game.get("days_since_release") or 1),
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


def week_shape(games, eligible):
    """How the platform moved over the window, roughly 0.9 (quiet) to 2.0."""
    settled = [
        g for g in games
        if int(g.get("visits") or 0) >= ELIGIBLE_VISITS
        and int(g.get("days_since_release") or 0) >= 45
        and len(g.get("daily_visits") or ()) >= DAYS
    ]
    if len(settled) < 8:
        return 1.2
    start = sum(sum(series(g)[:3]) for g in settled)
    end = sum(sum(series(g)[-3:]) for g in settled)
    ratio = (end + 1.0) / (start + 1.0)

    if eligible:
        e_start = sum(sum(series(g)[:3]) for g in eligible)
        e_end = sum(sum(series(g)[-3:]) for g in eligible)
        e_ratio = (e_end + 1.0) / (e_start + 1.0)
        ratio = 0.5 * ratio + 0.5 * min(e_ratio, ratio * 1.6)
    return ratio


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    eligible = [g for g in games if int(g.get("visits") or 0) < ELIGIBLE_VISITS]
    if not eligible:
        return []

    shape = week_shape(games, eligible)
    if shape < QUIET_MAX:
        # A quietly drifting platform produces no breakouts often enough that
        # an empty list is the better bet.
        return []

    mean_last = sum(float(series(g)[-1]) for g in eligible) / len(eligible)
    rows = [features(g, mean_last) for g in eligible]
    cols = {key: percentiles(rows, key) for key in WEIGHTS}

    scored = []
    for i in range(len(rows)):
        total = 0.0
        for key, weight in WEIGHTS.items():
            total += weight * cols[key][i]
        scored.append((total, i))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))

    if shape >= SHAPE_VIRAL:
        want = PICKS_VIRAL
    elif shape >= SHAPE_HOT:
        want = PICKS_NORMAL
    else:
        want = PICKS_QUIET

    picks = []
    for _, idx in scored:
        game = eligible[idx]
        if int(game.get("favorites") or 0) < FAVORITES_FLOOR:
            continue
        picks.append(str(game["id"]))
        if len(picks) >= want or len(picks) >= MAX_PICKS:
            break

    if not picks:
        for _, idx in scored[:PICKS_QUIET]:
            picks.append(str(eligible[idx]["id"]))
    return picks


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    src, dst = argv[1], argv[2]
    os.makedirs(dst, exist_ok=True)

    for name in sorted(os.listdir(src)):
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
        with open(os.path.join(dst, name[:-3] + ".out"), "w", encoding="utf-8") as out:
            out.write(payload)
            out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
