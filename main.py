import json, math, os, sys

CAP = 25000.0
MAXP = 5
# A real breakout collects favorites while it climbs, so a candidate with few
# favorites is a spike the visits cannot back up, however steep its curve.
FAV_MIN = 250.0
# Canonical breakout shape: the median daily curve of the practice breakouts,
# max-normalised. The near-exponential last four days is what separates a real
# breakout from a one-day spike -- the curve keeps climbing after the first big
# day, which a single spike does not.
CURVE = [0.058, 0.075, 0.081, 0.111, 0.135, 0.175, 0.180, 0.206,
         0.239, 0.322, 0.514, 0.645, 0.783, 1.000]
GATE = 2.0

def norm(dv):
    m = max(1.0, max(dv))
    return [x / m for x in dv]

def cosine(a, b):
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)

def resample(dv, k):
    # linear interpolation of an irregular-length series onto k points
    n = len(dv)
    if n == 0:
        return [0.0] * k
    if n == 1:
        return [dv[0]] * k
    out = []
    for i in range(k):
        t = i * (n - 1) / (k - 1)
        lo = int(t)
        hi = min(n - 1, lo + 1)
        out.append(dv[lo] + (dv[hi] - dv[lo]) * (t - lo))
    return out

def daily(g):
    dv = [float(x) for x in (g.get("daily_visits") or [])]
    return dv or [0.0]

def pick(snap):
    cand = []
    for g in snap.get("games") or []:
        v = g.get("visits")
        if v is None or float(v) >= CAP:
            continue
        dv = daily(g)
        n = len(dv)
        shape = cosine(norm(resample(dv, 14)), CURVE)
        # level: the last day is the single strongest raw separator of a
        # breakout (AUC 0.855 on the practice set), so it carries real weight
        # next to the shape term rather than acting as a tiebreak
        level = math.log1p(dv[-1] / 40.0) / 6.0
        s = 1.5 * shape + 0.5 * level
        cand.append((s, str(g["id"]), float(g.get("favorites") or 0)))
    if not cand:
        return []
    cand.sort(key=lambda t: (-t[0], t[1]))
    # drop candidates the visits cannot back up, then keep the top of what is
    # left: a curve that climbs without collecting favorites is a promotion
    # spike, not a launch, and naming it costs a slot a real pick needs
    keep = [c for c in cand if c[2] >= FAV_MIN]
    if not keep:
        return []
    return [i for _, i, _ in keep[:MAXP]]

def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "/input"
    dst = sys.argv[2] if len(sys.argv) > 2 else "/output"
    if not os.path.isdir(dst):
        os.makedirs(dst, exist_ok=True)
    for name in sorted(f for f in os.listdir(src) if f.endswith(".in")):
        with open(os.path.join(src, name), "r", encoding="utf-8-sig") as f:
            snap = json.load(f)
        with open(os.path.join(dst, name[:-3] + ".out"), "w", encoding="utf-8") as w:
            json.dump({"ranked": pick(snap)}, w)

if __name__ == "__main__":
    main()
