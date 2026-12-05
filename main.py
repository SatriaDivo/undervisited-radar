#!/usr/bin/env python3
"""Undervisited Radar: rank eligible games (visits < 25000) most likely to
break 100,000 visits within 30 days of the snapshot.

Reads <input_dir>/<id>.in, writes <output_dir>/<id>.out = {"ranked": [id, ...]}.

Pure stdlib, deterministic, runs well under the 100 ms/snapshot budget.
"""
import sys
import os
import json
import math
from bisect import bisect_right

# Target growth curve the simulation's breakouts tend to trace (14 points).
CURVE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]

# Weights, fixed from practice.
WEIGHTS = {
    "cos_all": 4.90,
    "cos_live": 2.27,
    "lvl": 2.03,
    "g_life": 1.46,
    "sess": 0.15,
    "tail": 2.30,
    "stay2": 0.50,
    "active": 0.70,
    "young": 0.00,
    "r7": 1.38,
    "mono": 2.13,
    "lvl_abs": 1.46,
}

SETTLED_VISITS = 25000
ELIGIBLE_VISITS = 25000
FAVORITES_FLOOR = 60
MAX_PICKS = 10


def _mean(xs):
    if not xs:
        return 0.0
    return sum(xs) / float(len(xs))


def _median(xs):
    if not xs:
        return 0.0
    s = sorted(xs)
    n = len(s)
    m = n // 2
    if n % 2 == 1:
        return float(s[m])
    return (s[m - 1] + s[m]) / 2.0


def resample14(arr):
    """Linear-resample arr to exactly 14 points (endpoints preserved)."""
    m = len(arr)
    if m == 14:
        return [float(v) for v in arr]
    if m == 0:
        return [0.0] * 14
    if m == 1:
        return [float(arr[0])] * 14
    out = []
    last = m - 1
    for i in range(14):
        pos = i * last / 13.0
        lo = int(math.floor(pos))
        if lo >= last:
            out.append(float(arr[last]))
            continue
        hi = lo + 1
        frac = pos - lo
        out.append(arr[lo] * (1.0 - frac) + arr[hi] * frac)
    return out


def cosine(a, b):
    """Cosine similarity of two equal-length vectors; 0.0 if either is zero."""
    n = len(a)
    if n == 0 or n != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for i in range(n):
        x = a[i]
        y = b[i]
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def stage1_pick_count(games):
    """Week thermometer: settled-game decay ratio R -> number of picks."""
    ratios = []
    for g in games:
        visits = g.get("visits", 0)
        dsr = g.get("days_since_release", 0)
        if visits >= SETTLED_VISITS and dsr >= 45:
            daily = g.get("daily_visits") or []
            if len(daily) >= 3:
                first = _mean(daily[:3])
                last = _mean(daily[-3:])
                ratios.append(last / max(1.0, first))
    if ratios:
        R = _median(ratios)
    else:
        R = 1.0
    if R < 0.85:
        picks = 0
    elif R < 0.99:
        picks = 2
    elif R < 1.25:
        picks = 4
    else:
        picks = 10
    if picks > 0 and picks < 2:
        picks = 2
    return picks, R


def features(g, med_last):
    daily = g.get("daily_visits") or []
    n = len(daily)
    d14 = resample14(daily)

    # cos_all: shape vs target curve.
    cos_all = cosine(d14, CURVE)

    # cos_live: from the first day with any visits, to the end.
    start = 0
    while start < 14 and d14[start] <= 0:
        start += 1
    if start >= 14:
        cos_live = 0.0
    else:
        cos_live = cosine(d14[start:], CURVE[start:])

    # lvl: last-day level relative to the snapshot-wide median last day.
    last_raw = daily[-1] if daily else 0
    last_val = float(last_raw)
    lvl = math.log1p(last_val) / max(1e-9, math.log1p(med_last))

    # g_life: recent span vs early span.
    if n >= 3:
        g_life = _mean(daily[-3:]) / max(1.0, _mean(daily[:3]))
    else:
        g_life = 1.0

    sess = float(g.get("avg_session_min", 0.0)) / 20.0

    if n >= 1:
        tail = _mean(daily[-4:]) / max(1.0, _mean(daily))
    else:
        tail = 0.0

    visits = g.get("visits", 0)
    stay2 = float(g.get("favorites", 0)) / max(1.0, float(visits))

    if n > 0:
        lead = 0
        while lead < n and daily[lead] <= 0:
            lead += 1
        active = (n - lead) / 14.0
    else:
        active = 0.0

    young = 1.0 if g.get("days_since_release", 0) <= 30 else 0.0

    if n >= 7:
        r7 = _mean(daily[-7:]) / max(1.0, _mean(daily[:7]))
    elif n >= 2:
        r7 = _mean(daily[-min(7, n):]) / max(1.0, _mean(daily[:min(7, n)]))
    else:
        r7 = 1.0

    ups = 0
    pairs = 0
    for i in range(1, n):
        pairs += 1
        if daily[i] > daily[i - 1]:
            ups += 1
    mono = (ups / float(pairs)) if pairs > 0 else 0.0

    lvl_abs = math.log1p(last_val) / 20.0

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
        "r7": r7,
        "mono": mono,
        "lvl_abs": lvl_abs,
    }


def percentiles(values):
    """For each value, fraction of the list whose value is <= it."""
    n = len(values)
    if n == 0:
        return []
    ordered = sorted(values)
    out = []
    for v in values:
        c = bisect_right(ordered, v)
        out.append(c / float(n))
    return out


def rank_snapshot(snap):
    games = snap.get("games") or []
    pick_count, _R = stage1_pick_count(games)
    if pick_count <= 0:
        return []

    # Candidates: eligible games only (visits < 25000).
    candidates = [g for g in games if g.get("visits", 0) < ELIGIBLE_VISITS]
    if not candidates:
        return []

    # Snapshot-wide median of last-day visits over candidates.
    lasts = [float((g.get("daily_visits") or [0])[-1]) if (g.get("daily_visits") or [0]) else 0.0
             for g in candidates]
    med_last = _median(lasts)

    feat_rows = [features(g, med_last) for g in candidates]
    keys = list(WEIGHTS.keys())

    # Per-feature percentile within the candidate set.
    pct = {}
    for k in keys:
        col = [row[k] for row in feat_rows]
        pct[k] = percentiles(col)

    # Favorites floor.
    scored = []
    for i, g in enumerate(candidates):
        if g.get("favorites", 0) < FAVORITES_FLOOR:
            continue
        s = 0.0
        for k in keys:
            s += WEIGHTS[k] * pct[k][i]
        scored.append((s, str(g.get("id", ""))))

    # Sort by score descending, tie-break id ascending.
    scored.sort(key=lambda t: (-t[0], t[1]))

    picks = [gid for _s, gid in scored[:pick_count]]
    # Cap and de-duplicate defensively (ids are unique by contract).
    seen = set()
    out = []
    for gid in picks:
        if gid in seen:
            continue
        seen.add(gid)
        out.append(gid)
        if len(out) >= MAX_PICKS:
            break
    return out


def process(in_dir, out_dir):
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        return
    for name in names:
        if not name.endswith(".in"):
            continue
        base = name[:-3]
        in_path = os.path.join(in_dir, name)
        try:
            with open(in_path, "r", encoding="utf-8") as fh:
                snap = json.load(fh)
        except (OSError, ValueError):
            snap = {"games": []}
        ranked = rank_snapshot(snap)
        out_path = os.path.join(out_dir, base + ".out")
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"ranked": ranked}, fh)


def main(argv):
    if len(argv) < 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    in_dir = argv[1]
    out_dir = argv[2]
    os.makedirs(out_dir, exist_ok=True)
    process(in_dir, out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
