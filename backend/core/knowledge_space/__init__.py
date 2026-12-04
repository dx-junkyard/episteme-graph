"""知識の空間（Knowledge Space）— 読み取り専用の層。

設計: ``docs/features/knowledge_space_design.md``。いま立っている点の周りを、種類（分野・攻略の型・手法・
式の形・そのほかの部品・論文）をまたいで 1 つ先までたどる。書き込みをしない（KS1）。

- ``schema``  語彙・参照・定数の正本
- ``sources`` 読み取り（SELECT のみ・論文に触れる関数は ``allowed_document_ids`` 必須）
- ``builder`` 純関数: 材料 → 索引 → 近傍の DTO
- ``search``  決定論の検索（対話からも ``find_candidates`` を呼ぶ）

FastAPI / LLM を import しない。
"""
