#!/usr/bin/env python3
"""Undervisited Radar - rank the next Roblox breakouts from one snapshot.

Reads every <id>.in in the input directory and writes <id>.out there with a
JSON object {"ranked": [...]} holding at most ten eligible game ids, the
surest pick first.

Stage 1 is a week thermometer: settled games (>= 25,000 visits and released
>= 45 days ago) give a median 3-day-over-3-day drift ratio R, and R decides
how many picks the week deserves (0 / 2 / 4 / 10, with a two-pick floor for
every week that is not dead).

Stage 2 scores every eligible game (visits < 25,000) on shape and staying
power features - launch-curve cosine, level, growth, tail ratio, momentum,
session length and favourites share - turns each feature into a within-week
percentile, and combines them with fitted weights. Games under 60 favourites
are dropped at pick time.
"""

import json
import math
import os
import sys

SETTLED_VISITS = 25000
SETTLED_DAYS = 45
MAX_PICKS = 10
FAVORITES_FLOOR = 60
BREAKOUT_TARGET = 100000

CURVE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]

WEIGHTS = {
    "cos_all": 3.916,
    "cos_live": 2.271,
    "lvl": 2.030,
    "g_life": 1.456,
    "sess": 0.151,
    "tail": 2.301,
    "stay2": 1.716,
    "active": 0.705,
    "young": 0.245,
    "headroom": 1.711,
    "r7": 1.378,
    "accel": 0.454,
    "mono": 2.133,
    "lvl_abs": 1.460,
    "tot": 1.367,
}


def mean(values):
    if not values:
        return 0.0
    return float(sum(values)) / float(len(values))


def median(values):
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def cosine(a, b):
    n = min(len(a), len(b))
    if n <= 0:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for i in range(n):
        x = float(a[i])
        y = float(b[i])
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def tail_curve(n):
    """Canonical launch curve aligned to a series of length n."""
    if n <= 0:
        return []
    if n >= len(CURVE):
        return CURVE[-n:] if n == len(CURVE) else CURVE[:]
    return CURVE[-n:]


def log_slope(values):
    """Least-squares slope of the series."""
    n = len(values)
    if n < 2:
        return 0.0
    mx = (n - 1) / 2.0
    my = mean(values)
    num = 0.0
    den = 0.0
    for i, v in enumerate(values):
        dx = i - mx
        num += dx * (float(v) - my)
        den += dx * dx
    if den <= 0.0:
        return 0.0
    return num / den


def slope_norm(values):
    n = len(values)
    if n < 2:
        return 0.0
    return log_slope(values) / max(1.0, mean(values))


def cos_all(daily):
    n = len(daily)
    if n <= 0:
        return 0.0
    top = max(1.0, float(max(daily)))
    series = [float(v) / top for v in daily]
    return cosine(series, tail_curve(n))


def cos_live(daily):
    """Cosine over the days after the first non-zero day."""
    start = 0
    while start < len(daily) and daily[start] <= 0:
        start += 1
    if start >= len(daily):
        return 0.0
    series = [float(v) for v in daily[start + 1:]]
    if len(series) < 2:
        return 0.0
    top = max(1.0, max(series))
    scaled = [v / top for v in series]
    return cosine(scaled, tail_curve(len(scaled)))


def week_ratio(game):
    daily = game.get("daily_visits") or []
    if not daily:
        return 1.0
    return mean(daily[-3:]) / max(1.0, mean(daily[:3]))


def pick_count(games):
    """Stage 1: settled-game drift -> number of picks for this week."""
    ratios = []
    for game in games:
        if int(game.get("visits", 0)) >= SETTLED_VISITS and int(
            game.get("days_since_release", 0)
        ) >= SETTLED_DAYS:
            ratios.append(week_ratio(game))
    r = median(ratios) if ratios else 1.0
    if r < 0.85:
        return 0
    if r < 0.99:
        picks = 2
    elif r < 1.25:
        picks = 4
    else:
        picks = 10
    return max(2, picks)


def features(game, med_last):
    daily = [float(v) for v in (game.get("daily_visits") or [])]
    n = len(daily)
    if n == 0:
        daily = [0.0]
        n = 1
    last = daily[-1]
    avg = mean(daily)
    top = max(1.0, max(daily))
    visits = float(game.get("visits", 0))
    favorites = float(game.get("favorites", 0))
    session = float(game.get("avg_session_min", 0.0) or 0.0)
    release = int(game.get("days_since_release", 0))

    start = 0
    while start < n and daily[start] <= 0:
        start += 1
    active = (n - start) / 14.0

    tail3 = mean(daily[-3:])
    head3 = mean(daily[:3])
    before3 = mean(daily[-6:-3]) if n >= 6 else mean(daily[:-3] or [0.0])
    after = daily[-7:-3] or daily[:-3] or [0.0]

    ups = 0
    for i in range(1, n):
        if daily[i] > daily[i - 1]:
            ups += 1

    log5 = [math.log(v + 1.0) for v in daily[-5:]] if sum(daily[-5:]) > 0 else [0.0]

    return {
        "cos_all": cos_all(daily),
        "cos_live": cos_live(daily),
        "lvl": math.log1p(max(0.0, last)) / max(1e-9, math.log1p(max(0.0, med_last))),
        "g_life": tail3 / max(1.0, head3),
        "sess": session / 20.0,
        "tail": mean(daily[-4:]) / max(1.0, avg),
        "stay2": favorites / max(1.0, visits),
        "last_mean": last / max(1.0, avg),
        "last_max": last / top,
        "active": active,
        "young": 1.0 if release <= 30 else 0.0,
        "headroom": min(1.0, float(SETTLED_VISITS) / max(1.0, visits)),
        "r7": mean(daily[-7:]) / max(1.0, mean(daily[:7])),
        "accel": tail3 / max(1.0, mean(after)),
        "mono": ups / float(max(1, n - 1)),
        "lvl_abs": math.log1p(max(0.0, last)) / 20.0,
        "tot": math.log1p(max(0.0, visits)) / 11.0,
        "logslope5": log_slope(log5) if len(log5) >= 2 else 0.0,
    }


def percentiles(values):
    """Within-snapshot rank fraction; ties take the highest rank."""
    ordered = sorted(values)
    n = len(ordered)
    out = []
    for v in values:
        lo = 0
        hi = n
        while lo < hi:
            mid = (lo + hi) // 2
            if ordered[mid] <= v:
                lo = mid + 1
            else:
                hi = mid
        out.append(float(lo) / float(n))
    return out


def rank_snapshot(games):
    picks = pick_count(games)
    if picks <= 0:
        return []

    candidates = [g for g in games if int(g.get("visits", 0)) < SETTLED_VISITS]
    if not candidates:
        return []

    med_last = median([float((g.get("daily_visits") or [0])[-1]) for g in candidates])

    rows = []
    for game in candidates:
        rows.append(
            {
                "id": str(game.get("id", "")),
                "fav": int(game.get("favorites", 0)),
                "f": features(game, med_last),
            }
        )

    for key in WEIGHTS:
        column = [row["f"][key] for row in rows]
        for row, p in zip(rows, percentiles(column)):
            row["f"][key] = p

    pool = [row for row in rows if row["fav"] >= FAVORITES_FLOOR] or rows

    scored = []
    for row in pool:
        score = 0.0
        for key, weight in WEIGHTS.items():
            score += weight * row["f"][key]
        scored.append((-score, row["id"]))
    scored.sort()

    return [gid for _, gid in scored[: min(picks, MAX_PICKS)]]


def read_games(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data
    games = data.get("games")
    return games if isinstance(games, list) else []


def main(argv):
    if len(argv) < 3:
        return 2
    in_dir = argv[1]
    out_dir = argv[2]
    os.makedirs(out_dir, exist_ok=True)

    for name in sorted(os.listdir(in_dir)):
        if not name.endswith(".in"):
            continue
        base = name[:-3]
        try:
            ranked = rank_snapshot(read_games(os.path.join(in_dir, name)))
        except Exception:
            ranked = []
        payload = json.dumps({"ranked": ranked}, separators=(",", ":"), sort_keys=False)
        with open(os.path.join(out_dir, base + ".out"), "w", encoding="utf-8") as fh:
            fh.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
