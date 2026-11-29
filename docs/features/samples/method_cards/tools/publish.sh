#!/bin/sh
# 見本をリポジトリへ写す（作業フォルダで実行）。
set -e
REPO=/Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph
DST=$REPO/docs/features/samples/method_cards
$REPO/backend/.venv/bin/python build.py $REPO | tail -1
mkdir -p $DST/cards_src
cp cards_src/*.json $DST/cards_src/
cp vocab.json sketch_contract.json mc-sketch.js $DST/
cp out/gallery_repo.html $DST/gallery.html
python3 - <<'PY'
import json
d=json.load(open('out/cards.json')); it=json.load(open('out/intents.json'))
for c in d['cards']: c['intent']=it.get(c['key'])
json.dump(d, open('/Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph/docs/features/samples/method_cards/cards.json','w'), ensure_ascii=False, indent=1)
print('published', len(d['cards']))
PY
