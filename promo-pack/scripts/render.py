"""排版引擎：三套画布（3:4 / 9:16 / 16:9）的整页画面渲染。

复用 xhs-vn-post/compose_screens.py 验证过的布局逻辑（cover 裁切、模糊铺底、
立绘贴底、只压暗不透明像素、按字测量换行），内置实现保证可移植——不依赖任何
本机路径。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------- 字体探测

_FONT_CACHE: dict[int, ImageFont.FreeTypeFont] = {}


def find_font(candidates: list[str]) -> str | None:
    for p in candidates:
        if p and Path(p).exists():
            return p
    return None


def get_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    key = hash((path, size))
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, size)
    return _FONT_CACHE[key]


# ------------------------------------------------- 基础几何/图片处理函数

def load_cover(path: str, w: int, h: int) -> Image.Image:
    """cover 裁切：等比放大到覆盖画布后居中裁。"""
    im = Image.open(path).convert("RGB")
    scale = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    left = (im.width - w) // 2
    top = (im.height - h) // 2
    return im.crop((left, top, left + w, top + h))


def blur_fill_cover(path: str | Image.Image, w: int, h: int) -> Image.Image:
    """非目标比例的图（CG/封面）：模糊铺底 + 原图 contain 居中。不硬裁、不留白边。"""
    if isinstance(path, Image.Image):
        im = path.convert("RGB")
    else:
        with Image.open(path) as source:
            im = source.convert("RGB")
    scale = max(w / im.width, h / im.height)
    big = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    left = (big.width - w) // 2
    top = (big.height - h) // 2
    bg = big.crop((left, top, left + w, top + h)).filter(ImageFilter.GaussianBlur(28))
    contain = min(w / im.width, h / im.height)
    fw, fh = round(im.width * contain), round(im.height * contain)
    fg = im.resize((fw, fh), Image.LANCZOS)
    bg.paste(fg, ((w - fw) // 2, (h - fh) // 2))
    return bg


def sprite(path: str, height: int, *, feather: float = 0.22) -> Image.Image:
    """立绘按高度等比缩放，保留 alpha，并对底端做柔和渐变羽化以融入画面。"""
    im = Image.open(path).convert("RGBA")
    scale = height / im.height
    resized = im.resize((max(1, round(im.width * scale)), height), Image.LANCZOS)
    if feather > 0:
        return feather_bottom(resized, feather)
    return resized


def feather_bottom(im: Image.Image, ratio: float = 0.22) -> Image.Image:
    """立绘底部柔和羽化，消除硬切割的贴纸感。"""
    w, h = im.size
    fade_h = max(1, round(h * ratio))
    start_y = h - fade_h
    alpha = im.getchannel("A")
    lut_rows = [255] * start_y + [round(255 * (1 - (i / fade_h) ** 1.35)) for i in range(fade_h)]
    grad = Image.new("L", (1, h))
    grad.putdata(lut_rows)
    grad = grad.resize((w, h), Image.BILINEAR)
    from PIL import ImageChops
    out = im.copy()
    out.putalpha(ImageChops.darker(alpha, grad))
    return out


def dim(im: Image.Image, factor: float = 0.55) -> Image.Image:
    """压暗立绘——只作用于不透明像素（矩形黑纱会盖出硬边，2026-10 实测坑）。"""
    black = Image.new("RGBA", im.size, (0, 0, 0, 255))
    alpha = im.getchannel("A").point(lambda a: round(a * factor))
    black.putalpha(alpha)
    out = im.copy()
    out.alpha_composite(black)
    return out


def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """按字测量换行（中文友好：逐字累积）。"""
    lines: list[str] = []
    cur = ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        trial = cur + ch
        if font.getlength(trial) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


@lru_cache(maxsize=256)
def dialogue_font(text, path, requested, width, height):
    for size in range(requested, max(24, requested - 10) - 1, -2):
        font = get_font(path, size)
        if len(wrap(text, font, width)) * (size + 12) <= height - 40:
            return font
    raise ValueError("完整台词超出对白框，请按原文分镜并对应拆分配音")


def draw_cover(art, title, path):
    try:
        from html_overlay import render_cover_overlay
        ov = render_cover_overlay(art.width, art.height, title)
        if ov is not None:
            return Image.alpha_composite(art.convert("RGBA"), ov).convert("RGB")
    except Exception:
        pass
    page = art.convert("RGBA")
    width, height = page.size
    font = get_font(path, max(34, width // 16))
    lines = wrap(title, font, int(width * 0.79))
    step = round(font.size * 1.4)
    top = height - int(height * 0.19) - step * len(lines)
    if top < height * 0.12:
        raise ValueError("封面标题过长")
    layer = Image.new("RGBA", page.size)
    draw = ImageDraw.Draw(layer)
    # Soft gradient scrim instead of hard flat rectangle.
    scrim_top = max(0, top - 110)
    for y in range(scrim_top, height):
        k = (y - scrim_top) / max(1, height - scrim_top)
        draw.line([(0, y), (width, y)], fill=(10, 14, 22, round(226 * min(1.0, k * 1.25))))
    for i, line in enumerate(lines):
        draw.text((width * 0.07, top + i * step), line, font=font, fill=(250, 247, 240, 255))
    return Image.alpha_composite(page, layer).convert("RGB")


def rounded(draw: ImageDraw.ImageDraw, box, radius: int, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


# ---------------------------------------------------------------- 整页渲染

NAME_PALETTE = [
    (230, 126, 162), (108, 152, 232), (240, 180, 108),
    (140, 212, 160), (196, 148, 240), (240, 148, 128),
]


def name_color(name: str, mapping: dict | None = None) -> tuple:
    if mapping and name in mapping:
        return tuple(mapping[name])
    idx = sum(ord(c) for c in name) % len(NAME_PALETTE)
    return NAME_PALETTE[idx]


def compose_overlay(profile: dict, shot: dict, font_path: str) -> Image.Image:
    """只画前景层（立绘 + 对话框 + 角标），透明底——视频模式下叠在
    逐帧 pan_cover 背景上。shot 字段同 compose_screen。"""
    w, h = profile["w"], profile["h"]
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    spk_h = shot.get("sprite_speaker_h") or profile["sprite_speaker"]
    oth_h = shot.get("sprite_other_h") or profile["sprite_other"]
    for sp in shot.get("sprites", []):
        im = sprite(sp["path"], sp.get("height_px") or (spk_h if sp.get("speaking") else oth_h))
        if not sp.get("speaking"):
            im = dim(im, 0.55)
        x = round(sp.get("x_ratio", 0.5) * w - im.width / 2)
        x = max(-im.width // 4, min(w - im.width * 3 // 4, x))
        if "left_ratio" in sp:
            x = round(sp["left_ratio"] * w)
        canvas.alpha_composite(im, (x, h - im.height + round(sp.get("y_ratio", 0) * h)))
    draw = ImageDraw.Draw(canvas, "RGBA")
    tag = shot.get("tag")
    if tag:
        f_tag = get_font(font_path, max(24, profile["font_body"] - 12))
        pad = 14
        tw = f_tag.getlength(tag)
        ty = 28
        rounded(draw, (24, ty, 24 + tw + pad * 2, ty + 24 + pad * 2 + 8), 18,
                (10, 14, 24, 150))
        draw.text((24 + pad, ty + pad - 2), tag, font=f_tag, fill=(235, 238, 246, 220))
    text = shot.get("text") or ""
    speaker = shot.get("speaker")
    if text:
        box_h = profile["box_h"]
        bottom = profile["box_bottom"]
        box_top = h - bottom - box_h
        margin = int(w * 0.05)
        box_w = w - margin * 2 - profile.get("safe_right", 0)
        rounded(draw, (margin, box_top, margin + box_w, box_top + box_h), 26,
                (10, 14, 24, 205))
        if speaker:
            f_name = get_font(font_path, profile["font_name"])
            color = name_color(speaker, shot.get("name_colors"))
            nw = f_name.getlength(speaker)
            ny = box_top - profile["font_name"] // 2 - 8
            rounded(draw, (margin + 18, ny, margin + 18 + nw + 28,
                           ny + profile["font_name"] + 16), 16, (*color, 245))
            draw.text((margin + 32, ny + 6), speaker, font=f_name, fill=(24, 26, 34, 255))
        f_body = dialogue_font(text, font_path, profile["font_body"], box_w - 56, box_h)
        lines = wrap(text, f_body, box_w - 56)
        ty = box_top + 24
        for ln in lines:
            draw.text((margin + 28, ty), ln, font=f_body, fill=(240, 243, 250, 252))
            ty += f_body.size + 12
        draw.polygon([(margin + box_w - 18, box_top + box_h - 34),
                      (margin + box_w - 4, box_top + box_h - 34),
                      (margin + box_w - 11, box_top + box_h - 22)],
                     fill=(220, 226, 240, 210))
    return canvas


def draw_dialogue(canvas: Image.Image, profile: dict, speaker: str, text: str,
                  font_path: str, *, chars: int | None = None, slide: float = 0.0,
                  advance: bool = True, box_alpha: int = 188,
                  name_colors: dict | None = None) -> None:
    """在 RGBA 画布上画对话框+名牌+文本+▼。原地修改。

    chars=已显示字数（打字机效果；None=全部）；slide=0 最终位置、1 完全在
    画布外（对话框滑入动画）；advance=是否画 ▼（打字机走完才闪现）。"""
    w, h = canvas.size
    box_h = profile["box_h"]
    bottom = profile["box_bottom"]
    offset = round(slide * (box_h + bottom + 24))
    box_top = h - bottom - box_h + offset
    margin = int(w * 0.05)
    box_w = w - margin * 2 - profile.get("safe_right", 0)
    draw = ImageDraw.Draw(canvas, "RGBA")
    rounded(draw, (margin, box_top, margin + box_w, box_top + box_h), 26,
            (10, 14, 24, box_alpha))
    draw.rounded_rectangle((margin, box_top, margin + box_w, box_top + box_h), radius=26,
                           outline=(255, 255, 255, 42), width=2)
    if speaker:
        f_name = get_font(font_path, profile["font_name"])
        color = name_color(speaker, name_colors)
        nw = f_name.getlength(speaker)
        ny = box_top - profile["font_name"] // 2 - 8
        rounded(draw, (margin + 18, ny, margin + 18 + nw + 28,
                       ny + profile["font_name"] + 16), 16, (*color, 235))
        draw.text((margin + 32, ny + 6), speaker, font=f_name, fill=(24, 26, 34, 255))
    if text:
        f_body = dialogue_font(text, font_path, profile["font_body"], box_w - 56, box_h)
        shown = text if chars is None else text[:chars]
        lines = wrap(shown, f_body, box_w - 56)
        ty = box_top + 24
        for ln in lines:
            draw.text((margin + 28, ty), ln, font=f_body, fill=(238, 241, 248, 245))
            ty += f_body.size + 12
        if advance and (chars is None or chars >= len(text)):
            draw.polygon([(margin + box_w - 18, box_top + box_h - 34),
                          (margin + box_w - 4, box_top + box_h - 34),
                          (margin + box_w - 11, box_top + box_h - 22)],
                         fill=(220, 226, 240, 200))


def compose_screen(profile: dict, shot: dict, font_path: str,
                   with_text: bool = True) -> Image.Image:
    """渲染一帧整页画面。

    shot 字段：
      bg: 背景图路径（contain 处理） 或 bg_cover: 需 cover 裁切的背景
      sprites: [{path, x_ratio, speaking, height_px?}]  x_ratio 为画布宽的百分比
      speaker: 说话人名（可空 = 旁白，不显示名牌）
      text: 台词正文
      tag: 左上角角标（如《作品名》第N章）
    """
    w, h = profile["w"], profile["h"]
    bg_path = shot.get("bg") or shot.get("bg_cover")
    if not bg_path:
        canvas = Image.new("RGB", (w, h), (16, 18, 26))
    elif shot.get("sprites"):
        # VN 画面：背景 cover + 景深虚化 + 压暗，人物跳出来（乙游画面语言）
        canvas = load_cover(bg_path, w, h)
        blur = profile.get("bg_blur", 0)
        if blur:
            canvas = canvas.filter(ImageFilter.GaussianBlur(blur))
        dark = profile.get("bg_dim", 0)
        if dark:
            shade = Image.new("RGBA", (w, h), (8, 10, 18, round(255 * dark)))
            canvas = canvas.convert("RGBA")
            canvas.alpha_composite(shade)
    elif shot.get("bg_cover"):
        canvas = load_cover(bg_path, w, h)
    else:
        # 成品图单发：模糊铺底 + contain（符合整帖 3:4 规范，不硬裁）
        canvas = blur_fill_cover(bg_path, w, h)
    canvas = canvas.convert("RGBA")

    spk_h = shot.get("sprite_speaker_h") or profile["sprite_speaker"]
    oth_h = shot.get("sprite_other_h") or profile["sprite_other"]

    for sp in shot.get("sprites", []):
        im = sprite(sp["path"], sp.get("height_px") or (spk_h if sp.get("speaking") else oth_h))
        if not sp.get("speaking"):
            im = dim(im, 0.55)
        x = round(sp.get("x_ratio", 0.5) * w - im.width / 2)
        x = max(-im.width // 4, min(w - im.width * 3 // 4, x))  # 允许略微出画
        if "left_ratio" in sp:
            x = round(sp["left_ratio"] * w)
        canvas.alpha_composite(im, (x, h - im.height + round(sp.get("y_ratio", 0) * h)))

    draw = ImageDraw.Draw(canvas, "RGBA")

    # 左上角角标
    tag = shot.get("tag")
    if tag:
        f_tag = get_font(font_path, max(24, profile["font_body"] - 12))
        pad = 14
        tw = f_tag.getlength(tag)
        ty = 28
        rounded(draw, (24, ty, 24 + tw + pad * 2, ty + 24 + pad * 2 + 8), 18,
                (10, 14, 24, 150))
        draw.text((24 + pad, ty + pad - 2), tag, font=f_tag, fill=(235, 238, 246, 220))

    # 底部对话框（with_text=False 留空——视频管线逐帧画打字机动画）
    if with_text and shot.get("text"):
        draw_dialogue(canvas, profile, shot.get("speaker") or "", shot.get("text") or "",
                      font_path, chars=None, slide=0.0, advance=True,
                      name_colors=shot.get("name_colors"))

    return canvas.convert("RGB")


def make_card(profile: dict, sprite_path: str, name: str, line: str,
              font_path: str, bg_color=(246, 244, 240)) -> Image.Image:
    """角色介绍卡：浅色底平铺裸立绘（透明 PNG 直传变黑底的坑，必须铺底）。"""
    w, h = profile["w"], profile["h"]
    card = Image.new("RGB", (w, h), bg_color).convert("RGBA")
    sp = sprite(sprite_path, round(h * 0.86))
    card.alpha_composite(sp, ((w - sp.width) // 2, h - sp.height))
    draw = ImageDraw.Draw(card, "RGBA")
    color = name_color(name)
    f_name = get_font(font_path, profile["font_caption"])
    f_line = get_font(font_path, profile["font_body"] - 4)
    # 顶部名牌
    rounded(draw, (30, 36, 30 + f_name.getlength(name) + 44, 36 + profile["font_caption"] + 26),
            18, (*color, 240))
    draw.text((52, 48), name, font=f_name, fill=(25, 27, 35, 255))
    # 一句话人设（底部条）
    lines = wrap(line, f_line, w - 120)
    if not lines or len(lines) > 2:
        return card.convert("RGB")
    ly = h - 64 - (profile["font_body"] - 4 + 10) * len(lines)
    rounded(draw, (30, ly - 18, w - 30, h - 30), 20, (255, 255, 255, 210))
    for ln in lines:
        draw.text((60, ly), ln, font=f_line, fill=(60, 62, 72, 255))
        ly += profile["font_body"] + 6
    return card.convert("RGB")


def make_preview(image_paths: list[str], out_path: str, thumb_w: int = 300,
                 cols: int = 5) -> None:
    """300px 拼贴：缩略图下人物应是第一视觉焦点的自检件。"""
    from PIL import Image as I
    thumbs = []
    for p in image_paths:
        im = I.open(p).convert("RGB")
        r = thumb_w / im.width
        thumbs.append(im.resize((thumb_w, round(im.height * r)), I.LANCZOS))
    if not thumbs:
        return
    rows = (len(thumbs) + cols - 1) // cols
    cell_h = max(t.height for t in thumbs) + 8
    sheet = I.new("RGB", (cols * (thumb_w + 8) + 8, rows * cell_h + 8), (24, 26, 34))
    for i, t in enumerate(thumbs):
        x = 8 + (i % cols) * (thumb_w + 8)
        y = 8 + (i // cols) * cell_h
        sheet.paste(t, (x, y))
    sheet.save(out_path, quality=88)


def load_profiles(config_dir: Path) -> dict:
    return json.loads((config_dir / "profiles.json").read_text("utf-8"))
