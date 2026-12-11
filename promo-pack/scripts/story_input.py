"""Load a shared xhs-vn-post script when producing a narrative introduction."""
import json
import os
import sys
from pathlib import Path


def read_pack(workdir, *, images_only=False, include_edit=True):
    settings = workdir / "pack.json"
    legacy = json.loads(settings.read_text("utf-8-sig")) if settings.exists() else {}
    source = legacy.get("story_post")
    post = workdir / (source or "post.json")
    if source or (post.is_file() and "editorial_brief" in json.loads(post.read_text("utf-8-sig"))):
        roots = [Path(os.environ["XHS_VN_SKILL_DIR"])] if os.environ.get("XHS_VN_SKILL_DIR") else []
        roots.append(Path(__file__).resolve().parents[2])  # shared source in a complete checkout
        roots += [Path.home() / folder / "skills" / "xhs-vn-post"
                  for folder in (".agents", ".claude", ".codex")]
        for root in roots:
            if (root / "scripts" / "vn_editorial.py").is_file():
                sys.path.insert(0, str(root / "scripts"))
                from vn_editorial import video_pack
                pack = video_pack(post, images_only=True) if images_only else video_pack(post)
                timeline = workdir / (legacy.get("video_edit") or "video-edit.json")
                if include_edit and pack["images"] and (legacy.get("video_edit") or timeline.exists()):
                    from video_edit import read_edit
                    pack.update(read_edit(timeline, pack))
                return pack
        raise ValueError("作品介绍需要 xhs-vn-post；可用 XHS_VN_SKILL_DIR 指定其目录")
    if not settings.is_file():
        raise ValueError("缺少带理解稿的 post.json 或素材配置 pack.json")
    return legacy

