"""Read the same reviewed story material for both the carousel and the video."""
from pathlib import Path
import hashlib
import json


def required(obj, field, where):
    value = obj.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 缺少 {field}")
    return value


def document(base, name):
    path = (base / name).resolve()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    return path


def read_editorial(config, base, *, require_scenes=False):
    brief = document(base, required(config, "editorial_brief", "介绍稿"))
    if not brief.read_text("utf-8-sig").strip():
        raise ValueError("作品理解稿为空")
    scenes = []
    has_scenes = any(isinstance(item, dict) and item.get("kind") == "scene" for item in config["images"])
    for i, item in enumerate(config["images"]):
        if not isinstance(item, dict):
            raise ValueError(f"第 {i + 1} 张须为对象")
        if item.get("kind") in {"image", "card"}:
            if item.get("kind") == "card" or not has_scenes or any(key in item for key in ("lettering", "art_box", "centering", "shade", "layout", "context_hook")):
                ref = item.get("source")
                if not isinstance(ref, dict):
                    raise ValueError(f"第 {i + 1} 张叙事镜头须在 source 填写 locator 和 visual")
                required(ref, "locator", f"第 {i + 1} 张")
                required(ref, "visual", f"第 {i + 1} 张")
            continue
        if item.get("kind") != "scene":
            raise ValueError(f"第 {i + 1} 张的 kind 应为 image、scene 或 card")
        ref = item.get("source")
        where = f"第 {i + 1} 张"
        if not isinstance(ref, dict) or ref.get("role") not in {"commentary", "quote"}:
            raise ValueError(f"{where} 请标明介绍人解说 commentary 或原话 quote")
        required(ref, "locator", where)
        required(ref, "visual", where)
        if "seconds" in ref and (type(ref["seconds"]) not in (float, int) or not 0 < ref["seconds"] <= 60):
            raise ValueError(f"{where} 的 seconds 应为大于 0 且不超过 60 的秒数")
        if "climax" in ref and not isinstance(ref["climax"], bool):
            raise ValueError(f"{where} 的 climax 应为布尔值")
        if ref["role"] == "quote":
            required(item, "speaker", where)
        audio = ref.get("audio")
        if audio:
            document(base, audio)
            if ref.get("voice_text") != item.get("text"):
                raise ValueError(f"{where} 字幕和配音记录不一致")
        scenes.append(item)
    if require_scenes and not scenes:
        raise ValueError("制作视频需要带介绍词或原话的 scene。纯图文请直接合成审核包。")
    return brief, scenes


def video_pack(config_path, *, images_only=False):
    from compose_screens import find_font, read_config, read_post
    from copy_review import number_notes

    path, config, style = read_config(config_path)
    base = path.parent
    brief, scenes = read_editorial(config, base, require_scenes=not images_only)
    post = read_post(config, base, [])
    images, audio = [], []
    for i, item in enumerate(scenes):
        ref = item["source"]
        bg = ref.get("video_background") or item.get("background") or config.get("background")
        sprites = []
        for sp in item.get("sprites", []):
            name = sp["name"]
            sprite = {"path": str(document(base, config["portraits"][name])), "name": name,
                      "speaking": sp.get("speaking", name == item.get("speaker"))}
            if "x" in sp:
                sprite["left_ratio"] = sp["x"] / 1080
            if "height" in sp:
                sprite["height_px"] = round(sp["height"] * 1920 / 1440)
            if "y_offset" in sp:
                sprite["y_ratio"] = sp["y_offset"] / 1440
            sprites.append(sprite)
        if not bg and not sprites:
            raise ValueError(f"镜头 {i+1} 缺少画面")
        images.append({"bg": str(document(base, bg)) if bg else "", "sprites": sprites,
                       "caption": item["text"], "speaker": item.get("speaker", "旁白"),
                       "context_hook": item.get("context_hook", ""),
                       "source": ref, "climax": ref.get("climax") is True,
                       "seconds": ref.get("seconds") or max(2.5, len(item["text"]) / 5 + 0.6)})
        if ref.get("audio"):
            audio.append({"for_index": i, "path": str(document(base, ref["audio"])),
                          "text": ref["voice_text"]})
    first = config["images"][0]
    cover = str(document(base, first["path"])) if first["kind"] == "image" else None
    platform = {"xiaohongshu": "xhs", "xiaoheihe": "xhh"}[post["platform"]]
    digest = hashlib.sha256(path.read_bytes() + brief.read_bytes() +
                            json.dumps(post, ensure_ascii=False).encode())
    assets = {row["path"] for row in audio}
    for image, scene in zip(images, scenes):
        assets.update(sp["path"] for sp in image["sprites"])
        assets.update(filter(None, (image["bg"], scene.get("background", config.get("background")))))
    assets.update(item["path"] for item in config["images"] if item["kind"] == "image")
    if config.get("font"):
        assets.add(config["font"])
    for item in config["images"]:
        for block in item.get("lettering", []):
            assets.add(find_font(base, block.get("font", config.get("font"))))
    for asset in sorted({document(base, a) for a in assets}):
        with asset.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
    return {"project": config["work_title"].removeprefix("《").removesuffix("》"),
            "story_post": str(path), "images": images, "audio": audio, "cover": cover, "post": post,
            "number_notes": number_notes(config.get("number_notes", [])),
            "cover_layout": first if cover else None,
            "cover_font": config.get("font"),
            "story_digest": digest.hexdigest(), "platforms": [platform], "profiles": ["xhs_34"],
            "style": "otome", "theme": config.get("theme", "noir_cinema"), "brand": {"display": "if_line"},
            "tagline": "", "question": ""}
