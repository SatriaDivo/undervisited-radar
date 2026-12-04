#!/usr/bin/env python3
"""Undervisited Radar: rank games under 25k visits likeliest to pass 100k in 30 days.

Reads <indir>/<id>.in, writes <outdir>/<id>.out = {"ranked": [id, ...]}.
Python 3 stdlib only, deterministic.
"""
import json
import math
import os
import sys

TEMPLATE = [47, 56, 66, 86, 110, 144, 146, 168, 194, 266, 406, 532, 640, 829]
WINDOW = 14
ELIGIBLE_VISITS = 25000
SETTLED_DAYS = 45
MIN_FAVORITES = 60

WEIGHTS = [
    ("cos_all", 4.90),
    ("cos_live", 1.0479),
    ("lvl", 2.5256),
    ("g_life", 0.8997),
    ("sess", 0.5504),
    ("tail", 1.6268),
    ("stay2", 0.3846),
    ("active", 0.7398),
    ("young", 0.1276),
    ("r7", 0.2011),
    ("mono", 0.6662),
    ("lvl_abs", 1.8691),
]


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _resample(series, n=WINDOW):
    """Linear resample of series to length n."""
    m = len(series)
    if m == n:
        return [float(x) for x in series]
    if m == 0:
        return [0.0] * n
    if m == 1:
        return [float(series[0])] * n
    out = []
    step = (m - 1) / (n - 1)
    for i in range(n):
        pos = i * step
        lo = int(math.floor(pos))
        hi = min(lo + 1, m - 1)
        frac = pos - lo
        out.append(float(series[lo]) * (1.0 - frac) + float(series[hi]) * frac)
    return out


def _cosine(a, b):
    num = 0.0
    da = 0.0
    db = 0.0
    for x, y in zip(a, b):
        num += x * y
        da += x * x
        db += y * y
    if da <= 0.0 or db <= 0.0:
        return 0.0
    return num / math.sqrt(da * db)


def _norm_max(series):
    mx = max(series) if series else 0.0
    if mx <= 0:
        return [0.0] * len(series)
    return [float(x) / mx for x in series]


def _median(xs):
    if not xs:
        return 0.0
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    if n % 2:
        return float(s[mid])
    return (s[mid - 1] + s[mid]) / 2.0


def week_thermometer(games):
    """Stage 1: pick count from median 3-day growth ratio of settled games."""
    ratios = []
    for g in games:
        if g["visits"] < ELIGIBLE_VISITS:
            continue
        if g["days_since_release"] < SETTLED_DAYS:
            continue
        dv = g["daily_visits"]
        if not dv:
            continue
        head = _mean([float(x) for x in dv[:3]])
        tail = _mean([float(x) for x in dv[-3:]])
        ratios.append(tail / max(1.0, head))
    r = _median(ratios) if ratios else 1.0
    if r < 0.85:
        return 0
    if r < 0.99:
        return 2
    if r < 1.25:
        return 4
    return 10


def features(g, med_last):
    dv = [float(x) for x in g["daily_visits"]]
    n = len(dv) if dv else 1
    if not dv:
        dv = [0.0]

    series = _resample(dv, WINDOW)
    cos_all = _cosine(_norm_max(series), _norm_max([float(t) for t in TEMPLATE]))

    start = 0
    for i, v in enumerate(dv):
        if v > 0.0:
            start = i
            break
    live = dv[start:]
    tpl = TEMPLATE[len(TEMPLATE) - len(live):] if len(live) <= len(TEMPLATE) else TEMPLATE
    cos_live = _cosine(_norm_max(live), _norm_max([float(t) for t in tpl]))

    last = dv[-1]
    lvl = math.log1p(last) / max(1e-9, math.log1p(med_last))

    g_life = _mean(dv[-3:]) / max(1.0, _mean(dv[:3]))

    sess = float(g.get("avg_session_min", 0.0)) / 20.0

    tail = _mean(dv[-4:]) / max(1.0, _mean(dv))

    stay2 = float(g.get("favorites", 0)) / max(1.0, float(g["visits"]))

    leading = 0
    for v in dv:
        if v == 0.0:
            leading += 1
        else:
            break
    active = (n - leading) / float(WINDOW)

    young = 1.0 if g["days_since_release"] <= 30 else 0.0

    r7 = _mean(dv[-7:]) / max(1.0, _mean(dv[:7]))

    ups = 0
    pairs = 0
    for i in range(len(dv) - 1):
        pairs += 1
        if dv[i + 1] > dv[i]:
            ups += 1
    mono = (ups / pairs) if pairs else 0.0

    lvl_abs = math.log1p(last) / 20.0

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


def percentile_table(values):
    """For each index: fraction of candidates whose value is <= this value."""
    n = len(values)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: values[i])
    pct = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        # all equal values share the same fraction: count through the block end
        frac = (j + 1) / float(n)
        for k in range(i, j + 1):
            pct[order[k]] = frac
        i = j + 1
    return pct


def solve(snapshot):
    games = snapshot.get("games") or []
    picks = week_thermometer(games)
    if picks <= 0:
        return []

    cands = [g for g in games if g["visits"] < ELIGIBLE_VISITS]
    if not cands:
        return []

    lasts = [float(g["daily_visits"][-1]) if g["daily_visits"] else 0.0 for g in cands]
    med_last = _median(lasts)

    feats = [features(g, med_last) for g in cands]

    pct = {}
    for name, _w in WEIGHTS:
        pct[name] = percentile_table([f[name] for f in feats])

    scored = []
    for idx, g in enumerate(cands):
        if int(g.get("favorites", 0)) < MIN_FAVORITES:
            continue
        s = 0.0
        for name, w in WEIGHTS:
            s += w * pct[name][idx]
        scored.append((s, str(g["id"])))

    scored.sort(key=lambda t: (-t[0], t[1]))
    return [gid for _s, gid in scored[:picks]]


def main(argv):
    if len(argv) < 3:
        sys.stderr.write("usage: main.py <input_dir> <output_dir>\n")
        return 2
    indir, outdir = argv[1], argv[2]
    os.makedirs(outdir, exist_ok=True)
    for fn in sorted(os.listdir(indir)):
        if not fn.endswith(".in"):
            continue
        base = fn[:-3]
        try:
            with open(os.path.join(indir, fn), "r", encoding="utf-8") as fh:
                snapshot = json.load(fh)
            ranked = solve(snapshot)
        except Exception as exc:  # keep other cases alive
            sys.stderr.write("%s: %s\n" % (fn, exc))
            ranked = []
        out_path = os.path.join(outdir, base + ".out")
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"ranked": ranked}, fh, separators=(",", ":"))
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
