"""作業台（Workbench）— 利用者が自分の部品と枠を立て、コーパスにぶつけて鍛える場。

正本: ``docs/features/workbench_design.md``。FastAPI を import しない（開発ルール2）。
``workbench_`` の表を読み書きしてよいのはこのパッケージと ``api/routes/workbench.py`` だけ
（``tests/test_workbench_guardrails.py`` が全文走査で固定する）。
"""
