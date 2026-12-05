#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

CLI: main.py <input_dir> <output_dir>
Reads /input/<id>.in, writes /output/<id>.out as {"ranked": [...]}.
Stdlib only, deterministic, no randomness.
"""

import json
import math
import os
import sys

VISITS_CAP = 25000
FAV_FLOOR = 60
SETTLED_VISITS = 25000
SETTLED_AGE = 45
MAX_PICKS = 10
CURVE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]
CURVE_N = len(CURVE)
CURVE_MAG = math.sqrt(sum(float(c) * c for c in CURVE))

# Ablation weights validated on the LOO practice set (entry2 base + cos_all 4.896).
WEIGHTS = {
    "cos_all": 4.896,
    "cos_live": 2.271,
    "lvl": 2.030,
    "g_life": 1.456,
    "sess": 0.151,
    "tail": 2.301,
    "stay2": 1.716,
    "active": 0.705,
    "young": 0.245,
    "r7": 1.378,
    "accel": 0.454,
    "mono": 2.133,
    "lvl_abs": 1.460,
    "tot": 1.367,
}

FEATURES = ("cos_all", "cos_live", "lvl", "g_life", "sess", "tail", "stay2",
            "active", "young", "r7", "accel", "mono", "lvl_abs", "tot")


def mean(vals):
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def safe_div(numer, denom):
    return numer / denom if denom > 1e-9 else 0.0


def resample(series, n):
    """Linear resample of a non-empty series to n points."""
    m = len(series)
    if m == n:
        return list(series)
    if m == 1:
        return [series[0]] * n
    out = []
    for i in range(n):
        pos = i * (m - 1) / (n - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, m - 1)
        frac = pos - lo
        out.append(series[lo] * (1.0 - frac) + series[hi] * frac)
    return out


def cosine(a, b, mag_b):
    mag_a = math.sqrt(sum(float(x) * x for x in a))
    if mag_a <= 0.0 or mag_b <= 0.0:
        return 0.0
    dot = sum(float(x) * y for x, y in zip(a, b))
    return dot / (mag_a * mag_b)


def monotone_share(daily):
    if len(daily) < 2:
        return 0.0
    rising = sum(1 for i in range(1, len(daily)) if daily[i] > daily[i - 1])
    return rising / (len(daily) - 1)


def settled_thermometer(games):
    """Fraction of settled games (visits>=25000, age>=45) whose
    mean(last3)/max(1,mean(first3)) sits under each drift threshold."""
    ratios = []
    for g in games:
        if g["visits"] < SETTLED_VISITS or g["days_since_release"] < SETTLED_AGE:
            continue
        dv = g["daily_visits"]
        ratios.append(mean(dv[-3:]) / max(1.0, mean(dv[:3])))
    if not ratios:
        return 0.0, 0.0, 0.0
    n = len(ratios)
    below = lambda t: sum(1 for r in ratios if r < t) / n
    return below(0.85), below(0.99), below(1.25)


def picks_for_week(b85, b99, b125):
    """Settled thermometer -> number of picks.

    The three band fractions are monotone (b85 <= b99 <= b125); the 50th
    percentile of the settled drift ratio falls in the first band whose
    fraction reaches 0.5, and that band sets the pick count.
    """
    if b85 >= 0.5:
        return 0
    if b99 >= 0.5:
        return 2
    if b125 >= 0.5:
        return 4
    return 10


def score_case(snapshot):
    games = snapshot.get("games", [])
    b85, b99, b125 = settled_thermometer(games)
    n_picks = picks_for_week(b85, b99, b125)
    if n_picks == 0:
        return []

    candidates = []
    for g in games:
        if g["visits"] >= VISITS_CAP:
            continue
        daily = list(g.get("daily_visits") or [])
        if len(daily) < 14:
            daily = [0] * (14 - len(daily)) + daily
        last = daily[-1] if daily else 0
        first3 = daily[:3]
        last3 = daily[-3:]
        last4 = daily[-4:]
        last7 = daily[-7:]
        first7 = daily[:7]
        after3 = daily[3:]

        g_life = mean(last3) / max(1.0, mean(first3))
        r7 = mean(last7) / max(1.0, mean(first7))
        accel = mean(last3) / max(1.0, mean(after3))

        cos_all = cosine(resample(daily, CURVE_N), CURVE, CURVE_MAG)
        live_daily = [v for v in daily if v > 0]
        if live_daily:
            cos_live = cosine(resample(live_daily, CURVE_N), CURVE, CURVE_MAG)
        else:
            cos_live = 0.0

        visits = g["visits"]
        favs = g.get("favorites", 0) or 0
        feats = {
            "cos_all": cos_all,
            "cos_live": cos_live,
            "lvl": 0.0,
            "g_life": g_life,
            "sess": (g.get("avg_session_min", 0) or 0) / 20.0,
            "tail": mean(last4) / max(1.0, mean(daily)),
            "stay2": favs / max(1, visits),
            "active": (14 - sum(1 for v in daily if v == 0)) / 14.0,
            "young": 1.0 if g["days_since_release"] <= 30 else 0.0,
            "r7": r7,
            "accel": accel,
            "mono": monotone_share(daily),
            "lvl_abs": math.log1p(last) / 20.0,
            "tot": math.log1p(visits) / 11.0,
            "_last": last,
        }
        feats["id"] = g["id"]
        feats["favs"] = favs
        candidates.append(feats)

    if not candidates:
        return []

    median_last = sorted(c["_last"] for c in candidates)
    n = len(candidates)
    mid = n // 2
    median_last = median_last[mid] if n % 2 else (median_last[mid - 1] + median_last[mid]) / 2.0
    for c in candidates:
        c["lvl"] = math.log1p(c["_last"]) / max(1e-9, math.log1p(median_last))

    # Percentile of every feature among all candidates (count(values <= v) / n).
    for f in FEATURES:
        vals = sorted(c[f] for c in candidates)
        for c in candidates:
            v = c[f]
            c[f + "_pct"] = sum(1 for x in vals if x <= v) / n

    ranked = []
    for c in candidates:
        if c["favs"] < FAV_FLOOR:
            continue
        score = sum(WEIGHTS[f] * c[f + "_pct"] for f in FEATURES)
        ranked.append((-score, c["id"]))

    ranked.sort()
    return [gid for _, gid in ranked[:n_picks]]


def main(argv):
    if len(argv) < 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    in_dir, out_dir = argv[1], argv[2]
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        if not name.endswith(".in"):
            continue
        cid = name[:-3]
        with open(os.path.join(in_dir, name), "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        picks = score_case(snapshot)
        with open(os.path.join(out_dir, cid + ".out"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": picks}, separators=(",", ":")))
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
