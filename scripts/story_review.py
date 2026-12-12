"""Prepare local reading copies and check the assistant's six editorial reviews.

No model calls or automatic ratings. A record belongs to one compiled revision.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROUNDS = {
    "剧本一读·易懂度": "一句话复述与最早的疑点",
    "剧本二读·吸引力": "前三秒的悬念、最想划走的时刻与原因",
    "剧本三读·兑现与视听适配": "场面如何兑现首页、改后因果与片尾复核",
    "分镜一看·易懂度": "静音复述与最易误认的动作",
    "分镜二看·吸引力": "最抓人的画面与最弱的剪点、时间和原因",
    "分镜三看·衔接与可拍性": "前后镜、提示词与实际采用段复核",
}


def _blank_record(revision):
    return {
        "版本": revision,
        "自审": {
            name: {"镜号": "", "原文证据": "", question: "", "修改或保留理由": "",
                   "评分": None, "有阻断": None}
            for name, question in ROUNDS.items()
        },
    }


def _story_cut(cut, evidence):
    """Keep only audience-facing content. Generated labels aren't quote evidence."""
    visible = {k: cut[k] for k in ("context_hook", "subtitle", "caption", "speaker") if k in cut}
    if visible.get("caption") == "none":
        visible.pop("subtitle", None)
    evidence.extend(s for s in (visible.get("context_hook"), visible.get("subtitle")) if isinstance(s, str))
    choice = cut.get("choice_overlay")
    if isinstance(choice, dict):
        visible["choice_overlay"] = {k: choice[k] for k in ("prompt", "options", "selected") if k in choice}
        for item in [choice.get("prompt"), *(choice.get("options") or [])]:
            value = item.get("text") if isinstance(item, dict) else item
            if isinstance(value, str):
                evidence.append(value)
    return visible


def _reading_copies(shots, segments, viewer_lines):
    """Withhold the homepage, author notes, verdicts and sales pitch."""
    opening = ["# 开头三秒", "", "只算此时已能看见的线索。字幕出现不代表已经读完或听完。", ""]
    story = ["# 正片故事", ""]
    silent = ["# 无对白分镜", ""]
    evidence = {}
    end = 0.0
    for shot, segment in zip(shots, segments):
        start = end
        end = round(start + segment["seconds"], 6)
        if segment["stage"] == "cta":
            continue
        sid = shot["id"].strip()
        action = shot["on_screen"].strip() if isinstance(shot.get("on_screen"), str) else ""
        heading = f"## {start:.2f}–{end:.2f}s　{sid}"
        picture = f"- 画面　{action or '待补'}"
        silent.extend([heading, picture, ""])
        story.extend([heading, picture])
        if start < 3:
            opening.extend([f"## {start:.2f}–{min(end, 3):.2f}s　{sid}",
                            picture if end <= 3 else "- 跨过三秒，整镜动作待预演核实。"])
        body = []
        voice = (shot.get("subtitle") or "").strip()
        if voice and not any(c.get("subtitle") == voice and c.get("caption") != "none" for c in segment["shots"]):
            body.append(voice)
            story.append(f"- 对白　{voice}")
            if end <= 3:
                opening.append(f"- 对白　{voice}")
        for cut in segment["shots"]:
            moment = round(start + float(cut.get("at") or 0) * segment["seconds"], 6)
            for item in viewer_lines(_story_cut(cut, body)):
                line = f"- {moment:.2f}s　{item}"
                story.append(line)
                if moment < 3:
                    opening.append(line)
        story.append("")
        if start < 3:
            opening.append("")
        evidence[sid] = (action, body)
    copies = {"opening.md": opening, "story.md": story, "silent.md": silent}
    return copies, evidence


def _check_record(path, revision, evidence):
    try:
        record = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return ["本版没有自审记录，请先编译再逐轮审稿。"]
    except (OSError, ValueError) as exc:
        return [f"自审记录无法读取，原文件已保留。{exc}"]
    if not isinstance(record, dict) or record.get("版本") != revision:
        return ["自审记录版本不符，需复核当前稿。"]
    rounds = record.get("自审")
    if not isinstance(rounds, dict):
        return ["缺少自审记录。"]
    problems = []
    missing = [sid for sid, (action, _) in evidence.items() if not action]
    if missing:
        problems.append(f"{'、'.join(missing)} 缺少 on_screen，无法无对白复看")
    answers = set()
    for name, question in ROUNDS.items():
        row = rounds.get(name)
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key].strip()
            for key in ("镜号", "原文证据", question, "修改或保留理由")
        ):
            problems.append(f"{name} 缺少镜号、证据、判断或修改依据")
            continue
        sid = row["镜号"].strip()
        action, body = evidence.get(sid, ("", []))
        sources = [action] if name.startswith("分镜") else [action, *body]
        quote = row["原文证据"].strip()
        if not any(c.isalnum() for c in quote) or not any(quote in text for text in sources):
            problems.append(f"{name} 的证据与镜号 {sid} 不符")
        answer = row[question].strip()
        if answer in answers:
            problems.append(f"{name} 与前轮判断完全重复，需回答本轮问题")
        answers.add(answer)
        score = row.get("评分")
        if type(score) not in (int, float) or not 0 <= score <= 10 or type(row.get("有阻断")) is not bool:
            problems.append(f"{name} 缺少有效评分或阻断判断")
        elif score < 8 or row["有阻断"]:
            problems.append(f"{name} {sid} 需返工")
    return problems


def review_packet(outdir: Path, data, edit, jobs, viewer_lines, *, check_only=False):
    # Include the compiled cut so changes in measured voice timing invalidate old notes.
    source = json.dumps([ROUNDS, data, edit, jobs], sort_keys=True, ensure_ascii=False)
    revision = hashlib.sha256(source.encode()).hexdigest()[:16]
    folder = outdir / "ai_review" / revision
    path = folder / "review.json"
    copies, evidence = _reading_copies(data["shots"], edit["segments"], viewer_lines)
    if not check_only:
        folder.mkdir(parents=True, exist_ok=True)
        for filename, lines in copies.items():
            (folder / filename).write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        if not path.exists():
            path.write_text(json.dumps(_blank_record(revision), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    problems = _check_record(path, revision, evidence)
    if len({s["id"].strip() for s in data["shots"]}) != len(data["shots"]):
        problems.append("镜号重复，无法唯一定位审稿证据")
    return path, problems
