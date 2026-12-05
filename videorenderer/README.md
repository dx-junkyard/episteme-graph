# video-renderer（論文の図解の動画を描画する隔離コンテナ）

論文の図解（PV層）の承認済みの図を、図ごとの読み上げ音声と合わせて 1 本の MP4 にするサーバです。
正本は `docs/features/paper_visual_explainer_design.md` §17（とくに §17.2 工夫・§17.3 部品のキー・§17.6）。

- 絵は共有レンダラ `frontend/public/js/paper-plates.js` / `css/paper-plates.css` をイメージのビルド時に
  そのまま COPY して描きます（**複製を書かない**）。舞台は `stage/stage.html` + `stage.js` + `stage.css`。
- 1 文（beat）= 1 コマ。`PaperPlates.applyBeat` で「いまの文が述べる部品」を強調し、まだ話していない部品は
  薄い影にします。コマの長さは `PaperPlates.beatDurations`（音声の実測の長さを文字数の比で按分・下限 1.2 秒）。
- ffmpeg で「コマ + 音声」を図ごとの区間にし、冒頭の札（無音 2.5 秒）と図のあいだの間（0.6 秒・前のコマを保持）を
  入れて結合します（H.264 yuv420p・AAC・25fps・`+faststart`）。
- ブラウザは `file://` 以外の読み込みを止めます。KaTeX（0.16.11）とフォント（Noto CJK）もイメージに同梱です。

## 契約

- `GET /health` → `{"ok": true}`
- `POST /render` `{title, language: "ja"|"en", width, height, plates: [{plate, beats: [{text, focus, emphasis}], audio_base64}]}`
  → `{"ok": true, "video_base64", "duration_ms"}` / 失敗は `{"ok": false, "error"}`（ffmpeg の失敗は stderr の末尾）。
  `plate` は学習者向け投影の 1 枚（図の仕様は `plate_spec`）。上限: 図 12 枚・リクエスト 64MB・幅 640〜1920・高さ 360〜1080（偶数）。
  同時に 1 件だけ処理し、処理中の 2 件目は 503 で返します。

## compose での配線

`docker-compose.yml` のサービス `video-renderer`（ビルドコンテキストはリポジトリのルート、取り込むファイルは
`Dockerfile.dockerignore` で絞る）。ポートを公開せず、外へ出られない内部ネットワーク `render-internal` にだけ参加します
（`cap_drop: [ALL]`・`no-new-privileges`・`tmpfs: /tmp`・`mem_limit`・`pids_limit`・`shm_size`）。api-server は
`VIDEO_RENDERER_URL`（既定 `http://video-renderer:8090`）で到達し、`depends_on` には入れません。

## 単体で動かす

```bash
docker build -f videorenderer/Dockerfile -t episteme-graph-video-renderer:dev .
docker run --rm -d --name pv-video-renderer-dev -p 127.0.0.1:18090:8090 \
  --cap-drop ALL --security-opt no-new-privileges:true --shm-size 1g --tmpfs /tmp \
  episteme-graph-video-renderer:dev
curl -s 127.0.0.1:18090/health
```

静的なガードレールと純関数のテストは `backend/tests/test_videorenderer_static.py`。
