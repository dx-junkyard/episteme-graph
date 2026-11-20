"""論文の図解（Paper Visual Explainer, PV層）。

設計: ``docs/features/paper_visual_explainer_design.md``（PV1〜PV10）。

FastAPI を import しない（core の規律）。モジュールと担当:

- ``schema.py``     : 語彙・上限・図の仕様のスキーマ（正本）
- ``store.py``      : 図の行の読み書き（``element_explanations`` への相乗り・状態遷移のみ）
- ``projection.py`` : 教員向け・学習者向けの DTO 投影（許可したキーだけで組む）
- ``material.py``   : 素材表の組み立て（非 LLM・持ち手 B/T/E/Y/M/S/C）
- ``prompt.py``     : 生成と照合のプロンプト
- ``validator.py``  : 機械検査 V1〜V9（図単位で落とす）
- ``verify.py``     : 独立照合（AI・候補）
- ``builder.py``    : 生成 + 照合 + 保存の唯一の入口（``build_and_store_plates``）
- ``audio.py``      : 図ごとの読み上げ音声の生成とキャッシュ（``document_plate_audio_cache``）
"""
