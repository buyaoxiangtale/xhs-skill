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
    print(json.dumps({"video_edit": str(outdir / "video-edit.json"), "media_jobs": str(outdir / "media_jobs.json"), "shots": len(jobs["jobs"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
