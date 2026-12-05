"""直した語彙での通しの読み直し（第 3 周）の集計。

使い方: python3 agg_v2.py <材料 all.json のあるフォルダ> <読み取り ra_*.json / rb_*.json のあるフォルダ>
"""
import collections as C
import glob
import json
import sys

MAT, RD = sys.argv[1], sys.argv[2]
mat = {p["pid"]: p for p in json.load(open(MAT + "/all.json"))}

OB = ["small_ratio", "unknown_part", "coupled_degrees", "observation_geometry", "too_costly", "finite_data",
      "no_closed_form", "tool_too_narrow", "too_many_options", "procedure_artifact", "validity_unknown", "other"]
CO = ["nothing", "detail", "determination", "scope", "assurance", "other"]
KS = ["K%d" % i for i in range(1, 25) if i != 18] + ["new"]


def load(pat):
    out = {}
    for f in sorted(glob.glob(RD + "/" + pat)):
        try:
            d = json.load(open(f))
        except Exception as e:  # noqa: BLE001
            print("BAD", f, e)
            continue
        for p in d["papers"]:
            out[p["pid"]] = p
    return out


def handles(r):
    return set((r.get("obstacle_handles") or []) + (r.get("concession_handles") or []) + (r.get("method_handles") or []))


def stats(rs, name):
    n = 0
    ob, co, st = C.Counter(), C.Counter(), C.Counter()
    oc, ko, kc = C.Counter(), C.Counter(), C.Counter()
    sure = badh = has_o = has_c = has_m = none_h = 0
    for pid, p in rs.items():
        hs = {x["h"] for x in mat[pid]["items"]}
        for r in p["readings"]:
            n += 1
            o, c, k = r.get("obstacle_kind"), r.get("concession_kind"), r.get("strategy")
            o = o if o in OB else "INVALID:" + str(o)
            c = c if c in CO else "INVALID:" + str(c)
            k = k if k in KS else "INVALID:" + str(k)
            ob[o] += 1; co[c] += 1; st[k] += 1; oc[(o, c)] += 1; ko[(k, o)] += 1; kc[(k, c)] += 1
            sure += bool(r.get("sure"))
            badh += sum(1 for h in handles(r) if h not in hs)
            has_o += bool(r.get("obstacle_handles")); has_c += bool(r.get("concession_handles")); has_m += bool(r.get("method_handles"))
            none_h += not handles(r)
    print("\n==", name, "papers", len(rs), "readings", n, "sure", sure, "bad_handles", badh,
          "| has obstacle/concession/method handle", has_o, has_c, has_m, "| no handle at all", none_h)
    print(" obstacle", sorted(ob.items(), key=lambda x: -x[1]))
    print(" concession", sorted(co.items(), key=lambda x: -x[1]))
    print(" strategy", sorted(st.items(), key=lambda x: -x[1]))
    print(" obstacle -> top concession")
    for o in OB:
        t = sum(v for (oo, _), v in oc.items() if oo == o)
        if t:
            c, v = max(((cc, v) for (oo, cc), v in oc.items() if oo == o), key=lambda x: x[1])
            print("   %-22s %3d  %-14s %3d%%" % (o, t, c, round(100 * v / t)))
    print(" strategy -> top concession / top obstacle")
    for k, t in sorted(st.items(), key=lambda x: -x[1]):
        c, cv = max(((cc, v) for (kk, cc), v in kc.items() if kk == k), key=lambda x: x[1])
        o, ov = max(((oo, v) for (kk, oo), v in ko.items() if kk == k), key=lambda x: x[1])
        print("   %-4s %3d | %-14s %2d/%-2d | %-22s %2d/%-2d" % (k, t, c, cv, t, o, ov, t))
    return n


ra, rb = load("ra_*.json"), load("rb_*.json")
print("missing ra", sorted(set(mat) - set(ra)), "missing rb", sorted(set(mat) - set(rb)))
stats(ra, "ra")
stats(rb, "rb")

# 一致: 持ち手の重なりで対にする（重なり 1 以上・最大のもの）
pairs = ao = ac = ak = aall = 0
js, jo, jc = [], [], []
conf_o, conf_k, conf_c = C.Counter(), C.Counter(), C.Counter()
unmatched_a = 0
for pid in sorted(set(ra) & set(rb)):
    a, b = ra[pid]["readings"], rb[pid]["readings"]
    for key, acc in (("strategy", js), ("obstacle_kind", jo), ("concession_kind", jc)):
        A = {r[key] for r in a if r[key] not in ("new", "other")}
        B = {r[key] for r in b if r[key] not in ("new", "other")}
        acc.append(len(A & B) / max(1, len(A | B)))
    for x in a:
        best, bo = None, 0
        for y in b:
            ov = len(handles(x) & handles(y))
            if ov > bo:
                bo, best = ov, y
        if best is None:
            unmatched_a += 1
            continue
        pairs += 1
        so, sc, sk = x["obstacle_kind"] == best["obstacle_kind"], x["concession_kind"] == best["concession_kind"], x["strategy"] == best["strategy"]
        ao += so; ac += sc; ak += sk; aall += so and sc and sk
        if not so: conf_o[tuple(sorted((x["obstacle_kind"], best["obstacle_kind"])))] += 1
        if not sk: conf_k[tuple(sorted((x["strategy"], best["strategy"])))] += 1
        if not sc: conf_c[tuple(sorted((x["concession_kind"], best["concession_kind"])))] += 1
print("\n== agreement: matched pairs", pairs, "(ra readings without a partner", unmatched_a, ")")
if pairs:
    print(" obstacle same %d (%d%%) concession same %d (%d%%) strategy same %d (%d%%) all three %d (%d%%)" % (
        ao, round(100 * ao / pairs), ac, round(100 * ac / pairs), ak, round(100 * ak / pairs), aall, round(100 * aall / pairs)))
    print(" per-paper jaccard: strategy %.2f obstacle %.2f concession %.2f" % (sum(js) / len(js), sum(jo) / len(jo), sum(jc) / len(jc)))
    print(" confusions obstacle", conf_o.most_common(10))
    print(" confusions strategy", conf_k.most_common(12))
    print(" confusions concession", conf_c.most_common(8))

# 順
for name, rs in (("ra", ra), ("rb", rb)):
    pos = C.defaultdict(list)
    for pid, p in rs.items():
        seq = [r["strategy"] for r in sorted(p["readings"], key=lambda r: r.get("order", 0))]
        for i, k in enumerate(seq):
            pos[k].append(i / max(1, len(seq) - 1))
    print("\n== order", name, sorted(((k, round(sum(v) / len(v), 2), len(v)) for k, v in pos.items() if len(v) >= 5), key=lambda x: x[1]))

json.dump({
    "obstacle_other": [(n, pid, r.get("obstacle_note")) for n, rs in (("ra", ra), ("rb", rb)) for pid, p in rs.items() for r in p["readings"] if r.get("obstacle_kind") not in OB[:-1]],
    "new_moves": [(n, pid, r.get("move")) for n, rs in (("ra", ra), ("rb", rb)) for pid, p in rs.items() for r in p["readings"] if r.get("strategy") not in KS[:-1]],
    "concession_other": [(n, pid, r.get("concession_note")) for n, rs in (("ra", ra), ("rb", rb)) for pid, p in rs.items() for r in p["readings"] if r.get("concession_kind") not in CO[:-1]],
}, open(RD + "/others_v2.json", "w"), ensure_ascii=False, indent=0)
