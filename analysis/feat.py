import json, math, statistics as st

D = json.load(open("/home/ubuntu/work/radar/an/data.json"))
CAP = 25000.0

def feats(r):
    dv = [float(x) for x in r["dv"]]
    n = len(dv)
    f = {}
    s = sum(dv) or 1.0
    f["n"] = n
    f["last"] = dv[-1]
    f["mean"] = s / n
    f["mx"] = max(dv) or 1.0
    f["last_mean"] = dv[-1] / (s / n) if s else 0
    f["last_max"] = dv[-1] / (max(dv) or 1)
    f["mean_max"] = (s / n) / (max(dv) or 1)
    # trend: linear slope of log1p over days, normalized
    xs = list(range(n))
    ys = [math.log1p(x) for x in dv]
    mx_ = sum(xs) / n; my = sum(ys) / n
    den = sum((x - mx_) ** 2 for x in xs) or 1
    f["slope"] = sum((x - mx_) * (y - my) for x, y in zip(xs, ys)) / den
    # recent growth
    k = min(3, n - 1)
    head = dv[:n - k]; tail = dv[n - k:]
    f["g3"] = (sum(tail) / k) / ((sum(head) / len(head)) or 1) if head else 0
    k2 = min(5, n - 1)
    h2 = dv[:n - k2]; t2 = dv[n - k2:]
    f["g5"] = (sum(t2) / k2) / ((sum(h2) / len(h2)) or 1) if h2 else 0
    f["last_over_prev5"] = dv[-1] / ((sum(dv[-6:-1]) / 5) or 1) if n > 5 else 0
    # max drawdown in last 5
    tail5 = dv[-5:]
    f["minratio5"] = min((tail5[i] / max(1.0, tail5[i - 1]) for i in range(1, len(tail5))), default=1)
    # steps non-decreasing fraction
    f["steps"] = sum(1 for i in range(1, min(6, n)) if dv[-i] >= 0.9 * dv[-i - 1]) / max(1, min(6, n) - 1)
    # spike: max day / median of rest
    if n > 2:
        rest = sorted(dv[:-1]); med = rest[len(rest) // 2] or 1
        f["spike"] = dv[-1] / med
    else: f["spike"] = 0
    f["cv"] = (st.pstdev(dv) / (s / n)) if s else 0
    f["zeros"] = sum(1 for x in dv if x <= 0)
    f["accel"] = (dv[-1] - dv[-2]) / (max(1.0, dv[-2])) if n > 1 else 0
    f["v"] = math.log1p(float(r["visits"])) if r["visits"] is not None else 0
    f["fav"] = math.log1p(float(r["favorites"] or 0))
    f["fav_ratio"] = (float(r["favorites"] or 0) / max(1.0, float(r["visits"] or 1)))
    f["asm"] = float(r["asm"] or 0)
    f["dsr"] = math.log1p(float(r["dsr"] or 0))
    f["new"] = 1.0 if (r["dsr"] or 999) <= 60 else 0.0
    f["v_per_day"] = (float(r["visits"] or 0) / max(1.0, float(r["dsr"] or 1) * min(s / n, 1e9)))
    return f

rows = [r for r in D if r["visits"] is not None and float(r["visits"]) < CAP]
print("candidates", len(rows), "pos", sum(1 for r in rows if r["T"]))
F = [feats(r) for r in rows]
keys = sorted(F[0])
y = [1 if r["T"] else 0 for r in rows]

def auc(vals, labels):
    pairs = sorted(zip(vals, labels))
    n1 = sum(labels); n0 = len(labels) - n1
    if n1 == 0 or n0 == 0: return 0.5
    rank = 0; s = 0.0; i = 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]: j += 1
        avg = (i + j + 1) / 2.0
        for k in range(i, j):
            if pairs[k][1] == 1: s += avg
        i = j
    return (s - n1 * (n1 + 1) / 2) / (n1 * n0)

res = []
for k in keys:
    vals = [f[k] for f in F]
    a = auc(vals, y)
    res.append((abs(a - 0.5), k, a))
res.sort(reverse=True)
print("\nfeature AUC (all cases pooled)")
for _, k, a in res[:20]:
    print("  %-14s %.3f" % (k, a))
