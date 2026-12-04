#!/usr/bin/env python3
"""Undervisited Radar engine.

Reads every <id>.in snapshot in an input directory and writes <id>.out holding
{"ranked": [...]}: eligible games judged likeliest to pass 100,000 visits in the
30 days after the snapshot, strongest first.

Stage 1 is a weekly thermometer over settled games: their median
last-three-days-to-first-three-days ratio says whether the whole week is dying,
flat or booming, which sets how many picks are worth spending. Stage 2 scores
every candidate on nine shape and staying-power features, converts each feature
to a percentile inside the snapshot so weeks are comparable, and ranks by the
weighted sum.

Only visits are used to decide eligibility; favorites gate out games too thin to
be worth a slot. Ties break on id so two runs are byte identical.
"""

import json
import math
import os
import sys

VISIT_FLOOR = 25000
SETTLE_DAYS = 45
FAV_FLOOR = 60
MAX_PICKS = 10
TARGET = 100000
HORIZON = 30

# canonical launch curve: a hit climbs hard for two weeks, then plateaus
CURVE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]

# weights fitted on the twelve public practice snapshots, then validated by
# leave-one-week-out tuning (every week still scored >= 0.4 held out)
WEIGHTS = (
    ("cos_all", 2.35),
    ("cos_live", 3.10),
    ("lvl", 2.03),
    ("g_life", 1.30),
    ("s6", 1.15),
    ("sess", 0.70),
    ("tail", 0.65),
    ("r3", 0.50),
    ("stay2", 0.50),
    ("stay1", 0.00),
)


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def median(xs):
    if not xs:
        return 1.0
    s = sorted(xs)
    n = len(s)
    half = n // 2
    if n % 2:
        return float(s[half])
    return (s[half - 1] + s[half]) / 2.0


def slope(xs):
    """Least-squares slope over x = 0..n-1."""
    n = len(xs)
    if n < 2:
        return 0.0
    mx = (n - 1) / 2.0
    my = mean(xs)
    num = 0.0
    den = 0.0
    for i, y in enumerate(xs):
        dx = i - mx
        num += dx * (y - my)
        den += dx * dx
    if den == 0.0:
        return 0.0
    return num / den


def resample(xs, n=14):
    """Stretch or squeeze a series onto n evenly spaced points."""
    m = len(xs)
    if m == n:
        return [float(v) for v in xs]
    if m == 0:
        return [0.0] * n
    if m == 1:
        return [float(xs[0])] * n
    span = m - 1
    out = []
    for i in range(n):
        pos = i * span / float(n - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, span)
        frac = pos - lo
        out.append(xs[lo] * (1.0 - frac) + xs[hi] * frac)
    return out


def cosine(a, b):
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def shaped(src):
    """Resample to 14 points and scale to a unit peak so shape alone is compared."""
    pts = resample(src, 14)
    peak = max(pts) if pts else 0.0
    if peak <= 0.0:
        return [0.0] * 14
    return [v / peak for v in pts]


def series(game):
    out = []
    for v in game.get("daily_visits") or []:
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = 0.0
        out.append(f if f > 0.0 else 0.0)
    return out


def rel_slope(window):
    """Slope divided by the window's own mean: size-independent momentum."""
    if len(window) < 2:
        return 0.0
    mu = mean(window)
    if mu <= 0.0:
        return 0.0
    return slope(window) / mu


def pick_count(games):
    """Weekly thermometer: settled games' median growth sets how many picks to spend."""
    ratios = []
    for g in games:
        if g.get("visits", 0) < VISIT_FLOOR:
            continue
        if g.get("days_since_release", 0) < SETTLE_DAYS:
            continue
        d = series(g)
        if len(d) < 3:
            continue
        ratios.append(mean(d[-3:]) / max(1.0, mean(d[:3])))
    if not ratios:
        return 4
    r = median(ratios)
    if r < 0.85:
        return 0
    if r < 0.99:
        return 2
    if r < 1.25:
        return 4
    return MAX_PICKS


def spend(picks):
    """Never spend fewer than two picks on a live week: the drift band reads a
    quiet market as 'nothing is coming', but a real launch still shows in the
    ranking, and two names cost little when the week is empty."""
    if picks <= 0:
        return 0
    return max(2, picks)


def features(game):
    """Shape, momentum and staying power for one candidate."""
    d = series(game)
    n = len(d)

    first_live = n
    for i, v in enumerate(d):
        if v > 0.0:
            first_live = i
            break
    live = d[first_live:] if first_live < n else [0.0]
    live_len = len(live)

    last3 = mean(d[-3:])
    avg = mean(d)

    # life growth: newest three days against the first three live days, so a
    # three-day-old launch is not judged on its leading zeros
    if live_len >= 3:
        life_growth = last3 / max(1.0, mean(live[:3]))
        if life_growth > 14.0:
            life_growth = 14.0
    else:
        life_growth = 0.0

    need = max(1.0, (TARGET - game.get("visits", 0)) / float(HORIZON))

    fav = float(game.get("favorites", 0) or 0)
    visits = max(1, int(game.get("visits", 0) or 1))
    days = max(1, int(game.get("days_since_release", 1) or 1))

    return {
        "cos_all": cosine(shaped(d), CURVE),
        "cos_live": cosine(shaped(live), CURVE),
        "lvl": math.log1p(last3),
        "g_life": life_growth,
        "s6": rel_slope(d[-6:]),
        "sess": float(game.get("avg_session_min", 0) or 0) / 20.0,
        "tail": mean(d[-4:]) / avg if avg > 0.0 else 0.0,
        "r3": math.log(max(1e-9, last3 / need)),
        "stay2": fav / float(visits),
        "stay1": fav / float(days),
    }


def percentiles(values):
    """Percentile of each value inside the snapshot; ties share the top rank."""
    n = len(values)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: (values[i], i))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        rank = (j + 1) / float(n)
        for k in range(i, j + 1):
            ranks[order[k]] = rank
        i = j + 1
    return ranks


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    picks = spend(pick_count(games))
    if picks <= 0:
        return []

    cands = [g for g in games if g.get("visits", 0) < VISIT_FLOOR]
    if not cands:
        return []

    feats = [features(g) for g in cands]
    cols = {}
    for key, _w in WEIGHTS:
        cols[key] = percentiles([f[key] for f in feats])

    scored = []
    for idx, g in enumerate(cands):
        if float(g.get("favorites", 0) or 0) < FAV_FLOOR:
            continue
        total = 0.0
        for key, w in WEIGHTS:
            total += w * cols[key][idx]
        scored.append((total, str(g.get("id", ""))))

    scored.sort(key=lambda t: (-t[0], t[1]))
    return [gid for _s, gid in scored[:picks]]


def main(argv):
    if len(argv) < 3:
        return 2
    in_dir, out_dir = argv[1], argv[2]
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(n for n in os.listdir(in_dir) if n.endswith(".in")):
        with open(os.path.join(in_dir, name), "r", encoding="utf-8-sig") as fh:
            snapshot = json.load(fh)
        ranked = rank_snapshot(snapshot)
        with open(os.path.join(out_dir, name[:-3] + ".out"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": ranked}, separators=(",", ":")))
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
