#!/usr/bin/env python3
"""Undervisited radar ranker.

Reads every <id>.in snapshot in the input directory (JSON: {"games": [...]})
and writes <id>.out holding {"ranked": [game_id, ...]} for the undervisited
games most likely to break out in the next 30 days.

Pure Python stdlib, deterministic, comfortably under 100 ms per snapshot.
"""

import json
import math
import os
import sys
from bisect import bisect_right

SETTLED_VISITS = 25000
SETTLED_DAYS = 45
MAX_PICKS = 10
FAVORITES_FLOOR = 60

CURVE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]

# Fitted weights. All 15 features now feed the percentile score; the three
# shape/scale features (headroom, accel, tot) were promoted out of [FASE2].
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
    "r7": 1.378,
    "mono": 2.133,
    "lvl_abs": 1.460,
    "headroom": 1.711,
    "accel": 0.454,
    "tot": 1.367,
}

# Features promoted from [FASE2] now participate in scoring; kept as a named
# tuple for documentation and so downstream tooling can recognise them.
FASE2_KEYS = ()


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def mean(xs):
    if not xs:
        return 0.0
    return sum(xs) / len(xs)


def median(xs):
    if not xs:
        return 0.0
    s = sorted(xs)
    n = len(s)
    if n % 2 == 1:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) / 2.0


def cosine(a, b):
    n = min(len(a), len(b))
    if n <= 0:
        return 0.0
    dot = 0.0
    aa = 0.0
    bb = 0.0
    for i in range(n):
        x = a[i]
        y = b[i]
        dot += x * y
        aa += x * x
        bb += y * y
    if aa == 0.0 and bb == 0.0:
        return 0.0
    denom = math.sqrt(aa) * math.sqrt(bb)
    if denom == 0.0:
        return 0.0
    return dot / denom


def tail_curve(n):
    if n <= 0:
        return []
    if n >= 14:
        return CURVE
    return CURVE[-n:]


# --------------------------------------------------------------------------- #
# features
# --------------------------------------------------------------------------- #
def daily_of(game):
    daily = [float(v) for v in (game.get("daily_visits") or [])]
    if not daily:
        daily = [0.0]
    return daily


def features(game, med_last):
    daily = daily_of(game)
    n = len(daily)
    last = daily[-1]
    avg = mean(daily)
    top = max(1.0, max(daily))
    visits = float(game.get("visits") or 0)
    favorites = float(game.get("favorites") or 0)
    session = float(game.get("avg_session_min") or 0)
    release = int(game.get("days_since_release") or 0)

    start = n
    for i, v in enumerate(daily):
        if v > 0:
            start = i
            break

    tail3 = mean(daily[-3:])
    head3 = mean(daily[:3])
    if n >= 7:
        after = daily[-7:-3]
    elif n > 3:
        after = daily[:-3]
    else:
        after = [0.0]

    ups = 0
    for i in range(1, n):
        if daily[i] > daily[i - 1]:
            ups += 1

    series = [v / top for v in daily]
    cos_all = cosine(series, tail_curve(n))

    live = daily[start + 1:]
    if len(live) < 2:
        cos_live = 0.0
    else:
        live_top = max(1.0, max(live))
        cos_live = cosine([v / live_top for v in live], tail_curve(len(live)))

    lvl = math.log1p(max(0.0, last)) / max(1e-9, math.log1p(max(0.0, med_last)))
    g_life = tail3 / max(1.0, head3)
    sess = session / 20.0
    tail = mean(daily[-4:]) / max(1.0, avg)
    stay2 = favorites / max(1.0, visits)
    active = (n - start) / 14.0
    young = 1.0 if release <= 30 else 0.0
    headroom = min(1.0, 25000.0 / max(1.0, visits))
    r7 = mean(daily[-7:]) / max(1.0, mean(daily[:7]))
    accel = tail3 / max(1.0, mean(after))
    mono = ups / float(max(1, n - 1))
    lvl_abs = math.log1p(max(0.0, last)) / 20.0
    tot = math.log1p(max(0.0, visits)) / 11.0

    return {
        "cos_all": cos_all,
        "cos_live": cos_live,
        "lvl": lvl,
        "g_life": g_life,
        "sess": sess,
        "tail": tail,
        "stay2": stay2,
        "active": active,
        "young": young,
        "headroom": headroom,
        "r7": r7,
        "accel": accel,
        "mono": mono,
        "lvl_abs": lvl_abs,
        "tot": tot,
    }


# --------------------------------------------------------------------------- #
# pick count
# --------------------------------------------------------------------------- #
def week_ratio(game):
    daily = [float(v) for v in (game.get("daily_visits") or [])]
    if not daily:
        return 1.0
    return mean(daily[-3:]) / max(1.0, mean(daily[:3]))


def pick_count(games):
    ratios = []
    for g in games:
        visits = float(g.get("visits") or 0)
        days = int(g.get("days_since_release") or 0)
        if visits >= SETTLED_VISITS and days >= SETTLED_DAYS:
            ratios.append(week_ratio(g))
    r = median(ratios) if ratios else 1.0
    if r < 0.85:
        picks = 0
    elif r < 0.99:
        picks = 2
    elif r < 1.25:
        picks = 4
    else:
        picks = 10
    if 0 < picks < 2:
        picks = 2
    return picks


# --------------------------------------------------------------------------- #
# ranking
# --------------------------------------------------------------------------- #
def percentile_map(values):
    s = sorted(values)
    n = len(s)
    out = []
    for v in values:
        out.append(bisect_right(s, v) / n)
    return out


def rank_snapshot(data):
    games = data if isinstance(data, list) else (data.get("games") or [])
    games = [g for g in games if isinstance(g, dict)]
    if not games:
        return []

    picks = pick_count(games)
    if picks <= 0:
        return []

    candidates = [g for g in games if float(g.get("visits") or 0) < SETTLED_VISITS]
    if not candidates:
        return []

    med_last = median([float((g.get("daily_visits") or [0])[-1]) for g in candidates])

    rows = []
    for g in candidates:
        rows.append({
            "id": str(g.get("id")),
            "fav": float(g.get("favorites") or 0),
            "f": features(g, med_last),
        })

    # Percentiles are computed over ALL candidates (visits < SETTLED_VISITS),
    # before the favourites floor is applied. The floor then only selects which
    # rows are eligible to be picked, keeping each row's original index so the
    # score still reads the percentile derived from the full candidate set.
    n_all = len(rows)
    pct = {}
    for key in WEIGHTS:
        pct[key] = percentile_map([r["f"][key] for r in rows])

    pool_idx = [i for i, r in enumerate(rows) if r["fav"] >= FAVORITES_FLOOR]
    if not pool_idx:
        pool_idx = list(range(n_all))

    scored = []
    for i in pool_idx:
        s = 0.0
        for key, w in WEIGHTS.items():
            s += w * pct[key][i]
        scored.append((-s, rows[i]["id"]))

    scored.sort()
    limit = min(picks, MAX_PICKS)
    return [gid for _, gid in scored[:limit]]


# --------------------------------------------------------------------------- #
# io
# --------------------------------------------------------------------------- #
def read_games(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return data
    games = data.get("games")
    if isinstance(games, list):
        return games
    return []


def main(argv):
    # Grader (make.fun) runs `python3 -P -s main.py` with NO argv and passes
    # the directories via env. Use env when present, fall back to argv only
    # for local manual runs.
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if not in_dir or not out_dir:
        if len(argv) < 3:
            sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
            return 2
        in_dir, out_dir = argv[1], argv[2]
    os.makedirs(out_dir, exist_ok=True)

    names = sorted(os.listdir(in_dir))
    for name in names:
        if not name.endswith(".in"):
            continue
        base = name[:-3]
        try:
            games = read_games(os.path.join(in_dir, name))
            try:
                ranked = rank_snapshot({"games": games})
            except Exception:
                ranked = []
            payload = json.dumps({"ranked": ranked}, separators=(",", ":"))
            with open(os.path.join(out_dir, base + ".out"), "w", encoding="utf-8") as fh:
                fh.write(payload)
        except Exception:
            # Per-file isolation: one bad snapshot never sinks the batch.
            try:
                with open(os.path.join(out_dir, base + ".out"), "w", encoding="utf-8") as fh:
                    fh.write('{"ranked":[]}')
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
