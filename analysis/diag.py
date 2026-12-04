import json, math, os

REF = "/home/ubuntu/work/radar/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4-kit/examples/reference"
CAP = 25000.0
CURVE = [0.058, 0.075, 0.081, 0.111, 0.135, 0.175, 0.180, 0.206,
         0.239, 0.322, 0.514, 0.645, 0.783, 1.000]

def norm(dv):
    m = max(1.0, max(dv))
    return [x / m for x in dv]

def cosine(a, b):
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)

def resample(dv, k):
    n = len(dv)
    if n == 0: return [0.0] * k
    if n == 1: return [dv[0]] * k
    out = []
    for i in range(k):
        t = i * (n - 1) / (k - 1)
        lo = int(t); hi = min(n - 1, lo + 1)
        out.append(dv[lo] + (dv[hi] - dv[lo]) * (t - lo))
    return out

def daily(g):
    dv = [float(x) for x in (g.get("daily_visits") or [])]
    return dv or [0.0]

def score(picks, T):
    if not picks:
        return 1.0 if not T else 0.0
    gain = 0.0
    for i, p in enumerate(picks):
        if p in T: gain += 1.0 / math.log2(i + 2)
    ideal = 0.0
    n = max(len(picks), min(len(T), 10))
    for i in range(n): ideal += 1.0 / math.log2(i + 2)
    return gain / ideal if ideal else 0.0

rows = []
percase = []
for name in sorted(f for f in os.listdir(REF) if f.endswith(".in")):
    base = name[:-3]
    s = json.load(open(os.path.join(REF, name), encoding="utf-8-sig"))
    e = json.load(open(os.path.join(REF, base + ".out"), encoding="utf-8-sig"))
    T = set(e.get("breakouts") if isinstance(e.get("breakouts"), list) else (e.get("ranked") or []))
    bar = e.get("pass_at", 1)

    cands = []
    for g in s.get("games") or []:
        v = g.get("visits")
        if v is None or float(v) >= CAP: continue
        dv = daily(g)
        sh = cosine(norm(resample(dv, 14)), CURVE)
        lv = math.log1p(dv[-1] / 40.0) / 6.0
        fav = float(g.get("favorites") or 0)
        cands.append(dict(id=str(g["id"]), sh=sh, lv=lv, s=1.5*sh+0.5*lv, fav=fav,
                          last=dv[-1], n=len(dv), dv=dv, isT=str(g["id"]) in T))
    # full-info ranking for diagnostics only
    cands_sorted = sorted(cands, key=lambda c: (-c["s"], c["id"]))
    best = cands_sorted[:10]
    # what does T look like
    tin = [c for c in cands if c["isT"]]
    percase.append(dict(base=base, T=len(T), bar=bar, ncand=len(cands),
                        Tsh=[round(c["sh"],3) for c in tin],
                        Tfav=[int(c["fav"]) for c in tin],
                        Bsh=[round(c["sh"],3) for c in best],
                        Bs=[round(c["s"],3) for c in best],
                        Bfav=[int(c["fav"]) for c in best],
                        BisT=[c["isT"] for c in best],
                        maxsh=round(max((c["sh"] for c in cands), default=0),3)))
    for c in best:
        rows.append((base, c["id"], round(c["sh"],4), round(c["s"],4), int(c["fav"]), int(c["last"]), c["n"], int(c["isT"])))

with open("/home/ubuntu/work/radar/an/diag.txt", "w") as w:
    for p in percase:
        w.write(json.dumps(p) + "\n")
with open("/home/ubuntu/work/radar/an/top.csv", "w") as w:
    w.write("case,id,shape,score,fav,last,n,isT\n")
    for r in rows: w.write(",".join(map(str, r)) + "\n")

# current engine score per case
import subprocess
eng = []
for name in sorted(f for f in os.listdir(REF) if f.endswith(".in")):
    base = name[:-3]
    s = json.load(open(os.path.join(REF, name), encoding="utf-8-sig"))
    e = json.load(open(os.path.join(REF, base + ".out"), encoding="utf-8-sig"))
    T = set(e.get("breakouts") if isinstance(e.get("breakouts"), list) else (e.get("ranked") or []))
    bar = e.get("pass_at", 1)
    # inline engine
    cand = []
    for g in s.get("games") or []:
        v = g.get("visits")
        if v is None or float(v) >= CAP: continue
        dv = daily(g); n=len(dv)
        sh = cosine(norm(resample(dv,14)), CURVE)
        lv = math.log1p(dv[-1]/40.0)/6.0
        cand.append((1.5*sh+0.5*lv, str(g["id"]), float(g.get("favorites") or 0)))
    cand.sort(key=lambda t:(-t[0], t[1]))
    keep = [c for c in cand if c[2] >= 250.0]
    picks = [i for _,i,_ in keep[:5]]
    sc = score(picks, T)
    eng.append((base, len(picks), round(sc,4), bar, sc >= bar - 1e-9))
print("CASE  picks  score  bar  pass")
for r in eng:
    print("%-5s %5d  %6.3f  %4s  %s" % r)
print("TOTAL %.1f/100" % sum(8 if r[4] else 0 for r in eng))
