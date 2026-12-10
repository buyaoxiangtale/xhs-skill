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
import re
from pathlib import Path
import sys
import wave
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audit_audio  # noqa: E402


class TtsError(RuntimeError):
    """Qwen-Audio TTS request or local wav check failed."""


PLUS_MODEL = "qwen-audio-3.1-tts-plus"
FLASH_MODEL = "qwen-audio-3.1-tts-flash"
_CATALOG: dict[str, dict] | None = None
_EMOTION = {
    "calm": "用中文自然口语表达，语气克制有层次，像在私下对话。",
    "happy": "用中文自然口语表达，嘴角带一点笑意，轻松鲜活。",
    "angry": "用中文自然口语表达，压低声线、字字带冷意和锋芒。",
    "excited": "用中文自然口语表达，语速紧凑、情绪往前送。",
    "sad": "用中文自然口语表达，声音放轻带一点疲惫与哽咽感。",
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
    """Index the Qwen-Audio 3.1 voices by profile id and voice id."""
    global _CATALOG
    if path is None and _CATALOG is not None:
        return _CATALOG
    catalog_path = path or Path(__file__).resolve().parent.parent / "references" / "qwen_tts_voices.json"
    rows = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) != 85:
        raise TtsError(f"音色表应有 85 条，实际 {len(rows) if isinstance(rows, list) else 0} 条")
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
    raise TtsError(f"{voice} 不在千问音色表里。写入 model，或改用 references/qwen_tts_voices.json 中的音色")


def performance(profile: dict | None, override: str | None = None) -> str:
    """Build a positive acting direction without leaking model names."""
    text = str(override or "").strip()
    if text:
        return text[:120]
    if not profile:
        return ""
    description = str(profile.get("description") or "")
    if "——" in description:
        description = description.split("——", 1)[1]
    description = re.sub(r"Qwen-Audio-[0-9.]+\s*(?:flash|plus)?\s*", "", description, flags=re.IGNORECASE)
    description = description.strip("。 ，,")
    emotion = _EMOTION.get(str(profile.get("emotion") or ""), "用中文自然口语表达，语气克制有层次。")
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


def tighten_wav(data: bytes, *, gap: float = 0.34, max_gap: float = 0.48, threshold: int = 180,
                lead: float = 0.04, tail: float = 0.12) -> bytes:
    """Trim leading/trailing dead air and smoothly cap abnormal pauses with 20ms RMS + crossfade."""
    import io
    import math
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
    if frames == 0:
        return data
    win = max(1, int(rate * 0.02))
    loud_win = []
    for start_f in range(0, frames, win):
        end_f = min(frames, start_f + win)
        sq = 0
        count = (end_f - start_f) * channels
        for idx in range(start_f * channels, end_f * channels):
            v = int(samples[idx])
            sq += v * v
        rms = math.sqrt(sq / max(1, count))
        loud_win.append(rms >= threshold)
    if not any(loud_win):
        return data
    first_w = loud_win.index(True)
    last_w = len(loud_win) - 1 - loud_win[::-1].index(True)
    start = max(0, first_w * win - int(rate * lead))
    end = min(frames, (last_w + 1) * win + int(rate * tail))
    max_gap_wins = max(1, int(max_gap / 0.02))
    keep_gap_wins = max(1, int(gap / 0.02))
    xfade = max(1, int(rate * 0.015))
    chunks: list[tuple[int, int]] = []
    w = first_w
    seg_start = start
    while w <= last_w:
        if loud_win[w]:
            w += 1
            continue
        run_end = w
        while run_end <= last_w and not loud_win[run_end]:
            run_end += 1
        if run_end - w > max_gap_wins:
            half_keep = max(1, keep_gap_wins // 2)
            cut_left = min(end, (w + half_keep) * win)
            cut_right = max(cut_left, (run_end - (keep_gap_wins - half_keep)) * win)
            chunks.append((seg_start, cut_left))
            seg_start = cut_right
        w = run_end
    chunks.append((seg_start, end))

    out = array.array("h")
    for ci, (a, b) in enumerate(chunks):
        piece = array.array("h", samples[a * channels:b * channels])
        pf = len(piece) // channels
        if ci == 0:
            edge = min(xfade, pf)
            for fi in range(edge):
                gain = fi / max(1, edge)
                for ch in range(channels):
                    piece[fi * channels + ch] = int(round(piece[fi * channels + ch] * gain))
        if ci == len(chunks) - 1:
            edge = min(xfade, pf)
            for fi in range(edge):
                gain = (edge - 1 - fi) / max(1, edge)
                pos = (pf - edge + fi) * channels
                for ch in range(channels):
                    piece[pos + ch] = int(round(piece[pos + ch] * gain))
        if ci > 0 and len(out) // channels >= xfade and pf >= xfade:
            out_tail_start = (len(out) // channels - xfade) * channels
            for fi in range(xfade):
                t = fi / max(1, xfade)
                for ch in range(channels):
                    prev_s = out[out_tail_start + fi * channels + ch]
                    next_s = piece[fi * channels + ch]
                    blended = int(round(prev_s * (1.0 - t) + next_s * t))
                    out[out_tail_start + fi * channels + ch] = max(-32768, min(32767, blended))
            out.extend(piece[xfade * channels:])
        else:
            out.extend(piece)
    target = io.BytesIO()
    with wave.open(target, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(out.tobytes())
    return target.getvalue()


def _cast(data: dict) -> dict[str, dict[str, str]]:
    found = {}
    for row in data.get("cast") or []:
        if isinstance(row, dict) and str(row.get("id") or "").strip() and str(row.get("voice_id") or "").strip():
            gender = str(row.get("gender") or "").strip().lower()
            if gender and gender not in {"female", "male"}:
                raise TtsError(f"{row['id']} 的 gender 只能是 female 或 male，实际为 {gender}")
            found[str(row["id"]).strip()] = {
                "voice_id": str(row["voice_id"]).strip(),
                "gender": gender,
                "model": str(row.get("model") or "").strip(),
                "instruction": str(row.get("instruction") or "").strip(),
                "rate": row.get("rate"),
            }
    return found


def assign_lines(data: dict, root: Path, *, key: str, rate: float | None, sample_rate: int, model: str,
                 overwrite: bool, shot_ids: set[str] | None = None, opener=urlopen) -> list[str]:
    """Write one wav per spoken shot and point that shot at it. Silent shots stay silent."""
    voices = _cast(data)
    written = []
    for shot in data.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        shot_id = str(shot.get("id") or "").strip()
        if shot_ids and shot_id not in shot_ids:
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
        expected_gender = row.get("gender") or ""
        actual_gender = str((profile or {}).get("gender") or "").strip().lower()
        if expected_gender and actual_gender and expected_gender != actual_gender:
            raise TtsError(
                f"{speaker} 设定为 {expected_gender}，但音色 {voice_id} 是 {actual_gender}，禁止跨性别错配"
            )
        line_rate = float(row["rate"]) if row.get("rate") not in (None, "") else rate
        if line_rate is None:
            line_rate = profile_rate(profile)
        volume = None
        if profile:
            raw_volume = int(profile.get("volume") or 50)
            if raw_volume != 50:
                volume = raw_volume
        shot_instruction = str(shot.get("instruction") or "").strip() or row["instruction"]
        rel = voice_rel(str(shot.get("id") or "line"))
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if overwrite or not target.is_file():
            data_bytes = synthesize(
                line, voice_id, key=key, rate=line_rate, sample_rate=sample_rate, model=chosen,
                instruction=performance(profile, shot_instruction), pitch=None, volume=volume, opener=opener,
            )
            target.write_bytes(data_bytes)
            with wave.open(str(target), "rb") as handle:
                if handle.getsampwidth() != 2:
                    raise TtsError(f"{rel} 不是 16-bit wav")
        shot["audio"] = rel
        written.append(rel)
    return written


_ANNOUNCER_VOICE_RE = re.compile(r"播报|新闻|客服|主持|公告|广播|电台|旁白播音")


def inspect_lines(data: dict, root: Path, *, shot_ids: set[str] | None = None) -> list[dict]:
    """Audit generated wav files and surface duration, voice archetype, or CN/EN mix warnings."""
    report = []
    lang = str(data.get("lang") or "zh").strip().lower()
    voices = _cast(data)
    catalog = voice_catalog()
    for shot in data.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        shot_id = str(shot.get("id") or "").strip()
        if shot_ids and shot_id not in shot_ids:
            continue
        rel = str(shot.get("audio") or "").strip()
        if not rel:
            continue
        target = root / rel
        if not target.is_file():
            continue
        with wave.open(str(target), "rb") as handle:
            dur = round(handle.getnframes() / max(1, handle.getframerate()), 3)
        warnings = list(audit_audio.audit_wav(str(target), expect_speech=True))
        if dur > 5.85:
            warnings.append(f"音频实测 {dur:.2f}s，加气口后可能超过 6.0s 上限")
        line = str(shot.get("subtitle") or "")
        if lang == "zh" and re.search(r"[A-Za-z]{2,}", line):
            warnings.append("中文台词含英文词，请先试听确认无中英混读生硬")
        speaker = str(shot.get("speaker") or "").strip()
        cast_row = voices.get(speaker) if speaker else None
        if cast_row:
            voice_id = cast_row["voice_id"]
            profile = catalog.get(voice_id) or {}
            blob = " ".join(str(profile.get(k) or "") for k in ("name", "description", "scene", "style", "tags"))
            if _ANNOUNCER_VOICE_RE.search(blob) or voice_id == "longanfengyue_v3.1":
                warnings.append(f"音色 {voice_id} 偏播报/新闻腔，角色剧情戏建议改用表演型音色")
            eff_instr = str(shot.get("instruction") or "").strip() or cast_row["instruction"]
            if not eff_instr:
                warnings.append("缺少表演指令（instruction），建议补充情绪与语态描述以防平读")
        report.append({"shot_id": shot_id, "audio": rel, "seconds": dur, "warnings": warnings})
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用阿里云 Qwen-Audio 3.1 为分镜台词生成 16-bit wav")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--rate", type=float, default=None, help="强制语速。省略时用音色表里的 speed")
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--model", default="", help="cast 没写 model 时的模型。旗舰音色仍走 plus")
    parser.add_argument("--shot", action="append", default=[], help="只重配指定镜头（可重复或逗号分隔，例如 --shot V5）")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        print("缺少环境变量 DASHSCOPE_API_KEY", file=sys.stderr)
        return 2
    if args.rate is not None and not 0.5 <= args.rate <= 2:
        print("rate 须在 0.5 到 2 之间", file=sys.stderr)
        return 2
    shot_ids = {item.strip() for raw in args.shot for item in raw.split(",") if item.strip()} or None
    source = args.input.resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    written = assign_lines(
        data, source.parent, key=key, rate=args.rate, sample_rate=args.sample_rate,
        model=args.model, overwrite=args.overwrite or bool(shot_ids), shot_ids=shot_ids,
    )
    source.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = inspect_lines(data, source.parent, shot_ids=shot_ids)
    print(json.dumps({"audio": written, "report": report}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
