"""OpenAI 互換の proxy — 製品側の LLM 呼び出しを Claude Code の頭脳（mailbox）へ回す。

砂場の api-server に ``OPENAI_BASE_URL=http://host.docker.internal:8090/v1`` を渡すと、製品コードを変えずに
chat.completions（テキスト / JSON モード / JSON Schema の構造化出力）がここへ届く。要求は mailbox に
kind="product" で置き、Claude Code の子エージェントが応える。埋め込み・音声は Claude では作れないので
本物の OpenAI へ素通しする（鍵は .env の LLM_API_KEY。残高が無ければ上流のエラーをそのまま返す）。
vision（image_url 付きメッセージ）は v1 未対応で 400 を返す（製品側は縮退する）。

起動: backend/.venv/bin/python uxsim/sandbox/claude_proxy.py --port 8090
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

from uxsim.mailbox import Mailbox, MailboxError, MailboxTimeout, default_root  # noqa: E402

app = FastAPI(title="uxsim claude proxy")
BOX = Mailbox(default_root())
STATS = {"chat": 0, "embeddings": 0, "vision_rejected": 0, "errors": 0}


def _env(key: str) -> str:
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""


def _has_image(messages: list) -> bool:
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


def _schema_note(response_format) -> str:
    if not isinstance(response_format, dict):
        return ""
    if response_format.get("type") == "json_object":
        return "応答は JSON オブジェクトだけを返す（前後に文章を付けない）。"
    if response_format.get("type") == "json_schema":
        schema = (response_format.get("json_schema") or {}).get("schema") or {}
        return "応答は次の JSON Schema に**厳密に**従う JSON だけを返す（前後に文章を付けない）:\n" + json.dumps(schema, ensure_ascii=False)
    return ""


def _slim_response_format(response_format):
    """要求ファイルに書く response_format。スキーマ本体は note に 1 回だけ置き、ここは指紋に替える（冪等）。

    頭脳は ``brain show`` で note を読む（response_format は先頭しか出ない）。両方に書くと 1 件が倍近くになる（IK-1471）。
    """
    import hashlib
    js = response_format.get("json_schema") if isinstance(response_format, dict) else None
    if not isinstance(js, dict) or "schema" not in js:
        return response_format
    slim = {k: v for k, v in js.items() if k != "schema"}
    raw = json.dumps(js["schema"], ensure_ascii=False, sort_keys=True)
    slim["schema_in_note_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return {**response_format, "json_schema": slim}


# 応答の再利用（2026-11-27）: api-server が落ちて解析を再開すると、段の頭から同じ要求が出直す。同じ messages +
# response_format の要求には、以前の頭脳の応答をそのまま返す（頭脳の使用量を二重に使わない）。環境変数
# UXSIM_PROXY_CACHE_AFTER=<seq>（その seq より後の req/res だけを材料にする。未設定なら無効）。
_CACHE: dict = {}


def _cache_key(messages, response_format) -> str:
    import hashlib
    return hashlib.sha256(json.dumps([messages, _slim_response_format(response_format)], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _cache_load() -> None:
    import os
    after = os.environ.get("UXSIM_PROXY_CACHE_AFTER")
    if not after:
        return
    for req in sorted(BOX.root.glob("req-*.json")):
        try:
            seq = int(req.stem.split("-")[1])
            if seq <= int(after):
                continue
            res = BOX.root / f"res-{seq:05d}.json"
            if not res.is_file():
                continue
            d = json.loads(req.read_text(encoding="utf-8")); r = json.loads(res.read_text(encoding="utf-8"))
            if d.get("kind") != "product" or not isinstance(r, dict) or r.get("error") or "content" not in r:
                continue
            _CACHE[_cache_key(d.get("messages") or [], d.get("response_format"))] = r["content"]
        except Exception:
            continue


async def _ask_async(request: Request, kind: str, payload: dict):
    """Mailbox.ask の非同期版（スレッド不使用）。切断を検知したら res に error を置き None を返す。"""
    import asyncio
    import os
    from datetime import datetime, timezone

    seq = BOX._next_seq()
    req = BOX.root / f"req-{seq:05d}.json"
    res = BOX.root / f"res-{seq:05d}.json"
    body = {"seq": seq, "kind": kind, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **payload}
    tmp = req.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, req)
    deadline = time.time() + BOX.timeout_s
    while time.time() < deadline:
        if res.is_file():
            try:
                data = json.loads(res.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                await asyncio.sleep(0.5)
                continue
            if isinstance(data, dict) and data.get("error"):
                raise MailboxError(str(data["error"]))
            return data if isinstance(data, dict) else {}
        if await request.is_disconnected():
            abandoned = res.with_suffix(".tmp")
            abandoned.write_text(json.dumps({"error": "client_disconnected", "abandoned_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
            os.replace(abandoned, res)
            return None
        await asyncio.sleep(1.0)
    raise MailboxTimeout(f"mailbox 応答待ちが {BOX.timeout_s:.0f} 秒を超えた: {req.name}")


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    messages = body.get("messages") or []
    if _has_image(messages):
        STATS["vision_rejected"] += 1
        return JSONResponse(status_code=400, content={"error": {"message": "vision is not supported by the uxsim claude proxy (v1)", "type": "invalid_request_error"}})
    if body.get("stream"):
        return JSONResponse(status_code=400, content={"error": {"message": "streaming is not supported by the uxsim claude proxy (v1)", "type": "invalid_request_error"}})
    STATS["chat"] += 1
    note = _schema_note(body.get("response_format"))
    import os as _os
    _key = _cache_key(messages, body.get("response_format")) if _os.environ.get("UXSIM_PROXY_CACHE_AFTER") else None
    if _key and not _CACHE.get("__loaded__"):
        _cache_load(); _CACHE["__loaded__"] = True
    if _key and _key in _CACHE:
        STATS["cache_hit"] = STATS.get("cache_hit", 0) + 1
        _c = _CACHE[_key]
        return {
            "id": f"chatcmpl-uxsim-{uuid.uuid4().hex[:12]}", "object": "chat.completion", "created": int(time.time()),
            "model": str(body.get("model") or "claude-code-brain"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": _c if isinstance(_c, str) else json.dumps(_c, ensure_ascii=False), "refusal": None}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }
    try:
        # 第 24 周（2026-10-16）: スレッドに逃がすと既定の executor（十数本）が、応答の来ない要求
        # （再作成された api-server の置き土産）に 45 分ずつ塞がれ、新しい要求が proxy の中で十数分待たされた
        # （製品側の打ち切りは延ばしてもフォールバックに落ちた根）。mailbox の待ちを非同期のポーリングにして
        # スレッドを使わず、呼び出し元が切断したら res に error を置いて頭脳の無駄を止める。
        data = await _ask_async(request, "product", {"model": body.get("model"), "messages": messages,
                                                      "response_format": _slim_response_format(body.get("response_format")), "note": note})
        if data is None:
            STATS["client_disconnected"] = STATS.get("client_disconnected", 0) + 1
            return JSONResponse(status_code=499, content={"error": {"message": "client disconnected", "type": "server_error"}})
    except (MailboxTimeout, MailboxError) as exc:
        STATS["errors"] += 1
        return JSONResponse(status_code=502, content={"error": {"message": f"uxsim brain: {exc}", "type": "server_error"}})
    content = data.get("content")
    if _key and content is not None:
        _CACHE[_key] = content
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    return {
        "id": f"chatcmpl-uxsim-{uuid.uuid4().hex[:12]}", "object": "chat.completion", "created": int(time.time()),
        "model": str(body.get("model") or "claude-code-brain"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content, "refusal": None}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


@app.post("/v1/embeddings")
async def embeddings(request: Request):
    STATS["embeddings"] += 1
    body = await request.json()
    key = _env("LLM_API_KEY") or _env("OPENAI_API_KEY")
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post("https://api.openai.com/v1/embeddings", json=body, headers={"Authorization": f"Bearer {key}"})
    return JSONResponse(status_code=r.status_code, content=r.json())


def _audio_passthrough_on() -> bool:
    """声（文字起こし・読み上げ）は頭脳が肩代わりできない。従量の実呼び出しになるので、明示したときだけ通す。"""
    import os as _os2
    return _os2.environ.get("UXSIM_PROXY_AUDIO_PASSTHROUGH", "") == "1"


@app.post("/v1/audio/transcriptions")
async def audio_transcriptions(request: Request):
    if not _audio_passthrough_on():
        return JSONResponse(status_code=501, content={"error": {"message": "audio passthrough is off (set UXSIM_PROXY_AUDIO_PASSTHROUGH=1)"}})
    STATS["audio_stt"] = STATS.get("audio_stt", 0) + 1
    raw = await request.body()
    key = _env("LLM_API_KEY") or _env("OPENAI_API_KEY")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": request.headers.get("content-type", "")}
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post("https://api.openai.com/v1/audio/transcriptions", content=raw, headers=headers)
    try:
        return JSONResponse(status_code=r.status_code, content=r.json())
    except Exception:  # noqa: BLE001
        return Response(status_code=r.status_code, content=r.content, media_type=r.headers.get("content-type"))


@app.post("/v1/audio/speech")
async def audio_speech(request: Request):
    if not _audio_passthrough_on():
        return JSONResponse(status_code=501, content={"error": {"message": "audio passthrough is off (set UXSIM_PROXY_AUDIO_PASSTHROUGH=1)"}})
    STATS["audio_tts"] = STATS.get("audio_tts", 0) + 1
    body = await request.json()
    key = _env("LLM_API_KEY") or _env("OPENAI_API_KEY")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post("https://api.openai.com/v1/audio/speech", json=body, headers={"Authorization": f"Bearer {key}"})
    return Response(status_code=r.status_code, content=r.content, media_type=r.headers.get("content-type", "audio/mpeg"))


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": "claude-code-brain", "object": "model"}]}


@app.get("/uxsim/stats")
async def stats():
    return STATS


if __name__ == "__main__":
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    a = ap.parse_args()
    uvicorn.run(app, host="0.0.0.0", port=a.port, log_level="info")
