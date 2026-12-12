"""Public episode copy and cover selection, derived from the same shots as the film."""
from __future__ import annotations

from pathlib import Path

from copy_review import number_notes, review_surfaces


def _line(obj, key, where="episode"):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
        raise ValueError(f"{where}.{key} 须填写一行完整文字")
    return value.strip()


def _cover(raw, shots, segments):
    if not isinstance(raw, dict):
        raise ValueError("episode.cover 须指定封面画面和标题")
    where = "episode.cover"
    title, subtitle, shot_id = (_line(raw, key, where) for key in ("title", "subtitle", "shot"))
    if title == subtitle:
        raise ValueError("封面副标题须补充新的处境或代价")
    indices = [i for i, shot in enumerate(shots) if shot["id"] == shot_id]
    if len(indices) != 1:
        raise ValueError(f"episode.cover.shot 须对应唯一的镜号，收到 {shot_id}")
    index = indices[0]
    if any(s["stage"] not in {"hook", "story"} or
           any(c.get("choice_overlay") or c.get("stamp") for c in s["shots"])
           for s in segments[:index + 1]):
        raise ValueError("封面请选抉择或结局揭晓前的戏，避免提前揭底")
    cover = {"shot": shot_id, "title": title, "subtitle": subtitle}
    if "path" in raw:
        path = Path(_line(raw, "path", where).replace("\\", "/"))
        if ("at" in raw or path.is_absolute() or path.drive or ".." in path.parts
                or path.suffix.lower() not in {".jpg", ".jpeg", ".webp", ".png"}):
            raise ValueError("episode.cover.path 使用作品目录内的相对图片路径，不能与 at 同填")
        return {**cover, "source": path.as_posix()}
    at = raw.get("at", .5)
    if type(at) not in (float, int) or not 0 <= at < 1:
        raise ValueError("episode.cover.at 是本镜内的时间比例，须在 [0, 1) 内")
    segment = segments[index]
    cut = next((c for c in reversed(segment["shots"]) if c.get("at", 0) <= at), None)
    if not cut or not (cut.get("video") or cut.get("image")):
        raise ValueError("封面选时没有可用画面，请核对镜号与切点")
    if cut.get("image"):
        return {**cover, "source": cut["image"]}
    elapsed = (at - cut.get("at", 0)) * segment["seconds"]
    time = cut.get("start", 0) + elapsed * cut.get("speed", 1)
    return {**cover, "source": cut["video"], "time": round(time, 5)}


def _ending(segments, mode):
    if mode not in ("story_be_cta", "story_cta"):
        raise ValueError("episode 仅用于 story_be_cta 或 story_cta")
    stages = [s["stage"] for s in segments]
    if stages[0] != "hook" or "story" not in stages or stages[-1] != "cta" or "cta" in stages[:-1]:
        raise ValueError("短剧需要 hook 开场、story 推进，最后一镜才是 cta")
    selected = loss = None
    for i, seg in enumerate(segments):
        for cut in seg["shots"]:
            if i < len(segments) - 1 and (cut.get("cta_card") or cut.get("rewrite_box")):
                raise ValueError("先演完故事，只在最后一镜放 if_line 引导卡")
            choice = cut.get("choice_overlay")
            if mode == "story_cta" and (choice or stages[i] not in {"hook", "story", "cta"} or cut.get("stamp")):
                raise ValueError("线性短剧不添加虚构选项或坏结局印章")
            if isinstance(choice, dict) and choice.get("selected") is not None and selected is None:
                selected = i
            if (cut.get("stamp") or stages[i] in {"be", "be1", "be2"}) and loss is None:
                loss = i
    if mode == "story_be_cta" and (selected is None or loss is None or not selected < loss < len(segments) - 1):
        raise ValueError("互动短剧须依次演出选中、实际损失和片尾引导")
    card = segments[-1]["shots"][-1].get("cta_card")
    if not isinstance(card, dict):
        raise ValueError("片尾最后一刀须有 if_line 的 cta_card")
    _line(card, "title", "cta_card")
    button = _line(card, "button", "cta_card")
    if "if_line" not in button or button == "if_line":
        raise ValueError("cta_card.button 须点明 if_line 和观众能做的事")
    return button


def build_episode(data, edit):
    """Validate the public surfaces before spending any media quota."""
    ep = data["episode"]
    if not isinstance(ep, dict):
        raise ValueError("episode 须为对象")
    project = _line(ep, "work_title")
    title = _line(ep, "title")
    cover = _cover(ep.get("cover"), data["shots"], edit["segments"])
    if project.strip("《》") in {title.strip("《》"), cover["title"].strip("《》")}:
        raise ValueError("请根据这集实际发生的事另写标题，不能直接照搬作品名")
    platform = ep.get("platform", "xhs")
    if platform not in ("xhs", "douyin", "bilibili"):
        raise ValueError("episode.platform 支持 xhs、douyin 或 bilibili")
    paragraphs = [_line(ep, key) for key in ("setup", "stakes", "question")]
    if len(set(paragraphs)) != 3:
        raise ValueError("简介分别交代关系和变故、利害、悬念，请勿重复同一句")
    button = _ending(edit["segments"], edit["sop_mode"])
    note = "\n\n".join([*paragraphs, button])
    if platform == "xhs" and (len(title) > 20 or len(note) > 1000):
        raise ValueError("小红书本地检查超限，请把本集标题控制在 20 字内、正文 1000 字内")
    tags = ep.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() and len(t.splitlines()) == 1 for t in tags):
        raise ValueError("episode.tags 须为话题名数组")
    post = {"title": title, "note": note, "tags": tags}
    if "account" in ep:
        post["account"] = _line(ep, "account")
    notes = number_notes(data.get("number_notes", []))
    surfaces = [("封面", cover["title"]), ("封面副题", cover["subtitle"]), ("标题", title),
                ("简介", note), *(("话题", tag) for tag in tags)]
    issues = review_surfaces(surfaces, notes)["issues"]
    if issues:
        raise ValueError("；".join(issues))
    return {"project": project, "cover": cover, "post": post, "platforms": [platform], "number_notes": notes}


def home_review(episode, *, rendered=False):
    """The blind reader only sees what the audience sees, never the plot summary."""
    post, cover = episode["post"], episode["cover"]
    art = "![封面](covers/home.jpg)" if rendered else f'{cover["title"]}\n\n{cover["subtitle"]}'
    return f'{art}\n\n**{post["title"]}**\n\n{post["note"]}\n'
