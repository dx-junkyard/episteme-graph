"""手法のカード（族 → 型 → 名前のある手法の 3 段と、説明の行き先の 1 枚）。

設計: ``docs/features/method_cards_design.md``（MC1〜MC11・§20 = Phase 1 の契約）。

- ``vocab``      型の語彙の正本（33 の型・語 → 型・カードのキー）
- ``schema``     カードの欄の形・字数の上限・出所ラベル・事実文
- ``resolve``    手順・族 → カードの参照（唯一の解決器・DB を読まない）
- ``store``      ``library_entries`` からカードを読む・§6.4 の材料を live 行から読む（SELECT のみ）
- ``projection`` カードの DTO・§6.4 の区画・一望

FastAPI / LLM を import しない。サブモジュールは個別に import する（このファイルは何も再エクスポートしない —
``core.theory_modules.builder`` が ``resolve`` を import するため、循環を作らない）。
"""
