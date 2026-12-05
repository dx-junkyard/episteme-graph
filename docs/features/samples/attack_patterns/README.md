# 攻略の型のライブラリ — Phase 0 の実測の記録（2026-12-02）

設計書は [attack_pattern_library_design.md](../../attack_pattern_library_design.md)（結果は §18）。

- `papers.json` — 読んだ 31 本（持ち手 A01〜A31 と題）。
- `READER_BRIEF.md` — 第 1 周の読み手への指示（仮置きの語彙: 妨げ 6・手放すもの 4・攻略 16）。
- `CARD_BRIEF.md` — 手法のカード 93 枚に型を付ける読み手への指示。
- `ROUND2_BRIEF.md` — 直した語彙（妨げ 11・手放すもの 5・攻略 24）で、第 1 周に入らなかった分を付け直す指示。
- `readings/out_*.json` — 1 人目の読み取り（31 本・219 件）。`readings/out2_*.json` — 2 人目（16 本・105 件）。
- `readings/cards_out_*.json` — カードの型付け（2 人）。`readings/round2_*.json` — 付け直しの材料と結果（2 人）。
- `READER_BRIEF_V2.md` — 第 3 周（直した語彙で 31 本を通しで読み直す）の指示。`readings/v2/ra_*.json`・`rb_*.json` — その読み取り（独立の 2 組・211 件と 223 件）。`agg_v2.py` — その集計（結果は設計書 §18.8）。
- `cards/` — 攻略の型の原案カード 23 枚（`attack_cards_draft.json`・`table.json` = 型ごとに固定した妨げと手放すもの）と、書き手への指示（`WRITER_BRIEF.md`）、読み合わせの記録（`match_*.json` = 実例を当てる試験・`review_teacher.json`・`review_student.json`・`judge_out.json`。カードの番号は `card_labels.json` で型に戻す）。結果は設計書 §18.9。
- `extract.py` — 材料の取り出し（開発スタックの api-server の中で流す）。`agg.py` — 集計。

読み手・付け直し役はどれも AI（定額枠の代役）で、人の専門家は見ていない。論文の本文の抜き出し（材料）はここに置いていない。
