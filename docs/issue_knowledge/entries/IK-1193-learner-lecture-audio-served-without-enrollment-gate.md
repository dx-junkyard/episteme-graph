---
id: IK-1193
title: "学習者向けのレクチャー音声の配信がログイン済みであることしか確かめず、受講していないコースのキャッシュ済み音声を ID だけで取得できる"
status: open
recorded_at: 2026-11-13
resolved_at: null
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "受講している学習者にだけ、コースのレクチャー音声（キャッシュ済み）を配信する"
  layers: [lecture_player, auth_visibility]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 condition — backend/api/routes/lecture.py の generate_tts（POST /api/learning/lecture/courses/{course_id}/topics/{topic_id}/tts）は
    依存が _get_current_user だけで、course_id を受け取るのにコースへのアクセス（受講・所有・共有）を確かめず、
    _get_topic_audio_cache(course_id, …) / _get_audio_cache(chunk_id, …) をそのまま引いて返す。受講の条件が音声の配信の段に
    渡っていない。chunk の UUID を渡す経路も、その chunk がコースのソースに属するかを見ない。処理軸は none
    （キャッシュの引き方と 404 の方針は意図どおり。medium なのは「この 1 ルートに判定を足せば足りる」とも読めるため）。
    構造軸は none（受講の判定の正本 get_accessible_course_data は在る）。統制軸は none。
generalization:
  level: repo_pattern
  general_form: "生成は権限のある経路に限ったが、生成物の配信の段が利用者の範囲を確かめない"
pattern: condition-not-propagated
discovery:
  perspective: [inventory, trace_walk]
  note: >-
    論文の図解の音声配信を設計するために、既存の音声の生成・キャッシュ・配信の経路を棚卸しした。配信のルートを
    入口から返すまで読み、利用者の範囲を確かめる呼び出しが 1 つも無いことを確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決。推奨: generate_tts の冒頭で get_accessible_course_data を通し、chunk の経路は chunk の document が
    コースのソースに含まれることを問い合わせの内側で確かめる。満たさない場合は音声なしと同じ 404 にする。
    教員向けの試聴（GET /api/admin/chunks/{chunk_id}/lecture-audio）も教員であること以外を見ないので、同じ波で確かめる。
related: []
view_of: []
history: []
---

## 課題

症状: ログイン済みの利用者は、受講していないコースでも、course_id と topic_id（または chunk の UUID）が分かれば、
キャッシュ済みのレクチャー音声を取得できる。音声の中身は教材の読み上げ原稿で、非公開のコースの内容が漏れうる。

原因: 音声の生成は教員の明示操作に限ってあるが、配信のルートは「キャッシュが在るか」だけを見て返す。
レクチャーの並びを返すルートと違い、受講の判定を通らない。

## 発見の観点

新しい機能（論文の図解の音声解説）の設計のための棚卸し（inventory）で、配信のルートを端から端まで読んだ（trace_walk）。

## 解決の観点

未解決。配信の段に受講の条件を渡し、判定できないときは 404 に倒す。ID を知っているかどうかを範囲の代わりにしない。

## 一般化

キャッシュ・画像・音声など「作るのは重いので生成側を固く守った」派生物で、配信側の範囲の確認が抜ける。
確かめ方は、受講していない利用者で配信のルートを直接呼び、404 になることを見ること（単体テストでは見えない）。
辞書の型は `condition-not-propagated`。
