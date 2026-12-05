# video-renderer — 論文の図解（PV層）の音声解説つき動画を描画する隔離コンテナ。
# 正本: docs/features/paper_visual_explainer_design.md §17.6。
#
# ビルドコンテキストはリポジトリのルート（共有レンダラ frontend/public/js/paper-plates.js と
# css/paper-plates.css を **そのまま COPY** するため。レンダラの複製を書かない）。
#   docker build -f videorenderer/Dockerfile -t episteme-graph-video-renderer:dev .
# 取り込むファイルは videorenderer/Dockerfile.dockerignore で絞る（BuildKit がこの Dockerfile 専用に読む）。
#
# ネットワーク・ports は compose 側で制限する（内部ネットワーク render-internal だけ・ポート非公開）。
FROM python:3.11-slim-bookworm

ARG PLAYWRIGHT_VERSION=1.48.0
ARG KATEX_VERSION=0.16.11
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# ffmpeg・日本語フォント（Noto CJK）・Chromium とその依存。
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-noto-cjk fonts-noto-core curl ca-certificates \
    && pip install --no-cache-dir "playwright==${PLAYWRIGHT_VERSION}" \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache

# KaTeX（画面と同じ版）。ビルド時にだけ取得し、実行時は外へ出ない。
RUN mkdir -p /tmp/katex-src /app/stage/katex \
    && curl -fsSL "https://registry.npmjs.org/katex/-/katex-${KATEX_VERSION}.tgz" -o /tmp/katex-src/katex.tgz \
    && tar -xzf /tmp/katex-src/katex.tgz -C /tmp/katex-src \
    && cp /tmp/katex-src/package/dist/katex.min.js /tmp/katex-src/package/dist/katex.min.css /app/stage/katex/ \
    && cp -r /tmp/katex-src/package/dist/fonts /app/stage/katex/fonts \
    && rm -rf /tmp/katex-src \
    && useradd --create-home --uid 10002 renderer

WORKDIR /app
COPY videorenderer/server.py /app/server.py
COPY videorenderer/stage/ /app/stage/
# 共有レンダラ（学習画面・管理画面と同じファイル）。
COPY frontend/public/js/math-macros.js /app/stage/math-macros.js
COPY frontend/public/js/paper-plates.js /app/stage/paper-plates.js
COPY frontend/public/js/paper-plates-chart.js /app/stage/paper-plates-chart.js
COPY frontend/public/js/paper-plates-space.js /app/stage/paper-plates-space.js
COPY frontend/public/js/paper-plates-matter.js /app/stage/paper-plates-matter.js
COPY frontend/public/css/paper-plates.css /app/stage/paper-plates.css

ENV VIDEO_RENDERER_STAGE_DIR=/app/stage \
    VIDEO_RENDERER_TMP=/tmp \
    VIDEO_RENDERER_PORT=8090
USER renderer
EXPOSE 8090
CMD ["python", "-I", "/app/server.py"]
