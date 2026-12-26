"""手法のカードの見本を組み立てる（検査 → 付加情報 → cards.json と見本ページ）。

使い方: backend/.venv/bin/python build.py <repo_root> [--strict]
入力: vocab.json（型の語彙と印）/ cards_src/*.json（カードの配列）/ uniq_full.json / eqs.jsonl / evid.jsonl / papers.json
出力: out/cards.json / out/gallery_container.html（撮影用）/ out/gallery_repo.html（リポジトリ用）/ out/problems.json
"""
import json, re, sys, glob, os, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "src"))
from core.theory_modules import schema as tm  # noqa: E402
from core.visual_explainer import schema as ve  # noqa: E402
from core.visual_explainer import catalog as ve_catalog  # noqa: E402
from core import display_projection as dp  # noqa: E402

LIMITS = {"one_line": 70, "contrast_line": 70, "keeps": 70, "loses": 70, "use_when": 110, "breaks_when": 110}
NAME_MAX = {"family": 12, "kind": 16, "named": 30}
EXAMPLE_LATEX_MAX = 260
LABELS = {"general_form": "一般の形", "siblings": "同じ系統の手法との違い", "keeps": "変わらないもの", "loses": "失われるもの",
          "use_when": "使う場面", "breaks_when": "効かなくなる条件", "example": "論文での使われ方", "requires": "先に知っておくこと", "glossary": "このカードの言葉"}
ORIGIN_LABELS = {"bundled": "同梱予定の原案（未確認）", "ai_draft": "AI の原案（未確認）", "teacher": "教員が確認"}

problems = []
bad_soft = []
def bad(key, msg): problems.append({"card": key, "problem": msg})

vocab = json.loads((HERE / "vocab.json").read_text(encoding="utf-8"))
# 下絵の契約の正本はサーバ側（§24 SK1）。見本フォルダに写しを置かない。
SKETCH_TYPES = {t["type"]: t for t in json.loads((REPO / "backend" / "core" / "method_cards" / "sketch_contract.json").read_text(encoding="utf-8"))["types"]}
kind_by_key = {k["key"]: k for k in vocab["kinds"]}
group_of, group_label = {}, {}
for g, label, fams in tm.ICON_GROUPS:
    group_label[g] = label
    for f in fams: group_of[f] = g
fam_keys = [f for f, _ in tm.ICON_FAMILIES]
arch_js = (REPO / "frontend/public/js/theory-architecture.js").read_text(encoding="utf-8")
styles = {m.group(1): {"color": m.group(2), "shape": m.group(3)}
          for m in re.finditer(r'(\w+):\s*\{\s*color:\s*"(#[0-9a-fA-F]+)",\s*shape:\s*"(\w+)"\s*\}', arch_js)}

uniq = {u["id"]: u for u in json.loads((HERE / "uniq_full.json").read_text(encoding="utf-8"))}
eqs = {}
for line in open(HERE / "eqs.jsonl", encoding="utf-8"):
    e = json.loads(line); eqs[(e["doc"], e["eid"])] = e
evid = {}
for line in open(HERE / "evid.jsonl", encoding="utf-8"):
    e = json.loads(line); evid[(e["doc"], e["eid"])] = e["text"] or ""
papers = json.loads((HERE / "papers.json").read_text(encoding="utf-8"))

def ws(s): return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()

CHECK = sys.argv[sys.argv.index("--check") + 1] if "--check" in sys.argv else None
KNOWN_KEYS = set()
if CHECK:
    for _p in glob.glob(str(HERE / "cards_src" / "*.json")):
        try: KNOWN_KEYS |= {str(_c.get("key")) for _c in json.loads(Path(_p).read_text(encoding="utf-8"))}
        except Exception: pass  # noqa: BLE001
cards = []
for path in ([CHECK] if CHECK else sorted(glob.glob(str(HERE / "cards_src" / "*.json")))):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        bad(os.path.basename(path), f"JSON として読めない: {exc}"); continue
    cards.extend(data if isinstance(data, list) else data.get("cards", []))

seen = set()
out = []
for c in cards:
    key = str(c.get("key") or "")
    if not key or key in seen: bad(key, "キーが空か重複"); continue
    seen.add(key)
    level = c.get("level"); fam = c.get("family")
    if level not in NAME_MAX: bad(key, f"level が不正: {level}"); continue
    if fam not in fam_keys: bad(key, f"family が語彙に無い: {fam}"); continue
    name = str(c.get("name") or "")
    if not name or len(name) > NAME_MAX[level]: bad(key, f"名前が空か長い（{len(name)} 字・上限 {NAME_MAX[level]}）")
    card = c.get("card") or {}
    for f, lim in LIMITS.items():
        v = str(card.get(f) or "")
        required = True
        if not v and required: bad(key, f"{f} が空")
        if len(v) > lim: bad(key, f"{f} が長い（{len(v)} 字・上限 {lim}）")
    texts = [name] + [str(card.get(f) or "") for f in LIMITS] + [str(x) for x in (c.get("requires") or [])]
    for t in texts:
        if dp.INTERNAL_ID_TOKEN_RE.search(t): bad(key, f"内部 ID の形の語がある: {t[:30]}")
        if re.search(r"\d+(\.\d+)?\s*[%％]", t): bad(key, f"一般の説明に数値の断定がある: {t[:30]}")
    gf = card.get("general_form")
    if gf is not None and not (isinstance(gf, dict) and (gf.get("before") or gf.get("after"))): bad(key, "general_form の形が不正")
    pic = card.get("picture")
    if pic:
        pt = str(pic.get("plate_type") or "")
        try:
            if not ve.is_picture_type(pt): raise ValueError(f"絵の型ではない: {pt}")
            if level != "named" and (pt in ve.COSMIC_PLATE_TYPES or pt in ve.PARTICLE_PLATE_TYPES):
                raise ValueError(f"対象を選ぶ絵の型は族・型のカードに使えない: {pt}")
            spec = ve.normalize_spec(pt, pic.get("spec"))
            ve.validate_spec(pt, spec)
            pic["spec"] = spec
        except Exception as exc:  # noqa: BLE001
            bad(key, f"絵の仕様が検査を通らない: {str(exc)[:300]}")
            card["picture"] = None
    sk = card.get("sketch")
    if sk:
        st = SKETCH_TYPES.get(str(sk.get("type") or ""))
        if not st: bad(key, f"下絵の型が契約に無い: {sk.get('type')}"); card["sketch"] = None
        else:
            labels = sk.get("labels") or {}
            for slot, val in labels.items():
                if slot not in st["slots"]: bad(key, f"下絵 {sk['type']} に無い欄: {slot}")
                vals = val if isinstance(val, list) else [val]
                for x in vals:
                    if isinstance(x, str) and len(x) > (40 if "$" in x else 18): bad(key, f"下絵の文字が長い（{slot}: {x[:20]}…）")
                    if isinstance(x, str) and dp.INTERNAL_ID_TOKEN_RE.search(x): bad(key, f"下絵に内部 ID の形の語: {x[:20]}")
            opt = sk.get("options") or {}
            for o, val in opt.items():
                if val not in (st.get("options") or {}).get(o, []): bad(key, f"下絵の選択肢が不正: {o}={val}")
            if card.get("picture"): bad(key, "下絵と絵の部品の両方がある（どちらか 1 つ）")
    gl = c.get("glossary") or []
    if not isinstance(gl, list) or len(gl) > 3: bad(key, "glossary は 3 つまでの配列")
    else:
        for g in gl:
            t, d = str((g or {}).get("term") or ""), str((g or {}).get("gloss") or "")
            if not t or not d: bad(key, "glossary の term / gloss が空")
            if len(t) > 14 or len(d) > 44: bad(key, f"glossary が長い（{t}）")
            if dp.INTERNAL_ID_TOKEN_RE.search(t + d): bad(key, "glossary に内部 ID の形の語")
    # 親と印
    if level == "family":
        c["parent"] = "group:" + group_of.get(fam, "other"); c["mark"] = None
    elif level == "kind":
        k = kind_by_key.get(key.split(":", 1)[1])
        if not k: bad(key, "型のキーが語彙に無い")
        else:
            c["mark"] = k.get("mark"); c["parent"] = "family:" + fam
            if k["label"] != name: bad(key, f"型の名前が語彙と違う（語彙: {k['label']}）")
    else:
        pk = str(c.get("parent") or "")
        if not pk.startswith(("kind:", "family:")): bad(key, "名前のある手法の親が型でも族でもない")
        k = kind_by_key.get(pk.split(":", 1)[1]) if pk.startswith("kind:") else None
        c["mark"] = (k or {}).get("mark")
    card["origin"] = card.get("origin") or ("bundled" if level in ("family", "kind") else "ai_draft")
    # 論文での例
    exs = []
    for ex in (c.get("examples") or [])[:1]:
        u = uniq.get(str(ex.get("item_id") or ""))
        if not u: bad(key, f"例の手順が見つからない: {ex.get('item_id')}"); continue
        title = next((p["title"] for p in papers.values() if p["doc"] == u["doc"]), "")
        def latex_of(ids):
            for e in ids or []:
                r = eqs.get((u["doc"], e))
                # 長い式はカードに収まらないので出さない（切って出すと壊れた式になる）。
                if r and r.get("latex") and len(r["latex"]) <= EXAMPLE_LATEX_MAX: return r["latex"]
            return ""
        quote = ws(ex.get("quote"))
        if quote:
            pool = [ws(evid.get((u["doc"], e), "")) for e in (u.get("ev") or [])]
            if not any(quote in t for t in pool):
                bad(key, "例の引用が逐語根拠に無い（引用を外した）"); quote = ""
        # 引用に TeX の命令が残るものは読めないので出さない（$…$ の中の式は描く）。
        if quote and re.search(r"\\[A-Za-z]+|[{}_^]", re.sub(r"\$[^$]*\$", "", quote)):
            bad_soft.append({"card": key, "note": "引用に TeX の命令が残るため外した"}); quote = ""
        # 入力の式は、作者が「この式からこの式へ」と確かめたときだけ出す（既定は出さない）。
        exs.append({"paper": title, "what": str(ex.get("what") or ""), "in_latex": latex_of(u.get("in")) if ex.get("show_input") is True and ex.get("input_checked") is True else "",
                    "out_latex": latex_of(u.get("out")) if ex.get("show_formula", True) else "", "quote": quote})
    c["examples"] = exs
    c["card"] = card
    out.append(c)

by_key = {c["key"]: c for c in out}
for c in out:
    fam = c["family"]; g = group_of.get(fam, "other")
    c["group"] = g; c["group_style"] = styles.get(g, styles.get("other"))
    fam_label = tm.icon_family_label(fam)
    if c["level"] == "family": c["path_label"] = group_label.get(g, "")
    elif c["level"] == "kind": c["path_label"] = f"{group_label.get(g, '')} › {fam_label}"
    else:
        pk = c.get("parent") or ""
        pname = by_key[pk]["name"] if pk in by_key and pk.startswith("kind:") else ""
        c["path_label"] = " › ".join(x for x in (group_label.get(g, ""), fam_label, pname) if x)
        if pk not in by_key and not CHECK: bad(c["key"], f"親のカードが無い: {pk}")
        if pk.startswith("kind:") and pk.split(":", 1)[1] not in kind_by_key: bad(c["key"], f"親の型が語彙に無い: {pk}")
        if pk.startswith("family:") and pk.split(":", 1)[1] not in fam_keys: bad(c["key"], f"親の族が語彙に無い: {pk}")
    c["origin_label"] = ORIGIN_LABELS.get(c["card"]["origin"], "")
    sibs = [o["key"] for o in out if o.get("parent") == c.get("parent") and o["level"] == c["level"]]
    if c["level"] == "named":
        # 名前のある手法は兄弟が多い。並べるのは「混同しやすい相手」（compare_with・3 つまで）だけにする。
        # compare_with の要素は キー か {"key": キー, "line": このカードとの違いの 1 文}。
        cw = [(x if isinstance(x, dict) else {"key": x}) for x in (c.get("compare_with") or [])]
        want, lines = [], {}
        for x in cw:
            k = str(x.get("key") or "")
            if k not in by_key and k not in KNOWN_KEYS: bad(c["key"], f"compare_with のカードが無い: {k}"); continue
            if k in by_key and k != c["key"] and by_key[k]["level"] in ("named", "kind") and len(want) < 3:
                want.append(k)
                ln = str(x.get("line") or "")
                if len(ln) > 70: bad(c["key"], f"compare_with の line が長い（{len(ln)} 字）")
                if ln: lines[k] = ln
        # 相手が指定されていなければ並べない（同じ親というだけの手法を並べても比較にならない）。
        sibs = ([c["key"]] + want) if want else []
        c["sibling_lines"] = lines
    c["sibling_keys"] = sibs

sections = []
for g, label, fams in tm.ICON_GROUPS:
    for f in fams:
        keys = [k for k in (["family:" + f] + [c["key"] for c in out if c["family"] == f and c["level"] == "kind"]
                            + [c["key"] for c in out if c["family"] == f and c["level"] == "named"]) if k in by_key]
        if keys: sections.append({"title": f"{label} › {tm.icon_family_label(f)}", "keys": keys})

for c in out:
    it = c.get("intent") or {}
    if not (isinstance(it, dict) and it.get("must")): bad(c["key"], "intent.must が空（評価に使う要点が無い）")
if CHECK:
    print(f"checked={len(out)} problems={len(problems)}")
    for p in problems: print(" -", p["card"], ":", p["problem"])
    sys.exit(1 if problems else 0)
cat = ve_catalog.build_catalog()
intents = {c["key"]: c.pop("intent", None) for c in out}
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out" / "intents.json").write_text(json.dumps(intents, ensure_ascii=False, indent=1), encoding="utf-8")
data = {"cards": out, "sections": sections, "labels": LABELS, "schematic_notice": cat.get("schematic_notice", ""),
        "lead": "取り込み済みの論文の式の手順から起こした手法のカードの見本です。どのカードも AI が書いた原案で、人の専門家による確認はまだです（教師役・学生役の AI による読み合わせは済み）。"}
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out" / "cards.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
(HERE / "out" / "soft_notes.json").write_text(json.dumps(bad_soft, ensure_ascii=False, indent=1), encoding="utf-8")
(HERE / "out" / "problems.json").write_text(json.dumps(problems, ensure_ascii=False, indent=1), encoding="utf-8")
tpl = (HERE / "gallery_template.html").read_text(encoding="utf-8")
def fill(mapping):
    s = tpl
    for k, v in mapping.items(): s = s.replace(k, v)
    return s.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
container = {"__KATEX_CSS__": "file:///app/stage/katex/katex.min.css", "__KATEX_JS__": "file:///app/stage/katex/katex.min.js",
             "__PLATES_CSS__": "file:///fe/css/paper-plates.css", "__MACROS_JS__": "file:///fe/js/math-macros.js",
             "__PLATES_JS__": "file:///fe/js/paper-plates.js", "__PLATES_CHART_JS__": "file:///fe/js/paper-plates-chart.js",
             "__PLATES_SPACE_JS__": "file:///fe/js/paper-plates-space.js", "__PLATES_MATTER_JS__": "file:///fe/js/paper-plates-matter.js",
             "__ARCH_JS__": "file:///fe/js/theory-architecture.js", "__SKETCH_JS__": "file:///work/mc-sketch.js"}
(HERE / "out" / "gallery_container.html").write_text(fill(container), encoding="utf-8")
rel = "../../../../frontend/public"
repo = {"__KATEX_CSS__": "https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css", "__KATEX_JS__": "https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js",
        "__PLATES_CSS__": rel + "/css/paper-plates.css", "__MACROS_JS__": rel + "/js/math-macros.js", "__PLATES_JS__": rel + "/js/paper-plates.js",
        "__PLATES_CHART_JS__": rel + "/js/paper-plates-chart.js", "__PLATES_SPACE_JS__": rel + "/js/paper-plates-space.js",
        "__PLATES_MATTER_JS__": rel + "/js/paper-plates-matter.js", "__ARCH_JS__": rel + "/js/theory-architecture.js", "__SKETCH_JS__": "mc-sketch.js"}
(HERE / "out" / "gallery_repo.html").write_text(fill(repo), encoding="utf-8")
print(f"cards={len(out)} problems={len(problems)}")
for p in problems[:40]: print(" -", p["card"], ":", p["problem"])
if "--strict" in sys.argv and problems: sys.exit(1)
