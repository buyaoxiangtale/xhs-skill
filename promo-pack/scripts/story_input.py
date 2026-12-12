"""Load a shared xhs-vn-post script when producing a narrative introduction."""
import hashlib
import json
import os
import sys
from pathlib import Path


def _load_shared_scripts():
    roots = [Path(os.environ["XHS_VN_SKILL_DIR"])] if os.environ.get("XHS_VN_SKILL_DIR") else []
    roots.append(Path(__file__).resolve().parents[2])
    roots += [Path.home() / folder / "skills" / "xhs-vn-post"
              for folder in (".agents", ".claude", ".codex")]
    for root in roots:
        if (root / "scripts" / "vn_editorial.py").is_file():
            sys.path.insert(0, str(root / "scripts"))
            return
    raise ValueError("作品介绍需要 xhs-vn-post；可用 XHS_VN_SKILL_DIR 指定其目录")


def _episode_pack(board, data, include_edit):
    _load_shared_scripts()
    from compile_storyboard import compile_storyboard
    from video_edit import read_edit

    edit, _ = compile_storyboard(data, source=board)
    timeline = board.with_name("video-edit.json")
    if not timeline.is_file() or json.loads(timeline.read_text("utf-8-sig")) != edit:
        raise ValueError("短剧分镜与剪辑稿不同步，请重新运行 compile_storyboard.py")
    episode = edit["episode"]
    pack = {**episode, "episode": episode, "images": [], "audio": [], "theme": edit["theme"],
            "brand": {"display": "if_line"}, "story_digest": "episode"}
    if include_edit:
        # The edit already fingerprints all clips. Include separately drawn cover art too.
        cover = episode["cover"]
        if "time" not in cover:
            pack["story_digest"] = hashlib.sha256((board.parent / cover["source"]).read_bytes()).hexdigest()
        pack.update(read_edit(timeline, pack))
        for shot, segment in zip(data["shots"], pack["edit_segments"]):
            line = shot.get("subtitle") or ""
            if not line.strip():
                continue
            cuts = [cut for cut in segment["cuts"] if cut["subtitle"].strip()]
            if not cuts or any(cut["subtitle"] != line for cut in cuts):
                raise ValueError(f"{shot['id']} 分刀字幕须完整保留原句")
            if not segment["audio"] and not any(cut["clip_audio"] for cut in cuts):
                raise ValueError(f"{shot['id']} 缺少对白音轨，请配音后重新编译")
    return pack


def read_pack(workdir, *, images_only=False, include_edit=True):
    board = workdir / "storyboard.json"
    if board.is_file() and (not images_only or not include_edit):
        data = json.loads(board.read_text("utf-8-sig"))
        if isinstance(data, dict) and "episode" in data:
            return _episode_pack(board, data, include_edit)
    settings = workdir / "pack.json"
    legacy = json.loads(settings.read_text("utf-8-sig")) if settings.exists() else {}
    source = legacy.get("story_post")
    post = workdir / (source or "post.json")
    if source or (post.is_file() and "editorial_brief" in json.loads(post.read_text("utf-8-sig"))):
        _load_shared_scripts()
        from vn_editorial import video_pack
        pack = video_pack(post, images_only=True) if images_only else video_pack(post)
        timeline = workdir / (legacy.get("video_edit") or "video-edit.json")
        if include_edit and pack["images"] and (legacy.get("video_edit") or timeline.exists()):
            from video_edit import read_edit
            pack.update(read_edit(timeline, pack))
        return pack
    if not settings.is_file():
        raise ValueError("缺少带 episode 的 storyboard.json、带理解稿的 post.json 或素材配置 pack.json")
    return legacy

