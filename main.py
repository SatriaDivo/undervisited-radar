#!/usr/bin/env python3
import bisect
import json
import math
import os
import sys

SETTLED_VISITS = 25000
SETTLED_DAYS = 45
MAX_PICKS = 10
FAVORITES_FLOOR = 60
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


def mean(xs):
    return 0.0 if not xs else sum(xs) / len(xs)


def median(xs):
    if not xs:
        return 0.0
    values = sorted(xs)
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2.0


def cosine(a, b):
    n = min(len(a), len(b))
    if n <= 0:
        return 0.0
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(x * x for x in a[:n]))
    nb = math.sqrt(sum(x * x for x in b[:n]))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def tail_curve(n):
    if n <= 0:
        return []
    if n >= 14:
        return CURVE[:]
    return CURVE[-n:]


def features(game, med_last):
    daily = [float(v) for v in (game.get("daily_visits") or [])]
    if not daily:
        daily = [0.0]
    n = len(daily)
    last = daily[-1]
    avg = mean(daily)
    top = max(1.0, max(daily))
    visits = float(game.get("visits", 0))
    favorites = float(game.get("favorites", 0))
    session = float(game.get("avg_session_min", 0))
    release = int(game.get("days_since_release", 0))
    start = next((i for i, value in enumerate(daily) if value > 0), n)
    active = (n - start) / 14.0
    tail3 = mean(daily[-3:])
    head3 = mean(daily[:3])
    after = daily[-7:-3] if n >= 7 else (daily[:-3] if n > 3 else [0.0])
    ups = sum(1 for i in range(1, n) if daily[i] > daily[i - 1])

    topv = max(1.0, max(daily))
    cos_all = cosine([v / topv for v in daily], tail_curve(n))
    if start >= n:
        cos_live = 0.0
    else:
        series = daily[start + 1:]
        if len(series) < 2:
            cos_live = 0.0
        else:
            top2 = max(1.0, max(series))
            cos_live = cosine([v / top2 for v in series], tail_curve(len(series)))

    return {
        "cos_all": cos_all,
        "cos_live": cos_live,
        "lvl": math.log1p(max(0.0, last)) / max(1e-9, math.log1p(max(0.0, med_last))),
        "g_life": tail3 / max(1.0, head3),
        "sess": session / 20.0,
        "tail": mean(daily[-4:]) / max(1.0, avg),
        "stay2": favorites / max(1.0, visits),
        "active": active,
        "young": 1.0 if release <= 30 else 0.0,
        "headroom": min(1.0, 25000.0 / max(1.0, visits)),
        "r7": mean(daily[-7:]) / max(1.0, mean(daily[:7])),
        "accel": tail3 / max(1.0, mean(after)),
        "mono": ups / float(max(1, n - 1)),
        "lvl_abs": math.log1p(max(0.0, last)) / 20.0,
        "tot": math.log1p(max(0.0, visits)) / 11.0,
    }


def week_ratio(game):
    daily = [float(v) for v in (game.get("daily_visits") or [])]
    if not daily:
        return 1.0
    return mean(daily[-3:]) / max(1.0, mean(daily[:3]))


def pick_count(games):
    ratios = [
        week_ratio(game)
        for game in games
        if float(game.get("visits", 0)) >= SETTLED_VISITS
        and int(game.get("days_since_release", 0)) >= SETTLED_DAYS
    ]
    ratio = median(ratios) if ratios else 1.0
    if ratio < 0.85:
        picks = 0
    elif ratio < 0.99:
        picks = 2
    elif ratio < 1.25:
        picks = 4
    else:
        picks = 10
    if 0 < picks < 2:
        picks = 2
    return picks


def rank_snapshot(games):
    picks = pick_count(games)
    if picks <= 0:
        return []
    candidates = [g for g in games if float(g.get("visits", 0)) < SETTLED_VISITS]
    if not candidates:
        return []
    med_last = median([
        float((g.get("daily_visits") or [0])[-1]) for g in candidates
    ])
    rows = [
        {
            "id": str(g.get("id", "")),
            "fav": int(g.get("favorites", 0)),
            "f": features(g, med_last),
        }
        for g in candidates
    ]
    percentiles = {}
    for key in WEIGHTS:
        column = sorted(row["f"][key] for row in rows)
        count = len(column)
        percentiles[key] = [bisect.bisect_right(column, row["f"][key]) / count for row in rows]
    pool = [i for i, row in enumerate(rows) if row["fav"] >= FAVORITES_FLOOR]
    if not pool:
        pool = list(range(len(rows)))
    scored = []
    for i in pool:
        score = sum(WEIGHTS[key] * percentiles[key][i] for key in WEIGHTS)
        scored.append((score, rows[i]["id"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [game_id for _, game_id in scored[:min(picks, MAX_PICKS)]]


def read_games(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data
    games = data.get("games") if isinstance(data, dict) else None
    return games if isinstance(games, list) else []


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: python3 main.py <input_dir> <output_dir>")
    input_dir, output_dir = sys.argv[1:]
    os.makedirs(output_dir, exist_ok=True)
    for name in sorted(os.listdir(input_dir)):
        if not name.endswith(".in"):
            continue
        base = name[:-3]
        try:
            ranked = rank_snapshot(read_games(os.path.join(input_dir, name)))
        except Exception:
            ranked = []
        with open(os.path.join(output_dir, base + ".out"), "w", encoding="utf-8") as handle:
            json.dump({"ranked": ranked}, handle, separators=(",", ":"))


if __name__ == "__main__":
    main()
