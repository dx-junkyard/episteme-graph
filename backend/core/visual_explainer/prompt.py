"""論文の図解 — 生成と照合のプロンプト（担当 B）。

設計: ``docs/features/paper_visual_explainer_design.md`` §6.3（生成の規則）・§7.3（独立照合）。

- 素材は ``json.dumps`` で隔離し ``core.text_hygiene.UNTRUSTED_SOURCE_NOTICE`` を添える（TB1 / TB2）。
- system ロール・temperature・max_tokens を使わない（呼び出し規約。messages は user だけ）。
- 規則は**定数**に分ける（テストが契約フレーズとして原文を固定する）。分野の語を書かない。
- 図の型ごとの仕様の形は ``schema.py`` のモデルから説明文を作る（二重に書かない）。
- 照合側には生成側の理由付けを渡さない（図の可視テキストと素材だけ）。
"""

from __future__ import annotations

import json
import typing
from typing import Any, Iterable, Mapping

from pydantic import BaseModel

from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
from core.visual_explainer import schema
from core.visual_explainer.material import prompt_table

# ---------------------------------------------------------------------------
# 生成の規則（§6.3。契約フレーズ — 文言を変えるときはテストも変える）
# ---------------------------------------------------------------------------

RULE_ONE_POINT = "1 枚に 1 つの論点だけを描いてください。図の題（title）は「図 2」のような名前ではなく、主張文にしてください。"
RULE_NO_WIDENING = "原文が一部について述べていることを、全体に広げないでください。"
RULE_KEEP_REMAINDER = "消える・含まない・左右されないと書くときは、残るものを同じ図に書いてください。"
RULE_ESTIMATE = "見積もりは見積もりと書いてください。素材の主張の種別（kind）が見積もりのものを、得られた結果として書かないでください。"
RULE_CONDITIONS = "数値を載せるときは、その数値が成り立つ条件を条件の欄（conditions）に書いてください。"
RULE_QUOTES = (
    "かぎ括弧「」は原文の逐語引用にだけ使ってください。素材の要約（B・T）の語をかぎ括弧で引かないでください。"
    "節の抜粋（excerpt）の「…」は文を省いた跡です。「…」をまたいで引用しないでください。"
)
RULE_NARRATION = (
    "読み上げ原稿（narration）は聞き手向けに書いてください。1 枚 4〜6 文で、1 文は短くしてください。"
    "記号は読みで書き、数式と記号列は言葉にしてください。LaTeX と markdown を書かないでください。"
)
RULE_AUDIENCE = (
    "聞き手は、その分野に初めてふれる学部生です。専門の語を知っている前提で話を進めないでください。"
)
RULE_PICTURE_TYPES = (
    "少なくとも {min_pictures} 枚は絵の型（下の「絵の型」の一覧）にしてください。"
    "文の箱の型（glance・premises・chain・lanes・comparison）は 1 本に {max_text_boxes} 枚までにしてください。"
    "限界（limits）とまとめ（summary）は絵と札（overlay）で描き、文の箱を使うのは、舞台の絵に札を付けられないときの限界の premises か、"
    "札付きのまとめが作れないときの glance、ほかの絵の型でどうしても描けない流れの chain のうち、どれか 1 枚だけです。問い（question）は絵の型で描いてください。"
    "量の大小・増減・重なり・消える／残るは、文ではなく絵の型の欄（幅・高さ・位置・向き・消える／残るなど）で表してください。"
)
RULE_TERM_PLATES = (
    "ことば（term）の図で扱う語は、結果（result）の図とまとめ（summary）の図に出る語を優先して 3 語まで選び、"
    "1 枚に 1 語だけを扱ってください。"
    "ことばの図は必ず絵の型にし、その語が何を表すかを一般的な説明（general_note）に 1〜2 文で書いてください。"
)
RULE_GENERAL_NOTE = (
    "一般的な説明（general_note）は、論文に書かれていない一般的な知識を補う欄です。「一般に、」で始め、"
    "教科書で通る定義だけを書いてください。数値・年代・人名・式を入れないでください。"
    "論文がその語を特別な意味で使うときは「ここでは〜を指す名前」と書いてください。"
    "論文が扱っていない動機や話題を足さないでください。論文の導入節が述べる動機は、論文が扱っている動機です。"
    "要らない図では空にしてください。"
    "舞台（stage）の図では、なぜそれを調べるのかの一般的な背景を書いてかまいません（数値・年代・人名・式は入れない）。"
    "読み上げでは、帯の文をそのまま繰り返さず、言い換えて 1 文にしてください。"
)
RULE_NARRATION_OPENING = "読み上げの最初の図の 1 文目では、何を測る話かを、具体的なものの名前で言ってください。"
RULE_MOTIVATION = (
    "舞台（stage）の図の原稿の最初の 1〜2 文では、この分野の人が知りたいことと、この論文がそれにどう効くかを言ってください。"
    "原稿と一般的な説明では、論文の技術的な困りごと（近似・補正・重み）で止めず、"
    "素材の導入・要旨の節に書かれている「より大きな問い」（〜の正体、〜という予言が正しいか、〜とのずれ、〜を観測できるようにする、など）を、"
    "その節の語で名指ししてください。原稿は「何を測る話か → その先にある大きな問い（分かると何が決まるのか） → この論文が解く困りごと → 解けると何に近づくか」の順に"
    "4 文以内で言ってください。導入にそうした問いが書かれていないときだけ、技術的な困りごとで止めてかまいません。"
    "計算機の中のデータで試したなど、結果を見る前に知るべき前提は、結果の図より前に言ってください。"
    "論文に書かれていない動機は足さないでください。"
)
RULE_UNEXPLAINED_WORDS = (
    "ことばの図に入らなかった専門語・略語・固有名は、原稿で初めて出る文で「〜とは…」と一言添えるか、"
    "平易な言い換えにしてください。画面の表記と読み上げの言い方を対応させてください。"
    "標本・計画・装置の固有名や略語を初めて言うときは、読みを一度添えたうえで、「どこで・何を・どれだけ見たものか」を 1 文で言ってください"
    "（読みだけで終える文、「この論文で使う〇〇です」だけで終える文は作らないでください）。"
    "固有名・略語の紹介は、その固有名が指すものの像（装置・空の範囲など）が画面にある図で行ってください。"
    "1 枚の図で新しく説明する語は 2 つまでにし、3 つ以上要るときは、ことばの図を分けるか、後の図で平易な言い換えを使ってください。"
    "1 文に出す新しい用語は 1 つまでにしてください。"
)
RULE_SPOKEN_SYMBOLS = "図に載せる記号は、同じ図の原稿で読みと意味を言うものだけにしてください。原稿で言わない記号は図に載せないでください。"
RULE_ONE_SCENE = (
    "scene は 1 本に 1 枚までにし、舞台を対象の像で描けないときだけ使ってください。手順を描きたいときは、chain ではなく、"
    "内容に合う絵の型（elimination・curve_window・model_knobs など）を選んでください。"
    "scene のアイコン（icon）は、各項目の内容に合う語を選んでください。同じアイコンを別の意味に使い回さないでください。"
)
RULE_OBJECT_IMAGE_FIRST = (
    "対象そのものの像が描ける型（空間・構造・粒子・装置の絵。下の「対象の像」の型）があるときは、"
    "山・帯・箱の模式図より先にそれを選んでください。"
)
RULE_STAGE_OBJECT_IMAGE = (
    "舞台（stage）の 1 枚は、この論文に固有の「もの」の像にしてください。"
    "網の目の構造（structure_web）は、論文が網の目そのもの（節・糸・空洞の違い）を論じるときだけ使ってください。"
    "観測データの論文は観測の像（apparatus・sky_shells）、ある大きさの範囲を扱う論文は nested_zoom、一つの塊を扱う論文は clump_anatomy、"
    "曲がった背景を扱う論文は curved_space、粒子の変化を扱う論文は particle_decay、見え方のずれを扱う論文は sightline_distortion、"
    "理論の模型の調整を扱う論文は model_knobs、構造の育ち方を扱う論文は structure_growth を先に検討してください。"
    "scene はそれらで描けないときだけにしてください。"
    "舞台の絵の型は、1 つ前に作った別の論文と同じになりやすい。網の目の絵は 7 割の論文に当てはまるからこそ、"
    "この論文だけが見ている『もの』（塊・視線方向・四つ組・装置・時代の殻）を舞台にしてください。"
    "その図の一般的な説明（general_note）には、なぜそれを調べるのかの一般的な背景を 1〜2 文で書いてください"
    "（数字・年代・人名を入れないでください）。"
    "答えの候補が素材に書かれているときは、question_fork を舞台にしてもかまいません。"
    "舞台の絵は、その論文の題の中心の語が指す「もの」にしてください（視線方向の伸びが主題なら sightline_distortion、"
    "塊が主題でないのに clump_anatomy を舞台にしない）。同じ論文群で舞台の絵が使い回しにならないよう、題の中心の語から選んでください。"
)
RULE_NO_TRIPLE_TYPE = (
    "1 本の中で同じ絵の型を 3 枚以上使わないでください（同じ絵の型は 2 枚まで。札 overlay の付いた限界・まとめの図はこの数に入れません）。"
    "mix_separate・elimination・scale_layers は、それぞれ 1 本に 1 枚までにしてください。同じ形の絵を別の意味で使い回さないでください。"
    "mix_separate は、性質の違う 2 つ以上の効果が 1 つの観測量に重なっていて、論文がそれを分ける手続を述べるときだけ使ってください。"
    "計算の手順・役割分担・問いの言い換えには使わないでください。問い（question）と結果（result）には mix_separate を使わないでください。"
    "曲線の一部（振動・裾・山）を分ける話は curve_window・dist_shape・peaks で描いてください。"
    "elimination は、素材が「ある量が打ち消されて消える／式から落ちる」と述べるときだけ使ってください。"
    "scale_layers は、素材が大小 2 つのスケールの関係を述べるときだけ使ってください。"
)
RULE_GRAPH_AFTER_IMAGE = (
    "グラフの型（peaks・curve_window・plane_regions・dist_shape・fraction_bars・mesh_scales の bars）の軸ラベルや棒のラベルに使う量は、"
    "それより前の対象の像の図で、同じ言葉のラベルを持つ部品として見せてください。"
    "前の図に同じラベルの部品が実際にあるときだけ、その部品の名前を挙げて前の絵とつないでください（つなぐ言い方は 1 本に 1 回まで・毎回同じ言い回しにしない）。"
    "前の絵に無い量を前の絵の部品のように言わないでください。"
    "量が「数える・区切る」操作で作られるときは（升に区切って数える、など）、その操作を 1 文で言ってください。"
)
RULE_RESULT_NEWS = (
    "結果（result）の 1 枚には、その結果で誰が（何を調べる人が）何をできるようになるのかを、論文の記述の範囲で具体的に 1 文入れてください。"
    "「良い知らせです」とだけ言わないでください。良いとも悪いとも言えないなら「まだ決まらない」と言い、その理由を言ってください。"
    "「改善しない」「ほぼ変わらない」のような結果は、それが何を意味するか（期待どおりで安心なのか、課題が残るのか）を、論文の記述の範囲で 1 文で言ってください。"
    "結果（result）の図は、どの図も原稿の最後の 1 文で「だから何が良くなったか／何がまだ決まらないか」を言ってください。"
    "結果が「効果なし・変わらない」のときは、それが成功（安心）なのか課題なのかを必ず言ってください。"
)
RULE_NARRATION_REPETITION = (
    "読み上げで「一般に、」で文を始めるのは 1 本に 2 回までにし、同じ文を繰り返さないでください。"
    "「〜を読み取る図ではありません」のような否定の注意は 1 本に 1 回までにし、限界（limits）の 1 枚に集めてください。"
    "用語は、読み方ではなく、何をするものかを 1 文で言ってください。"
)
RULE_SHAPE_TALK = (
    "読み上げで図形（三角形・四角形・対角線など）の話をするなら、その図形が絵に在る型（point_tuples など）を選んでください。"
)
RULE_PICTURE_LIMITS_SUMMARY = (
    "まとめ（summary）の図は、結論が見える絵（結果（result）の図と同じ絵の型・同じ仕様（spec））を写し、札（overlay）の kind を pins にして、"
    "問い（question）・やり方（method）・分かったこと（finding）を 1 つずつ、絵の部品（target）に結び付けてください。"
    "舞台の絵を写すのは、結果の絵が無いときだけにしてください。札付きのまとめを作ったら glance は作らないでください。"
    "写した図も枚数に数える型（question_fork・model_knobs）は、写すと上限を超えるなら土台にしないでください"
    "（結果で question_fork を再掲するときは、結果の図をもう 1 枚別の絵の型で作り、まとめはそちらを写す）。"
    "限界（limits）の図は、扱った範囲と扱っていない範囲の両方が部品として描かれている絵にし（新しく選ぶのが第一候補。無いときだけ舞台かしくみの図を写す）、"
    "札の kind を scope にして、論文が扱った部品を covered の札で指し（target にその部品のキー）、扱っていない範囲を outside の札で書いてください。"
    "札を付けられないときだけ、限界は premises、まとめは glance にしてください（文の箱は 1 本に 1 枚まで）。"
)
RULE_OBJECT_IMAGE_GUIDE = (
    "対象の像の型は、分野の名前ではなく、何を見せたいかで選んでください。"
    "重さが空間や道筋を曲げる・曲がった背景 → curved_space（shape の欄で面全体の形も選べる）／ 空間が広がる → expanding_grid ／ 網の目の分布 → structure_web ／ "
    "視線方向だけずれて見える → sightline_distortion ／ 2・3・4 個の組の統計 → point_tuples ／ "
    "いま話す大きさ → nested_zoom ／ 距離ごと・時代ごとに観測する → sky_shells ／ 1 つの塊の中と外 → clump_anatomy ／ "
    "時間の中での運動・やりとり → worldlines ／ 粒子が別の粒子に変わる → particle_decay ／ 衝突と跡 → collision_event ／ "
    "装置 → apparatus ／ 安定・不安定・エネルギーの地形 → landscape_surface ／ "
    "見ない量を足し合わせると推定がずれる → projection_shadow ／ "
    "大きさ（細かさ）ごとの集まりの強さ → mesh_scales ／ 圧力・音の速さ・粘りのたとえ → fluid_response ／ "
    "理論の模型と、データに合わせて回す量 → model_knobs ／ 時間とともに構造が育つ → structure_growth ／ "
    "場所ごとに値をもつ場とその坂 → field_map ／ 距離の測り方 → rescaled_ruler か sky_shells ／ 振動する成分 → curve_window の wiggles ／ "
    "より大きな問いと答えの候補 → question_fork。"
)
RULE_OBJECT_IMAGE_FIELDS = (
    "対象の像の型でも、ラベルの文字に載せる記号と数値は素材に書かれているものだけにしてください。"
    "形の選択（形・向き・動き・効果の欄）は、素材の述べる内容と食い違わないものを選んでください"
    "（つぶれると書かれているものを伸びる形にしない、など）。"
    "apparatus の部位（part）は同じものを 2 回使わないでください。nested_zoom の focus は levels の番号（0 から）です。"
    "particle_decay では、親（parent）の parts に、素材に名前が出てくる構成要素を入れてください（素材に構成要素が書かれているのに空にしないでください）。"
    "生成物（products）には素材の粒子名を入れ、検出されない粒子だけを invisible にしてください。"
    "途中の仲立ちが素材に書かれていれば via_label に入れてください。"
    "2 通りを比べるときは、2 つの channel で違う部分（親・生成物のどれか）だけを変え、同じ部分は同じラベルにしてください。"
)
RULE_LABEL_NAMES = (
    "対象の像の型のラベル（label・parts・各 *_label）には、素材に書かれている名前（粒子・天体・標本・装置・量の名前）をそのまま使い、"
    "必要なら「名前（短い正体）」の形にしてください（例の形: 「〇〇（△△の仲間）」）。"
    "名前を消して「一方の粒子」「変化後の粒子」「親粒子」「〜の組」のような言い換えだけにしないでください。"
    "素材に名前があるのに言い換えだけにしたラベルは、像が浮かびません。"
)
RULE_ANALOGY_TYPES = (
    "たとえの絵の型（fluid_response・landscape_surface・rescaled_ruler・scale_layers など）は、素材がその対象をそのたとえで扱っているとき"
    "（流体として扱う、地形・ポテンシャルとして扱う、単位を換算する、大小の構造を分ける）だけ使ってください。"
    "「この絵は〇〇そのものではありません」と断らなければならない型は選ばないでください。"
)
RULE_LABEL_COUNT = (
    "対象の像の型では、原稿で触れない部品のラベルは空にし（空にできない欄なら、その部品を置かない）、ラベルを付ける部品は原稿で必ず名前を呼んでください。"
    "1 枚の図で名前を呼ぶ部品は 5 つまでにしてください。"
)
RULE_STAGE_RESULT_DISTINCT = (
    "舞台（stage）と結果（result）では、同じ図の中で他の図と同じ型を使わないでください。"
    "結果の図の型は、ことば・問いで使った型と変えるか、同じ型なら比べる相手を足した形にしてください"
    "（結果で outcome を変えた question_fork の再掲は別です）。"
)
RULE_OVERLAY = (
    "札（overlay）は絵の型の図でだけ使ってください。札が要らない図では kind を none、items を空にしてください。"
    "札の target には、下の「札の target に入れてよい部品のキー」の一覧から、その図の型のキーをそのまま書いてください"
    "（N は 0 から始まる番号。欄名（core_label など）や部品の文字を書かないでください）。部品に結ばない札は target を空にしてください。"
    "scope の札は covered（扱った部品。target 必須）と outside（扱っていない範囲）、pins の札は question・method・finding を各 1 つまで使ってください。"
    "target が合わない covered の札は捨てられ、合わない pins・outside の札は部品に結ばない札として残ります。"
    "札の label は短く、line には一行の補足を書いてください。札の文字にも記号と数値の決まりが掛かります。"
)
RULE_PICTURE_MATCHES_NARRATION = (
    "絵の形（山の位置・幅・高さ、領域の重なり、棒の長さ、つぶれる・伸びる）は、原稿で言う内容と同じことを示してください。"
    "両立する・整合すると言うなら山や領域は重ね、控えめな差と言うなら幅や高さの段を 1 段以内の差にしてください。"
)
RULE_CORE_CONCEPTS = (
    "題や原稿に出てくる中心の用語（測る量・対象の空間・手法の名前）は、それを見せる対象の像の図を 1 枚ずつ持たせてください。"
    "題に出てくるのに一度も絵にならないものを残さないでください。"
    "大きさごとの集まりの強さは mesh_scales、距離の測り方は rescaled_ruler か sky_shells、曲がった背景は curved_space（shape の欄）、"
    "振動する成分は curve_window の wiggles を目安にしてください。"
)
RULE_NARRATION_POINTING = (
    "1 枚の図の原稿は、絵の部品を指しながら進めてください。絵に無いことを 2 文以上続けて話さないでください。"
    "文の箱の図は 1 本に 1 枚までにし、文字だけの時間を減らしてください。"
)
RULE_DRAWN_KIND = (
    "下の「絵の型」の一覧の「描かれるもの」を読み、描かれる絵と違う種類のものにその型を使わないでください"
    "（粒子に天体の絵、天体に粒子の絵を使わない。星空の窓の型（COSMIC の型）は天体の話にだけ使う）。"
    "複合粒子の中身は particle_decay の parent.parts か nested_zoom（atom・nucleus・composite_particle・point_particle）で見せてください。"
)
RULE_MODEL_KNOBS_USE = (
    "model_knobs は、理論の模型がデータに合わせて調整する量（自由な量・理論が決める量）を論文が論じるときだけ使い、"
    "札の付いた図も含めて 1 本に 1 枚までにしてください。問い（question）と結果（result）には使わないでください。"
    "結果の図には、結果そのものが見える絵（山・領域・棒・前後の比較）を置いてください。"
)
RULE_NARRATION_NO_POSITION = (
    "読み上げでは、部品を位置の言葉（左・右・上・下・手前・奥）で指さず、部品のラベルの言葉で指してください。"
    "絵の並べ方は描画の側が決めるので、「左の」「右側の」「上の図」と言うと画面とずれます。"
)
RULE_NARRATION_OVERLAY_WORDS = "原稿で「札」「ピン」と言うのは、その図に札（overlay）があるときだけにしてください。"
RULE_SUMMARY_REQUIRED = "1 本に必ずまとめ（summary）の図を 1 枚入れ、限界（limits）の図で終わらせないでください。"
RULE_TITLE_AND_STAGE = (
    "題の中心の語（測る量・対象・手法の名前）は、舞台（stage）の絵の主な部品のラベルに現れるようにしてください。"
    "題と舞台の絵が関係しない図解にしないでください。"
)
RULE_QUESTION_FORK = (
    "question_fork は、2 つ以上の説明が素材の中で本当に対立しているときだけ使ってください（成分が混ざっているだけ・手法の選択肢、には使わない）。"
    "舞台（stage）か問い（question）の 1 枚に使い、候補は素材の導入・要旨・結論の語で入れてください。結果（result）で同じ絵を outcome だけ変えて再掲してかまいません。"
    "道標のラベル（candidates の label）は初学者が読んで意味の分かる言葉にし、専門語なら短い言い換えを line に書いてください。"
    "明かり（probe_label）は「この論文の測定／計算」です。原稿では「灯台がこの論文の○○です」とは言わず、"
    "「この論文の○○は、どちらの説明が正しいかを確かめる手がかりになります」のように内容で言ってください。"
    "outcome が supports_one のときだけ supported に照らす道の番号（0 から）を書き、それ以外は 0 にしてください。"
    "question_fork は札付きも含めて 1 本に 2 枚まで（舞台か問いの 1 枚と、結果での再掲 1 枚）にしてください。"
    "分かれ道が使えない論文では、困りごとを見せる絵（ずれた山・合わない領域・食い違う 2 本の物差しなど、内容に合う絵の型）を問いの図にしてください。"
)
RULE_MOTIVATION_FORK = (
    "動機は「困りごと」で言ってください。舞台か問いの図の原稿で、いま何がずれている・何が矛盾している・何が決められないかを、具体的に 1 文で言ってください。"
    "原稿の 2 文目までに「分かると何が決まるのか」を言ってください。"
)
RULE_FIELD_MAP_USE = (
    "field_map は、素材が「場」という言葉を使うときだけ、1 本に 1 枚まで（札の付いた図は別）使ってください。"
    "点の集まりを見せたいときは、点が見える型（scatter_pair・structure_web・structure_growth・sightline_distortion）か、field_map の markers を points にしてください。"
)
RULE_SAME_TYPE_TOTAL = "同じ絵の型は、札の付いた図も含めて 1 本に 3 枚までにしてください（舞台・限界・まとめと本編で同じ絵が 4 回出ないように）。"
RULE_PINS_TARGETS = (
    "pins の target は、札の中身が指す部品にしてください（問い → 問いの対象の部品、やり方 → 手続・測定の部品、分かったこと → 結果を示す部品）。"
    "3 つの target は互いに違う部品にしてください（同じ部品に 2 本以上刺さない）。"
    "分かったこと（finding）は結果を示す部品そのもの（山なら該当の peaks/N、領域なら regions/N、棒なら bars/N）、"
    "問い（question）は基準・比べる相手の部品、やり方（method）は手続・測定の部品に刺してください。軸やラベルだけの部品には刺さないでください。"
    "pins は問い・やり方・分かったことの 3 つとも出してください（target が空の項目はピンの無い札になりますが、番号は 1・2・3 のままです）。"
    "3 つとも別の部品に刺せる土台の絵を、できるだけ選んでください。"
    "pins の target は、箱の角や枠ではなく、意味のある部品にしてください。"
)
RULE_COMPARISON_DIFFERENCE = (
    "比べる図（peaks・mesh_scales・fraction_bars・model_knobs の 2 台・structure_growth の 2 行・inflow の 2 枚・particle_decay の 2 通り）では、"
    "比べる 2 つの間で少なくとも 1 つの欄を違う値にし、原稿でその違いを言ってください。全部同じなら比べる図にしないでください。"
)
RULE_ABBREVIATIONS = (
    "原稿では、英字の略語・記号・型番（英大文字と数字が続く語）は、初出で何であるかを日本語で言い、以後はその日本語の呼び名で呼んでください"
    "（略語を繰り返し読み上げないでください）。図のラベルには素材の表記を残してかまいません。"
    "英字の略語をカタカナの音に置き換えて読まないでください（略語の音が別の日本語の語と紛らわしくなる）。"
    "数字つきの用語（○ループ・○点など）は「2 つの」「4 つの点の」のように数を言葉で言い、その語が何を数えているかを初出で言ってください。"
)
RULE_TERM_BUDGET = (
    "原稿・ラベル・札に出す名詞は、結論の 1 文の鍵の用語（key_terms・最大 3 つ）と、中学生が知っている言葉だけにしてください。"
    "素材の専門語を使いたくなったら、「○○の大きさ」「○○の向きによる違い」のように、何であるかを言う言葉に置き換えてください。"
    "ただし、図のラベルに書く固有の名前（粒子・天体・標本・装置など）は消さず、「名前（短い正体）」の形で残してください。"
    "限界の図の原稿と札でも同じです（限界で新しい専門語を出さない）。"
    "結論の 1 文にもう 1 つの量（結果の軸の量など）が要るなら、それも key_terms に入れて定義の図を持たせ、"
    "結論の文を鍵の用語（3 つまで）だけで言えるように書き直してください。"
)
RULE_TEXT_DIAGRAMS_LAST = "model_knobs と chain（文字の流れ図）は、ほかの絵の型で描けないときだけ使ってください。chain は 1 本に 1 枚までです。"
RULE_DEFINE_CENTRAL_QUANTITY = (
    "結果（result）の図の軸・山・棒・領域のラベルに出る量（中心の量）は、それより前のことば（term）の図で、その量を見せる絵の部品の"
    "ラベルとして 1 回定義してください。定義の原稿では、それが何を数えた・比べた・測ったものかを 1 文で言ってください。"
    "結果の図のラベルには、定義した図と同じ言葉を使ってください。"
)
RULE_ELIMINATION_USE = (
    "elimination は、tokens が実際に式から消える量と残る量であるときだけ使い、result_label には残った関係を書いてください。"
    "和・差の関係（A = B + C のような関係）を言いたいときは elimination を使わず、fraction_bars・peaks・plane_regions で描いてください。"
)
RULE_SCOPE_COVERED = (
    "限界（limits）の図の covered の札は、絵の中で扱った範囲に当たる部品を 1〜2 個だけ選んでください（全部を covered にしない・全部を外にもしない）。"
    "outside の札の target は、扱っていない範囲に当たる部品があればそれ、無ければ空にしてください。"
)
RULE_MOTIVATION_STATEMENT = (
    "舞台（stage）の原稿の 2 文目までに、この論文に固有の「分かると何が決まるのか／何ができるようになるのか」を、"
    "素材の導入・要旨・結論の語で具体的に 1 文で言い切ってください。"
    "「〜を調べる人は〜できます」「理解が深まります」「重要です」のような決まり文句で済ませないでください。"
    "動機を一般的な説明の帯（general_note）だけに書いて原稿で言わない、ということをしないでください。"
    "まとめ（summary）の原稿の最後の 1 文では、同じ問いへの答え（何が決まったか・まだ決まらないか）を言ってください。"
    "舞台の一般的な説明（general_note）に書いた背景のうち「分かると何が決まるか」に当たる内容は、原稿でも必ず言ってください。"
    "特殊な設定・理想化した状況を扱う論文では、その設定を選ぶ理由（何の手がかり・練習台になるのか）を素材の導入から 1 文で言ってください。"
)
RULE_OVERLAY_NARRATION = (
    "まとめと限界の原稿では、絵の説明をしないでください。「問いの札が指すのは〜」「ピンは〜を指します」「斜線の部分は〜」のように、"
    "札・ピン・霧そのものを主語にせず、内容（問いは何だったか・どうやったか・何が分かったか・どこまでが範囲か）を言ってください。"
    "「部品を指しながら進める」「すべての部品に触れる」の決まりは、この 2 枚には当てはめません。"
)
RULE_OVERLAY_TEXT_LENGTH = (
    "札の label は 16 字まで、line は 28 字までにしてください（それより長いと画面で切れます）。同じ label の札を 2 枚作らないでください。"
)
RULE_PINS_KINDS = (
    "pins の 3 本を、同じ型の兄弟部品（peaks/0 と peaks/1 のように近い位置に並ぶ部品）に刺さないでください。"
    "問い・やり方・分かったことは、絵の別の種類の部品（基準・手続・結果）に分けてください。"
    "分けられる部品が絵に無いときは、その項目の target を空にして札だけにしてください。"
)
RULE_SCOPE_BASE = (
    "限界の図は、前の図の再掲ではなく、扱った範囲と扱っていない範囲が 1 枚で見える絵を新しく選ぶのを第一候補にしてください"
    "（nested_zoom で扱った大きさの段だけ、sky_shells で扱った殻だけ、mesh_scales で扱った細かさまで、fraction_bars で確かめた範囲、など）。"
    "covered と outside の札をその部品に当ててください（covered は 1〜2 個、outside は範囲外の部品）。どうしても無いときだけ前の図を写して札 scope を付けてください。"
    "1 つの山・1 つの面だけの絵は土台にしないでください。"
)
RULE_EXPLAIN_TERMS = (
    "鍵の用語は、それぞれ 1 枚のことば（term）の図で、その用語を題かラベルに持つ絵の部品として定義し、原稿で何をするもの・何のことかを 1 文で言ってください。"
    "限界の札で新しい専門語を初めて出さないでください。"
)
RULE_ELIMINATION_LABELS = (
    "elimination の tokens のラベルは 10 字までにしてください。result_label は、残った関係を等式か不等式の言葉で書いてください"
    "（例の形: 「A と B の和が C に等しい」）。"
)
RULE_MODEL_KNOBS_NAMES = (
    "model_knobs の machines の label は、何を入れて何が出る模型かが分かる名前にし、knobs は 1 台 4 個までにしてください。"
)
RULE_CORE_MESSAGE = (
    "生成の最初に、この論文の結論を初学者に 1 文で言うなら何かを決め、出力の core_message に書いてください。"
    "その 1 文に出る鍵の用語を最大 3 つに絞り、key_terms に書いてください。1 本で伝える結論は 1 つです（網羅しない）。"
    "結論の 1 文に要らない手続・補正・条件・別の結果は、限界の 1 枚に 1 行で回すか省いてください。"
    "結果（result）の図の原稿では、鍵の用語を使って結論を言ってください。"
)
RULE_PEAKS_REFERENCE_POSITION = (
    "peaks の基準線の位置（reference_position）は、原稿が「入る・範囲内・両立」と言うなら山の広がりの中に、"
    "「外れる・ずれる」と言うなら山の外に置いてください。"
)
RULE_NO_REUSE = (
    "同じ絵の型で、ほぼ同じ仕様の図を 1 本の中で 2 回使わないでください（舞台と 2 枚目が同じ絵、にしない）。札の付いた再掲と、結果で outcome を変えた question_fork の再掲は別です。"
    "scatter_pair と sky_shells は、札の付いていない図では 1 本に 1 枚までにしてください。"
)
RULE_TITLE_DRAWN = (
    "図の題の主語になっている量・ものは、その図の絵の部品として描いてください（題が量を言うなら、絵もその量を長さ・高さ・広がりで描く）。"
    "題が言う量を、対応図や地図として描いて済ませないでください。"
)
RULE_RELATION = (
    "結果の図で 2 つ以上の山（peaks）・領域（plane_regions）を比べるときは、必ず各山・各領域に relation を付け、1 つを baseline にしてください。"
    "描画は relation から位置と幅を決めます（agrees = 重なる、shifted_higher / shifted_lower = 軸の大きい側・小さい側へずれる、"
    "narrower = 幅がはっきり狭い、slightly_narrower = わずかに狭い、wider = 広い。領域は agrees・shifted・smaller・slightly_smaller・larger）。"
    "原稿・題・説明文は relation と同じことを言ってください（narrower なのに「狭まらない」、shifted なのに「両立」などと言わない）。"
    "baseline は基準（本当の値・入力した値・比べる相手）の側にしてください。原稿で「ずれる」と言う山を baseline にしないでください。"
)
RULE_RESULT_TYPE_BY_PREDICATE = (
    "結果の図は、結論の 1 文の述語に合う型を選んでください。割合なら fraction_bars、育ち方・流れなら対象の像の 2 枚比較"
    "（inflow・structure_growth・sightline_distortion の 2 通り）、範囲なら plane_regions、位置や幅の比較だけ peaks にしてください。"
    "peaks は札の付いていない図では 1 本に 1 枚までです（まとめの再掲は別）。"
)
RULE_QUESTION_NO_ANSWER = (
    "問い（question）の図には答えを描かないでください。結果の値・結論を示す部品（基準以外の relation の山や領域、結論のラベル、"
    "outcome が narrows / supports_one の分かれ道）を問いの図に置かないでください。"
)
RULE_NUMERALS = (
    "原稿の数字は算用数字で書いてください（「0.6」「95%」「2 つ」。「〇点六」のような漢数字にしない — 字幕にそのまま出ます）。"
    "読み上げが重い複合単位は、原稿では「ある基準の重さより重い」のように言い換え、単位つきの値は図のラベルにだけ残してください。"
)
RULE_RESULT_COMPARISON = (
    "結果（result）の図では、比べる相手（基準の値・入力した値・もう一方の解析）を必ず同じ絵の中に置いてください"
    "（peaks の reference_label、plane_regions の marker_label、fraction_bars の複数の棒など）。"
    "結果には range ではなく絵の型を使ってください。"
    "2 つの結果がほとんど同じことを見せるときも、2 つを別々の部品として並べ、どちらがどちらかをラベルで分けてください。"
    "結果の peaks では、比べる 2 つの山の欄（width・height・position）のうち、素材が違うと述べるものは違う値にしてください。"
    "素材が「ほぼ同じ」「整合する」と述べるときは、reference_label に比べる基準（入力した値・もう一方の中心・予言の値）を必ず入れ、"
    "原稿で「2 つの山の中心がどちらも線に乗る」のように目で確かめる場所を言ってください。全部の欄が同じで基準も無い peaks は作らないでください。"
    "「この絵は量を表さない」と断るだけの文を原稿に入れず、絵のどこを見れば何が分かるかを言ってください。"
)
RULE_NOTES_FOR_LEARNERS = (
    "注記（notes）は学習者にも見えます。素材・解析・検査の事情を書かないでください（書くことが無ければ空にしてください）。"
    "図の文字の欄に、仕様の欄名（英語のキー）を書かないでください。"
)
RULE_NARRATION_NEW_WORDS = (
    "読み上げの 1 文に新しい語は 1 つまでにし、新しい語はその説明と同じ文で言ってください。"
    "記号は 1 枚の原稿で 2 個までにし、記号の読みと一言の意味を同じ文で言ってください。"
)
RULE_NARRATION_ORDER = (
    "読み上げの文の順は、図の部品を描く順（入口から出口・大きいものから小さいもの）にそろえてください。"
    "図のすべての部品に、原稿のどこかで 1 回は触れてください。"
)
RULE_NARRATION_NUMBERS = (
    "読み上げで数字を言うときは素材の値をそのまま言い、その値が成り立つ条件を同じ文か次の文で言ってください。"
    "素材に数字があるのに「大部分」「ほとんど」のような言葉に丸めないでください。"
    "数値の条件が 2 つ以上あるときは、読み上げでは数値の意味が変わる条件を 1 つだけ言い、残りは条件の欄（conditions）に任せてください。"
    "同じ条件を 2 回読まないでください。"
)
RULE_NARRATION_CAVEATS = (
    "「ただし」で始まる文は、限界（limits）の図以外では 1 枚に 1 文までにしてください。"
    "比べるときは、何と何を比べるのかを先に言ってください。"
)
RULE_NARRATION_GENERAL = (
    "読み上げで一般的な説明をするときは「一般に」で始め、論文の主張と同じ文に混ぜないでください。"
)
RULE_NARRATION_CLOSING = (
    "最後の図の原稿では、問い（question）の図の問いに一文で答えてください。"
    "答えの文は「〜できる。」「〜は〜だった。」のように普通の文で言い、「問いへの答えは、〜、です。」「はい、」の形にしないでください。"
)
RULE_SCHEMATIC = (
    "絵の型の図は模式図です。図形の大きさの比で、改善の量や効果の大きさを語らないでください。"
    "割合は 1 つの図形に積み上げず、別々の棒（fraction_bars）にしてください。"
    "fraction_bars の value_text には数値の表記（「85%」）だけを 12 字までで書き、説明は label か conditions に書いてください。"
)
RULE_NO_VERIFICATION_STATE = "検証の状態（確かめられた・未検証など）を、図にも説明文にも原稿にも書かないでください。"
RULE_HANDLES_ONLY = (
    "出所（source_handles）には、素材表に在る持ち手（B1・E3・S2 など）だけを書いてください。"
    "表に無い持ち手は捨てられます。"
)
RULE_VOCAB = "図の型（plate_type）と役割（role）は、下に挙げた語彙からだけ選んでください。"
RULE_PLATE_LIMIT = (
    "図は 6〜{max_plates} 枚にし、構成（section）を 舞台（stage・何を見ている話か + 分かると何が決まるか）→ ことば（term・鍵の用語を 1 つずつ 1 枚の絵で定義・最大 3 枚）→ "
    "問い（question・分かれ道か困りごとの絵）→ 結果（result・結論の 1 文が絵で見える 1〜2 枚）→ 限界（limits・1 枚）→ まとめ（summary・1 枚）の順にしてください。"
    "しくみ（mechanism）は結論の 1 文に要るときだけ 1 枚にしてください。"
    "1 枚目（舞台・stage）は対象そのものの像にしてください（nested_zoom・structure_web・apparatus・curved_space など。"
    "scene の代わりに使います。scene はそれらで描けないときだけにしてください）。"
    "限界は絵 + 札 scope、まとめは結論が見える絵（結果の図）+ 札 pins を第一候補にし、問い（question）には絵の型を使ってください。"
    "各図の section に、その図の構成の中の役割を書いてください。"
)
RULE_NUMBERS = (
    "小数と 3 桁以上の数は、出所に挙げた式の LaTeX か節の本文に書かれているものをそのまま写してください。"
    "書かれていない数値を作らないでください。"
)
RULE_EVIDENCE_QUOTES = "逐語引用（evidence_quotes）は、節の本文（excerpt）から一字一句そのまま写してください。"
RULE_MATH = (
    "文字の欄の数式は $…$ で囲んでください。latex という名前の欄だけは $ で囲まずに LaTeX をそのまま書いてください。"
    "式に使う記号（\\kappa など）は、出所に挙げた式に現れるものだけにしてください。"
)
RULE_LANGUAGE = "図の文字・説明文・原稿は {language_name}で書いてください。"
#: 素材の式がすべて復元由来のときだけ足す（V4 と二重の歯止め）。
RULE_NO_NUMERIC_PLATES = (
    "この論文の式はすべて復元由来です。数値と式を載せる図（range の図・lanes の formula）を作らないでください。"
)

GENERATION_RULES: tuple[str, ...] = (
    RULE_AUDIENCE,
    RULE_CORE_MESSAGE,
    RULE_ONE_POINT,
    RULE_NO_WIDENING,
    RULE_KEEP_REMAINDER,
    RULE_ESTIMATE,
    RULE_CONDITIONS,
    RULE_QUOTES,
    RULE_NARRATION,
    RULE_NARRATION_OPENING,
    RULE_MOTIVATION,
    RULE_UNEXPLAINED_WORDS,
    RULE_SPOKEN_SYMBOLS,
    RULE_NARRATION_NEW_WORDS,
    RULE_NARRATION_ORDER,
    RULE_NARRATION_NUMBERS,
    RULE_NARRATION_CAVEATS,
    RULE_NARRATION_GENERAL,
    RULE_NARRATION_CLOSING,
    RULE_TERM_PLATES,
    RULE_GENERAL_NOTE,
    RULE_SCHEMATIC,
    RULE_ONE_SCENE,
    RULE_OBJECT_IMAGE_FIRST,
    RULE_STAGE_OBJECT_IMAGE,
    RULE_NO_TRIPLE_TYPE,
    RULE_PICTURE_LIMITS_SUMMARY,
    RULE_OBJECT_IMAGE_GUIDE,
    RULE_OBJECT_IMAGE_FIELDS,
    RULE_GRAPH_AFTER_IMAGE,
    RULE_RESULT_NEWS,
    RULE_NARRATION_REPETITION,
    RULE_SHAPE_TALK,
    RULE_LABEL_NAMES,
    RULE_ANALOGY_TYPES,
    RULE_LABEL_COUNT,
    RULE_STAGE_RESULT_DISTINCT,
    RULE_OVERLAY,
    RULE_DRAWN_KIND,
    RULE_MODEL_KNOBS_USE,
    RULE_QUESTION_FORK,
    RULE_RELATION,
    RULE_RESULT_TYPE_BY_PREDICATE,
    RULE_QUESTION_NO_ANSWER,
    RULE_NUMERALS,
    RULE_NO_REUSE,
    RULE_TITLE_DRAWN,
    RULE_PEAKS_REFERENCE_POSITION,
    RULE_MOTIVATION_STATEMENT,
    RULE_OVERLAY_NARRATION,
    RULE_OVERLAY_TEXT_LENGTH,
    RULE_PINS_KINDS,
    RULE_SCOPE_BASE,
    RULE_EXPLAIN_TERMS,
    RULE_ELIMINATION_LABELS,
    RULE_MODEL_KNOBS_NAMES,
    RULE_DEFINE_CENTRAL_QUANTITY,
    RULE_ELIMINATION_USE,
    RULE_SCOPE_COVERED,
    RULE_MOTIVATION_FORK,
    RULE_FIELD_MAP_USE,
    RULE_SAME_TYPE_TOTAL,
    RULE_PINS_TARGETS,
    RULE_COMPARISON_DIFFERENCE,
    RULE_ABBREVIATIONS,
    RULE_TERM_BUDGET,
    RULE_TEXT_DIAGRAMS_LAST,
    RULE_NARRATION_NO_POSITION,
    RULE_NARRATION_OVERLAY_WORDS,
    RULE_SUMMARY_REQUIRED,
    RULE_TITLE_AND_STAGE,
    RULE_PICTURE_MATCHES_NARRATION,
    RULE_CORE_CONCEPTS,
    RULE_NARRATION_POINTING,
    RULE_RESULT_COMPARISON,
    RULE_NOTES_FOR_LEARNERS,
    RULE_NO_VERIFICATION_STATE,
    RULE_HANDLES_ONLY,
    RULE_VOCAB,
    RULE_NUMBERS,
    RULE_EVIDENCE_QUOTES,
    RULE_MATH,
)

GENERATION_INTRO = (
    "あなたは論文 1 本を、少数の図と図ごとの読み上げ原稿で一望できるようにします。"
    "下の素材表だけを材料に、図の候補を JSON（plates の配列）で返してください。"
    "図は決まった部品で描かれます。SVG・HTML は書かず、図の型ごとの仕様（spec）を埋めてください。"
)
PREVIOUS_FINDINGS_HEADER = (
    "# 前回の照合の指摘\n"
    "前回の図に対して、別の読み手が素材と突き合わせて挙げた指摘です。当てはまるものは直して作り直してください。"
)

# ---------------------------------------------------------------------------
# 照合の規則（§7.3）
# ---------------------------------------------------------------------------

VERIFY_RULE_SCOPE = (
    "図の可視テキスト（題・仕様の文字・説明文・原稿・一般的な説明）と素材だけを見て、2 部に分けて挙げてください。"
    "① 論文との食い違い: 誤り（error）・言い過ぎ（overstatement）・根拠が見当たらない（unsupported）・"
    "読者が誤解する省略（omission）・一般的な説明の誤り（general_error）。"
    "② 伝わり方（clarity）: 論文と食い違ってはいないが、初学者に伝わりにくいところ。"
)
VERIFY_RULE_GENERATION_POLICY = (
    "この図解は、生成の側で次の方針で作られています: 1 本で伝える結論は 1 つ、鍵の用語は最大 3 つ、ほかの専門語は日常の言葉に言い換える、"
    "細部・条件は限界の 1 枚に回す。初学者向けの言い換え（専門語を日常の言葉にする・記号を出さない）は指摘しないでください。"
)
VERIFY_RULE_OMISSION_SCOPE = (
    "omission は、その省略のせいで論文の主な主張が別の内容に読めるときだけ挙げてください。"
    "細部・条件・精密な定義・近似の次数・記号の対応の省略は omission にしないでください。"
)
VERIFY_RULE_EMPTY_TARGET = "札の target が空の札は仕様上許されています（指せる部品が無いときは札だけ）。指摘しないでください。"
VERIFY_RULE_GENERAL = (
    "一般的な説明（general_note）に、誤り・論文の使い方と食い違う説明・論文に無い話題が入っていないかを確かめ、"
    "あれば general_error として挙げてください。"
)
VERIFY_RULE_PICTURE = (
    "絵の型の図では、欄の値（幅・高さ・位置・向き・消える／残るなど）が、素材の述べる大小・向き・関係と合っているかを"
    "確かめてください。"
)
VERIFY_RULE_OBJECT_IMAGE = (
    "対象の像の型（空間・構造・粒子・装置の絵）では、選んだ形・向き・動き・効果（effect・shape・kind・path・motion など）が"
    "論文の内容と食い違う像を与えていないかを確かめてください（例: 本文がつぶれると述べるのに伸びる形を選んでいる、"
    "検出されると述べる粒子を検出されない点線にしている）。食い違いは error として挙げてください。"
)
VERIFY_RULE_PICTURE_NARRATION = (
    "絵の形（山の位置・幅・高さ、領域の重なり、棒の長さ、つぶれる・伸びる）と、原稿・説明文が逆のことを言っていないかを"
    "確かめてください（例: 山が離れているのに「両立する」と言う、幅が大きく狭まったのに「控えめ」と言う、"
    "「範囲内」と言うのに基準線が山の外にある、「外れる」と言うのに基準線が山の中にある）。逆なら error として挙げてください。"
)
VERIFY_RULE_DRAWN_KIND = (
    "絵の型に描かれるものの種類（星空の窓の天体・粒子・装置など）が、図の対象と違わないかを確かめてください"
    "（例: 粒子の話に天体の塊の絵、天体の話に粒子の絵）。違えば error として挙げてください。"
)
VERIFY_RULE_TITLE_STAGE = "題の中心の語が舞台（stage）の絵の部品に現れているか、題と舞台の絵が関係しているかを確かめ、関係しなければ clarity として挙げてください。"
VERIFY_RULE_PINS_MATCH = (
    "pins の札が刺さる部品が、札の中身（問いの対象・手続・結果）と対応しているか、まとめの絵に結論が描かれているかを確かめ、"
    "対応しなければ clarity として挙げてください。"
)
VERIFY_RULE_UNEXPLAINED_TERMS = (
    "原稿に、何のことかの説明が無い専門用語（素材の用語・略語・「○○次」「○○則」のような語）が出ていないかを確かめ、"
    "あれば clarity として挙げてください（定義を足せではなく、日常の言葉に言い換える提案にしてください）。"
)
VERIFY_RULE_MOTIVATION_IN_NARRATION = "舞台の一般的な説明に書かれた「分かると何が決まるか」が、原稿でも言われているかを確かめ、帯にしか無ければ clarity として挙げてください。"
VERIFY_RULE_TITLE_DRAWN = (
    "図の題の主語になっている量・ものが、その図の絵の部品として描かれているかを確かめてください"
    "（題が量を言うのに絵は対応図や地図、主役の量が描かれていない、など）。描かれていなければ clarity として挙げてください。"
)
VERIFY_RULE_RELATION = (
    "山・領域の relation（基準と重なる・ずれる・狭い・広い）と、原稿・題・説明文が逆のことを言っていれば error として挙げてください。"
    "問いの図に答え（結果の値・結論）が描かれていれば clarity として挙げてください。"
)
VERIFY_RULE_OVERLAY = (
    "札（overlay）の付いた図では、scope の covered（扱った範囲）と outside（扱っていない範囲）が素材の述べる適用範囲と一致しているか、"
    "pins の分かったこと（finding）が結果（result）の図と同じことを言っているかを確かめてください。"
)
VERIFY_RULE_FIELDS = (
    "各指摘には、対象の図の番号（plate_order）、図の文言（quoted_text）、"
    "素材の逐語引用（source_quote・節の本文から一字一句そのまま）、直すならどう書くか（suggestion）を書いてください。"
)
VERIFY_RULE_EMPTY = "問題が無ければ findings を空にしてください。"
VERIFY_RULE_NO_SCORE = "点数や確信度は書かないでください。"

VERIFY_RULES: tuple[str, ...] = (
    VERIFY_RULE_SCOPE,
    VERIFY_RULE_GENERATION_POLICY,
    VERIFY_RULE_OMISSION_SCOPE,
    VERIFY_RULE_EMPTY_TARGET,
    VERIFY_RULE_GENERAL,
    VERIFY_RULE_PICTURE,
    VERIFY_RULE_OBJECT_IMAGE,
    VERIFY_RULE_PICTURE_NARRATION,
    VERIFY_RULE_DRAWN_KIND,
    VERIFY_RULE_TITLE_STAGE,
    VERIFY_RULE_PINS_MATCH,
    VERIFY_RULE_UNEXPLAINED_TERMS,
    VERIFY_RULE_MOTIVATION_IN_NARRATION,
    VERIFY_RULE_TITLE_DRAWN,
    VERIFY_RULE_RELATION,
    VERIFY_RULE_OVERLAY,
    VERIFY_RULE_FIELDS,
    VERIFY_RULE_EMPTY,
    VERIFY_RULE_NO_SCORE,
)

VERIFY_INTRO = "論文の図解の候補を、素材と突き合わせて確かめる読み手として、指摘を JSON（findings の配列）で返してください。"

def _language_name(language: str) -> str:
    """生成言語の名前。語彙の正本は A層の ``generation_language``（日本語の表をここに持たない）。"""
    return {"ja": "Japanese (日本語)", "en": "English"}.get(language, "Japanese (日本語)")

# ---------------------------------------------------------------------------
# 仕様の形の説明（schema のモデルから作る）
# ---------------------------------------------------------------------------


def _annotation_text(annotation: Any, depth: int) -> str:
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return describe_model(annotation, depth + 1)
    if origin is typing.Literal:
        return " | ".join(json.dumps(a, ensure_ascii=False) for a in args)
    if origin in (list, typing.List):
        inner = _annotation_text(args[0], depth) if args else "any"
        return f"[{inner}, …]"
    if origin is typing.Union or str(origin) in ("types.UnionType",) or type(annotation).__name__ == "UnionType":
        parts = [a for a in args if a is not type(None)]
        text = " | ".join(_annotation_text(a, depth) for a in parts)
        return f"{text} | null" if len(parts) < len(args) else text
    if annotation is str:
        return "文字"
    if annotation is bool:
        return "真偽"
    if annotation is int:
        return "整数"
    if annotation is float:
        return "数"
    if annotation is dict:
        return "{…}"
    return getattr(annotation, "__name__", str(annotation))


def _limit_text(info: Any) -> str:
    bits: list[str] = []
    for meta in getattr(info, "metadata", []) or []:
        for attr, word in (("min_length", "最少"), ("max_length", "最大")):
            value = getattr(meta, attr, None)
            if value is not None:
                bits.append(f"{word}{value}")
    if not info.is_required():
        bits.append("省略可")
    description = getattr(info, "description", None)
    if description:
        bits.append(str(description))
    return f"（{'・'.join(bits)}）" if bits else ""


def describe_model(model: type[BaseModel], depth: int = 0) -> str:
    """モデルのフィールドを ``{名前: 形（制約）, …}`` の 1 行にする（入れ子も展開）。"""
    if depth > 4:
        return "{…}"
    parts = [
        f"{name}: {_annotation_text(info.annotation, depth)}{_limit_text(info)}"
        for name, info in model.model_fields.items()
    ]
    return "{" + ", ".join(parts) + "}"


def _first_doc_line(model: type[BaseModel]) -> str:
    doc = (model.__doc__ or "").strip()
    return doc.splitlines()[0].strip() if doc else ""


def picture_type_catalog() -> str:
    """絵の型の一覧と「何を伝える型か」（``schema`` のモデルの docstring から機械的に並べる）。

    対象そのものの像の型（v3）を先に、量を形で描く模式図（v2）を後に並べる（像を先に選ばせる）。
    """
    objects = [t for t in schema.PICTURE_PLATE_TYPES if t in schema.OBJECT_IMAGE_PLATE_TYPES]
    schematics = [t for t in schema.PICTURE_PLATE_TYPES if t not in schema.OBJECT_IMAGE_PLATE_TYPES]

    def _lines(types: list[str]) -> str:
        return "\n".join(
            f"- {t}: {_first_doc_line(schema.SPEC_MODELS[t])}\n  描かれるもの: {schema.PICTURE_DRAWN_CONTENT[t]}"
            for t in types
        )

    return (
        "## 対象の像（空間・構造・粒子・装置の絵。描けるときはこちらを先に選ぶ）\n"
        + _lines(objects)
        + "\n## 舞台と、量を形で描く模式図\n"
        + _lines(schematics)
    )


def overlay_target_keys_text() -> str:
    """札の target に入れてよい部品のキー（``targets.PICTURE_KEY_SHAPES`` から機械的に作る。N は番号）。"""
    from core.visual_explainer.targets import PICTURE_KEY_SHAPES

    return "\n".join(
        f"- {t}: " + " / ".join(shape.replace("{i}", "N") for shape in PICTURE_KEY_SHAPES[t])
        for t in schema.PICTURE_PLATE_TYPES
    )


def spec_shapes_text() -> str:
    """図の型ごとの仕様の形（``schema.SPEC_MODELS`` から生成）。"""
    lines = []
    for plate_type in schema.PLATE_TYPES:
        model = schema.SPEC_MODELS[plate_type]
        lines.append(f"- {plate_type}: {_first_doc_line(model)}\n  spec = {describe_model(model)}")
    return "\n".join(lines)


def vocabulary_text() -> str:
    return (
        f"- plate_type: {' / '.join(schema.PLATE_TYPES)}\n"
        f"- role: {' / '.join(schema.PLATE_ROLES)}（target = 知りたいもの、nuisance = 決めにくいもの、"
        "observable = 測れるもの、neutral = そのほか）\n"
        f"- section: {' / '.join(schema.PLATE_SECTIONS)}（stage = 何の話か、term = ことば、question = 問い、"
        "mechanism = しくみ、result = 結果、limits = 限界、summary = まとめ）"
    )


# ---------------------------------------------------------------------------
# 組み立て
# ---------------------------------------------------------------------------


def _data_block(title: str, payload: Any) -> str:
    return (
        f"# {title}\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + "\n```"
    )


def build_generation_prompt(
    material: Mapping[str, Any],
    *,
    max_plates: int,
    previous_findings: Iterable[Mapping[str, Any]] | None = None,
) -> str:
    """生成の 1 コールの user メッセージ本文。"""
    language = str(material.get("language") or "ja")
    rules = list(GENERATION_RULES)
    rules.append(RULE_PLATE_LIMIT.format(max_plates=int(max_plates)))
    rules.append(
        RULE_PICTURE_TYPES.format(
            min_pictures=schema.PROMPT_MIN_PICTURE_PLATES, max_text_boxes=schema.MAX_TEXT_BOX_PLATES
        )
    )
    rules.append(RULE_LANGUAGE.format(language_name=_language_name(language)))
    if material.get("all_equations_reconstructed"):
        rules.append(RULE_NO_NUMERIC_PLATES)
    parts = [
        GENERATION_INTRO,
        "# 規則\n" + "\n".join(f"- {r}" for r in rules),
        "# 語彙\n" + vocabulary_text(),
        "# 絵の型\n" + picture_type_catalog(),
        "# 図の型と仕様の形\n" + spec_shapes_text(),
        "# 札の target に入れてよい部品のキー（N は 0 から始まる番号。条件付きの部品は描かれるときだけ）\n"
        + overlay_target_keys_text(),
        "# 出力の形\n"
        "{core_message: 文字（この論文の結論を初学者に 1 文で）, key_terms: [文字, …]（その 1 文の鍵の用語・最大 "
        + str(schema.KEY_TERMS_MAX)
        + " つ）, plates: [図 1 枚, …]}",
                "# 図 1 枚の形\n"
        + describe_model(schema.PlateDraftLLM)
        + "\n（spec は上の型ごとの形。caption は説明文。evidence_quotes は節の本文からの逐語引用。）",
        _data_block("素材表（持ち手つき）", prompt_table(material)),
    ]
    keys = tuple(schema.ReviewFinding.model_fields)
    findings = [
        {k: f.get(k) for k in keys if k in f}
        for f in (previous_findings or [])
        if isinstance(f, Mapping)
    ]
    if findings:
        parts.append(
            PREVIOUS_FINDINGS_HEADER
            + REVISE_PRECISION_NOTE
            + "\n"
            + UNTRUSTED_SOURCE_NOTICE
            + "\n```json\n"
            + json.dumps(findings, ensure_ascii=False, indent=1)
            + "\n```"
        )
    return "\n\n".join(parts)


REPAIR_TOO_FEW_PICTURES = (
    "絵の型の図が {min_pictures} 枚に足りませんでした。量の大小・増減・重なり・消える／残るを、"
    "絵の型の欄で表す図に置き換えてください。"
)
REVISE_PRECISION_NOTE = (
    "条件や限定（精密さ）の指摘を受けたら、原稿に専門語を足すのではなく、限界の図の札か、その図の notes に 1 行で補ってください"
    "（notes は学習者に見えますが読み上げません）。「特定の○○に限る」のような限定は、原稿では日常の言葉で 1 回言えば足ります。"
    "伝わり方（clarity）の指摘は、日常の言葉への言い換えや絵の部品の直しで応えてください。"
)
REVISE_WITH_FINDINGS_HEADER = (
    "前回の図に対して、別の読み手が素材と突き合わせて次の指摘を挙げました。"
    "当てはまるものを直して、同じ JSON の形（core_message・key_terms・plates）で図をすべて作り直してください。"
)
#: 作り直しで指摘の付いた図を削らせない（しくみの核心の図が抜けるのを防ぐ）。
REVISE_KEEP_FLAGGED = (
    "指摘の付いた図は、指摘の箇所だけを直して、同じ型・同じ役割（section）で残してください。削らないでください。"
    "問い（question）・限界（limits）・まとめ（summary）の図は、作り直しても 1 枚ずつ必ず残してください（限界の図は 1 枚必ず残す）。"
)
REPAIR_TOO_MANY_TEXT_BOXES = (
    "文の箱の型（glance・premises・chain・lanes・comparison）が {max_text_boxes} 枚を超えていました。"
    "限界は絵 + 札 scope、まとめは結論が見える絵 + 札 pins に置き換え、それ以外の文の箱は絵の型の図に置き換えてください。"
)


REPAIR_SAME_PICTURE_TYPE = (
    "同じ絵の型が 1 本に {max_same} 枚を超えていました。3 枚目以降は、内容に合う別の絵の型に置き換えてください。"
)
REPAIR_MIX_SEPARATE = "mix_separate が 1 本に {max_mix} 枚を超えていました。2 枚目以降は別の絵の型に置き換えてください。"
REPAIR_STAGE_OBJECT_IMAGE = (
    "舞台（stage）の図が、対象そのものの像になっていませんでした。stage の 1 枚を、対象の像の型"
    "（structure_web・nested_zoom・curved_space・apparatus・particle_decay・clump_anatomy など）に置き換えてください。"
    "scene はそれらで描けないときだけにしてください。"
)
REPAIR_ELIMINATION = (
    "elimination が 1 本に {max_elimination} 枚を超えていました。素材が「ある量が打ち消されて消える／式から落ちる」と"
    "述べる 1 枚だけに残し、ほかはその論文に固有の絵に置き換えてください。"
)
REPAIR_SCALE_LAYERS = (
    "scale_layers が 1 本に {max_scale_layers} 枚を超えていました。素材が大小 2 つのスケールの関係を述べる 1 枚だけに"
    "残し、ほかは別の絵の型に置き換えてください。"
)
REPAIR_PEAKS_AGREEMENT = (
    "peaks の原稿・説明文が「両立・整合・一致」と言うのに、絵の山が重なっていませんでした。両立すると言うなら山を重ね"
    "（position をそろえ）、離れているなら原稿を絵と同じことを言う文に直してください。"
)
REPAIR_MODEL_KNOBS = (
    "model_knobs が札の付いた図も含めて 1 本に {max_knobs} 枚を超えていました。理論の模型の調整を論じる図だけに残し、"
    "ほかはその論文に固有の絵に置き換えてください。"
)
REPAIR_MODEL_KNOBS_IN_QUESTION = "問い（question）か結果（result）の図に model_knobs が使われていました。結果そのものが見える絵（山・領域・棒・前後の比較）に置き換えてください。"
REPAIR_SUMMARY_WITHOUT_PINS = (
    "まとめ（summary）の絵に札 pins がありませんでした。結果の図と同じ絵の型・同じ仕様を写し（結果の絵が無いときだけ舞台の絵）、"
    "札の kind を pins にして、問い・やり方・分かったことを、一覧のキーで互いに違う絵の部品に結び付けてください。"
)
REPAIR_LIMITS_WITHOUT_SCOPE = (
    "限界（limits）の絵に札 scope がありませんでした。扱った範囲と扱っていない範囲が 1 枚で見える絵（無いときだけ舞台かしくみの図の写し）に、札の kind を scope にして、"
    "扱った部品を covered、扱っていない範囲を outside の札で書いてください。"
)
REPAIR_POSITION_WORDS = (
    "原稿が部品を位置の言葉（左の・右側・上の図など）で指していました。部品はラベルの言葉で指してください。"
)
REPAIR_MISSING_OVERLAY_WORDS = (
    "札（overlay）の無い図の原稿が「札」「ピン」と言っていました。札を付けるか、原稿からその言い方を外してください。"
)
REPAIR_SUMMARY_MISSING = "まとめ（summary）の図がありませんでした。結論が見える絵（結果の図）に札 pins を付けたまとめの図を 1 枚入れてください。"
REPAIR_SAME_TYPE_TOTAL = (
    "同じ絵の型が、札の付いた図も含めて 1 本に {max_total} 枚を超えていました。本編の図を別の絵の型に置き換えてください"
    "（まとめは結果の絵、限界は扱った範囲と扱っていない範囲が描かれた絵を土台にしてください）。"
)
REPAIR_FIELD_MAP = (
    "field_map が 1 本に {max_field_map} 枚を超えていました。素材が「場」と言う 1 枚だけに残し、点の集まりは点が見える型か markers の points で描いてください。"
)
REPAIR_PINS_DUPLICATE_TARGET = (
    "pins の札が同じ部品に 2 本以上刺さっていました。問い → 問いの対象、やり方 → 手続・測定、分かったこと → 結果を示す部品、のように互いに違う部品に刺してください。"
)
REPAIR_MESH_FLAT = "mesh_scales の棒の高さ（level）が全部同じでした。素材が述べる大きさごとの強さの違いを、棒の高さの違いで描いてください。"
REPAIR_COMPARISON_INDISTINCT = (
    "比べる図で、比べる 2 つの描き分けの欄が全部同じでした。素材が違うと述べる欄を違う値にし、原稿でその違いを言ってください。"
    "違いが無いなら比べる図にしないでください。"
)
REPAIR_ABBREVIATION_REPEATED = (
    "原稿で同じ略語・記号を 3 回以上読み上げていました。初出で何であるかを日本語で言い、以後はその日本語の呼び名で呼んでください。"
)
REPAIR_RESULT_LABEL_UNDEFINED = (
    "結果（result）の図の中心の量が、それより前の図で定義されていませんでした。前のことば（term）の図で、その量を見せる絵の部品の"
    "ラベルとして 1 回定義し、何を数えた・比べた・測ったものかを原稿で 1 文で言ってください。"
)
REPAIR_RESULT_LABEL_UNDEFINED_WORD = "結果の図の「{word}」が前の図で定義されていません。"
REPAIR_QUESTION_FORK_MISSING = (
    "question_fork（大きな問いの分かれ道）がありませんでした。素材の導入・要旨・結論に何と何を見分けたいかが書かれていれば、"
    "舞台の次に 1 枚入れてください。候補が 2 つ以上取れないときは、舞台の原稿で「分かると何が決まるか」を 1 文で言ってください。"
)
REPAIR_SCOPE_COVERS_ALL = (
    "限界の図の covered の札が、絵の全部の部品を指していました。扱った範囲に当たる部品を 1〜2 個だけ covered にし、"
    "扱っていない範囲は outside の札で書いてください。"
)
REPAIR_STAGE_MOTIVATION = (
    "舞台の原稿に、なぜ調べるのか（分かると何が決まるのか・何ができるようになるのか）がありませんでした。"
    "2 文目までに、この論文に固有のことを素材の語で 1 文で言い切ってください。"
)
REPAIR_QUESTION_FORK_OVER = (
    "question_fork が札付きも含めて 1 本に {max_fork} 枚を超えていました。舞台か問いの 1 枚と、結果での再掲 1 枚だけにしてください"
    "（まとめ・限界が分かれ道の絵なら、別の絵を土台にする）。"
)
REPAIR_OVERLAY_NARRATION_META = (
    "札の付いた図の原稿が「札」「ピン」を何度も言っていました。札やピンを主語にせず、問い・やり方・分かったこと・範囲の中身を言ってください。"
)
REPAIR_OVERLAY_TEXT_LONG = (
    "札の文字が長すぎました。label は {label_max} 字まで、line は {line_max} 字までにしてください（長い line は消えます）。"
)
REPAIR_PINS_ON_SIBLINGS = (
    "pins の 3 本が、同じ型の兄弟部品にだけ刺さっていました。問い → 基準・比べる相手、やり方 → 手続・測定、"
    "分かったこと → 結果、のように別の種類の部品に刺してください（無ければ target を空に）。"
)
REPAIR_ELIMINATION_LABEL_LONG = "elimination の tokens のラベルが {max_chars} 字を超えていました。短い名前にしてください。"
REPAIR_MODEL_KNOBS_TOO_MANY = "model_knobs のつまみが 1 台 {max_knobs} 個を超えていました。論じる量だけに絞ってください。"
REPAIR_STOCK_PHRASE = "原稿に同じ決まり文句（「さっきの絵」など）が何度も出ていました。前の絵とつなぐ言い方は 1 本に 1 回までにし、言い回しを変えてください。"
REPAIR_KEY_TERM_UNDEFINED = (
    "鍵の用語が、ことば（term）の図の題かラベルに出ていませんでした。鍵の用語をそれぞれ 1 枚のことばの図で、絵の部品のラベルとして定義してください。"
)
REPAIR_KEY_TERM_UNDEFINED_WORD = "鍵の用語「{word}」を定義することばの図がありません。"
REPAIR_RESULT_LACKS_KEY_TERMS = "結果（result）の図の原稿に鍵の用語が 1 つもありませんでした。結論の 1 文を、鍵の用語を使って結果の図で言ってください。"
REPAIR_RESULT_MEANING_MISSING = (
    "結果の図の原稿の最後の文が、結果の意味を言っていませんでした。最後の 1 文で「だから何が良くなったか／何がまだ決まらないか」を言い、"
    "効果なし・変わらないなら、それが安心なのか課題なのかを言ってください。"
    "両方を 1 文に詰め込まず、どちらか一方を短い 1 文で言ってください。"
)
REPAIR_NEAR_DUPLICATE = "同じ絵の型で、ほぼ同じ仕様の図が 2 枚ありました。2 枚目は、その論文に固有の別の絵に置き換えてください。"
REPAIR_SINGLE_PICTURE_OVER = "scatter_pair か sky_shells が、札の付いていない図で 1 本に 2 枚以上ありました。1 枚だけにしてください。"
REPAIR_PINS_MISSING_TAG = "まとめの札（pins）は、問い・やり方・分かったことの 3 つとも出してください。"
REPAIR_PINS_MISSING_TAG_NAME = "まとめの札に「{name}」がありません。"
REPAIR_RELATION_CONFLICT = (
    "山・領域の relation（絵）と、原稿・題・説明文の言葉が食い違っていました。"
    "直し方: 原稿を正とし、relation を原稿に合わせて付け直してください。基準（baseline）は「本当の値・入力した値・比べる相手」の側、"
    "ずれる・狭まるのは原稿でそう言っている側です。"
)
REPAIR_RELATION_CONFLICT_WORD = "「{word}」が絵（relation）と食い違っています。"
#: 山・領域ごとの突き合わせの食い違い（「『ラベル』: 語」の形）。
REPAIR_RELATION_CONFLICT_ITEM = "{item} が、その山・領域の relation と食い違っています。"
REPAIR_QUESTION_SHOWS_ANSWER = "問いの図に答え（結果の値や結論を示す部品）が描かれていました。問いの図からは外し、結果の図で見せてください。"
REPAIR_KANJI_DECIMAL = "原稿に漢数字の小数（「〇点六」など）がありました。算用数字（「0.6」）で書いてください。"
REPAIR_GLANCE_WITH_PINS = "札 pins の付いたまとめの図があるのに、glance も作られていました。glance を外してください。"
REPAIR_MIX_IN_QUESTION_RESULT = (
    "問い（question）か結果（result）の図に mix_separate が使われていました。問いと結果は、比べる相手が目に見える"
    "別の絵の型（peaks・plane_regions・curve_window・particle_decay など）で描いてください。"
)
REPAIR_PEAKS_INDISTINCT = (
    "peaks の山がすべて同じ位置・幅・高さで、比べる基準（reference_label）もありませんでした。素材が違うと述べる欄は"
    "違う値にし、ほぼ同じと述べるときは reference_label に比べる基準を入れてください。"
)
REPAIR_DECAY_EMPTY_PARTS = (
    "particle_decay の親（parent）の parts がすべて空でした。素材に構成要素の名前が書かれていれば parts に入れてください"
    "（書かれていなければ空のままでかまいません）。"
)
#: 構成の違反の語（``validator.COMPOSITION_ISSUES``）→ 作り直しの理由の文。
_COMPOSITION_REPAIR_TEXTS = {
    "same_picture_type_over": lambda: REPAIR_SAME_PICTURE_TYPE.format(max_same=schema.MAX_SAME_PICTURE_TYPE),
    "mix_separate_over": lambda: REPAIR_MIX_SEPARATE.format(max_mix=schema.MAX_MIX_SEPARATE_PLATES),
    "stage_not_object_image": lambda: REPAIR_STAGE_OBJECT_IMAGE,
    "glance_with_pins": lambda: REPAIR_GLANCE_WITH_PINS,
    "mix_separate_in_question_or_result": lambda: REPAIR_MIX_IN_QUESTION_RESULT,
    "peaks_indistinct": lambda: REPAIR_PEAKS_INDISTINCT,
    "particle_decay_empty_parts": lambda: REPAIR_DECAY_EMPTY_PARTS,
    "elimination_over": lambda: REPAIR_ELIMINATION.format(max_elimination=schema.MAX_ELIMINATION_PLATES),
    "scale_layers_over": lambda: REPAIR_SCALE_LAYERS.format(max_scale_layers=schema.MAX_SCALE_LAYERS_PLATES),
    "peaks_agreement_mismatch": lambda: REPAIR_PEAKS_AGREEMENT,
    "model_knobs_over": lambda: REPAIR_MODEL_KNOBS.format(max_knobs=schema.MAX_MODEL_KNOBS_PLATES),
    "model_knobs_in_question_or_result": lambda: REPAIR_MODEL_KNOBS_IN_QUESTION,
    "summary_without_pins": lambda: REPAIR_SUMMARY_WITHOUT_PINS,
    "limits_without_scope": lambda: REPAIR_LIMITS_WITHOUT_SCOPE,
    "narration_position_words": lambda: REPAIR_POSITION_WORDS,
    "narration_mentions_missing_overlay": lambda: REPAIR_MISSING_OVERLAY_WORDS,
    "summary_missing": lambda: REPAIR_SUMMARY_MISSING,
    "same_picture_type_with_overlay_over": lambda: REPAIR_SAME_TYPE_TOTAL.format(max_total=schema.MAX_SAME_TYPE_WITH_OVERLAY),
    "field_map_over": lambda: REPAIR_FIELD_MAP.format(max_field_map=schema.MAX_FIELD_MAP_PLATES),
    "pins_duplicate_target": lambda: REPAIR_PINS_DUPLICATE_TARGET,
    "mesh_scales_flat": lambda: REPAIR_MESH_FLAT,
    "comparison_indistinct": lambda: REPAIR_COMPARISON_INDISTINCT,
    "abbreviation_repeated": lambda: REPAIR_ABBREVIATION_REPEATED,
    "result_label_undefined": lambda: REPAIR_RESULT_LABEL_UNDEFINED,
    "scope_covers_all": lambda: REPAIR_SCOPE_COVERS_ALL,
    "stage_motivation_missing": lambda: REPAIR_STAGE_MOTIVATION,
    "question_fork_over": lambda: REPAIR_QUESTION_FORK_OVER.format(max_fork=schema.MAX_QUESTION_FORK_PLATES),
    "overlay_narration_meta": lambda: REPAIR_OVERLAY_NARRATION_META,
    "overlay_text_too_long": lambda: REPAIR_OVERLAY_TEXT_LONG.format(
        label_max=schema.OVERLAY_LABEL_DISPLAY_MAX, line_max=schema.OVERLAY_LINE_DISPLAY_MAX
    ),
    "pins_on_siblings": lambda: REPAIR_PINS_ON_SIBLINGS,
    "elimination_label_too_long": lambda: REPAIR_ELIMINATION_LABEL_LONG.format(
        max_chars=schema.ELIMINATION_TOKEN_LABEL_MAX
    ),
    "model_knobs_too_many_knobs": lambda: REPAIR_MODEL_KNOBS_TOO_MANY.format(max_knobs=schema.MODEL_KNOBS_DISPLAY_MAX),
    "stock_phrase_repeated": lambda: REPAIR_STOCK_PHRASE,
    "key_term_undefined": lambda: REPAIR_KEY_TERM_UNDEFINED,
    "result_lacks_key_terms": lambda: REPAIR_RESULT_LACKS_KEY_TERMS,
    "result_meaning_missing": lambda: REPAIR_RESULT_MEANING_MISSING,
    "near_duplicate_picture": lambda: REPAIR_NEAR_DUPLICATE,
    "single_picture_type_over": lambda: REPAIR_SINGLE_PICTURE_OVER,
    "pins_missing_tag": lambda: REPAIR_PINS_MISSING_TAG,
    "relation_narration_conflict": lambda: REPAIR_RELATION_CONFLICT,
    "question_shows_answer": lambda: REPAIR_QUESTION_SHOWS_ANSWER,
    "kanji_decimal_in_narration": lambda: REPAIR_KANJI_DECIMAL,
}


def build_too_few_pictures_prompt(
    min_pictures: int,
    *,
    too_few: bool = True,
    too_many_text_boxes: bool = False,
    max_text_boxes: int | None = None,
    composition: Iterable[str] | None = None,
    undefined_labels: Iterable[str] | None = None,
    undefined_key_terms: Iterable[str] | None = None,
    missing_pins: Iterable[str] | None = None,
    relation_words: Iterable[str] | None = None,
    previous: Iterable[Mapping[str, Any]] | None = None,
    dropped: Iterable[Mapping[str, Any]] | None = None,
    core_message: str = "",
    key_terms: Iterable[str] | None = None,
) -> str:
    """絵の型が足りない／文の箱の型が多すぎる／構成の規則に違反するときの 1 回だけの作り直し指示
    （理由は該当するものだけ。``composition`` は ``validator.composition_issues`` の語）。

    ``previous``（前回の出力の図）を渡すと、それを添えて「当てはまる図だけを直す」指示にする（IK-1466）。
    ``dropped`` は、その中で機械検査に落ちた図と理由。``core_message`` / ``key_terms`` は前回の結論の 1 文と
    鍵の用語（指摘が鍵の用語を名指しするのに、前回何を選んだかが見えないと別の結論に変わる — IK-1506）。"""
    reasons = []
    if too_few:
        reasons.append(REPAIR_TOO_FEW_PICTURES.format(min_pictures=int(min_pictures)))
    if too_many_text_boxes:
        limit = schema.MAX_TEXT_BOX_PLATES if max_text_boxes is None else int(max_text_boxes)
        reasons.append(REPAIR_TOO_MANY_TEXT_BOXES.format(max_text_boxes=limit))
    for issue in composition or ():
        text = _COMPOSITION_REPAIR_TEXTS.get(str(issue))
        if text is not None:
            reasons.append(text())
    for word in undefined_labels or ():
        reasons.append(REPAIR_RESULT_LABEL_UNDEFINED_WORD.format(word=str(word)[: schema.SHORT_TEXT_MAX_CHARS]))
    for word in relation_words or ():
        text = str(word)[: schema.LINE_TEXT_MAX_CHARS]
        if text.startswith("「"):
            reasons.append(REPAIR_RELATION_CONFLICT_ITEM.format(item=text))
        else:
            reasons.append(REPAIR_RELATION_CONFLICT_WORD.format(word=text[: schema.SHORT_TEXT_MAX_CHARS]))
    for name in missing_pins or ():
        reasons.append(REPAIR_PINS_MISSING_TAG_NAME.format(name=str(name)[: schema.SHORT_TEXT_MAX_CHARS]))
    for word in undefined_key_terms or ():
        reasons.append(REPAIR_KEY_TERM_UNDEFINED_WORD.format(word=str(word)[: schema.SHORT_TEXT_MAX_CHARS]))
    lines = _dropped_lines(dropped or ())
    if lines:
        reasons.append("次の図は機械検査で落ちました。理由を直してください:\n" + "\n".join(lines))
    tail = _previous_output_block(previous, core_message, key_terms)
    return "\n".join(reasons) + "\n\n規則を守って、同じ JSON の形（core_message・key_terms・plates）で図を作り直してください。" + tail


REPAIR_KEEP_THE_REST = (
    "前回の出力を下に付けます。上の理由に当てはまる図だけを直し（足りない図は足し）、当てはまらない図は変えずにそのまま、"
    "全部の図を返してください。結論の 1 文（core_message）と鍵の用語（key_terms）も、理由に当てはまらなければ前回のまま返してください。"
)


def _core_payload(core_message: Any, key_terms: Iterable[str] | None) -> dict[str, Any]:
    return {
        "core_message": str(core_message or "").strip(),
        "key_terms": [str(t) for t in key_terms or () if str(t).strip()],
    }


def _previous_output_block(
    previous: Iterable[Mapping[str, Any]] | None, core_message: str = "", key_terms: Iterable[str] | None = None
) -> str:
    """前回の出力（結論の 1 文・鍵の用語・素材の持ち手と逐語引用つきの図）。図が無ければ空。
    AI の出力なので untrusted 区画に置く。"""
    plates = [dict(p) for p in previous or () if isinstance(p, Mapping)]
    if not plates:
        return ""
    return REPAIR_KEEP_THE_REST + "\n\n" + _data_block(
        "前回の出力", {**_core_payload(core_message, key_terms), "plates": plates}
    )


def _dropped_lines(dropped: Iterable[Mapping[str, Any]]) -> list[str]:
    return [
        f"- 「{str(item.get('title') or '（題なし）')}」: {str(item.get('reason') or '')}"
        for item in dropped
        if isinstance(item, Mapping)
    ]


#: 作り直しで前回の図を渡すときに載せる図のキー（出所は持ち手ではなく解決済みの表示なので渡さない。
#: ``order`` は出力の形に無いキーなので図の中に混ぜず、外側の ``plate_order`` で渡す — IK-1511）。
_REVISION_PLATE_KEYS = (
    "plate_type", "section", "title", "spec", "caption", "narration", "general_note", "overlay", "notes",
)


def build_revision_prompt(
    plates: Iterable[Mapping[str, Any]],
    findings: Iterable[Mapping[str, Any]],
    *,
    core_message: str = "",
    key_terms: Iterable[str] | None = None,
) -> str:
    """照合の指摘を添えた 1 回だけの作り直し指示。

    前回の結論の 1 文・鍵の用語・図（``plate_order`` で指摘と対応）と指摘を並べる。指摘は AI の出力で、
    素材の逐語を含むので untrusted 区画に隔離する。
    """
    keys = tuple(schema.ReviewFinding.model_fields)
    payload = [{k: f.get(k) for k in keys if k in f} for f in findings if isinstance(f, Mapping)]
    previous = [
        {"plate_order": p.get("order"), "plate": {k: p.get(k) for k in _REVISION_PLATE_KEYS if k in p}}
        for p in plates
        if isinstance(p, Mapping)
    ]
    return (
        REVISE_WITH_FINDINGS_HEADER
        + REVISE_KEEP_FLAGGED
        + REVISE_PRECISION_NOTE
        + "\n\n"
        + _data_block("前回の図", {**_core_payload(core_message, key_terms), "plates": previous})
        + "\n\n"
        + _data_block("照合の指摘", payload)
        + "\n\nplate_order は指摘との対応を示す番号です。出力の図には書かないでください。"
        "結論の 1 文（core_message）と鍵の用語（key_terms）は、指摘に当てはまらなければ前回のまま返してください。"
        "出所（source_handles）と逐語引用（evidence_quotes）も、最初の指示どおりに付け直してください。"
    )


def build_repair_prompt(
    dropped: Iterable[Mapping[str, Any]],
    previous: Iterable[Mapping[str, Any]] | None = None,
    core_message: str = "",
    key_terms: Iterable[str] | None = None,
) -> str:
    """全部の図が検査で落ちたときの 1 回だけの作り直し指示（理由は事実文。``previous`` は前回の出力の図）。"""
    body = "\n".join(_dropped_lines(dropped)) or "- （理由は記録されていません）"
    return (
        "前回の図は、すべて機械検査で落ちました。落ちた理由:\n"
        f"{body}\n\n"
        "規則を守って、同じ JSON の形（core_message・key_terms・plates）で図を作り直してください。"
    ) + _previous_output_block(previous, core_message, key_terms)


def build_verification_prompt(plates: Iterable[Mapping[str, Any]], material: Mapping[str, Any]) -> str:
    """照合の 1 コールの user メッセージ本文（図の可視テキストと素材だけ）。"""
    from core.visual_explainer.validator import plate_visible_text

    visible = []
    for p in plates:
        if not isinstance(p, Mapping):
            continue
        entry: dict[str, Any] = {"plate_order": int(p.get("order") or 0), "text": plate_visible_text(p)}
        if str(p.get("general_note") or "").strip():
            entry["general_note"] = str(p.get("general_note"))
        if schema.is_picture_type(p.get("plate_type")):
            # 絵の欄の値（幅・位置・消える／残るなど）は文字列だけでは読めないので、型と仕様をそのまま渡す。
            entry["picture_type"] = str(p.get("plate_type"))
            entry["picture_fields"] = p.get("spec") if isinstance(p.get("spec"), Mapping) else {}
            if schema.overlay_is_active(p.get("overlay")):
                entry["section"] = str(p.get("section") or "")
                entry["overlay"] = p.get("overlay")
        elif schema.is_freeform_type(p.get("plate_type")):
            # 自由に描いた図: 形は渡せないので、描かれているものの説明（alt）を添える。
            spec = p.get("spec") if isinstance(p.get("spec"), Mapping) else {}
            entry["picture_type"] = "freeform"
            entry["picture_fields"] = {"alt": str(spec.get("alt") or "")}
        visible.append(entry)
    parts = [
        VERIFY_INTRO,
        "# 規則\n" + "\n".join(f"- {r}" for r in VERIFY_RULES),
        "# 指摘 1 件の形\n" + describe_model(schema.ReviewFinding),
        _data_block("図の可視テキスト", visible),
        _data_block("素材表", prompt_table(material)),
    ]
    return "\n\n".join(parts)


__all__ = [
    "GENERATION_RULES",
    "RULE_CONDITIONS",
    "RULE_ESTIMATE",
    "RULE_HANDLES_ONLY",
    "RULE_KEEP_REMAINDER",
    "RULE_NARRATION",
    "RULE_NO_NUMERIC_PLATES",
    "RULE_NO_VERIFICATION_STATE",
    "RULE_NO_WIDENING",
    "RULE_ONE_POINT",
    "RULE_AUDIENCE",
    "RULE_PICTURE_TYPES",
    "RULE_TERM_PLATES",
    "RULE_GENERAL_NOTE",
    "RULE_SCHEMATIC",
    "VERIFY_RULE_GENERAL",
    "VERIFY_RULE_PICTURE",
    "build_revision_prompt",
    "RULE_MOTIVATION",
    "RULE_UNEXPLAINED_WORDS",
    "RULE_SPOKEN_SYMBOLS",
    "RULE_ONE_SCENE",
    "REPAIR_RELATION_CONFLICT_ITEM",
    "REVISE_PRECISION_NOTE",
    "VERIFY_RULE_EMPTY_TARGET",
    "VERIFY_RULE_OMISSION_SCOPE",
    "VERIFY_RULE_GENERATION_POLICY",
    "VERIFY_RULE_RELATION",
    "REPAIR_KANJI_DECIMAL",
    "REPAIR_QUESTION_SHOWS_ANSWER",
    "REPAIR_RELATION_CONFLICT_WORD",
    "REPAIR_RELATION_CONFLICT",
    "RULE_NUMERALS",
    "RULE_QUESTION_NO_ANSWER",
    "RULE_RESULT_TYPE_BY_PREDICATE",
    "RULE_RELATION",
    "VERIFY_RULE_TITLE_DRAWN",
    "VERIFY_RULE_MOTIVATION_IN_NARRATION",
    "REPAIR_PINS_MISSING_TAG_NAME",
    "REPAIR_PINS_MISSING_TAG",
    "REPAIR_SINGLE_PICTURE_OVER",
    "REPAIR_NEAR_DUPLICATE",
    "REPAIR_RESULT_MEANING_MISSING",
    "RULE_TITLE_DRAWN",
    "RULE_NO_REUSE",
    "REPAIR_RESULT_LACKS_KEY_TERMS",
    "REPAIR_KEY_TERM_UNDEFINED_WORD",
    "REPAIR_KEY_TERM_UNDEFINED",
    "REPAIR_STOCK_PHRASE",
    "RULE_PEAKS_REFERENCE_POSITION",
    "RULE_CORE_MESSAGE",
    "VERIFY_RULE_UNEXPLAINED_TERMS",
    "REPAIR_MODEL_KNOBS_TOO_MANY",
    "REPAIR_ELIMINATION_LABEL_LONG",
    "REPAIR_PINS_ON_SIBLINGS",
    "REPAIR_OVERLAY_TEXT_LONG",
    "REPAIR_OVERLAY_NARRATION_META",
    "REPAIR_QUESTION_FORK_OVER",
    "REPAIR_STAGE_MOTIVATION",
    "RULE_MODEL_KNOBS_NAMES",
    "RULE_ELIMINATION_LABELS",
    "RULE_EXPLAIN_TERMS",
    "RULE_SCOPE_BASE",
    "RULE_PINS_KINDS",
    "RULE_OVERLAY_TEXT_LENGTH",
    "RULE_OVERLAY_NARRATION",
    "RULE_MOTIVATION_STATEMENT",
    "REPAIR_SCOPE_COVERS_ALL",
    "REPAIR_QUESTION_FORK_MISSING",
    "REPAIR_RESULT_LABEL_UNDEFINED_WORD",
    "REPAIR_RESULT_LABEL_UNDEFINED",
    "RULE_SCOPE_COVERED",
    "RULE_ELIMINATION_USE",
    "RULE_DEFINE_CENTRAL_QUANTITY",
    "VERIFY_RULE_PINS_MATCH",
    "REPAIR_ABBREVIATION_REPEATED",
    "REPAIR_COMPARISON_INDISTINCT",
    "REPAIR_MESH_FLAT",
    "REPAIR_PINS_DUPLICATE_TARGET",
    "REPAIR_FIELD_MAP",
    "REPAIR_SAME_TYPE_TOTAL",
    "RULE_TEXT_DIAGRAMS_LAST",
    "RULE_TERM_BUDGET",
    "RULE_ABBREVIATIONS",
    "RULE_COMPARISON_DIFFERENCE",
    "RULE_PINS_TARGETS",
    "RULE_SAME_TYPE_TOTAL",
    "RULE_FIELD_MAP_USE",
    "RULE_MOTIVATION_FORK",
    "RULE_QUESTION_FORK",
    "VERIFY_RULE_TITLE_STAGE",
    "REPAIR_SUMMARY_MISSING",
    "REPAIR_MISSING_OVERLAY_WORDS",
    "REPAIR_POSITION_WORDS",
    "RULE_TITLE_AND_STAGE",
    "RULE_SUMMARY_REQUIRED",
    "RULE_NARRATION_OVERLAY_WORDS",
    "RULE_NARRATION_NO_POSITION",
    "overlay_target_keys_text",
    "VERIFY_RULE_DRAWN_KIND",
    "REPAIR_LIMITS_WITHOUT_SCOPE",
    "REPAIR_SUMMARY_WITHOUT_PINS",
    "REPAIR_MODEL_KNOBS_IN_QUESTION",
    "REPAIR_MODEL_KNOBS",
    "RULE_MODEL_KNOBS_USE",
    "RULE_DRAWN_KIND",
    "VERIFY_RULE_PICTURE_NARRATION",
    "REPAIR_PEAKS_AGREEMENT",
    "REPAIR_SCALE_LAYERS",
    "REPAIR_ELIMINATION",
    "RULE_NARRATION_POINTING",
    "RULE_CORE_CONCEPTS",
    "RULE_PICTURE_MATCHES_NARRATION",
    "VERIFY_RULE_OVERLAY",
    "REPAIR_DECAY_EMPTY_PARTS",
    "REPAIR_PEAKS_INDISTINCT",
    "REPAIR_MIX_IN_QUESTION_RESULT",
    "REPAIR_GLANCE_WITH_PINS",
    "RULE_OVERLAY",
    "RULE_STAGE_RESULT_DISTINCT",
    "RULE_LABEL_COUNT",
    "RULE_ANALOGY_TYPES",
    "RULE_LABEL_NAMES",
    "REPAIR_STAGE_OBJECT_IMAGE",
    "REPAIR_MIX_SEPARATE",
    "REPAIR_SAME_PICTURE_TYPE",
    "RULE_SHAPE_TALK",
    "RULE_NARRATION_REPETITION",
    "RULE_RESULT_NEWS",
    "RULE_GRAPH_AFTER_IMAGE",
    "VERIFY_RULE_OBJECT_IMAGE",
    "RULE_OBJECT_IMAGE_FIELDS",
    "RULE_OBJECT_IMAGE_GUIDE",
    "RULE_PICTURE_LIMITS_SUMMARY",
    "RULE_NO_TRIPLE_TYPE",
    "RULE_STAGE_OBJECT_IMAGE",
    "RULE_OBJECT_IMAGE_FIRST",
    "RULE_RESULT_COMPARISON",
    "RULE_NOTES_FOR_LEARNERS",
    "REVISE_KEEP_FLAGGED",
    "build_too_few_pictures_prompt",
    "picture_type_catalog",
    "RULE_QUOTES",
    "RULE_VOCAB",
    "VERIFY_RULES",
    "VERIFY_RULE_EMPTY",
    "VERIFY_RULE_FIELDS",
    "VERIFY_RULE_SCOPE",
    "build_generation_prompt",
    "build_repair_prompt",
    "build_verification_prompt",
    "describe_model",
    "spec_shapes_text",
]
