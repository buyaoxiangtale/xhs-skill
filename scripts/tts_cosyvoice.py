#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthesize storyboard lines with DashScope CosyVoice.

The API key is read from DASHSCOPE_API_KEY. It is never written to the
storyboard, the work directory, or the error text. Set DASHSCOPE_WORKSPACE_ID
when the key belongs to a workspace endpoint.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import wave
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))


class TtsError(RuntimeError):
    """CosyVoice request or local wav check failed."""


def endpoint(env: dict[str, str] | None = None) -> str:
    found = env if env is not None else os.environ
    workspace = str(found.get("DASHSCOPE_WORKSPACE_ID") or "").strip()
    if workspace:
        return f"https://{workspace}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    return "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"


def voice_rel(shot_id: str) -> str:
    text = shot_id.strip()
    if len(text) >= 2 and text[0] in "Vv" and text[1:].isdigit():
        return f"assets/voice_v{int(text[1:]):02d}.wav"
    safe = "".join(ch if ch.isalnum() else "_" for ch in text.lower())
    return f"assets/voice_{safe}.wav"


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _http_detail(exc: HTTPError, key: str) -> str:
    """Surface the service code and message without keeping the API key."""
    raw = b""
    try:
        raw = exc.read() or b""
    except Exception:
        raw = b""
    text = raw.decode("utf-8", "replace")
    code = ""
    message = text
    try:
        payload = json.loads(text) if text else {}
    except json.JSONDecodeError:
        payload = {}
    if isinstance(payload, dict):
        code = str(payload.get("code") or "")
        message = str(payload.get("message") or text)
    return _redact(f"HTTP {getattr(exc, 'code', '')} {code} {message}".strip(), key)


def synthesize(text: str, voice: str, *, key: str, rate: float = 1.12, sample_rate: int = 24000,
               model: str = "cosyvoice-v2", opener=urlopen, env: dict[str, str] | None = None) -> bytes:
    """Return a 16-bit wav. `opener` is injectable so tests do not touch the network."""
    body = json.dumps({
        "model": model,
        "input": {
            "text": text,
            "voice": voice,
            "format": "wav",
            "sample_rate": sample_rate,
            "rate": rate,
        },
    }, ensure_ascii=False).encode("utf-8")
    request = Request(endpoint(env), data=body, headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    })
    try:
        with opener(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise TtsError(f"CosyVoice 请求失败：{_http_detail(exc, key)}") from None
    except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise TtsError(_redact(f"CosyVoice 请求失败：{exc}", key)) from None
    url = str(((payload.get("output") or {}).get("audio") or {}).get("url") or "")
    if not url:
        raise TtsError("CosyVoice 没有返回音频地址")
    try:
        with opener(Request(url), timeout=120) as response:
            data = response.read()
    except HTTPError as exc:
        raise TtsError(f"下载配音失败：{_http_detail(exc, key)}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise TtsError(_redact(f"下载配音失败：{exc}", key)) from None
    if not data.startswith(b"RIFF"):
        raise TtsError("CosyVoice 返回的不是 wav")
    return data


def _cast(data: dict) -> dict[str, str]:
    found = {}
    for row in data.get("cast") or []:
        if isinstance(row, dict) and str(row.get("id") or "").strip() and str(row.get("voice_id") or "").strip():
            found[str(row["id"]).strip()] = str(row["voice_id"]).strip()
    return found


def assign_lines(data: dict, root: Path, *, key: str, rate: float, sample_rate: int, model: str,
                 overwrite: bool, opener=urlopen) -> list[str]:
    """Write one wav per spoken shot and point that shot at it. Silent shots stay silent."""
    voices = _cast(data)
    written = []
    for shot in data.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        line = str(shot.get("subtitle") or "").strip()
        speaker = str(shot.get("speaker") or "").strip()
        if not line or not speaker:
            shot.pop("audio", None)
            continue
        voice = voices.get(speaker)
        if not voice:
            raise TtsError(f"{shot.get('id')} 的说话人 {speaker} 没有 voice_id")
        if "<" in voice or ">" in voice:
            raise TtsError(f"{speaker} 的 voice_id 还是占位符，换成阿里云音色 ID 后再生成")
        rel = voice_rel(str(shot.get("id") or "line"))
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if overwrite or not target.is_file():
            data_bytes = synthesize(
                line, voice, key=key, rate=rate, sample_rate=sample_rate, model=model, opener=opener,
            )
            target.write_bytes(data_bytes)
            with wave.open(str(target), "rb") as handle:
                if handle.getsampwidth() != 2:
                    raise TtsError(f"{rel} 不是 16-bit wav")
        shot["audio"] = rel
        written.append(rel)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用阿里云 CosyVoice 为分镜台词生成 16-bit wav")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--rate", type=float, default=1.12)
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--model", default="cosyvoice-v2")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        print("缺少环境变量 DASHSCOPE_API_KEY", file=sys.stderr)
        return 2
    if not 0.5 <= args.rate <= 2:
        print("rate 须在 0.5 到 2 之间", file=sys.stderr)
        return 2
    source = args.input.resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    written = assign_lines(
        data, source.parent, key=key, rate=args.rate, sample_rate=args.sample_rate,
        model=args.model, overwrite=args.overwrite,
    )
    source.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audio": written}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
