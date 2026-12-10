#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthesize storyboard lines with DashScope Qwen-Audio 3.1 TTS.

Flagship voices use qwen-audio-3.1-tts-plus. Other _v3.1 voices use
qwen-audio-3.1-tts-flash. The API key is read from DASHSCOPE_API_KEY and is
never written to the storyboard, the work directory, or the error text. Set
DASHSCOPE_WORKSPACE_ID when the key belongs to a workspace endpoint.
"""
from __future__ import annotations

import argparse
import array
import json
import os
from pathlib import Path
import sys
import wave
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))


class TtsError(RuntimeError):
    """Qwen-Audio TTS request or local wav check failed."""


PLUS_MODEL = "qwen-audio-3.1-tts-plus"
FLASH_MODEL = "qwen-audio-3.1-tts-flash"
_CATALOG: dict[str, dict] | None = None
_EMOTION = {
    "calm": "语气有起伏，不要播音腔。",
    "happy": "带一点笑意，不要播音腔。",
    "angry": "压着火气说，不要喊，也不要播音腔。",
    "excited": "语气往前送，不要播音腔。",
    "sad": "声音放轻，带着委屈，不要播音腔。",
}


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


def voice_catalog(path: Path | None = None) -> dict[str, dict]:
    """Index the 86 Qwen-Audio 3.1 voices by profile id and voice id."""
    global _CATALOG
    if path is None and _CATALOG is not None:
        return _CATALOG
    catalog_path = path or Path(__file__).resolve().parent.parent / "references" / "qwen_tts_voices.json"
    rows = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) != 86:
        raise TtsError(f"音色表应有 86 条，实际 {len(rows) if isinstance(rows, list) else 0} 条")
    found: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TtsError("音色表每一项都要是对象")
        for key in ("profile_id", "voice_id"):
            token = str(row.get(key) or "").strip()
            if not token:
                raise TtsError("音色表缺少 profile_id 或 voice_id")
            found[token] = row
    if path is None:
        _CATALOG = found
    return found


def resolve_voice(voice: str, explicit: str | None = None) -> tuple[str, str, dict | None]:
    """Return the API voice id, model, and catalog row. An explicit model must be allowed."""
    chosen = str(explicit or "").strip()
    row = voice_catalog().get(voice)
    if row:
        voice_id = str(row["voice_id"])
        allowed = [str(row.get("model") or "")] + [str(item) for item in row.get("also_models") or []]
        allowed = [item for item in allowed if item]
        model = allowed[0]
        if chosen:
            if chosen not in allowed:
                raise TtsError(f"{voice_id} 属于 {model}，不能改用 {chosen}")
            model = chosen
        return voice_id, model, row
    if chosen:
        return voice, chosen, None
    raise TtsError(f"{voice} 不在 86 个千问音色里。写入 model，或改用 references/qwen_tts_voices.json 中的音色")


def performance(profile: dict | None, override: str | None = None) -> str:
    """Ask the model to act the line instead of reading it like a broadcast."""
    text = str(override or "").strip()
    if text:
        return text
    if not profile:
        return ""
    description = str(profile.get("description") or "")
    if "——" in description:
        description = description.split("——", 1)[1]
    description = description.strip("。 ")
    emotion = _EMOTION.get(str(profile.get("emotion") or ""), "不要播音腔。")
    spoken = f"{description}。{emotion}" if description else emotion
    return spoken[:120]


def profile_rate(profile: dict | None) -> float:
    speed = float((profile or {}).get("speed") or 50)
    return round(speed / 50, 3)


def synthesize(text: str, voice: str, *, key: str, rate: float = 1.0, sample_rate: int = 24000,
               model: str = FLASH_MODEL, instruction: str = "", pitch: float | None = None,
               volume: int | None = None, opener=urlopen, env: dict[str, str] | None = None) -> bytes:
    """Return a 16-bit wav. `opener` is injectable so tests do not touch the network."""
    payload = {
        "text": text,
        "voice": voice,
        "format": "wav",
        "sample_rate": sample_rate,
        "rate": rate,
    }
    if instruction:
        payload["instruction"] = instruction
    if pitch is not None:
        payload["pitch"] = pitch
    if volume is not None:
        payload["volume"] = volume
    body = json.dumps({"model": model, "input": payload}, ensure_ascii=False).encode("utf-8")
    request = Request(endpoint(env), data=body, headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    })
    try:
        with opener(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise TtsError(f"配音请求失败：{_http_detail(exc, key)}") from None
    except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise TtsError(_redact(f"配音请求失败：{exc}", key)) from None
    url = str(((payload.get("output") or {}).get("audio") or {}).get("url") or "")
    if not url:
        raise TtsError("配音服务没有返回音频地址")
    try:
        with opener(Request(url), timeout=120) as response:
            data = response.read()
    except HTTPError as exc:
        raise TtsError(f"下载配音失败：{_http_detail(exc, key)}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise TtsError(_redact(f"下载配音失败：{exc}", key)) from None
    if not data.startswith(b"RIFF"):
        raise TtsError("配音服务返回的不是 wav")
    return tighten_wav(data)


def tighten_wav(data: bytes, *, gap: float = 0.32, threshold: int = 400, lead: float = 0.04, tail: float = 0.12) -> bytes:
    """Drop the model's dead air. Keep a short breath so the line does not click or hard-cut."""
    import io
    source = io.BytesIO(data)
    with wave.open(source, "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    if width != 2 or rate <= 0 or channels < 1:
        return data
    samples = array.array("h")
    usable = raw[: len(raw) - (len(raw) % (2 * channels))]
    samples.frombytes(usable)
    frames = len(samples) // channels
    loud = [
        max(abs(int(samples[index * channels + channel])) for channel in range(channels)) >= threshold
        for index in range(frames)
    ]
    if not any(loud):
        return data
    first = loud.index(True)
    last = len(loud) - 1 - loud[::-1].index(True)
    start = max(0, first - int(rate * lead))
    end = min(frames, last + 1 + int(rate * tail))
    gap_keep = max(1, int(rate * gap))
    tightened = array.array("h")
    index = start
    while index < end:
        if loud[index]:
            base = index * channels
            tightened.extend(samples[base:base + channels])
            index += 1
            continue
        run_end = index
        while run_end < end and not loud[run_end]:
            run_end += 1
        keep = min(run_end - index, gap_keep)
        for cursor in range(index, index + keep):
            base = cursor * channels
            tightened.extend(samples[base:base + channels])
        index = run_end
    target = io.BytesIO()
    with wave.open(target, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(tightened.tobytes())
    return target.getvalue()


def _cast(data: dict) -> dict[str, dict[str, str]]:
    found = {}
    for row in data.get("cast") or []:
        if isinstance(row, dict) and str(row.get("id") or "").strip() and str(row.get("voice_id") or "").strip():
            found[str(row["id"]).strip()] = {
                "voice_id": str(row["voice_id"]).strip(),
                "model": str(row.get("model") or "").strip(),
                "instruction": str(row.get("instruction") or "").strip(),
                "rate": row.get("rate"),
            }
    return found


def assign_lines(data: dict, root: Path, *, key: str, rate: float | None, sample_rate: int, model: str,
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
        row = voices.get(speaker)
        if not row:
            raise TtsError(f"{shot.get('id')} 的说话人 {speaker} 没有 voice_id")
        voice = row["voice_id"]
        if "<" in voice or ">" in voice:
            raise TtsError(f"{speaker} 的 voice_id 还是占位符，换成阿里云音色 ID 后再生成")
        voice_id, chosen, profile = resolve_voice(voice, row["model"] or model)
        line_rate = float(row["rate"]) if row.get("rate") not in (None, "") else rate
        if line_rate is None:
            line_rate = profile_rate(profile)
        pitch = None
        volume = None
        if profile:
            raw_pitch = float(profile.get("pitch") or 50)
            if raw_pitch != 50:
                pitch = round(raw_pitch / 50, 3)
            raw_volume = int(profile.get("volume") or 50)
            if raw_volume != 50:
                volume = raw_volume
        rel = voice_rel(str(shot.get("id") or "line"))
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if overwrite or not target.is_file():
            data_bytes = synthesize(
                line, voice_id, key=key, rate=line_rate, sample_rate=sample_rate, model=chosen,
                instruction=performance(profile, row["instruction"]), pitch=pitch, volume=volume, opener=opener,
            )
            target.write_bytes(data_bytes)
            with wave.open(str(target), "rb") as handle:
                if handle.getsampwidth() != 2:
                    raise TtsError(f"{rel} 不是 16-bit wav")
        shot["audio"] = rel
        written.append(rel)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用阿里云 Qwen-Audio 3.1 为分镜台词生成 16-bit wav")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--rate", type=float, default=None, help="强制语速。省略时用音色表里的 speed")
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--model", default="", help="cast 没写 model 时的模型。旗舰音色仍走 plus")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        print("缺少环境变量 DASHSCOPE_API_KEY", file=sys.stderr)
        return 2
    if args.rate is not None and not 0.5 <= args.rate <= 2:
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
