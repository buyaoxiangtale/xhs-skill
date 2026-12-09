#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a local VN review package from JSON. Requires Pillow; never publishes."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import statistics
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from copy_review import number_notes, review_copy

W, H = 1080, 1440
RESAMPLE = Image.Resampling.LANCZOS
STYLE = {
    "text_size": 38, "name_size": 40, "tag_size": 27,
    "speaker_height": 980, "other_height": 850, "dim_factor": 0.55,
    "box_color": "#0a0e18bc", "name_colors": {},
}


class ConfigError(ValueError):
    pass


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def object_id(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8"))


def text_value(value, label, *, empty=False, multiline=False):
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ConfigError(f"{label} 必须是{'可为空的' if empty else '非空'}字符串")
    if any(unicodedata.category(c) == "Cc" and not (multiline and c == "\n") for c in value):
        raise ConfigError(f"{label} 含控制字符或不允许的换行")
    return value


def fields(value, allowed, label):
    if not isinstance(value, dict):
        raise ConfigError(f"{label} 必须是对象")
    unknown = set(value) - set(allowed)
    if unknown:
        raise ConfigError(f"{label} 不支持字段：{', '.join(sorted(unknown))}")


def number(value, label, low, high, *, integer=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{label} 必须是有限数值")
    if integer and not isinstance(value, int):
        raise ConfigError(f"{label} 必须是整数")
    if not low <= value <= high:
        raise ConfigError(f"{label} 必须在 {low}–{high} 之间")
    return value


def color(value, label):
    try:
        return ImageColor.getcolor(value, "RGBA")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ConfigError(f"{label} 不是有效颜色：{value}") from exc


def local_path(base, value, label):
    text_value(value, label)
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def find_font(base, specified):
    if specified is not None:
        candidates = [local_path(base, specified, "font")]
    else:
        candidates = [Path(p) for p in (
            "C:/Windows/Fonts/HarmonyOS_Sans_SC_Medium.ttf",
            "C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf",
            "C:/Windows/Fonts/NotoSansSC-VF.ttf",
            "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/System/Library/Fonts/PingFang.ttc",
        )]
    for path in candidates:
        if path.is_file():
            try:
                ImageFont.truetype(str(path), 38)
                return str(path)
            except OSError:
                continue
    raise ConfigError("未找到可用中文字体；请在 font 中指定本机中文 TTF/TTC/OTF 文件")


def read_config(path):
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    fields(config, {"version", "work_title", "chapter_tag", "font", "output_dir",
                    "background", "portraits", "style", "text_overflow", "post", "images",
                    "editorial_brief", "number_notes", "renderer", "theme",
                    "sop_mode", "comment_seed"}, "配置")
    if "sop_mode" in config and config["sop_mode"] not in {"be_rewrite", "double_be_rewrite", "story_be_cta"}:
        raise ConfigError("sop_mode 仅支持 be_rewrite / double_be_rewrite / story_be_cta")
    if "comment_seed" in config:
        text_value(config["comment_seed"], "comment_seed", multiline=True)
    if type(config.get("version")) is not int or config["version"] != 1:
        raise ConfigError("version 必须为 1")
    text_value(config.get("work_title"), "work_title")
    text_value(config.get("chapter_tag", ""), "chapter_tag", empty=True)
    if config.get("text_overflow", "error") not in {"error", "paginate"}:
        raise ConfigError("text_overflow 仅支持 error / paginate")
    if "renderer" in config and config["renderer"] not in {"pillow", "html", "auto"}:
        raise ConfigError("renderer 仅支持 pillow / html / auto")
    if "theme" in config:
        from themes import resolve_theme
        try:
            resolve_theme(config["theme"], base=path.parent, custom_font=config.get("font"))
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
    images = config.get("images")
    if not isinstance(images, list) or not images:
        raise ConfigError("images 必须是按发布顺序排列的非空数组")
    portraits = config.get("portraits", {})
    if not isinstance(portraits, dict):
        raise ConfigError("portraits 必须是角色名到本地 PNG 路径的对象")
    for name, image_path in portraits.items():
        text_value(name, "portraits 角色名")
        local_path(path.parent, image_path, f"portraits.{name}")
    overrides = config.get("style", {})
    fields(overrides, STYLE, "style")
    style = {**STYLE, **overrides}
    for key in ("text_size", "name_size", "tag_size"):
        number(style[key], f"style.{key}", 16, 72)
    for key in ("speaker_height", "other_height"):
        number(style[key], f"style.{key}", 100, H * 2)
    number(style["dim_factor"], "style.dim_factor", 0, 1, integer=False)
    color(style["box_color"], "style.box_color")
    if not isinstance(style["name_colors"], dict):
        raise ConfigError("style.name_colors 必须是对象")
    for name, value in style["name_colors"].items():
        color(value, f"style.name_colors.{name}")
    return path, config, style


def read_post(config, base, warnings):
    post = dict(config.get("post", {})) if isinstance(config.get("post"), dict) else None
    fields(post, {"platform", "account", "title", "note", "note_file", "tags"}, "post")
    platform = post.get("platform", "xiaohongshu")
    if platform not in {"xiaohongshu", "xiaoheihe"}:
        raise ConfigError("post.platform 仅支持 xiaohongshu / xiaoheihe")
    if ("note" in post) == ("note_file" in post):
        raise ConfigError("post.note 与 post.note_file 必须且只能填写一个")
    if "note_file" in post:
        post["note"] = local_path(base, post.pop("note_file"), "post.note_file").read_text(encoding="utf-8-sig")
    title = text_value(post.get("title"), "post.title")
    note = text_value(post.get("note"), "post.note", multiline=True)
    if "editorial_brief" in config and any(marker in title + "\n" + note for marker in (
            "填写本次标题", "填写发布正文全文", "【开头钩子", "【中间两三段", "【结尾互动提问")):
        raise ConfigError("作品介绍仍含文案模板，请填写定稿")
    title_limit = 20 if platform == "xiaohongshu" else 30
    if len(title) > title_limit or (platform == "xiaohongshu" and len(note) > 1000):
        raise ConfigError(f"文案超过本地检查上限：标题 {len(title)}/{title_limit}，正文 {len(note)}"
                          + ("/1000" if platform == "xiaohongshu" else ""))
    tags = post.get("tags", [])
    if not isinstance(tags, list):
        raise ConfigError("post.tags 必须是字符串数组")
    for tag in tags:
        text_value(tag, "post.tags 条目")
    if "account" in post:
        text_value(post["account"], "post.account")
    for left, right in (("“", "”"), ("‘", "’"), ("《", "》"), ("「", "」"), ("『", "』")):
        if (title + note).count(left) != (title + note).count(right):
            warnings.append(f"文案中的 {left}{right} 数量不配对，请人工确认。")
    if platform == "xiaoheihe" and not note.rstrip().endswith("图文由 if_line 制作"):
        warnings.append("小黑盒正文末尾缺少「图文由 if_line 制作」署名；提交发布前必须补齐并重审。")
    warnings.append("话题存在性及平台实际计数口径未联网核验；提交发布前人工确认。")
    return {**post, "platform": platform, "tags": tags}


def open_rgba(path):
    with Image.open(path) as original:
        return ImageOps.exif_transpose(original).convert("RGBA")


def flatten(image, matte):
    background = Image.new("RGBA", image.size, matte[:3] + (255,))
    return Image.alpha_composite(background, image).convert("RGB")


def fit_image(path, mode="cover", matte=None, centering=(0.5, 0.5), size=(W, H)):
    rgba = open_rgba(path)
    if matte is None:
        # Use an opaque card's corner colour; transparent cutouts get a light matte.
        corners = [rgba.getpixel(p) for p in ((0, 0), (rgba.width - 1, 0),
                   (0, rgba.height - 1), (rgba.width - 1, rgba.height - 1))]
        matte = (tuple(int(statistics.median(p[c] for p in corners)) for c in range(3)) + (255,)
                 if all(p[3] == 255 for p in corners) else (246, 243, 239, 255))
    rgb = flatten(rgba, matte)
    if mode == "cover":
        return ImageOps.fit(rgb, size, method=RESAMPLE, centering=centering)
    foreground = ImageOps.contain(rgb, size, method=RESAMPLE)
    background = (ImageOps.fit(rgb, size, method=RESAMPLE).filter(ImageFilter.GaussianBlur(28))
                  if mode == "blur" else Image.new("RGB", size, matte[:3]))
    background.paste(foreground, ((size[0] - foreground.width) // 2, (size[1] - foreground.height) // 2))
    return background


def wrap_lines(text, font, max_width):
    """Return (display, start, end) slices; explicit newlines stay in source spans."""
    lines, current, start = [], "", 0
    for index, char in enumerate(text):
        if char == "\n":
            lines.append((current, start, index + 1))
            current, start = "", index + 1
        elif current and font.getlength(current + char) > max_width:
            lines.append((current, start, index))
            current, start = char, index
        else:
            current += char
    if current or not lines:
        lines.append((current, start, len(text)))
    return lines


def scene_frames(item, config, base, style, font_path, input_index, warnings):
    text = text_value(item.get("text"), f"images[{input_index}].text", multiline=True)
    speaker = text_value(item.get("speaker", "旁白"), "speaker")
    font = ImageFont.truetype(font_path, style["text_size"])
    name_font = ImageFont.truetype(font_path, style["name_size"])
    tag_font = ImageFont.truetype(font_path, style["tag_size"])
    lines = wrap_lines(text, font, W - 108)
    if len(lines) > 3 and config.get("text_overflow", "error") == "error":
        raise ConfigError(f"images[{input_index}] 台词需 {len(lines)} 行，超过 3 行；"
                          "请选更短原句或设置 text_overflow=paginate，禁止静默截断")
    background = item.get("background", config.get("background"))
    if not background:
        raise ConfigError(f"images[{input_index}] 缺 background（可在顶层设置默认背景）")
    bg_path = local_path(base, background, "background")
    mode = item.get("background_mode", "cover")
    if mode not in {"cover", "blur", "solid"}:
        raise ConfigError("background_mode 仅支持 cover / blur / solid")
    canvas = fit_image(bg_path, mode).convert("RGBA")
    inputs = [str(bg_path)]
    sprites = item.get("sprites", [])
    if not isinstance(sprites, list):
        raise ConfigError("sprites 必须是数组")
    for sprite in sprites:
        fields(sprite, {"name", "x", "y_offset", "height", "speaking"}, "sprite")
        name = text_value(sprite.get("name"), "sprite.name")
        if name not in config.get("portraits", {}):
            raise ConfigError(f"portraits 中缺少角色：{name}")
        path = local_path(base, config["portraits"][name], f"portraits.{name}")
        portrait = open_rgba(path)
        alpha = portrait.getchannel("A")
        bbox = alpha.getbbox()
        if bbox is None:
            raise ConfigError(f"立绘完全透明：{name}")
        if alpha.getextrema()[0] == 255:
            warnings.append(f"立绘「{name}」没有透明像素，请确认使用了原始透明 PNG。")
        portrait = portrait.crop(bbox)
        speaking = sprite.get("speaking", speaker == name)
        if not isinstance(speaking, bool):
            raise ConfigError("sprite.speaking 必须是布尔值")
        height = number(sprite.get("height", style["speaker_height"] if speaking else style["other_height"]),
                        "sprite.height", 100, H * 2)
        portrait = portrait.resize((max(1, round(portrait.width * height / portrait.height)), height), RESAMPLE)
        if not speaking:
            # Adjust RGB only: translucent edges must retain their original alpha.
            original_alpha = portrait.getchannel("A")
            portrait = ImageEnhance.Brightness(portrait).enhance(1 - style["dim_factor"])
            portrait.putalpha(original_alpha)
        x = number(sprite.get("x", (W - portrait.width) // 2), "sprite.x", -W * 4, W * 4)
        dy = number(sprite.get("y_offset", 0), "sprite.y_offset", -H * 2, H * 2)
        canvas.alpha_composite(portrait, (x, H - height + dy))
        inputs.append(str(path))
    show_tag = item.get("show_tag", True)
    if not isinstance(show_tag, bool):
        raise ConfigError("scene.show_tag 须为布尔值")
    tag = " ".join(filter(None, [config["work_title"], config.get("chapter_tag", "")])) if show_tag else ""
    if tag_font.getlength(tag) > W - 70:
        raise ConfigError("作品/章节角标过长；请缩短 chapter_tag 或减小 style.tag_size")
    if speaker != "旁白" and name_font.getlength(speaker) > W - 150:
        raise ConfigError("说话人名牌过宽；请减小 style.name_size")
    frames = []
    page_groups = [lines[i:i + 3] for i in range(0, len(lines), 3)]
    line_height = math.ceil(style["text_size"] * 1.42)
    box_height = max(240, line_height * 3 + 78)
    box_y = H - 28 - box_height
    for page, group in enumerate(page_groups, 1):
        image = canvas.copy()
        overlay = Image.new("RGBA", (W, H))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((24, box_y, W - 24, H - 28), radius=20,
                               fill=color(style["box_color"], "box_color"), outline=(255, 255, 255, 60), width=2)
        if speaker != "旁白":
            plate_height = style["name_size"] + 20
            plate_width = math.ceil(name_font.getlength(speaker)) + 52
            plate_color = color(style["name_colors"].get(speaker, "#78828fe8"), "name_colors")
            draw.rounded_rectangle((48, box_y - plate_height + 36, 48 + plate_width, box_y + 36),
                                   radius=12, fill=plate_color)
            draw.text((74, box_y - plate_height + 43), speaker, font=name_font, fill="white")
        for offset, (line, _, _) in enumerate(group):
            draw.text((60, box_y + 48 + line_height * offset), line, font=font, fill=(244, 246, 250, 255))
        draw.polygon(((W - 104, H - 60), (W - 70, H - 60), (W - 87, H - 40)), fill=(255, 255, 255, 215))
        if tag:
            draw.rounded_rectangle((18, 16, 52 + math.ceil(tag_font.getlength(tag)), style["tag_size"] + 37),
                                   radius=11, fill=(10, 14, 24, 132))
            draw.text((35, 24), tag, font=tag_font, fill=(255, 255, 255, 222))
        page_text = text[group[0][1]:group[-1][2]]
        frames.append((Image.alpha_composite(image, overlay).convert("RGB"), {
            "kind": "composite", "input_index": input_index, "speaker": speaker,
            "text": page_text, "source_text": text,
            "printed_text": list(filter(None, [tag, speaker if speaker != "旁白" else "", page_text])),
            "art_text": item.get("art_text"),
            "page": page, "pages": len(page_groups), "inputs": inputs,
            "source": item.get("source", {}),
        }))
    return frames


def image_frame(item, base, font_path, index):
    label = f"images[{index}] image"
    fields(item, {"kind", "path", "fit", "matte", "source", "centering", "art_box", "shade", "lettering", "art_text"}, label)
    path = local_path(base, item.get("path"), label + ".path")
    mode = item.get("fit", "blur")
    if mode not in {"cover", "blur", "solid"}:
        raise ConfigError("image.fit 仅支持 cover / blur / solid")
    centering = item.get("centering", [0.5, 0.5])
    if not isinstance(centering, list) or len(centering) != 2 or ("centering" in item and mode != "cover"):
        raise ConfigError("centering 用于 cover 裁切，请填横向、纵向两个比例")
    center = tuple(number(axis, "centering", 0, 1, integer=False) for axis in centering)
    matte = color(item["matte"], "image.matte") if "matte" in item else None
    box = item.get("art_box", [0, 0, W, H])
    if not isinstance(box, list) or len(box) != 4:
        raise ConfigError("art_box 请填画布内的左、上、右、下边界")
    left, top, right, bottom = [number(v, "art_box", 0, limit) for v, limit in zip(box, (W, H, W, H))]
    if right <= left or bottom <= top:
        raise ConfigError("art_box 的宽和高均须大于零")
    artwork = fit_image(path, mode, matte, center, (right - left, bottom - top))
    if artwork.size == (W, H):
        canvas = artwork
    else:
        canvas = Image.new("RGB", (W, H), matte[:3] if matte else "#f7f2e8")
        canvas.paste(artwork, (left, top))
    shade = item.get("shade", "none")
    if shade not in {"none", "top", "bottom"}:
        raise ConfigError("image.shade 仅支持 none / top / bottom")
    if shade != "none":
        mask = Image.new("L", (1, H))
        mask.putdata([round(202 * max(0, 1 - y / (H * .52)) ** 1.25) for y in range(H)])
        if shade == "bottom":
            mask = ImageOps.flip(mask)
        canvas.paste((12, 18, 31), (0, 0, W, H), mask.resize((W, H)))
    blocks = item.get("lettering", [])
    if not isinstance(blocks, list):
        raise ConfigError(label + ".lettering 须为有序文字块数组")
    draw = ImageDraw.Draw(canvas)
    printed, inputs = [], [str(path)]
    for idx, block in enumerate(blocks, 1):
        where = f"{label}.lettering[{idx}]"
        fields(block, {"text", "xy", "size", "color", "font", "leading"}, where)
        words = text_value(block.get("text"), where + ".text", multiline=True)
        xy = block.get("xy")
        if not isinstance(xy, list) or len(xy) != 2:
            raise ConfigError(where + ".xy 须填写左上角的 x、y")
        x = number(xy[0], where + ".x", 0, W - 1)
        y = number(xy[1], where + ".y", 0, H - 1)
        size = number(block.get("size"), where + ".size", 12, H)
        leading = number(block.get("leading", round(size * 1.24)), where + ".leading", 1, H)
        face_path = find_font(base, block["font"]) if "font" in block else font_path
        face = ImageFont.truetype(face_path, size)
        ink = color(block.get("color", "#fff9ed"), where + ".color")
        if ink[3] != 255:
            raise ConfigError(where + ".color 请用不透明字色")
        for offset, line in enumerate(words.split("\n")):
            if not line:
                continue
            pos = (x, y + offset * leading)
            left, top, right, bottom = draw.textbbox(pos, line, font=face, anchor="lt")
            if left < 0 or top < 0 or right > W or bottom > H:
                raise ConfigError(f"{where} 的「{line}」超出画布，请调整断行、字号或位置")
            draw.text(pos, line, font=face, fill=ink[:3], anchor="lt")
        printed.append(words)
        if face_path not in inputs:
            inputs.append(face_path)
    return canvas, {"kind": "image", "input_index": index, "fit": mode, "inputs": inputs,
                    "source": item.get("source", {}), "printed_text": printed, "art_text": item.get("art_text")}


SCENE_ALLOWED_FIELDS = {
    "kind", "background", "background_mode", "speaker", "text", "sprites",
    "source", "art_text", "show_tag", "layout", "context_hook", "kicker",
    "theme", "grain", "grade", "bg_blur",
}
IMAGE_ALLOWED_FIELDS = {
    "kind", "path", "fit", "matte", "source", "centering", "art_box", "shade",
    "lettering", "art_text", "layout", "title", "subtitle", "kicker",
    "context_hook", "frame", "title_position", "theme", "grain", "grade",
}
CARD_ALLOWED_FIELDS = {
    "kind", "layout", "theme", "background", "path", "fit", "matte", "centering",
    "sprites", "panels", "title", "subtitle", "kicker", "context_hook",
    "speaker", "text", "tags", "summary", "prompt", "choices", "footer",
    "frame", "title_position", "grain", "grade", "shade", "source", "art_text", "show_tag",
    "selected_choice", "rewind_label", "stamp_badge", "stamp_title", "stamp_position",
    "rewrite_prompt", "status_label", "brand_label", "teaser_note",
}


def _wants_html(config):
    if config.get("renderer") == "html":
        return True
    if config.get("renderer") == "pillow":
        return False
    if "theme" in config:
        return True
    html_item_keys = {"layout", "context_hook", "kicker", "frame", "title_position", "grain", "grade", "bg_blur"}
    for item in config.get("images", []):
        if isinstance(item, dict) and (item.get("kind") == "card" or any(k in item for k in html_item_keys)):
            return True
    return False


def _validate_html_item_fields(item, index):
    kind = item.get("kind")
    if kind == "scene":
        fields(item, SCENE_ALLOWED_FIELDS, f"images[{index}] scene")
        for sp in item.get("sprites", []):
            fields(sp, {"name", "x", "y_offset", "height", "speaking"}, "sprite")
    elif kind == "image":
        fields(item, IMAGE_ALLOWED_FIELDS, f"images[{index}] image")
    elif kind == "card":
        fields(item, CARD_ALLOWED_FIELDS, f"images[{index}] card")
        for sp in item.get("sprites", []):
            fields(sp, {"name", "x", "y_offset", "height", "speaking"}, "sprite")
    else:
        raise ConfigError(f"images[{index}].kind 仅支持 scene / image / card")


def render_all(config, base, style, font_path, warnings):
    renderer_pref = config.get("renderer")
    use_html = _wants_html(config)
    if renderer_pref == "auto":
        from html_renderer import playwright_available
        has_cards = any(isinstance(it, dict) and it.get("kind") == "card" for it in config["images"])
        if has_cards and not playwright_available():
            raise ConfigError("配置含 kind=card，但当前环境未安装或无法启动 Playwright Chromium")
        use_html = playwright_available() and (use_html or True)
    elif use_html:
        from html_renderer import playwright_available
        if not playwright_available():
            raise ConfigError("HTML/CSS 渲染模式需要 Playwright Chromium，请检查本地 Playwright 环境")

    if use_html:
        from html_renderer import HtmlRenderer, build_item_specs
        frames = []
        sprite_counter = 1
        with HtmlRenderer() as renderer:
            for index, item in enumerate(config["images"], 1):
                if not isinstance(item, dict):
                    raise ConfigError(f"images[{index}] 须为对象")
                if "art_text" in item:
                    text_value(item["art_text"], "art_text", empty=True, multiline=True)
                if "source" in item and not isinstance(item["source"], (dict, str)):
                    raise ConfigError(f"images[{index}].source 必须是对象或字符串")
                if not item.get("source"):
                    warnings.append(f"第 {index} 项未填写 source；请人工核对素材/台词出处。")
                _validate_html_item_fields(item, index)
                try:
                    specs, sprite_counter = build_item_specs(
                        item,
                        config=config,
                        base=base,
                        style=style,
                        font_path=font_path,
                        input_index=index,
                        temp_dir=renderer.temp_dir,
                        sprite_counter_start=sprite_counter,
                        warnings=warnings,
                    )
                except (ValueError, FileNotFoundError, OSError) as exc:
                    raise ConfigError(str(exc)) from exc
                for html_doc, meta in specs:
                    frames.append((renderer.render_html(html_doc), meta))
        return frames

    frames = []
    for index, item in enumerate(config["images"], 1):
        if not isinstance(item, dict):
            raise ConfigError(f"images[{index}] 须为对象")
        kind = item.get("kind")
        if "art_text" in item:
            text_value(item["art_text"], "art_text", empty=True, multiline=True)
        if "source" in item and not isinstance(item["source"], (dict, str)):
            raise ConfigError(f"images[{index}].source 必须是对象或字符串")
        if not item.get("source"):
            warnings.append(f"第 {index} 项未填写 source；请人工核对素材/台词出处。")
        if kind == "scene":
            fields(item, {"kind", "background", "background_mode", "speaker", "text", "sprites", "source", "art_text", "show_tag"},
                   f"images[{index}] scene")
            frames.extend(scene_frames(item, config, base, style, font_path, index, warnings))
        elif kind == "image":
            frames.append(image_frame(item, base, font_path, index))
        elif kind == "card":
            raise ConfigError("kind=card 需要启用 HTML/CSS 渲染模式（移除 renderer=pillow）")
        else:
            raise ConfigError(f"images[{index}].kind 仅支持 scene / image / card")
    return frames


def encoded_image(image, format):
    buffer = io.BytesIO()
    image.save(buffer, format, **({"quality": 92} if format == "JPEG" else {}))
    return buffer.getvalue()


def preview_image(frames):
    columns = min(3, math.ceil(math.sqrt(len(frames))))
    rows = math.ceil(len(frames) / columns)
    gap = 12
    sheet = Image.new("RGB", (columns * (300 + gap) + gap, rows * (400 + gap) + gap), "#f5f2ec")
    for index, (image, _) in enumerate(frames):
        x = gap + (index % columns) * (300 + gap)
        y = gap + (index // columns) * (400 + gap)
        sheet.paste(image.resize((300, 400), RESAMPLE), (x, y))
    return sheet


def review_markdown(post, records, warnings, review, *, sop_mode=None, comment_seed=None):
    fence = "`" * max(3, max((len(part) for part in re.findall(r"`+", post["note"])), default=0) + 1)
    platform = {"xiaohongshu": "小红书", "xiaoheihe": "小黑盒"}[post["platform"]]
    lines = ["# 发布审核单", "", "**人话摘要**　先看封面和连续内页，再核对下面的完整文案。选定账号并明确同意这一版后，才可以发布。", "",
             f"发布到{platform} · {post.get('account', '账号待指定')}", "",
             "![按阅读顺序排列的图文](preview.jpg)", "", "## 依次查看原图", ""]
    for item in records:
        label = "封面" if item["order"] == 1 else f"第 {item['order']} 张"
        lines.append(f"- [{label}]({item['path']})")
    lines += ["", "## 标题", "", post["title"], "", "## 正文全文", "", fence + "text", post["note"], fence,
              "", "## 话题", "", "  ".join("#" + tag.lstrip("#") for tag in post["tags"]) or "无"]
    if comment_seed:
        lines += ["", "## 评论区冷启动置顶话术", "", comment_seed]
    if sop_mode in {"be_rewrite", "double_be_rewrite", "story_be_cta"}:
        lines += [
            "", "## 坏结局 + 平台改写 SOP 必查清单", "",
            "- [ ] 封面/首屏无片头、无 Logo，第一眼看懂绝境与关键抉择",
            "- [ ] 坏结局（1 个高冲击 BE 或 2 个递进 BE）憋屈/意难平感足，能激发“我要改写”冲动",
            "- [ ] 如演示倒带，标记明确；`if_line` 实时改写/好选项入口在手机端清晰可读",
            "- [ ] 改写新结局只演反转起势留白，把做出好结局的机会留给平台用户",
            "- [ ] 核心字幕与输入框避开平台底部/右侧 UI 遮挡区",
            "- [ ] 主页/评论区导流链接已实测可 3 秒直达视频同款抉择节点且游客免登录可体验",
            "- [ ] 评论区已备好置顶互动话术（引导「如果是你，你会怎么选/怎么写」）",
        ]
    if review["issues"]:
        lines += ["", "## 交给发布工具前须处理", ""]
        lines += [f"- {issue}" for issue in review["issues"]]
    if review["retained"]:
        lines += ["", "## 成品中保留的数字", ""]
        for row in review["retained"]:
            lines.append(f"- 「{row['phrase']}」出现在{'、'.join(row['locations'])}。{row['source']}。{row['reason']}")
    lines += ["", "## 看成图时核对", "",
              "- 用手机大小连读。能否从画面说出谁在求什么、谁做了什么、另一人怎样反应？",
              "- 打开原图看脸、手、道具与文字。逐张看招牌、钟表、纸张和生成纹理里的字形与数字。"]
    lines += [f"- {message}" for message in warnings]
    lines += ["- 发布前先运行 --preflight 核对这份包，再按 manifest.json 的 images 顺序交接。",
              "- 改图、顺序、文案、平台或账号后，重新生成并交给用户审核。", ""]
    return "\n".join(lines).encode("utf-8")


def compose(config_path, *, output=None, validate_only=False):
    config_path, config, style = read_config(config_path)
    warnings = []
    base = config_path.parent
    font_path = find_font(base, config.get("font"))
    post = read_post(config, base, warnings)
    notes = number_notes(config.get("number_notes", []))
    if "editorial_brief" in config:
        from vn_editorial import read_editorial
        read_editorial(config, base)
    frames = render_all(config, base, style, font_path, warnings)
    sop_mode = config.get("sop_mode")
    if sop_mode in {"be_rewrite", "double_be_rewrite", "story_be_cta"}:
        layouts = [meta.get("layout") for _, meta in frames]
        if layouts.count("bad_end") < 1:
            warnings.append(f"{sop_mode} 模式建议至少包含 1 张 bad_end 卡（可做 1 个或 2 个坏结局）。")
        if "rewrite_demo" not in layouts and "choice_ending" not in layouts:
            warnings.append("建议包含 rewrite_demo 实时改写演示卡或 choice_ending 互动引导卡，引导用户去平台做更好的选择。")
    warnings = list(dict.fromkeys(warnings))
    artifacts, records = {}, []
    for index, (image, meta) in enumerate(frames, 1):
        name = f"images/{index:02d}.png"
        data = encoded_image(image, "PNG")
        artifacts[name] = data
        records.append({"order": index, "path": name, "sha256": sha256(data), **meta})
    review = review_copy(post, records, notes)
    payload = {"schema_version": 2, "canvas": [W, H], "post": post, "images": records, "copy_review": review}
    bundle_id = object_id(payload)
    if validate_only:
        return {"image_count": len(records), "warnings": warnings, "copy_review": review, "bundle_id": bundle_id}
    artifacts["post.json"] = json_bytes(post)
    artifacts["preview.jpg"] = encoded_image(preview_image(frames), "JPEG")
    artifacts["发布审核单.md"] = review_markdown(
        post, records, warnings, review,
        sop_mode=sop_mode, comment_seed=config.get("comment_seed"),
    )
    manifest = {**payload, "bundle_id": bundle_id, "status": "awaiting_user_review",
                "warnings": warnings, "files": {name: sha256(data) for name, data in artifacts.items()}}
    # Finish all validation/rendering before creating an output directory.
    root = Path(output).resolve() if output is not None else local_path(base, config.get("output_dir", "out"), "output_dir")
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"pack-{bundle_id[:12]}"
    suffix = 1
    while True:
        try:
            destination.mkdir()
            break
        except FileExistsError:
            suffix += 1
            destination = root / f"pack-{bundle_id[:12]}-{suffix}"
    for name, data in artifacts.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    # Manifest is the completion marker, written last.
    (destination / "manifest.json").write_bytes(json_bytes(manifest))
    return {"package": str(destination), "image_count": len(records),
            "warnings": warnings, "copy_review": review, "bundle_id": bundle_id}


def verify_package(directory, *, preflight=False):
    root = Path(directory).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload = {key: manifest[key] for key in ("schema_version", "canvas", "post", "images")}
    if payload["schema_version"] == 2:
        payload["copy_review"] = manifest["copy_review"]
    elif payload["schema_version"] != 1:
        raise ConfigError("未知审核包版本")
    if object_id(payload) != manifest["bundle_id"]:
        raise ConfigError("manifest 内容与包编号不一致")
    images = manifest["images"]
    expected_paths = [f"images/{i:02d}.png" for i in range(1, len(images) + 1)]
    orders = [row["order"] for row in images]
    if not images or orders != list(range(1, len(images) + 1)) or [row["path"] for row in images] != expected_paths:
        raise ConfigError("审核包图片顺序或清单不完整")
    if set(manifest["files"]) != {"post.json", "preview.jpg", "发布审核单.md", *expected_paths}:
        raise ConfigError("审核包缺少应有文件或清单混入其他文件")
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or sha256(path.read_bytes()) != expected:
            raise ConfigError(f"审核包文件缺失或已修改：{name}")
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    if actual != set(manifest["files"]) | {"manifest.json"}:
        raise ConfigError("审核包出现清单外文件；请重新生成，避免混入旧图")
    if json.loads((root / "post.json").read_text(encoding="utf-8")) != manifest["post"]:
        raise ConfigError("post.json 与 manifest 中的发布文案不一致")
    for item in manifest["images"]:
        if manifest["files"].get(item["path"]) != item["sha256"]:
            raise ConfigError(f"图片校验信息不一致：{item['path']}")
    result = {"package": str(root), "image_count": len(images),
              "status": "files_verified_user_approval_still_required"}
    if preflight:
        if "copy_review" in payload:
            saved = manifest["copy_review"]["retained"]
            notes = number_notes([{key: row[key] for key in ("phrase", "source", "reason")} for row in saved])
            issues = review_copy(manifest["post"], images, notes)["issues"]
        else:
            issues = ["这份旧包只记录了文件校验。用原配置重建后核对上屏文字和目标账号。"]
        result.update(issues=issues, status="needs_revision" if issues else "ready_for_user_review")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", type=Path, help="UTF-8 post.json；素材相对配置文件解析")
    group.add_argument("--verify", type=Path, help="核对已生成包的内容和顺序，不代表用户批准")
    group.add_argument("--preflight", type=Path, help="核对文件、账号及观众可见文案，仍须用户审核")
    parser.add_argument("--output", type=Path, help="覆盖 output_dir；相对当前工作目录解析")
    parser.add_argument("--validate-only", action="store_true", help="实际渲染校验，但不写产物")
    args = parser.parse_args(argv)
    if (args.verify or args.preflight) and (args.output or args.validate_only):
        parser.error("检查审核包时不能指定 --output / --validate-only")
    try:
        if args.config:
            result = compose(args.config, output=args.output, validate_only=args.validate_only)
        else:
            result = verify_package(args.verify or args.preflight, preflight=bool(args.preflight))
    except (ConfigError, OSError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "needs_revision" else 0


if __name__ == "__main__":
    raise SystemExit(main())
