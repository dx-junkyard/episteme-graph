"""撮ったカードを評価役の束に分ける。使い方: python3 batches.py <round> <束の大きさ> [キー…（省略時は全カード）]"""
import json, sys, random
rnd, size = sys.argv[1], int(sys.argv[2]); only = set(sys.argv[3:])
rep = json.load(open("out/shoot_report.json", encoding="utf-8"))
rows = [r for r in rep if r.get("info") and (not only or r["key"] in only)]
random.Random(int(rnd) * 7 + 1).shuffle(rows)   # 兄弟を同じ束に固めない
n = max(1, -(-len(rows) // size))
out = []
for i in range(n):
    part = rows[i::n]
    out.append({"batch": f"r{rnd}_b{i+1:02d}", "keys": [r["key"] for r in part],
                "files": ["shots/" + r["file"] for r in part]})
json.dump(out, open(f"out/batches_r{rnd}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(rows), "cards ->", n, "batches", [len(b["keys"]) for b in out])
