#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile one storyboard.json into video-edit.json and a media job list.

Subtitles, choices, stamps and prompts live only in the storyboard. The edit
file and the generation jobs are derived, so a line cannot drift between them.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import media_gen as mg  # noqa: E402


class StoryboardError(ValueError):
    """Invalid single-source storyboard."""


_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
# Ordinary spoken shots. Choice cards and CTA cards are not continuous speech.
_DENSE_CHARS_PER_SEC = 6.5
_NORMAL_CHARS_PER_SEC = 4.5
_NORMAL_PAUSE_SEC = 0.8
_LIP_SYNC_SLACK_SEC = 2.2
_PACE_SKIP_STAGES = {"choice", "cta"}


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

    lip_sync = 0
    previous_size = None
    durations: list[float] = []
    segments = []
    jobs = []
    known_videos: dict[str, str] = {}
    missing_refs: list[str] = []
    for index, shot in enumerate(shots, 1):
        where = f"镜头 {index}"
        if not isinstance(shot, dict):
            raise StoryboardError(f"{where} 必须是对象")
        shot_id = _need_str(shot, "id", where)
        purpose = _need_str(shot, "purpose", where)
        stage = _need_str(shot, "stage", where)
        if stage not in {"hook", "story", "choice", "be", "be1", "be2", "rewrite", "cta"}:
            raise StoryboardError(f"{where}.stage 不支持 {stage}")
        shot_size = _need_str(shot, "shot_size", where)
        if previous_size == shot_size:
            raise StoryboardError(f"{where} 与上一镜景别相同（{shot_size}），必须交替")
        previous_size = shot_size
        seconds = shot.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 2 <= float(seconds) <= 8:
            raise StoryboardError(f"{where}.seconds 必须在 2 到 8 秒之间")
        durations.append(float(seconds))
        subtitle = shot.get("subtitle") or ""
        dialogue = shot.get("dialogue", subtitle)
        if not isinstance(subtitle, str) or not isinstance(dialogue, str):
            raise StoryboardError(f"{where} 的 subtitle / dialogue 必须是字符串")
        if dialogue.strip() != subtitle.strip():
            raise StoryboardError(f"{where} 的 dialogue 必须与 subtitle 逐字相同")
        video_prompt = shot.get("prompt_video") or ""
        if not isinstance(video_prompt, str):
            raise StoryboardError(f"{where}.prompt_video 必须是字符串")
        spoken = subtitle.strip()
        if spoken:
            if "{dialogue}" in video_prompt:
                video_prompt = video_prompt.replace("{dialogue}", spoken)
            elif spoken not in video_prompt:
                raise StoryboardError(f"{where} 的 prompt_video 必须包含字幕原文，或使用 {{dialogue}} 占位")
        if shot.get("lip_sync") is True and subtitle.strip():
            lip_sync += 1
        _check_line_pace(where, stage, float(seconds), spoken, shot.get("lip_sync") is True)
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
        end_raw = shot.get("end_frame") or shot.get("prompt_end_frame") or ""
        if shot.get("end_frame") not in (None, "") and shot.get("prompt_end_frame") not in (None, ""):
            if str(shot.get("end_frame")).strip() != str(shot.get("prompt_end_frame")).strip():
                raise StoryboardError(f"{where} 的 end_frame 与 prompt_end_frame 不一致")
        end_frame = _safe_relative(str(end_raw), f"{where}.end_frame", _IMAGE_SUFFIXES) if str(end_raw or "").strip() else ""
        complexity = shot.get("complexity", "")
        if complexity not in (None, ""):
            if not isinstance(complexity, str) or not complexity.strip():
                raise StoryboardError(f"{where}.complexity 必须是字符串")
            complexity = complexity.strip()
        else:
            complexity = ""
        frame_seed = _optional_seed(shot, "frame_seed", where)
        video_seed = _optional_seed(shot, "video_seed", where)
        segment = {
            "stage": stage,
            "purpose": purpose,
            "seconds": float(seconds),
            "music": shot.get("music", 0.5),
            "shots": shot.get("cuts") or [{
                "at": 0.0,
                "video": video,
                "start": 0.0,
                "clip_audio": True,
                "speaker": shot.get("speaker") or "",
                "subtitle": subtitle,
                "caption": shot.get("caption") or ("subtitle" if subtitle.strip() else "none"),
            }],
        }
        if shot.get("audio_lead_in"):
            segment["audio_lead_in"] = shot["audio_lead_in"]
        if shot.get("audio_tail"):
            segment["audio_tail"] = shot["audio_tail"]
        if shot.get("effects"):
            segment["effects"] = shot["effects"]
        primary = segment["shots"][0]
        for key in ("context_hook", "choice_overlay", "cta_card", "stamp", "transition", "headline"):
            if shot.get(key) not in (None, "", {}):
                primary[key] = shot[key]
        if shot.get("caption") == "none":
            primary["caption"] = "none"
            primary["subtitle"] = ""
        segments.append(segment)

        prop_notes = []
        for prop_id in shot.get("prop_ids") or []:
            prop = props.get(prop_id)
            if prop is None:
                raise StoryboardError(f"{where} 引用了未定义道具 {prop_id}")
            prop_notes.append(f"{prop_id}: {prop['appearance']}")
        prop_line = (" Keep these props exactly: " + "; ".join(prop_notes) + ".") if prop_notes else ""
        job = {
            "shot_id": shot_id,
            "style_id": style_id,
            "dialogue": subtitle.strip(),
            "dialogue_sha256": mg.dialogue_sha256(subtitle) if subtitle.strip() else "",
            "video": video,
            "refs": refs,
            "frame_prompt": (shot.get("prompt_frame") or "") + prop_line,
            "video_prompt": video_prompt + prop_line,
            "last_frame_from": last_from,
        }
        if complexity:
            job["complexity"] = complexity
        if frame_seed is not None:
            job["frame_seed"] = frame_seed
        if video_seed is not None:
            job["video_seed"] = video_seed
        if end_frame:
            job["end_frame"] = end_frame
        jobs.append(job)

    if lip_sync > 2:
        raise StoryboardError(f"正脸开口镜最多 2 个，当前 {lip_sync} 个")
    if len(durations) >= 6 and len({round(item, 3) for item in durations}) == 1:
        raise StoryboardError("全片镜长完全相同，禁止 8×5 秒机械均分")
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
    media_jobs = {
        "source": source.name,
        "style_id": style_id,
        "provider": data.get("provider") or "comfyui",
        "props": list(props.values()),
        "jobs": jobs,
    }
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


def render_blind_timeline(data: dict) -> str:
    """A viewer-only timeline. Understanding notes and generation prompts are omitted."""
    shots = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(shots, list):
        raise StoryboardError("shots 必须是非空数组")
    lines = [
        "# 时间轴盲测稿",
        "",
        "只记录观众按时间能看到的内容。盲测时只发这一份，不要附理解稿、生成提示词或人设说明。",
        "",
        "逐条挑刺，五项都要过。任一项不通过，就打回改 storyboard.json。",
        "1. 人物认领：每个人为什么在这里。只出现在选项按钮里的名字不算介绍。",
        "2. 突发设定拦截：身份、继承权、旧仇有没有突然蹦出来，而且这句自己也没把因果说完。",
        "3. 因果咬合：结尾人物凭什么接得上前面的选择。只报名字、不给动机，不算埋上。",
        "4. 去说明书腔：有没有「他的××叫某某」这种给观众上课的台词。",
        "5. 语速时长匹配：用每段秒数对字幕字数，字少会不会说完发呆，字多会不会念不完。口型镜还要能看清脸和嘴。",
        "",
    ]
    cursor = 0.0
    visible_keys = ("context_hook", "subtitle", "choice_overlay", "stamp", "cta_card")
    for index, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            raise StoryboardError(f"镜头 {index} 必须是对象")
        seconds = shot.get("seconds")
        duration = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
        start, end = cursor, cursor + duration
        cursor = end
        shot_id = str(shot.get("id") or f"V{index}")
        on_screen = shot.get("on_screen")
        if not isinstance(on_screen, str) or not on_screen.strip():
            on_screen = "（本镜未写 on_screen，盲测无法知道画面里是谁）"
        lines.append(f"## {start:.1f}–{end:.1f}s　{shot_id}")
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
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--outdir", type=Path)
    parser.add_argument("--check-refs", action="store_true", help="缺少参考图时失败。默认只提示；上一镜尾帧不要求已经存在")
    args = parser.parse_args(argv)
    source = args.input.resolve()
    try:
        data = json.loads(source.read_text(encoding="utf-8-sig"))
        edit, jobs = compile_storyboard(
            data, source=source, check_refs=args.check_refs, hint_missing_refs=not args.check_refs,
        )
    except (OSError, json.JSONDecodeError, StoryboardError, mg.MediaGenError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    outdir = (args.outdir or source.parent).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "video-edit.json").write_text(json.dumps(edit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (outdir / "media_jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    timeline = outdir / "blind_review_timeline.md"
    timeline.write_text(render_blind_timeline(data), encoding="utf-8")
    print(json.dumps({
        "video_edit": str(outdir / "video-edit.json"),
        "media_jobs": str(outdir / "media_jobs.json"),
        "blind_review": str(timeline),
        "shots": len(jobs["jobs"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
