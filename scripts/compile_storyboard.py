#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile one storyboard.json into video-edit.json and a media job list.

Subtitles, choices, stamps and prompts live only in the storyboard. The edit
file and the generation jobs are derived, so a line cannot drift between them.
"""
from __future__ import annotations

import argparse
import array
import json
import math
from pathlib import Path
import re
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))

import media_gen as mg  # noqa: E402
import metaso_h3 as mh  # noqa: E402
import story_direction as direction  # noqa: E402
import story_review  # noqa: E402
import tts_cosyvoice as tts  # noqa: E402
from episode import build_episode, home_review  # noqa: E402


class StoryboardError(ValueError):
    """Invalid single-source storyboard."""


_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
# Ordinary spoken shots. Choice cards and CTA cards are not continuous speech.
_DENSE_CHARS_PER_SEC = 6.5
_NORMAL_CHARS_PER_SEC = 4.5
_NORMAL_PAUSE_SEC = 0.8
_LIP_SYNC_SLACK_SEC = 2.2
_PACE_SKIP_STAGES = {"choice", "cta"}
_MIN_SECONDS = 0.4
_MAX_SECONDS = 6.0
_BREATH_SEC = 0.15
_TRANSITIONS = {"none", "flash_white", "rewind", "flash_black", "whip_pan", "crossfade"}
_CAMERA_PRESETS = {
    "static": [[0.5, 0.5, 1], [0.5, 0.5, 1]],
    "punch_in": [[0.5, 0.46, 1], [0.5, 0.42, 1.22]],
    "slow_push": [[0.5, 0.48, 1.0], [0.5, 0.46, 1.08]],
    "slow_pull": [[0.5, 0.46, 1.10], [0.5, 0.48, 1.0]],
    "impact_zoom": [[0.5, 0.46, 1.0], [0.5, 0.43, 1.28]],
    "drift_right": [[0.46, 0.48, 1.08], [0.54, 0.48, 1.08]],
}
_OUTFIT_RE = re.compile(r"(?:^|/)ref_([A-Za-z0-9]+)_outfit_([A-Za-z0-9_]+)\.[A-Za-z0-9]+$")
_TIME_CUE_RE = re.compile(r"次日|第二天|翌日|几天后|一周后|几个月后|一年后|天亮|清晨|次晨")
_SPEECH_PROMPT_RE = re.compile(
    r"\{dialogue\}|does not speak|do not speak|don't speak|offscreen|mandarin|"
    r"lip[- ]?sync|画外音|不要说话|配音|台词|voiceover|voice over|\bsays\b|\bsaid\b|narration",
    re.IGNORECASE,
)
_FRAME_PROCESS_RE = re.compile(
    r"\b(?:while speaking|and then|continues? to|starts? (?:to speak|speaking)|"
    r"is (?:speaking|signing|talking))\b|"
    r"正在(?:签字|签名|说话|开口|放下|摘下)|边说边|一边[^。；]{0,16}一边|继续(?:说|签|开口)|然后|随后",
    re.IGNORECASE,
)
_ANNOUNCER_SPEAKER_RE = re.compile(
    r"^(?:旁白|解说|系统|画外音|播音|播音员|narrator|announcer|voiceover)$",
    re.IGNORECASE,
)
_CAMERA_REFRAME_ZOOM_DELTA = 0.28
_CAMERA_REFRAME_SHIFT = 0.14
_REUSE_TIGHT_ZOOM = 1.35
_MAX_STATIC_IMAGE_CUT_SEC = 1.05
_KINETIC_TRANSITIONS = {"whip_pan", "flash_white", "flash_black", "rewind"}


def _need_str(row: dict, key: str, where: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise StoryboardError(f"{where} 缺少 {key}")
    return value.strip()


def _safe_relative(raw: str, where: str, suffixes: set[str] | None = None) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise StoryboardError(f"{where} 不能为空")
    text = raw.strip().replace("\\", "/")
    if text.startswith(("/", "~")) or (len(text) >= 2 and text[1] == ":"):
        raise StoryboardError(f"{where} 必须是工作目录内的相对路径")
    path = Path(text)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise StoryboardError(f"{where} 必须是工作目录内的相对路径")
    if suffixes is not None and path.suffix.lower() not in suffixes:
        raise StoryboardError(f"{where} 必须是图片文件（png、jpg、jpeg、webp）")
    return path.as_posix()


def _tail_rel(video_rel: str) -> str:
    path = Path(video_rel)
    return path.with_name(path.stem + "_tail.png").as_posix()


def _frame_prompt(shot: dict, key: str, where: str) -> str:
    raw = shot.get(key)
    if raw in (None, ""):
        return ""
    if not isinstance(raw, str):
        raise StoryboardError(f"{where}.{key} 必须是字符串")
    return raw.strip()


def _with_subjects(prompt: str, subjects: list[str] | None) -> str:
    """Only send explicitly described, visible identities. Never create a missing frame job."""
    if not prompt or subjects is None:
        return prompt
    zh = mh.is_chinese_prompt(prompt)
    if not subjects:
        return ("无人入画。" if zh else "No people in frame. ") + prompt
    anchors = ("；" if zh else "; ").join(item.strip() for item in subjects)
    return (f"入画主体：{anchors}。" if zh else f"In frame: {anchors}. ") + prompt


def _time_prompt(prompt: str, used_seconds: float, where: str) -> str:
    """Resolve percentages on the *source clip* timeline, after WAV measurement and speed."""
    def time_at(match):
        value = match[1]
        if not re.fullmatch(r"\d{1,3}", value) or int(value) > 100:
            raise StoryboardError(f"{where}.prompt_video 的 {match[0]} 须在 {{t0}} 到 {{t100}} 之间")
        if used_seconds <= 0:
            raise StoryboardError(f"{where}.prompt_video 使用时间标记，但 cuts 没有采用本镜视频")
        return f"{used_seconds * int(value) / 100:.3f}".rstrip("0").rstrip(".")

    return re.sub(r"\{t([^{}]*)\}", time_at, prompt)


def _end_frame_inputs(shot: dict, where: str, root: Path) -> tuple[str, str]:
    prompt = _frame_prompt(shot, "prompt_end_frame", where)
    end = _frame_prompt(shot, "end_frame", where)
    # Recognize the old path alias when the value is a path or names an existing image.
    candidate = prompt.replace("\\", "/")
    if Path(candidate).suffix.lower() in _IMAGE_SUFFIXES and (
        not re.search(r"\s", candidate)
        or re.fullmatch(r"[^/\s]+/[^\n]+", candidate)
        or end == prompt
        or (root / candidate).is_file()
    ):
        if end and _safe_relative(end, f"{where}.end_frame") != _safe_relative(prompt, f"{where}.prompt_end_frame"):
            raise StoryboardError(f"{where} 的 end_frame 与旧版 prompt_end_frame 路径不一致")
        end, prompt = end or prompt, ""
    if end and prompt:
        raise StoryboardError(f"{where} 的 end_frame 与 prompt_end_frame 只能二选一")
    return (_safe_relative(end, f"{where}.end_frame", _IMAGE_SUFFIXES) if end else ""), prompt


def _metaso_image_roles(
    where: str, prompt: str, first: str, refs: list[str], end: str, *, has_audio: bool,
) -> tuple[list[dict], set[int]]:
    try:
        inputs = mh.image_inputs(first, refs, end, has_audio=has_audio)
        numbers = mh.check_image_numbers(prompt, len(inputs))
    except mh.MetasoError as exc:
        mapping = "、".join(f"图片{i}={rel}" for i, rel in enumerate(filter(None, [first, *refs, end]), 1))
        raise StoryboardError(f"{where} {exc}。实际图号 {mapping or '无'}") from exc
    return [
        {"number": i, "role": role, "path": path}
        for i, (path, role) in enumerate(inputs, 1)
    ], numbers


def _spoken_char_count(text: str) -> int:
    """Count speakable units. Punctuation is ignored.

    One Han character is one unit. A run of Latin letters or digits counts as
    half its length, rounded up, and at least one (Adrian is about 3).
    """
    count = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if "\u3400" <= char <= "\u9fff":
            count += 1
            index += 1
            continue
        if char.isascii() and char.isalnum():
            end = index + 1
            while end < length and text[end].isascii() and text[end].isalnum():
                end += 1
            count += max(1, (end - index + 1) // 2)
            index = end
            continue
        index += 1
    return count


def _check_line_pace(where: str, stage: str, seconds: float, subtitle: str, lip_sync: bool) -> None:
    """Reject lines H3 cannot finish, and lip-sync shots that finish then idle."""
    if stage in _PACE_SKIP_STAGES:
        return
    spoken = subtitle.strip()
    if not spoken:
        return
    chars = _spoken_char_count(spoken)
    if chars <= 0:
        return
    rate = chars / seconds
    if rate > _DENSE_CHARS_PER_SEC:
        raise StoryboardError(
            f"{where} 台词过密：{chars} 字 / {seconds:.1f} 秒（{rate:.1f} 字/秒），"
            f"超过 {_DENSE_CHARS_PER_SEC:g} 字/秒，这句念不完"
        )
    if lip_sync:
        normal = chars / _NORMAL_CHARS_PER_SEC + _NORMAL_PAUSE_SEC
        extra = seconds - normal
        if extra > _LIP_SYNC_SLACK_SEC:
            raise StoryboardError(
                f"{where} 口型镜留白过长：{seconds:.1f} 秒，按 {chars} 字正常念完约 {normal:.1f} 秒，"
                f"多出 {extra:.1f} 秒，超过 {_LIP_SYNC_SLACK_SEC:g} 秒，说完会发呆"
            )


def _speech_seconds(path: Path) -> float:
    """Keep the real leading offset, trim only the trailing dead air, then add one breath.

    Playback starts at 0. Dropping the opening silence here would cut the end of the line.
    """
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        width = handle.getsampwidth()
        channels = handle.getnchannels()
        raw = handle.readframes(handle.getnframes())
    if rate <= 0 or width != 2 or channels < 1:
        raise StoryboardError(f"无法测量音频时长：{path.name}")
    usable = raw[: len(raw) - (len(raw) % (2 * channels))]
    samples = array.array("h")
    samples.frombytes(usable)
    frame_count = len(samples) // channels
    last = None
    for index in range(frame_count):
        peak = max(abs(int(samples[index * channels + channel])) for channel in range(channels))
        if peak >= 400:
            last = index
    span = 0.0 if last is None else (last + 1) / rate
    seconds = round(span + _BREATH_SEC, 3)
    if not _MIN_SECONDS <= seconds <= _MAX_SECONDS:
        raise StoryboardError(
            f"{path.name} 实测 {span:.2f} 秒，加 {_BREATH_SEC:.2f} 秒气口后为 {seconds:.2f} 秒，"
            f"超出 {_MIN_SECONDS:g}–{_MAX_SECONDS:g} 秒"
        )
    return seconds


def _cast_ids(data: dict) -> set[str] | None:
    raw = data.get("cast")
    if raw in (None, []):
        return None
    if not isinstance(raw, list):
        raise StoryboardError("cast 必须是数组")
    names = []
    for row in raw:
        if not isinstance(row, dict):
            raise StoryboardError("cast 每一项都要有 id 和 voice_id")
        name = str(row.get("id") or "").strip()
        voice = str(row.get("voice_id") or "").strip()
        if not name or not voice:
            raise StoryboardError("cast 每一项都要有 id 和 voice_id")
        gender = str(row.get("gender") or "").strip().lower()
        if gender and gender not in {"female", "male"}:
            raise StoryboardError(f"cast.{name}.gender 只能是 female 或 male")
        if gender:
            profile = tts.voice_catalog().get(voice)
            actual = str((profile or {}).get("gender") or "").strip().lower()
            if actual and actual != gender:
                raise StoryboardError(f"cast.{name} 设定为 {gender}，但音色 {voice} 是 {actual}，禁止跨性别错配")
        names.append(name)
    return set(names)


def _clip_audio_enabled(shot: dict) -> bool:
    if shot.get("clip_audio") is True:
        return True
    if shot.get("clip_audio") is False:
        return False
    cuts = shot.get("cuts") or []
    return any(isinstance(item, dict) and item.get("clip_audio") is True for item in cuts)


def _reject_speech_prompt(where: str, prompt: str, spoken: str) -> None:
    if _SPEECH_PROMPT_RE.search(prompt) or (spoken and spoken in prompt):
        raise StoryboardError(f"{where} 的 prompt_video 只写看得见的动作和表情，不要写台词或语音指令")


def _chain_cut_starts(cuts: list[dict], seconds: float) -> dict[str, float]:
    consumed: dict[str, float] = {}
    for index, cut in enumerate(cuts):
        video = cut.get("video")
        if not video:
            continue
        at = float(cut.get("at") or 0)
        nxt = float(cuts[index + 1]["at"]) if index + 1 < len(cuts) else 1.0
        speed = float(cut.get("speed") or 1.0)
        span = max(0.0, (nxt - at) * seconds * speed)
        start = consumed.get(str(video), 0.0)
        cut["start"] = round(start, 3)
        consumed[str(video)] = start + span
    return consumed


def _cut_camera_points(cut: dict) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    camera = cut.get("camera")
    if isinstance(camera, list) and len(camera) == 2:
        try:
            p0 = (float(camera[0][0]), float(camera[0][1]), float(camera[0][2]))
            p1 = (float(camera[1][0]), float(camera[1][1]), float(camera[1][2]))
            return p0, p1
        except (TypeError, ValueError, IndexError):
            pass
    return (0.5, 0.5, 1.0), (0.5, 0.5, 1.0)


def _is_overlay_state_change(prev_cut: dict, cur_cut: dict) -> bool:
    for key in ("choice_overlay", "stamp", "cta_card", "rewrite_box", "headline"):
        if prev_cut.get(key) != cur_cut.get(key):
            return True
    return False


def _is_real_visual_cut(prev_cut: dict, cur_cut: dict) -> bool:
    prev_media = (prev_cut.get("video") or "", prev_cut.get("image") or "")
    cur_media = (cur_cut.get("video") or "", cur_cut.get("image") or "")
    if prev_media != cur_media:
        return True
    if str(cur_cut.get("transition") or "none") in _KINETIC_TRANSITIONS:
        return True
    _, prev_end = _cut_camera_points(prev_cut)
    cur_start, _ = _cut_camera_points(cur_cut)
    if (
        abs(cur_start[2] - prev_end[2]) >= _CAMERA_REFRAME_ZOOM_DELTA
        or math.hypot(cur_start[0] - prev_end[0], cur_start[1] - prev_end[1]) >= _CAMERA_REFRAME_SHIFT
    ):
        return True
    return False


def _analyze_segment_cuts(
    cuts: list[dict],
    seconds: float,
    sop_mode: str,
    where: str,
    *,
    hint_prompts: bool = False,
) -> int:
    """Enforce static-PNG caps, single-hook-per-segment, and real-vs-fake cuts."""
    hooks_by_video: dict[str, set[str]] = {}
    for index, cut in enumerate(cuts):
        at = float(cut.get("at") or 0)
        nxt = float(cuts[index + 1]["at"]) if index + 1 < len(cuts) else 1.0
        cut_dur = max(0.0, (nxt - at) * seconds)
        if sop_mode in {"story_be_cta", "story_cta"} and cut.get("image") and not cut.get("video"):
            if cut_dur > _MAX_STATIC_IMAGE_CUT_SEC:
                raise StoryboardError(
                    f"{where} 静态图 {cut['image']} 停留 {cut_dur:.2f}s（上限 1.05s），"
                    "全视频模式会产生 PPT 冻帧感；请改用动态视频反打或压到 ≤ 1.0s 并加推镜"
                )
            p0, p1 = _cut_camera_points(cut)
            if hint_prompts and abs(p1[2] - p0[2]) < 0.10:
                print(
                    f"提示：{where} 静态反打 {cut['image']} 推镜幅度仅 {abs(p1[2] - p0[2]):.2f}x，建议 ≥ 0.12x 以免像定格图",
                    file=sys.stderr,
                )
        hook = str(cut.get("context_hook") or "").strip()
        if hook and cut.get("video"):
            hooks_by_video.setdefault(str(cut["video"]), set()).add(hook)
    for video_name, hooks in hooks_by_video.items():
        if len(hooks) >= 2:
            raise StoryboardError(
                f"{where} 同一镜头素材 {video_name} 在中途更换了顶部 context_hook（共 {len(hooks)} 条），"
                "同一段对白只允许保留 1 条核心导读，禁止靠顶部换字掩盖无新画面"
            )

    real_cuts = 1
    for index in range(1, len(cuts)):
        prev_cut, cur_cut = cuts[index - 1], cuts[index]
        if _is_real_visual_cut(prev_cut, cur_cut):
            real_cuts += 1
        elif _is_overlay_state_change(prev_cut, cur_cut):
            # Legitimate UI state change (choice highlight / BAD END stamp / CTA card)
            # is allowed, but does not count as a visual camera cut.
            continue
        else:
            raise StoryboardError(
                f"{where} 第 {index + 1} 刀为伪切（同素材微缩放 < {_CAMERA_REFRAME_ZOOM_DELTA:g}x 且无画幅/转场变化）；"
                "请切入独立反打/道具视频，或在切点直接改变取景（缩放差 ≥ 0.28）"
            )
    return real_cuts


def _check_silent_stage_budget(
    where: str, stage: str, seconds: float, spoken: str, cuts: list[dict], *, hint_prompts: bool
) -> None:
    if spoken:
        return
    if stage == "choice":
        if seconds > 4.2:
            raise StoryboardError(f"{where} 抉择段（choice）时长 {seconds:.1f}s 超限（上限 4.2s，推荐 3.0–3.8s）")
        reading_since = 0.0
        reading_text = None
        for cut in cuts:
            overlay = cut.get("choice_overlay")
            text = (overlay.get("prompt"), overlay.get("options")) if isinstance(overlay, dict) else None
            if text != reading_text:
                reading_since = float(cut.get("at") or 0) * seconds
                reading_text = text
            if isinstance(overlay, dict) and overlay.get("selected") is not None:
                sel_t = float(cut.get("at") or 0) * seconds
                hold_t = seconds - sel_t
                read_t = sel_t - reading_since
                if read_t > 3.2:
                    raise StoryboardError(
                        f"{where} 选项阅读窗 {read_t:.1f}s 过长（上限 3.2s，推荐 2.0–2.8s），手机端会卡顿"
                    )
                if hold_t > 2.2:
                    raise StoryboardError(
                        f"{where} 选中后停留 {hold_t:.1f}s 过长（上限 2.2s，推荐 0.7–1.0s）"
                    )
                if hint_prompts and hold_t > 1.2:
                    print(
                        f"提示：{where} 选中选项后空等 {hold_t:.1f}s，建议压至 0.7–1.0s 直接切下一动作",
                        file=sys.stderr,
                    )
                break
    elif stage in {"be", "be1", "be2"}:
        if seconds > 3.8:
            raise StoryboardError(
                f"{where} 无台词坏结局段（{stage}）时长 {seconds:.1f}s 超限（上限 3.8s，推荐 2.5–3.5s）"
            )
        for cut in cuts:
            if isinstance(cut.get("stamp"), dict) and float(cut.get("at") or 0) > 0:
                stamp_t = float(cut.get("at") or 0) * seconds
                if stamp_t > 2.2:
                    raise StoryboardError(
                        f"{where} 坏结局砸章前空等 {stamp_t:.1f}s 过长（上限 2.2s，推荐 ≤ 1.8s）"
                    )
                break
    elif stage == "cta":
        if seconds > 4.2:
            raise StoryboardError(
                f"{where} 无台词结尾引导段（cta）时长 {seconds:.1f}s 超限（上限 4.2s，推荐 3.0–3.8s）"
            )


def _resolve_music_drop(raw, seconds: float, cuts: list[dict], where: str):
    """True drops at 0. An event name is resolved to the same second as that picture cut."""
    if raw in (None, False):
        return None
    if raw is True:
        return 0.0
    if isinstance(raw, str) and raw.strip():
        return _event_time(raw.strip(), seconds, cuts, where)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise StoryboardError(f"{where}.music_drop 须为布尔值、秒数或 on_choice_select / on_stamp_enter")
    value = round(float(raw), 3)
    if not 0 <= value <= seconds + 0.001:
        raise StoryboardError(f"{where}.music_drop {value} 超出本镜 {seconds:.2f} 秒")
    return value


def _event_time(event: str, seconds: float, cuts: list[dict], where: str) -> float:
    if event == "on_choice_select":
        for cut in cuts:
            overlay = cut.get("choice_overlay")
            if isinstance(overlay, dict) and overlay.get("selected") is not None:
                return round(float(cut.get("at") or 0) * seconds, 3)
        raise StoryboardError(f"{where} 的 on_choice_select 找不到已选中的选项")
    if event == "on_stamp_enter":
        for cut in cuts:
            if isinstance(cut.get("stamp"), dict):
                return round(float(cut.get("at") or 0) * seconds, 3)
        raise StoryboardError(f"{where} 的 on_stamp_enter 找不到印章")
    raise StoryboardError(f"{where} 未知音效事件 {event}")


def _resolve_effects(effects, seconds: float, cuts: list[dict], where: str):
    if not effects:
        return None
    if not isinstance(effects, list):
        raise StoryboardError(f"{where}.effects 必须是数组")
    resolved = []
    for cue in effects:
        if not isinstance(cue, dict) or not str(cue.get("path") or "").strip():
            raise StoryboardError(f"{where}.effects 需要 path")
        event = str(cue.get("event") or "").strip()
        if event:
            at = _event_time(event, seconds, cuts, where)
        elif "at" in cue and not isinstance(cue.get("at"), bool):
            at = round(float(cue["at"]), 3)
        else:
            raise StoryboardError(f"{where}.effects 需要 at 或 event")
        if not 0 <= at <= seconds + 0.001:
            raise StoryboardError(f"{where} 音效时间 {at} 超出本镜 {seconds:.2f} 秒")
        item = {"path": str(cue["path"]).strip().replace("\\", "/"), "at": at}
        if "gain" in cue:
            item["gain"] = cue["gain"]
        resolved.append(item)
    return resolved


def _picture_follows_lips(shot: dict) -> bool:
    """正脸口型或带对白的非特写跟原声走；手部、桌面、道具特写是画外音。"""
    if isinstance(shot.get("lip_sync"), bool):
        return shot["lip_sync"]
    if not str(shot.get("audio") or "").strip():
        return False
    return shot.get("shot_size") != "detail"


def _inherit_camera(cuts: list[dict], camera: list, where: str) -> None:
    """Split one move at UI changes. Explicit cut framing and actual edits are independent."""
    if len(camera) != 2 or any(
        not isinstance(point, list) or len(point) != 3
        or any(type(v) not in (int, float) or not low <= v <= high
               for v, (low, high) in zip(point, ((0, 1), (0, 1), (1, 3))))
        for point in camera
    ):
        raise StoryboardError(f"{where}.camera 需要两个 [中心x, 中心y, 放大倍数] 取景点")
    i = 0
    while i < len(cuts):
        if "camera" in cuts[i]:
            i += 1
            continue
        j = i + 1
        while j < len(cuts):
            prev, cur = cuts[j - 1], cuts[j]
            if ("camera" in cur or cur.get("transition", "none") != "none"
                    or prev.get("video") != cur.get("video") or prev.get("image") != cur.get("image")
                    or not _is_overlay_state_change(prev, cur)):
                break
            j += 1
        start = cuts[i]["at"]
        stop = cuts[j]["at"] if j < len(cuts) else 1.0
        point = camera[0]
        for k in range(i, j):
            if k + 1 == j:
                nxt = camera[1]
            else:
                ratio = (cuts[k + 1]["at"] - start) / (stop - start)
                nxt = [round(a + (b - a) * ratio, 7) for a, b in zip(*camera)]
            cuts[k]["camera"] = [list(point), list(nxt)]
            point = nxt
        i = j


def _apply_motion(shot: dict, cuts: list[dict], where: str) -> None:
    for i, cut in enumerate(cuts):
        at = cut.setdefault("at", 0.0)
        if (type(at) not in (int, float) or not 0 <= at <= 0.99
                or (i == 0 and at != 0) or (i > 0 and at <= cuts[i - 1]["at"])):
            raise StoryboardError(f"{where}.cuts 的 at 须从 0 开始，严格递增至多 0.99")
    camera = shot.get("camera")
    if isinstance(camera, str):
        preset = _CAMERA_PRESETS.get(camera)
        if preset is None:
            raise StoryboardError(f"{where}.camera 不支持 {camera}")
        _inherit_camera(cuts, preset, where)
    elif isinstance(camera, list):
        _inherit_camera(cuts, camera, where)
    elif camera not in (None, ""):
        raise StoryboardError(f"{where}.camera 须是预设名称或两个取景点")
    speed = shot.get("speed")
    if speed not in (None, ""):
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 1 <= float(speed) <= 1.5:
            raise StoryboardError(f"{where}.speed 必须在 1 到 1.5 之间")
        for cut in cuts:
            cut["speed"] = float(speed)
    motion = shot.get("motion")
    if motion not in (None, "", "none", "shake"):
        raise StoryboardError(f"{where}.motion 只支持 shake")
    if motion == "shake":
        for cut in cuts:
            cut["motion"] = "shake"
    follows_lips = _picture_follows_lips(shot)
    for cut in cuts:
        cut_speed = cut.get("speed", 1)
        if follows_lips and isinstance(cut_speed, (int, float)) and cut_speed > 1:
            raise StoryboardError(
                f"{where} 开了 lip_sync，镜头和 cuts 都禁止设置 speed > 1.0，否则画面会与口型错位"
            )
        transition = cut.get("transition", shot.get("transition") or "none")
        if transition not in _TRANSITIONS:
            raise StoryboardError(f"{where}.transition 不支持 {transition}")


def _enforce_scene_outfits(shots: list) -> None:
    blocks = []
    for index, shot in enumerate(shots, 1):
        raw = shot.get("scene_block", "")
        if raw in (None, ""):
            blocks.append("")
            continue
        if not isinstance(raw, str) or not raw.strip():
            raise StoryboardError(f"镜头 {index}.scene_block 必须是非空字符串")
        blocks.append(raw.strip())
    if not any(blocks):
        return
    if not all(blocks):
        raise StoryboardError("写了 scene_block 之后，每一镜都要有 scene_block")
    outfits: dict[tuple[str, str], str] = {}
    last: dict[str, tuple[str, str]] = {}
    changed: set[str] = set()
    for shot, block in zip(shots, blocks):
        for ref in [*(shot.get("refs") or []), *(shot.get("video_refs") or [])]:
            text = str(ref).replace("\\", "/")
            match = _OUTFIT_RE.search(text)
            if not match:
                continue
            who = match.group(1).lower()
            key = (block, who)
            previous = outfits.get(key)
            if previous and previous != text:
                raise StoryboardError(f"场次 {block} 里 {who} 只能有一套服装：{previous} 与 {text}")
            outfits[key] = text
            seen = last.get(who)
            if seen and seen[0] != block and seen[1] != text:
                changed.add(block)
            last[who] = (block, text)
    texts: dict[str, str] = {}
    for shot, block in zip(shots, blocks):
        blob = " ".join(str(shot.get(key) or "") for key in ("subtitle", "context_hook", "on_screen"))
        texts[block] = texts.get(block, "") + " " + blob
    for block in changed:
        if not _TIME_CUE_RE.search(texts.get(block, "")):
            raise StoryboardError(f"场次 {block} 换了服装，必须写时间过渡，例如「同一夜」或「次日」")


def _optional_seed(shot: dict, key: str, where: str) -> int | None:
    if key not in shot or shot[key] in (None, ""):
        return None
    value = shot[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise StoryboardError(f"{where}.{key} 必须是非负整数")
    return value


def compile_storyboard(
    data: dict,
    *,
    source: Path,
    check_refs: bool = False,
    hint_missing_refs: bool = False,
    hint_prompts: bool = False,
) -> tuple[dict, dict]:
    if not isinstance(data, dict):
        raise StoryboardError("storyboard.json 根必须是对象")
    style_id = _need_str(data, "style_id", "顶层")
    if style_id not in mg.load_visual_styles():
        raise StoryboardError(f"未知 style_id：{style_id}")
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        raise StoryboardError("shots 必须是非空数组")
    props = {row.get("id"): row for row in data.get("props") or []}
    for prop_id, prop in props.items():
        if not isinstance(prop_id, str) or not isinstance(prop, dict) or not str(prop.get("appearance") or "").strip():
            raise StoryboardError("每个 prop 都要有 id 和 appearance")
        if "appearance_zh" in prop and (
            not isinstance(prop["appearance_zh"], str) or not prop["appearance_zh"].strip()
        ):
            raise StoryboardError(f"道具 {prop_id} 的 appearance_zh 必须是非空字符串")
    cast_ids = _cast_ids(data)
    provider = data.get("provider") or "comfyui"
    sop_mode = data.get("sop_mode") or "story_be_cta"

    lip_sync = 0
    previous_size = None
    durations: list[float] = []
    segments = []
    jobs = []
    known_videos: dict[str, str] = {}
    missing_refs: list[str] = []
    segment_real_cuts: list[int] = []
    shot_meta: list[dict] = []
    video_spans: dict[str, list[tuple[int, float, float, float, str]]] = {}
    for index, shot in enumerate(shots, 1):
        where = f"镜头 {index}"
        if not isinstance(shot, dict):
            raise StoryboardError(f"{where} 必须是对象")
        shot_id = _need_str(shot, "id", where)
        purpose = _need_str(shot, "purpose", where)
        if "choice_setup" in shot:
            _need_str(shot, "choice_setup", where)
        if "animatic_frame" in shot:
            _safe_relative(shot["animatic_frame"], f"{where}.animatic_frame", _IMAGE_SUFFIXES)
        if "visual_focus" in shot and shot["visual_focus"] not in ("character", "insert", "space"):
            raise StoryboardError(f"{where}.visual_focus 只能是 character、insert 或 space")
        subjects = shot.get("visible_subjects")
        if "visible_subjects" in shot:
            if not isinstance(subjects, list) or not all(isinstance(s, str) and s.strip() for s in subjects):
                raise StoryboardError(f"{where}.visible_subjects 须逐人写可见特征，无人入画用空数组")
            if not subjects and (shot.get("lip_sync") or shot.get("silent_on_screen") or shot.get("visual_focus") == "character"):
                raise StoryboardError(f"{where}.visible_subjects 为无人入画，与人物表演设置冲突")
        stage = _need_str(shot, "stage", where)
        if stage not in {"hook", "story", "choice", "be", "be1", "be2", "rewrite", "cta"}:
            raise StoryboardError(f"{where}.stage 不支持 {stage}")
        shot_size = _need_str(shot, "shot_size", where)
        if previous_size == shot_size:
            raise StoryboardError(f"{where} 与上一镜景别相同（{shot_size}），必须交替")
        previous_size = shot_size
        speaker = str(shot.get("speaker") or "").strip()
        if cast_ids is not None and speaker and speaker not in cast_ids:
            raise StoryboardError(f"{where} 的说话人 {speaker} 不在 cast 里")
        hold_after = shot.get("hold_after", 0)
        if type(hold_after) not in (int, float) or not 0 <= hold_after <= 1:
            raise StoryboardError(f"{where}.hold_after 必须在 0 到 1.0 秒之间")
        audio_rel = str(shot.get("audio") or "").strip()
        if audio_rel:
            audio_rel = _safe_relative(audio_rel, f"{where}.audio", {".wav"})
            audio_path = (source.parent / audio_rel).resolve()
            if not audio_path.is_file():
                raise StoryboardError(f"{where} 的 audio 不存在：{audio_rel}")
            speech_seconds = _speech_seconds(audio_path)
            seconds = round(speech_seconds + hold_after, 3)
            if shot.get("audio_lead_in") and shot.get("lip_sync") is True and not shot.get("clip_audio"):
                raise StoryboardError(f"{where} 独立配音的 audio_lead_in 仅用于画外音，口型镜须保持声画同步")
            if seconds > _MAX_SECONDS:
                raise StoryboardError(f"{where} 加上 hold_after 后为 {seconds:.2f} 秒，超出 {_MAX_SECONDS:g} 秒上限")
        else:
            seconds = shot.get("seconds")
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not _MIN_SECONDS <= float(seconds) <= _MAX_SECONDS:
                raise StoryboardError(f"{where}.seconds 必须在 {_MIN_SECONDS:g} 到 {_MAX_SECONDS:g} 秒之间")
            seconds = float(seconds)
        durations.append(float(seconds))
        subtitle = shot.get("subtitle") or ""
        dialogue = shot.get("dialogue", subtitle)
        if not isinstance(subtitle, str) or not isinstance(dialogue, str):
            raise StoryboardError(f"{where} 的 subtitle / dialogue 必须是字符串")
        if dialogue.strip() != subtitle.strip():
            raise StoryboardError(f"{where} 的 dialogue 必须与 subtitle 逐字相同")
        video_prompt = _with_subjects(_need_str(shot, "prompt_video", where), subjects)
        spoken = subtitle.strip()
        if not _clip_audio_enabled(shot):
            _reject_speech_prompt(where, video_prompt, spoken)
        if stage in {"be", "be1", "be2"} and spoken:
            if not speaker or _ANNOUNCER_SPEAKER_RE.match(speaker):
                raise StoryboardError(
                    f"{where} 是坏结局（{stage}），禁止使用旁白/播音员或无归属说教；"
                    "请注明承受后果的角色并使用原作对白，或用无台词动作呈现结果"
                )
        if shot.get("lip_sync") is True and subtitle.strip():
            lip_sync += 1
        mouth_visible = shot.get("mouth_visible")
        if mouth_visible is not None and not isinstance(mouth_visible, bool):
            raise StoryboardError(f"{where}.mouth_visible 须为布尔值")
        if (
            spoken
            and stage not in _PACE_SKIP_STAGES
            and shot.get("lip_sync") is not True
            and shot_size in {"close", "closeup", "medium"}
            and mouth_visible is not False
        ):
            if provider == "metaso":
                raise StoryboardError(
                    f"{where} 景别为 {shot_size} 且有对白，正脸露嘴镜头须设 lip_sync: true；"
                    "若为背影/侧影/手物画外音，请改用 detail/ots 或显式标注 mouth_visible: false"
                )
            if hint_prompts and shot_size in {"close", "closeup"}:
                print(
                    f"提示：{shot_id} 景别为 {shot_size} 且有对白但未开 lip_sync；如正脸露嘴请改设 lip_sync: true",
                    file=sys.stderr,
                )
        raw_silent = shot.get("silent_on_screen")
        silent_on_screen: list[str] = []
        if raw_silent not in (None, []):
            if not isinstance(raw_silent, list) or not all(
                isinstance(item, str) and item.strip() for item in raw_silent
            ):
                raise StoryboardError(f"{where}.silent_on_screen 必须是非空字符串数组")
            silent_on_screen = [item.strip() for item in raw_silent]
        _check_line_pace(where, stage, speech_seconds if audio_rel else float(seconds),
                         spoken, shot.get("lip_sync") is True)
        video = _safe_relative(_need_str(shot, "video", where), f"{where}.video")
        last_from = str(shot.get("last_frame_from") or "").strip()
        tail_rel = ""
        if last_from:
            if last_from not in known_videos:
                raise StoryboardError(f"{where} 的 last_frame_from 必须指向前面已经出现的镜头")
            tail_rel = _tail_rel(known_videos[last_from])
        known_videos[shot_id] = video
        raw_refs = shot.get("refs") or []
        if not isinstance(raw_refs, list):
            raise StoryboardError(f"{where}.refs 必须是数组")
        refs = [_safe_relative(item, f"{where}.refs", _IMAGE_SUFFIXES) for item in raw_refs]
        exempt = {tail_rel} if tail_rel else set()
        for rel in refs:
            if rel in exempt:
                continue
            if not (source.parent / rel).is_file():
                missing_refs.append(f"{shot_id} {rel}")
        raw_video_refs = shot.get("video_refs", [])
        if not isinstance(raw_video_refs, list):
            raise StoryboardError(f"{where}.video_refs 必须是数组")
        video_refs = [_safe_relative(item, f"{where}.video_refs", _IMAGE_SUFFIXES) for item in raw_video_refs]
        for rel in video_refs:
            if not (source.parent / rel).is_file():
                missing_refs.append(f"{shot_id} {rel}")
        frame_prompt = _with_subjects(_frame_prompt(shot, "prompt_frame", where), subjects)
        process = _FRAME_PROCESS_RE.search(frame_prompt)
        if process:
            raise StoryboardError(f"{where}.prompt_frame 只写静止的起手状态，发现过程词「{process.group()}」")
        end_frame, end_prompt = _end_frame_inputs(shot, where, source.parent)
        end_prompt = _with_subjects(end_prompt, subjects)
        first_image = mg._frame_output_for(video) if frame_prompt else tail_rel
        if end_prompt and not first_image:
            raise StoryboardError(f"{where}.prompt_end_frame 需要本镜 prompt_frame 或 last_frame_from 提供首帧")
        if end_frame and not (source.parent / end_frame).is_file():
            missing_refs.append(f"{shot_id} {end_frame}")
        metaso_roles = []
        if provider == "metaso" or video_refs:
            audio_reference = shot.get("lip_sync") is True and bool(audio_rel or spoken)
            if audio_reference and (end_frame or end_prompt or last_from):
                raise StoryboardError(
                    f"{where} 的秘塔口型参考不能用 last_frame_from、end_frame 或 prompt_end_frame 锁帧。"
                    "用 lip_sync: false 做画外音，或把口型安排到独立镜头"
                )
            if audio_reference and not (first_image or video_refs):
                raise StoryboardError(f"{where} 的秘塔口型镜需要 prompt_frame 或 video_refs")
            end_image = mg._end_frame_output_for(video) if end_prompt else end_frame
            metaso_roles, numbers = _metaso_image_roles(
                where, video_prompt, first_image, video_refs, end_image, has_audio=audio_reference,
            )
            if hint_prompts and first_image and video_refs:
                mapping = "、".join(f"图片{item['number']}={item['path']}" for item in metaso_roles)
                missing = "、".join(f"图片{i}" for i in range(2, len(video_refs) + 2) if i not in numbers)
                tip = f"。建议在 prompt_video 说明 {missing} 的职责" if missing else ""
                print(f"提示：{shot_id} 实际图号 {mapping}{tip}", file=sys.stderr)
        complexity = shot.get("complexity", "")
        if complexity not in (None, ""):
            if not isinstance(complexity, str) or not complexity.strip():
                raise StoryboardError(f"{where}.complexity 必须是字符串")
            complexity = complexity.strip()
        else:
            complexity = ""
        frame_seed = _optional_seed(shot, "frame_seed", where)
        video_seed = _optional_seed(shot, "video_seed", where)
        raw_cuts = shot.get("cuts")
        if raw_cuts:
            if not isinstance(raw_cuts, list) or not all(isinstance(item, dict) for item in raw_cuts):
                raise StoryboardError(f"{where}.cuts 必须是对象数组")
            cuts = [dict(item) for item in raw_cuts]
        else:
            cuts = [{
                "at": 0.0,
                "video": video,
                "speaker": shot.get("speaker") or "",
                "subtitle": subtitle,
                "caption": shot.get("caption") or ("subtitle" if subtitle.strip() else "none"),
            }]
        if "clip_audio" in shot:
            if shot.get("clip_audio") is not True and shot.get("clip_audio") is not False:
                raise StoryboardError(f"{where}.clip_audio 须为布尔值")
            for cut in cuts:
                cut["clip_audio"] = shot["clip_audio"]
        else:
            for cut in cuts:
                if "clip_audio" not in cut:
                    cut["clip_audio"] = False
                elif cut["clip_audio"] is not True and cut["clip_audio"] is not False:
                    raise StoryboardError(f"{where}.clip_audio 须为布尔值")
        segment = {
            "stage": stage,
            "purpose": purpose,
            "seconds": float(seconds),
            "music": shot.get("music", 0.5 if data.get("music") else 0),
            "shots": cuts,
        }
        if audio_rel:
            segment["audio"] = audio_rel
            segment["voice_text"] = subtitle
        if shot.get("audio_lead_in"):
            segment["audio_lead_in"] = shot["audio_lead_in"]
        if shot.get("audio_tail"):
            segment["audio_tail"] = shot["audio_tail"]
        primary = cuts[0]
        for key in ("context_hook", "choice_overlay", "cta_card", "stamp", "transition", "headline"):
            if shot.get(key) not in (None, "", {}):
                primary[key] = shot[key]
        if shot.get("caption") == "none":
            primary["caption"] = "none"
            primary["subtitle"] = ""
        _apply_motion(shot, cuts, where)
        consumed_videos = _chain_cut_starts(cuts, float(seconds))
        video_prompt = _time_prompt(video_prompt, consumed_videos.get(video, 0.0), where)
        _check_silent_stage_budget(where, stage, float(seconds), spoken, cuts, hint_prompts=hint_prompts)
        real_cuts_count = _analyze_segment_cuts(
            cuts, float(seconds), sop_mode, where, hint_prompts=hint_prompts,
        )
        segment_real_cuts.append(real_cuts_count)
        shot_meta.append({
            "id": shot_id,
            "last_frame_from": last_from,
            "has_prompt_frame": bool(frame_prompt),
            "has_spoken": bool(spoken),
            "seconds": float(seconds),
            "stage": stage,
        })
        for cut_idx, cut in enumerate(cuts):
            cut_vid = cut.get("video")
            if not cut_vid:
                continue
            c_at = float(cut.get("at") or 0)
            c_nxt = float(cuts[cut_idx + 1]["at"]) if cut_idx + 1 < len(cuts) else 1.0
            c_speed = float(cut.get("speed") or 1.0)
            c_start = float(cut.get("start") or 0.0)
            c_end = c_start + max(0.0, (c_nxt - c_at) * float(seconds) * c_speed)
            p0, p1 = _cut_camera_points(cut)
            video_spans.setdefault(str(cut_vid), []).append(
                (index, c_start, c_end, max(p0[2], p1[2]), shot_id)
            )
        resolved_effects = _resolve_effects(shot.get("effects"), float(seconds), cuts, where)
        if resolved_effects:
            segment["effects"] = resolved_effects
        music_drop = _resolve_music_drop(shot.get("music_drop", False), float(seconds), cuts, where)
        if music_drop is not None:
            segment["music_drop"] = music_drop
        segments.append(segment)

        prop_notes = []
        zh_notes = []
        chinese_video = (provider == "metaso" or bool(video_refs)) and mh.is_chinese_prompt(video_prompt)
        for prop_id in shot.get("prop_ids") or []:
            prop = props.get(prop_id)
            if prop is None:
                raise StoryboardError(f"{where} 引用了未定义道具 {prop_id}")
            prop_notes.append(f"{prop_id}: {prop['appearance']}")
            if chinese_video:
                appearance = str(prop.get("appearance_zh") or prop["appearance"]).strip()
                zh_notes.append(appearance)
                if hint_prompts and not mh.is_chinese_prompt(appearance):
                    print(f"提示：{shot_id} 的道具 {prop_id} 建议补 appearance_zh", file=sys.stderr)
        prop_line = (" Keep these props exactly: " + "; ".join(prop_notes) + ".") if prop_notes else ""
        video_prop_line = ("\n保持道具一致：" + "；".join(zh_notes) + "。") if zh_notes else prop_line
        job = {
            "shot_id": shot_id,
            "style_id": style_id,
            "dialogue": subtitle.strip(),
            "dialogue_sha256": mg.dialogue_sha256(subtitle) if subtitle.strip() else "",
            "lip_sync": shot.get("lip_sync") is True,
            "clip_audio": any(cut.get("clip_audio") for cut in cuts),
            "video": video,
            "refs": refs,
            "frame_prompt": frame_prompt + prop_line if frame_prompt else "",
            "video_prompt": video_prompt + video_prop_line,
            "last_frame_from": last_from,
        }
        if complexity:
            job["complexity"] = complexity
        if video_refs:
            job["video_refs"] = video_refs
        if frame_seed is not None:
            job["frame_seed"] = frame_seed
        if video_seed is not None:
            job["video_seed"] = video_seed
        if end_frame:
            job["end_frame"] = end_frame
        if end_prompt:
            job["prompt_end_frame"] = end_prompt
        if metaso_roles:
            job["image_roles"] = metaso_roles
        if speaker:
            job["speaker"] = speaker
        if silent_on_screen:
            job["silent_on_screen"] = silent_on_screen
        if audio_rel:
            job["audio"] = audio_rel
        job["seconds"] = float(seconds)
        needed_clip = consumed_videos.get(video, float(seconds))
        job["clip_seconds"] = round(max(float(seconds), needed_clip), 3)
        jobs.append(job)

    _enforce_scene_outfits(shots)
    if lip_sync > 4:
        raise StoryboardError(f"正脸开口镜最多 4 个，当前 {lip_sync} 个")
    if len(durations) >= 6 and len({round(item, 3) for item in durations}) == 1:
        raise StoryboardError("全片镜长完全相同，禁止 8×5 秒机械均分")

    total_sec = sum(durations)
    total_cuts = sum(len(seg["shots"]) for seg in segments)
    total_real_cuts = sum(segment_real_cuts)
    # Director guardrail 1: consecutive static long shots (> 4.0s with <= 1 real visual cut)
    static_run = 0
    for seg, real_c in zip(segments, segment_real_cuts):
        if seg["stage"] not in _PACE_SKIP_STAGES and seg["seconds"] > 4.0 and real_c <= 1:
            static_run += 1
            if static_run >= 3:
                raise StoryboardError(
                    "连续 3 镜以上单镜超过 4 秒且未拆真实 cuts，节奏过于站桩；"
                    "请按 A-B-R 切镜法拆出多刀真实 cuts 或穿插 1.2–1.8 秒反应镜"
                )
        else:
            static_run = 0

    # Expressiveness guardrail A: silent dead-air budget across full story
    silent_sec = sum(meta["seconds"] for meta in shot_meta if not meta["has_spoken"])
    if total_sec >= 25.0 and silent_sec / total_sec > 0.30:
        raise StoryboardError(
            f"全片无对白静默占比过高：{silent_sec:.1f}s / {total_sec:.1f}s（{silent_sec / total_sec * 100:.1f}% > 30%），"
            "手机端会明显拖沓；请压缩 choice / be / cta 空窗或补充短句"
        )

    # Expressiveness guardrail B: cross-segment overlapping video reuse without >=1.35x tight crop
    for video_rel, spans in video_spans.items():
        for idx_a in range(len(spans)):
            seg_a, sa, ea, za, id_a = spans[idx_a]
            for idx_b in range(idx_a + 1, len(spans)):
                seg_b, sb, eb, zb, id_b = spans[idx_b]
                if seg_a == seg_b:
                    continue
                if sa < eb - 0.05 and sb < ea - 0.05:
                    if max(za, zb) < _REUSE_TIGHT_ZOOM:
                        raise StoryboardError(
                            f"镜头 {id_a} 与 {id_b} 跨段重叠复用 {video_rel}（{sa:.1f}-{ea:.1f}s vs {sb:.1f}-{eb:.1f}s），"
                            f"且裁切缩放仅 {max(za, zb):.2f}x < {_REUSE_TIGHT_ZOOM:g}x；请换独立反打素材或裁紧至 ≥ 1.35x 眼部/半脸特写"
                        )
                    if hint_prompts:
                        print(
                            f"提示：镜头 {id_a} 与 {id_b} 跨段借用同一视频 {video_rel}（已裁切 {max(za, zb):.2f}x），有条件建议补独立反打",
                            file=sys.stderr,
                        )

    # Expressiveness guardrail C: consecutive locked-camera drag via last_frame_from into a silent tail
    for prev_meta, cur_meta in zip(shot_meta, shot_meta[1:]):
        if (
            cur_meta["last_frame_from"] == prev_meta["id"]
            and not cur_meta["has_prompt_frame"]
            and not cur_meta["has_spoken"]
            and prev_meta["seconds"] + cur_meta["seconds"] > 7.5
        ):
            raise StoryboardError(
                f"镜头 {prev_meta['id']} → {cur_meta['id']} 通过 last_frame_from 连续锁死同一机位进入静音尾段，"
                f"合计 {prev_meta['seconds'] + cur_meta['seconds']:.1f}s（> 7.5s）极易被划走；请切新动作/手机特写或压缩尾段"
            )

    # Director guardrail 2: full story (>= 30s) must show a lip-sync face in the first 15s and >= 2 overall
    if total_sec >= 30.0:
        cursor = 0.0
        early_lip = 0
        for shot_row, job_row in zip(shots, jobs):
            if cursor < 15.0 and job_row["lip_sync"] and job_row["dialogue"]:
                early_lip += 1
            cursor += float(job_row["seconds"])
        if early_lip < 1:
            raise StoryboardError(
                "总时长 ≥ 30 秒的故事片，前 15 秒内至少须安排 1 个正脸开口镜（lip_sync: true），"
                "禁止前十几秒全程藏脸画外音"
            )
        if lip_sync < 2:
            raise StoryboardError(
                f"总时长 ≥ 30 秒的故事片，全片正脸开口镜至少 2 个（上限 4 个），当前仅 {lip_sync} 个"
            )

    if hint_prompts:
        if total_sec >= 25.0 and 0.25 < (silent_sec / total_sec) <= 0.30:
            print(
                f"提示：当前无对白静默占 {silent_sec / total_sec * 100:.1f}%（{silent_sec:.1f}s / {total_sec:.1f}s），"
                "建议压到 25% 以内以保持手机端紧迫感",
                file=sys.stderr,
            )
        if total_sec >= 35.0 and total_real_cuts > 0 and (total_sec / total_real_cuts) > 3.0:
            print(
                f"提示：当前总时长 {total_sec:.1f}s、真实画面切镜 {total_real_cuts} 刀（平均 {total_sec / total_real_cuts:.2f}s/刀 > 3.0s；"
                f"含叠层共 {total_cuts} 刀），建议在画外音或反应段拆出更多真实 cuts",
                file=sys.stderr,
            )
        missing_fx = [
            f"第 {idx} 段({seg['stage']})"
            for idx, seg in enumerate(segments, 1)
            if seg["stage"] in {"choice", "be", "be1", "be2"}
            and not seg.get("effects")
            and seg.get("music_drop") is None
        ]
        if missing_fx:
            print(
                f"提示：{'、'.join(missing_fx)} 未配置 effects 或 music_drop，建议绑定音效或配乐骤停增强冲击",
                file=sys.stderr,
            )
    if missing_refs:
        detail = "、".join(missing_refs)
        if check_refs:
            raise StoryboardError(f"参考图不存在：{detail}")
        if hint_missing_refs:
            print(f"提示：参考图还不存在（上一镜尾帧除外）：{detail}", file=sys.stderr)

    edit = {
        "sop_mode": data.get("sop_mode") or "story_be_cta",
        "lang": data.get("lang") or "zh",
        "theme": data.get("theme") or "noir_cinema",
        "accent": data.get("accent") or "#d4b88c",
        "segments": segments,
    }
    if str(data.get("comment_seed") or "").strip():
        edit["comment_seed"] = str(data["comment_seed"]).strip()
    if data.get("music"):
        edit["music"] = data["music"]
    if "episode" in data:
        try:
            edit["episode"] = build_episode(data, edit)
        except ValueError as exc:
            raise StoryboardError(str(exc)) from exc
    elif sop_mode == "story_cta":
        raise StoryboardError("线性短剧请填写 episode")
    media_jobs = {
        "source": source.name,
        "style_id": style_id,
        "provider": provider,
        "props": list(props.values()),
        "jobs": jobs,
    }
    if hint_prompts:
        for message in direction.review_notes(shots, segments, jobs, provider):
            print(f"导演复核：{message}", file=sys.stderr)
    return edit, media_jobs


def _viewer_lines(row: dict) -> list[str]:
    """Surface only what a viewer can read. Prompts and private notes stay out."""
    lines = []
    hook = row.get("context_hook")
    if isinstance(hook, str) and hook.strip():
        lines.append(f"导读：{hook.strip()}")
    subtitle = row.get("subtitle") or ""
    if isinstance(subtitle, str) and subtitle.strip() and row.get("caption") != "none":
        speaker = row.get("speaker") or ""
        prefix = f"{speaker}：" if isinstance(speaker, str) and speaker.strip() else ""
        lines.append(f"字幕：{prefix}{subtitle.strip()}")
    choice = row.get("choice_overlay")
    if isinstance(choice, dict):
        prompt = choice.get("prompt") or ""
        options = []
        for index, opt in enumerate(choice.get("options") or []):
            letter = "ABCD"[index] if index < 4 else str(index + 1)
            if isinstance(opt, str) and opt.strip():
                options.append(f"{letter}. {opt.strip()}")
            elif isinstance(opt, dict) and str(opt.get("text") or "").strip():
                label = str(opt.get("label") or letter).strip()
                options.append(f"{label}. {str(opt['text']).strip()}")
        selected = choice.get("selected")
        state = "未选择" if selected is None else f"选中第 {selected + 1} 项"
        badge = choice.get("badge") or ""
        if isinstance(badge, str) and badge.strip():
            state += f"，{badge.strip()}"
        lines.append(f"选项（{state}）：{prompt}" + (("；" + "；".join(options)) if options else ""))
    stamp = row.get("stamp")
    if isinstance(stamp, dict) and str(stamp.get("title") or "").strip():
        badge = str(stamp.get("badge") or "BAD END").strip()
        lines.append(f"印章：{badge} {str(stamp['title']).strip()}")
    card = row.get("cta_card")
    if isinstance(card, dict) and str(card.get("title") or "").strip():
        parts = [str(card.get(key) or "").strip() for key in ("brand", "title", "subtitle", "prompt", "button")]
        lines.append("引导卡：" + " / ".join(part for part in parts if part))
    return lines


def render_blind_timeline(data: dict, segments: list[dict] | None = None) -> str:
    """A viewer-only timeline. Understanding notes and generation prompts are omitted."""
    shots = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(shots, list):
        raise StoryboardError("shots 必须是非空数组")
    lines = [
        "# 时间轴盲测稿",
        "",
        "完整时间轴用于第二轮。先单独发 blind_review_choice.md 并收回原答，再发本稿。理解稿、提示词与人设说明留给编辑。",
        "",
        "逐条检查六项。注明具体镜号；区分影响理解、错选和代价的阻断问题与措辞、画面细节的提醒。",
        "1. 人物认领：每个人为什么在这里。只出现在选项按钮里的名字不算介绍。",
        "2. 突发设定拦截：理解抉择或后果所需的关键信息，有没有到结局才突然出现？",
        "3. 因果咬合：结尾人物凭什么接得上前面的选择。只报名字、不给动机，不算埋上。",
        "4. 去说明书腔：角色是在当前场景中对人说话，还是在向观众念设定？",
        "5. 语速时长匹配：用每段秒数对字幕字数，字少会不会说完发呆，字多会不会念不完。口型镜还要能看清脸和嘴。",
        "6. 节奏与视觉冲突：前 3 秒能否看清引发变化的事件？角色反应是否符合当时所知与所求？无对白静默是否 ≤ 25%；是否存在同机位连拖超过 7 秒。",
        "",
        "三问因果自测（逐题引镜号，区分上屏事实和猜测）：",
        "- Q1：沿用第一轮原答。你当时想劝主角怎么做，依据是什么？主角为什么会赌另一项？",
        "- Q2：这个选择怎样改变了主角最在意的事？举出选前、选后各一幕，说明已经发生的具体代价。",
        "- Q3：遮住印章和引导卡，你想回到哪一刻改哪个动作，想挽回什么？可以回答不想重选并说明原因。",
        "若危险仅在事后揭晓、决定性的损失只靠标签或猜测、引导卡与这次损失无关，记为阻断。编译成功只说明稿件可供评审。",
        "",
    ]
    if data.get("sop_mode") == "story_cta":
        lines = ["# 时间轴盲测稿", "",
                 "只看本稿，谁遇到了什么变故？为什么要这样做？用镜号说明人物行动、后果和反应。",
                 "遮住引导卡，能否说出本集结果？看完引导卡，去 if_line 可以做什么？", ""]
    total_sec_bt = 0.0
    total_cuts_bt = 0
    real_cuts_bt = 0
    silent_sec_bt = 0.0
    lip_total_bt = 0
    lip_early_bt = 0
    be_speakers_bt = []
    for idx_bt, s_bt in enumerate(shots):
        if not isinstance(s_bt, dict):
            continue
        sec_bt = segments[idx_bt]["seconds"] if segments is not None else s_bt.get("seconds")
        dur_bt = float(sec_bt) if isinstance(sec_bt, (int, float)) and not isinstance(sec_bt, bool) else 0.0
        spoken_bt = str(s_bt.get("subtitle") or "").strip()
        if not spoken_bt:
            silent_sec_bt += dur_bt
        if s_bt.get("lip_sync") is True and spoken_bt:
            lip_total_bt += 1
            if total_sec_bt < 15.0:
                lip_early_bt += 1
        cuts_bt = (
            segments[idx_bt]["shots"]
            if segments is not None
            else (s_bt.get("cuts") if isinstance(s_bt.get("cuts"), list) and s_bt.get("cuts") else [s_bt])
        )
        total_cuts_bt += len(cuts_bt)
        real_cuts_bt += 1 + sum(
            1 for c_i in range(1, len(cuts_bt)) if _is_real_visual_cut(cuts_bt[c_i - 1], cuts_bt[c_i])
        )
        if str(s_bt.get("stage") or "") in {"be", "be1", "be2"}:
            be_speakers_bt.append(str(s_bt.get("speaker") or "静音").strip() or "静音")
        total_sec_bt += dur_bt
    avg_real_bt = (total_sec_bt / real_cuts_bt) if real_cuts_bt else 0.0
    silent_pct_bt = round(silent_sec_bt / total_sec_bt * 100) if total_sec_bt else 0
    be_desc_bt = "、".join(be_speakers_bt) if be_speakers_bt else "无"
    lines += [
        f"视觉节奏摘要：总时长 {total_sec_bt:.1f}s｜真实切镜 {real_cuts_bt} 刀（平均 {avg_real_bt:.2f}s/刀；含叠层共 {total_cuts_bt} 刀）"
        f"｜无对白静默 {silent_sec_bt:.1f}s（{silent_pct_bt}%）｜正脸口型 {lip_total_bt} 镜（前 15s：{lip_early_bt} 镜）｜BE 视角：{be_desc_bt}",
        "",
    ]
    for _, block in _viewer_shot_blocks(shots, segments):
        lines.extend(block)
    return "\n".join(lines).rstrip() + "\n"


def _viewer_shot_blocks(shots, segments):
    cursor = 0.0
    visible_keys = ("context_hook", "subtitle", "choice_overlay", "stamp", "cta_card")
    for index, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            raise StoryboardError(f"镜头 {index} 必须是对象")
        seconds = segments[index - 1]["seconds"] if segments is not None else shot.get("seconds")
        duration = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
        start, end = cursor, cursor + duration
        cursor = end
        shot_id = str(shot.get("id") or f"V{index}")
        on_screen = shot.get("on_screen")
        if not isinstance(on_screen, str) or not on_screen.strip():
            on_screen = "（本镜未写 on_screen，盲测无法知道画面里是谁）"
        lines = [f"## {start:.1f}–{end:.1f}s　{shot_id}"]
        lines.append(f"- 画面：{on_screen.strip()}")
        cuts = shot.get("cuts") if isinstance(shot.get("cuts"), list) else []
        if cuts:
            for key in visible_keys:
                shot_value = shot.get(key)
                if shot_value in (None, "", {}):
                    continue
                if any(isinstance(cut, dict) and cut.get(key) not in (None, "", {}) for cut in cuts):
                    continue
                for item in _viewer_lines({key: shot_value, "speaker": shot.get("speaker"), "caption": shot.get("caption")}):
                    lines.append(f"- {start:.1f}s {item}")
            for cut in cuts:
                if not isinstance(cut, dict):
                    continue
                at = cut.get("at") if isinstance(cut.get("at"), (int, float)) and not isinstance(cut.get("at"), bool) else 0.0
                moment = start + max(0.0, float(at)) * duration
                for item in _viewer_lines(cut):
                    lines.append(f"- {moment:.1f}s {item}")
        else:
            for item in _viewer_lines(shot):
                lines.append(f"- {item}")
        lines.append("")
        yield start, lines


def render_blind_choice(data: dict, segments: list[dict]) -> str:
    """End at the first displayed choice. Its shot description may reveal the outcome."""
    lines = ["# 抉择前盲测稿", "", "此刻你会劝主角怎么做？哪一幕让你这么想？另一项对主角有什么吸引力？请先回复，再看后文。", ""]
    for shot, (start, block), segment in zip(data["shots"], _viewer_shot_blocks(data["shots"], segments), segments):
        earlier_cuts = []
        for cut in segment["shots"]:
            moment = start + cut.get("at", 0.0) * segment["seconds"]
            choice = cut.get("choice_overlay")
            if isinstance(choice, dict) and choice.get("options"):
                lines.extend(earlier_cuts)
                visible = {key: choice[key] for key in ("prompt", "options") if key in choice}
                lines.append(f"## {moment:.1f}s　抉择")
                if shot.get("choice_setup") and choice.get("selected") is None:
                    lines.append(f"- 画面：{shot['choice_setup'].strip()}")
                lines.extend(_viewer_lines({"choice_overlay": visible}))
                if choice.get("selected") is not None:
                    lines.append("审稿提示：成片首次亮出选项时已经选中，观众没有独立作答的阅读窗。")
                return "\n".join(lines).rstrip() + "\n"
            earlier_cuts.extend(f"- {moment:.1f}s {item}" for item in _viewer_lines(cut))
        lines.extend(block)
    # An incomplete storyboard should never expose its ending as a first-round packet.
    return "本稿没有上屏的互动选项，无法进行抉择前盲测。\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--outdir", type=Path)
    parser.add_argument("--check-refs", action="store_true", help="缺少参考图时失败。默认只提示；上一镜尾帧不要求已经存在")
    parser.add_argument("--check-review", action="store_true", help="只读核对本版剧本、分镜各三轮 AI 自审记录，不写编译产物")
    args = parser.parse_args(argv)
    source = args.input.resolve()
    outdir = (args.outdir or source.parent).resolve()
    try:
        data = json.loads(source.read_text(encoding="utf-8-sig"))
        edit, jobs = compile_storyboard(
            data, source=source, check_refs=args.check_refs, hint_missing_refs=not (args.check_refs or args.check_review),
            hint_prompts=not args.check_review,
        )
        record, issues = story_review.review_packet(
            outdir, data, edit, jobs, _viewer_lines, check_only=args.check_review,
        )
    except (OSError, json.JSONDecodeError, StoryboardError, mg.MediaGenError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    audit = {"ai_review": str(record), "review_issues": issues}
    if args.check_review:
        print(json.dumps(audit, ensure_ascii=False))
        return 2 if issues else 0
    (outdir / "video-edit.json").write_text(json.dumps(edit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (outdir / "media_jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    timeline = outdir / "blind_review_timeline.md"
    timeline.write_text(render_blind_timeline(data, edit["segments"]), encoding="utf-8")
    preview = outdir / "blind_review_choice.md"
    preview.write_text(render_blind_choice(data, edit["segments"]), encoding="utf-8")
    review = outdir / "direction_review.md"
    review.write_text(direction.render_review(data["shots"], edit["segments"], jobs["jobs"], jobs["provider"]), encoding="utf-8")
    extra = {}
    if "episode" in edit:
        home = outdir / "blind_review_home.md"
        home.write_text(home_review(edit["episode"]), encoding="utf-8")
        extra["blind_home"] = str(home)
    print(json.dumps({
        **audit,
        **extra,
        "video_edit": str(outdir / "video-edit.json"),
        "media_jobs": str(outdir / "media_jobs.json"),
        "blind_review": str(timeline),
        "blind_choice": str(preview),
        "direction_review": str(review),
        "shots": len(jobs["jobs"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
