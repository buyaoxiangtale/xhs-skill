"""Local editorial checks on the compiled cut. Heuristics are prompts for review, never approval."""
from __future__ import annotations

import math
import re


_INSERT = re.compile(
    r"只(?:拍|见|露|至)[^。；]{0,14}(?:手|腕|袖)|(?:裁|截)[^。；]{0,5}(?:腕|肘)|"
    r"脸在画框[^。；]{0,3}外|纯道具|手部特写|hands? only|cropped at (?:the )?(?:wrist|elbow)",
    re.I,
)
_TIME_RANGE = re.compile(r"\d+(?:\.\d+)?\s*(?:秒|s)?\s*[-–—~至]\s*(\d+(?:\.\d+)?)\s*(?:秒|s\b)", re.I)
_FOCUS = {"character": "人物", "insert": "局部", "space": "空间"}


def _focus(shot):
    if shot.get("visual_focus"):
        return _FOCUS[shot["visual_focus"]]
    if shot.get("lip_sync"):
        return "人物？"
    if shot["shot_size"] in ("detail", "insert") or any(
        _INSERT.search(shot.get(key) or "") for key in ("prompt_video", "prompt_frame", "on_screen")
    ):
        return "局部？"
    return "待核"


def _runs(shots, segments, flags, minimum, duration, advice):
    first = 0
    for index, flag in enumerate([*flags, False]):
        if flag:
            continue
        if index - first >= minimum:
            length = sum(seg["seconds"] for seg in segments[first:index])
            if length >= duration:
                yield f"{shots[first]['id']}–{shots[index - 1]['id']}（{length:g}s）{advice}"
        first = index + 1


def _windows(shots, segments):
    """Measure actual contiguous, unchanged, unselected choices and CTA text across cuts."""
    active = None
    for shot, seg in zip(shots, segments):
        cuts = seg["shots"]
        for i, cut in enumerate(cuts):
            stop = cuts[i + 1]["at"] if i + 1 < len(cuts) else 1
            seconds = (stop - cut["at"]) * seg["seconds"]
            choice, card = cut.get("choice_overlay"), cut.get("cta_card")
            key = None
            if isinstance(choice, dict) and choice.get("selected") is None:
                options = [o.get("text") if isinstance(o, dict) else o for o in choice.get("options") or []]
                key = ("选项", [choice.get("prompt"), *options])
            elif isinstance(card, dict):
                key = ("引导卡", [card.get("title"), card.get("subtitle"), card.get("prompt"),
                                  card.get("button", "去 if_line 改写剧情")])
            if active and key != active[0]:
                yield active
                active = None
            if key:
                if not active:
                    active = [key, shot["id"], 0.0]
                active[2] += seconds
    if active:
        yield active


def _read_load(shots, segments):
    for (label, fields), sid, seconds in _windows(shots, segments):
        count = sum(ch.isalnum() for field in fields for ch in str(field or ""))
        # Rough screen-reading cue for Chinese, independent of spoken dialogue pacing.
        text = "".join(str(f or "") for f in fields)
        dense = bool(re.search("[\u3400-\u9fff]", text)) and count > 8 * seconds
        yield f"{sid} {label}可读 {seconds:.2f}s，正文约 {count} 字符", dense or (label == "选项" and seconds < 2)


def _used_seconds(job, seg):
    cuts = seg["shots"]
    used = 0.0
    for i, cut in enumerate(cuts):
        if cut.get("video") == job["video"]:
            stop = cuts[i + 1]["at"] if i + 1 < len(cuts) else 1
            used += (stop - cut["at"]) * seg["seconds"] * float(cut.get("speed", 1))
    return round(used, 3)


def review_notes(shots, segments, jobs, provider):
    if any("visible_subjects" in s for s in shots):
        missing = [s["id"] for s in shots if "visible_subjects" not in s]
        if missing:
            yield f"{'、'.join(missing)} 未登记 visible_subjects。逐人核对生成正文，纯空镜或道具用空数组。"
    yield from _runs(shots, segments, [_focus(s).startswith("局部") for s in shots], 3, 6,
                     "连续局部或道具。遮住对白，能否看出谁在犹豫、谁改变了行动？必要时切人物反应或空间关系。")
    yield from _runs(shots, segments, [any(c.get("context_hook") for c in seg["shots"]) for seg in segments],
                     4, 0, "连续顶部导读。先去掉重复解释，检查眼睛是否一直在上下追字。")
    for line, short in _read_load(shots, segments):
        if short:
            yield line + "，阅读偏紧。按原速试读并给出选择，保留原文，调整入场或停留。"
    previous_choice = None
    for shot, seg, job in zip(shots, segments, jobs):
        sid = shot["id"]
        used = _used_seconds(job, seg)
        end = max((float(t) for t in _TIME_RANGE.findall(job["video_prompt"])), default=0)
        if end > used + 0.01:
            yield f"{sid} 动作写到 {end:g}s，本镜素材只采用 {used:g}s。重排动作或用 {{t100}} 对齐出点。"
        if provider == "metaso" and (job.get("end_frame") or job.get("prompt_end_frame")):
            request = max(4, math.ceil(job["clip_seconds"]))
            if request > used + 0.01:
                yield f"{sid} H3 尾帧在 {request}s，采用至 {used:g}s。提前完成关键动作，检查实际切出帧。"
        if not shot.get("on_screen"):
            yield f"{sid} 缺少 on_screen，补充观众能直接看见的变化。"
        if shot.get("visual_focus") == "insert" and shot.get("lip_sync"):
            yield f"{sid} 局部镜开了口型，确认能同时看见说话人的眼睛和嘴。"
        for cut in seg["shots"]:
            choice = cut.get("choice_overlay")
            if isinstance(choice, dict):
                if choice.get("selected") is None:
                    if not previous_choice and not shot.get("choice_setup"):
                        yield f"{sid} 没写 choice_setup。第一轮盲测只展示选项，核对选择前还有哪些关键画面。"
                elif not previous_choice or any(previous_choice.get(k) != choice.get(k) for k in ("prompt", "options")):
                    yield f"{sid} 选项首次出现或换字时就已选中，没有独立阅读窗。"
            previous_choice = choice
        if seg["stage"] in ("be", "be1", "be2") and seg["shots"][0].get("stamp"):
            yield f"{sid} 入镜即盖章。确认上一镜已经让人看清后果和当事人的反应。"


def render_review(shots, segments, jobs, provider):
    lines = [
        "# 导演复核稿", "", "内部审稿，勿发给隔离读者。先遮住台词和提示词，检查人物、动作和后果。"
        "问号表示按文字推测，需对照画面。", "", "## 只看画面", "",
        "| 片中时间 | 镜号 | 视觉重心 | 画面 |", "| --- | --- | --- | --- |",
    ]
    cursor = 0
    for shot, seg in zip(shots, segments):
        end = cursor + seg["seconds"]
        action = str(shot.get("on_screen") or "待补").replace("|", r"\|").replace("\n", " ")
        lines.append(f"| {cursor:.2f}–{end:.2f}s | {shot['id']} | {_focus(shot)} | {action} |")
        cursor = end
    notes = list(review_notes(shots, segments, jobs, provider))
    lines += ["", "## 需要复看", "", *[f"- {note}" for note in notes or ["未发现规则命中的疑点，仍需对照实际画面。"]]]
    lines += ["", "## 阅读与剪点", "", *[f"- {line}" for line, _ in _read_load(shots, segments)], "",
              "以下为各镜主素材的采用范围。实际切入切出、反打与音效以剪辑稿为准。", ""]
    for shot, seg, job in zip(shots, segments, jobs):
        used = _used_seconds(job, seg)
        prompts = [("首帧", job["frame_prompt"]), ("尾帧", job.get("prompt_end_frame")), ("视频", job["video_prompt"])]
        lines.append(f"### {shot['id']} · 成片 {seg['seconds']:g}s · 主素材 0–{used:g}s")
        lines.append("")
        if job["refs"] and job["frame_prompt"]:
            lines.append("- 首帧参考　" + "、".join(job["refs"]))
        if job.get("image_roles"):
            lines.append("- 视频输入　" + "、".join(
                f"图片{item['number']}={item['path']}（{item['role']}）" for item in job["image_roles"]
            ))
        for cut in seg["shots"]:
            media = cut.get("video") or cut.get("image") or "原画"
            lines.append(f"- 段内 {cut['at'] * seg['seconds']:.2f}s　{media} 从 {cut.get('start', 0):g}s 起，"
                         f"{cut.get('speed', 1):g} 倍速，取景 {cut.get('camera', '原构图')}，转场 {cut.get('transition', 'none')}")
        for key, body in prompts:
            if body:
                lines.append(f"- {key}　{body.replace(chr(10), ' ')}")
        lines.append("")
    return "\n".join(lines)
