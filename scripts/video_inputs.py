"""Local review of the actual prompt, ordered pictures and dry voice before video generation."""
from __future__ import annotations

import hashlib
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import quote
import wave

from PIL import Image

import audit_audio
from metaso_h3 import MIN_AUDIO_SECONDS, PADDED_AUDIO_SECONDS


def _local(root, path):
    path = Path(path)
    if path.anchor or ".." in path.parts or not (root / path).resolve().is_relative_to(root):
        raise ValueError("视频输入必须使用作品目录内的相对路径")
    return (root / path).resolve()


def validate_paths(root, selected, by_id):
    _local(root, "ai_review/video")
    for row in selected:
        for field in ("video", "frame", "end_frame", "audio"):
            if row.get(field):
                _local(root, row[field])
        prev = by_id.get(row.get("last_frame_from"))
        if prev:
            _local(root, prev["video"])


def source_notes(root, data, selected):
    """When a source is available, catch an uncompiled edit or a replacement WAV."""
    if not data.get("source"):
        return {}
    source = _local(root, data["source"])
    if not source.is_file():
        raise ValueError("找不到任务对应的源分镜，请在作品目录重编译后审核")
    from compile_storyboard import compile_storyboard

    board = json.loads(source.read_text(encoding="utf-8-sig"))
    _, fresh = compile_storyboard(board, source=source)
    current = {job["shot_id"]: job for job in fresh["jobs"]}
    cast = {c["id"].strip(): c for c in board.get("cast") or []}
    shots = {s["id"]: s for s in board["shots"]}
    notes = {}
    for job in selected:
        sid = job["shot_id"]
        if job != current.get(sid):
            raise ValueError(f"{sid} 与源分镜或配音实测时长不符，请重新编译")
        shot = shots[sid]
        actor = cast.get(shot.get("speaker"), {})
        notes[sid] = {
            "action": str(shot.get("on_screen") or ""),
            "voice_id": actor.get("voice_id") or "",
            "instruction": str(shot.get("instruction") or actor.get("instruction") or ""),
            "custom": bool(shot.get("instruction")),
        }
    return notes


_TIMED = re.compile(r"(\d+(?:\.\d+)?)\s*(?:秒|s)?\s*[-–—~至]\s*(\d+(?:\.\d+)?)\s*(?:秒|s\b)", re.I)


def _timing_notes(prompt, profile):
    """Flag likely conflicts, leaving speaker identification to the reviewer."""
    spans = list(_TIMED.finditer(prompt))
    for i, match in enumerate(spans):
        action = prompt[match.end():spans[i + 1].start() if i + 1 < len(spans) else None]
        start, stop = map(float, match.groups())
        if re.search(r"开口|张嘴|开始说|begins? (?:to speak|speaking)", action, re.I):
            if start > profile["start"] + .15:
                yield f"指令约 {start:.2f}s 开口，WAV 约 {profile['start']:.2f}s 起声。核对是否让说话人晚开口。"
            if stop < profile["end"] - .15:
                yield f"开口段到 {stop:.2f}s，WAV 约 {profile['end']:.2f}s 才结束。检查是否提前闭嘴。"


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _target_ratio(settings):
    if "width" in settings:
        return settings["width"] / settings["height"]
    if settings["ratio"] != "adaptive":
        w, h = settings["ratio"].split(":")
        return int(w) / int(h)
    return None


def inspect_job(root, row, options, preview, source=None):
    sid = row["shot_id"]
    item = dict(preview, shot_id=sid, dialogue=row.get("dialogue") or "", speaker=row.get("speaker") or "",
                seconds=row.get("seconds"), clip_seconds=row.get("clip_seconds"), notes=source or {},
                frame_prompt=row.get("frame_prompt") or "", end_prompt=row.get("prompt_end_frame") or "",
                images=[], warnings=[], blockers=[])
    warnings = item["warnings"]
    ratio = _target_ratio(preview["settings"])
    paths = [p for p in (options["first_frame"], *(options.get("reference_images") or []), options["last_frame"]) if p]
    roles = preview["roles"]
    if len(roles) != len(paths) + int(bool(options["audio"])):
        raise ValueError(f"{sid} 图片、声音与请求顺序不符")
    for index, path in enumerate(paths, 1):
        rel = path.resolve().relative_to(root).as_posix()
        with Image.open(path) as image:
            w, h = image.size
            image.load()
        role = roles[index - 1]
        item["images"].append(dict(path=rel, role=role, width=w, height=h, sha256=_sha(path)))
        if ratio and (role != "reference_image" or (index == 1 and options["first_frame"])):
            loss = 1 - min(w / h / ratio, ratio * h / w)
            if loss >= .05:
                warnings.append(f"图{index} 与输出比例不同，居中铺满时约裁掉 {loss:.0%}。检查人脸、手和道具。")
    if row.get("image_roles") is not None:
        actual = [{"number": i, "role": pic["role"], "path": pic["path"]} for i, pic in enumerate(item["images"], 1)]
        if actual != row["image_roles"]:
            item["blockers"].append("实际图序或用途与编译稿不符")
    if row.get("audio"):
        audio = _local(root, row["audio"])
        try:
            profile = audit_audio.voice_profile(str(audio))
        except (ValueError, wave.Error, EOFError) as exc:
            raise ValueError(f"{sid} 配音不可用。{exc}") from exc
        warnings.extend(profile.pop("warnings"))
        role = roles[-1] if options["audio"] else "edit_only"
        item["audio"] = dict(profile, path=audio.relative_to(root).as_posix(), role=role, sha256=_sha(audio))
        if role == "reference_audio" and profile["seconds"] < MIN_AUDIO_SECONDS:
            item["audio"]["padded_to"] = PADDED_AUDIO_SECONDS
        if profile["full_scale"]:
            warnings.append(f"原声有 {profile['full_scale']} 个满量程采样点，试听尖峰是否失真。")
        if row.get("seconds") and profile["end"] > float(row["seconds"]) + .02:
            item["blockers"].append("有声段超过成片镜长，请重编译或调整剪点")
        if source and not source["custom"]:
            warnings.append("未单独指定本句表演，连听前后对白，检查语气是否随处境变化。")
        if row.get("lip_sync"):
            if not options["audio"]:
                item["blockers"].append("口型镜的配音未接入视频模型")
            if row.get("speaker") in (row.get("silent_on_screen") or []):
                item["blockers"].append("同一角色同时被要求开口和闭嘴")
            warnings.extend(_timing_notes(row["video_prompt"], profile))
    elif row.get("dialogue") and not row.get("clip_audio"):
        item["blockers"].append("缺少独立配音")
    if row.get("clip_audio"):
        warnings.append("剪辑采用片段原声，生成后须另听实际音轨。")
    return item


def check_files(root, item):
    for asset in [*item["images"], item.get("audio")]:
        if asset and _sha(_local(root, asset["path"])) != asset["sha256"]:
            raise ValueError(f"{item['shot_id']} 送审后素材发生变化，请复审")


_ROLES = {"first_frame": "首帧", "last_frame": "尾帧", "reference_image": "构图或人物参考",
          "reference_audio": "口型参考音频", "audio": "模型驱动音频", "edit_only": "仅用于剪辑"}
_FIELDS = ("提示词核对", "图片核对", "声音核对")


def _record(folder, item, write):
    sid = item["shot_id"]
    encoded = json.dumps(item, ensure_ascii=False, sort_keys=True).encode()
    version = hashlib.sha256(encoded).hexdigest()
    path = folder / f"{version[:20]}.json"
    if write and not path.exists():
        blank = {"镜号": sid, "版本": version, **dict.fromkeys(_FIELDS, ""), "结论": "待审"}
        path.write_text(json.dumps(blank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        review = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return path, "本版未审或输入已更换"
    except (ValueError, OSError):
        return path, "记录无法读取"
    if not isinstance(review, dict) or review.get("版本") != version or review.get("镜号") != sid:
        return path, "记录与本镜输入不符"
    if review.get("结论") != "通过":
        return path, "需返工" if review.get("结论") == "返工" else "待审"
    answers = [review.get(key) for key in _FIELDS]
    if not all(isinstance(a, str) and a.strip() for a in answers) or len({a.strip() for a in answers}) != len(answers):
        return path, "请分别写明提示词、实际图片和声音的核对结果"
    return path, ""


def review_packet(folder: Path, items, *, write):
    """Only the review action writes files. A check or submission never fills in answers."""
    result = {"jobs": [], "issues": []}
    if write:
        folder.mkdir(exist_ok=True, parents=True)
    previous = None
    for item in items:
        path, issue = _record(folder, item, write)
        item["record"] = path.name
        item["status"] = "、".join(item["blockers"]) or issue or "记录齐全"
        if issue or item["blockers"]:
            result["issues"].append(f"{item['shot_id']} {item['status']}")
        if item.get("audio"):
            if previous:
                change = item["audio"]["rms_dbfs"] - previous["audio"]["rms_dbfs"]
                if abs(change) >= 6:
                    item["warnings"].append(f"与 {previous['shot_id']} 原声电平相差 {change:+.1f} dB，连听确认。")
            previous = item
        result["jobs"].append({"shot_id": item["shot_id"], "record": str(path), "warnings": item["warnings"]})
    if write:
        page = folder / "index.html"
        page.write_text(_render(items), encoding="utf-8")
        result["input_review"] = str(page)
    return result


def _render(items):
    parts = ['''<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>视频生成前逐镜复核</title>
<style>
body{margin:0 auto;max-width:1080px;padding:4vw;background:#f5f4ef;color:#252a32;font:16px/1.6 system-ui}
article{padding:24px;background:white;margin:20px 0;border-radius:14px}
h1,h2,p{margin:0 0 10px}a{color:#126456}nav{display:flex;gap:15px;flex-wrap:wrap}
.row,section{display:flex;flex-wrap:wrap;gap:16px}.text{flex:1 1 350px;min-width:0}
figure{margin:0;width:210px}img{width:100%;max-height:380px;object-fit:contain;background:#eee}
figcaption,small{font-size:14px;color:#505667}audio{max-width:100%}
li{color:#914020}pre{font:14px/1.7 system-ui;white-space:pre-wrap;background:#f4f6f6;padding:14px}
body{overflow-wrap:anywhere}summary{color:#126456;cursor:pointer}
</style><h1>视频生成前逐镜复核</h1>
<p>本地预览 · 逐镜打开原图、听完整对白，再对照送出的提示词。电平按原 WAV 估算，有声区间精度约 20 毫秒。核对结果以本版记录为准。</p>''']
    parts.append("<nav>" + "".join(f'<a href="#s{i}">{escape(x["shot_id"])}</a>' for i, x in enumerate(items)) + "</nav>")
    for i, item in enumerate(items):
        notes = item["notes"]
        parts.append(f'<article id="s{i}"><h2>{escape(item["shot_id"])}　{escape(item["speaker"])}　'
                     f'<small>{escape(item["status"])}</small></h2><div class="row"><section>')
        for j, pic in enumerate(item["images"], 1):
            url = "../../" + quote(pic["path"])
            label = f'图{j} · {_ROLES[pic["role"]]} · {pic["width"]}×{pic["height"]}'
            parts.append(f'<figure><a href="{url}"><img loading="lazy" alt="{label}" src="{url}"></a>'
                         f'<figcaption>{label}</figcaption></figure>')
        parts.append('</section><div class="text">')
        if notes.get("action"):
            parts.append(f'<p>{escape(notes["action"])}</p>')
        if item["dialogue"]:
            parts.append(f'<p><b>{escape(item["dialogue"])}</b></p>')
        a = item.get("audio")
        if a:
            parts.append(f'<audio controls preload="none" src="../../{quote(a["path"])}"></audio>'
                         f'<p>{_ROLES[a["role"]]} · {a["seconds"]:g}s · 有声约 {a["start"]:.2f}–{a["end"]:.2f}s'
                         f' · RMS {a["rms_dbfs"]:.1f} dBFS</p>')
            if "padded_to" in a:
                parts.append(f'<p>仅上传时补静音到 {a["padded_to"]}s，试听与剪辑用原录音。</p>')
            if notes.get("instruction"):
                parts.append(f'<p>分镜配音指令　{escape(notes["instruction"])}</p>')
        else:
            parts.append('<p>没有独立 WAV，核对是否需要片段原声。</p>')
        parts.append("<ul>" + "".join(f"<li>{escape(msg)}</li>" for msg in item["warnings"]) + "</ul>")
        parts.append(f'<small>{item["provider"]} · 计划镜长 {escape(str(item["seconds"] or "待核"))}s · '
                     f'<a href="{item["record"]}">本镜审查记录</a></small></div></div>')
        if item["frame_prompt"] or item["end_prompt"]:
            prompts = "\n".join(p for p in (item["frame_prompt"], item["end_prompt"]) if p)
            parts.append(f'<details><summary>另查生图提示词</summary><pre>{escape(prompts)}</pre></details>')
        parts.append(f'<details open><summary>最终视频提示词与参数</summary><pre>{escape(item["prompt"])}</pre>'
                     f'<small>{escape(json.dumps(item["settings"], ensure_ascii=False))}</small></details></article>')
    return "\n".join(parts) + "</html>"
