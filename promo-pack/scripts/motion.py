"""乙游质感效果器：对一帧画面做「光斑粒子 / 漏光扫过 / 极慢推近 / 心跳脉冲 /
色调分级 / 逐字柔光字幕 / 柔焦落版」。全部 Pillow 实现，不依赖外部素材。
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

from render import get_font, wrap


# ---------------------------------------------------------------- 基础效果

def pan_cover(path: str, w: int, h: int, t: float, dur: float,
              zoom: tuple[float, float] = (1.10, 1.18),
              axis: str = "auto") -> Image.Image:
    """满屏裁切 + 镜头缓移（乙游 PV 标准手法，替代 contain+模糊边）。

    把图 cover 放大到 (zoom_t × 画布)，裁窗在可用范围内随 t 平移——
    横图在竖屏里上下移，竖图左右移。画面永远满屏，且有电影运镜感。
    """
    from PIL import Image as I
    src = I.open(path).convert("RGB")
    frac = (t / dur) if dur > 0 else 0.0
    z = zoom[0] + (zoom[1] - zoom[0]) * frac
    cw, ch = round(w * z), round(h * z)
    scale = max(cw / src.width, ch / src.height)
    big = src.resize((max(cw, round(src.width * scale)),
                      max(ch, round(src.height * scale))), I.LANCZOS)
    # 余量（>=0；cover 保证覆盖）
    margin_x = max(0, big.width - cw)
    margin_y = max(0, big.height - ch)
    ease = frac * frac * (3 - 2 * frac)  # smoothstep，起停更柔
    if axis == "auto":
        axis = "y" if margin_y >= margin_x else "x"
    if axis == "y":
        top = round(margin_y * (0.85 - 0.7 * ease)) if margin_y else 0
        left = round(margin_x * 0.5)
    else:
        left = round(margin_x * (0.15 + 0.7 * ease)) if margin_x else 0
        top = round(margin_y * 0.5)
    return big.crop((left, top, left + cw, top + ch)).resize((w, h), I.LANCZOS)


def zoom(im: Image.Image, scale: float) -> Image.Image:
    """以中心为原点放大 scale 倍再裁回原尺寸（Ken Burns 单帧）。"""
    if abs(scale - 1.0) < 1e-4:
        return im
    w, h = im.size
    sw, sh = round(w / scale), round(h / scale)
    left, top = (w - sw) // 2, (h - sh) // 2
    return im.resize((w, h), Image.LANCZOS, box=(left, top, left + sw, top + sh))


def tone(im: Image.Image, rgb: tuple | None, alpha: int = 26) -> Image.Image:
    """色调分级：整帧叠加一层低透明纯色（暖金/雾蓝/冷紫）。"""
    if not rgb:
        return im
    overlay = Image.new("RGBA", im.size, (*rgb, alpha))
    out = im.convert("RGBA")
    out.alpha_composite(overlay)
    return out.convert("RGB")


def vignette(im: Image.Image, strength: float = 0.3) -> Image.Image:
    """暗角：径向渐变黑罩。"""
    w, h = im.size
    mask = Image.new("L", (w // 4, h // 4), 0)
    d = ImageDraw.Draw(mask)
    cx, cy = w // 8, h // 8
    maxr = math.hypot(cx, cy)
    steps = 24
    for i in range(steps):
        r = maxr * (1 - i / steps)
        a = round(255 * strength * (i / steps) ** 2)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=a)
    mask = mask.resize((w, h), Image.BILINEAR).filter(ImageFilter.GaussianBlur(24))
    black = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(black, im, mask)


def particles(im: Image.Image, cfg: dict, t: float, seed: int = 7) -> Image.Image:
    """柔焦光斑：随机圆形光点缓慢下坠 + 轻微横漂 + 呼吸闪烁。"""
    count = cfg.get("count", 0)
    if count <= 0:
        return im
    w, h = im.size
    rng = random.Random(seed)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    drift = cfg.get("drift", 0.35)
    for i in range(count):
        x0 = rng.uniform(0, w)
        y0 = rng.uniform(0, h)
        r = rng.uniform(cfg.get("r_min", 6), cfg.get("r_max", 22))
        vy = rng.uniform(18, 46) * drift / 0.35
        vx = rng.uniform(-8, 8)
        x = (x0 + vx * t) % (w + 60) - 30
        y = (y0 + vy * t) % (h + 60) - 30
        twinkle = 0.72 + 0.28 * math.sin(t * 1.7 + i * 2.1)
        a = round(cfg.get("alpha", 46) * twinkle)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 244, 214, a))
    layer = layer.filter(ImageFilter.GaussianBlur(r_max := cfg.get("r_max", 22) / 3))
    out = im.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")


def light_sweep(im: Image.Image, cfg: dict, t: float, duration: float) -> Image.Image:
    """漏光转场：一道斜向暖光带从左扫到右（电影片头感）。"""
    if not cfg.get("enabled"):
        return im
    if t < 0 or t > duration:
        return im
    w, h = im.size
    prog = t / duration  # 0..1
    band_w = w * 0.55
    center_x = -band_w + (w + band_w * 2) * prog
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    color = cfg.get("color", (255, 214, 160))
    peak = cfg.get("alpha", 60)
    steps = 28
    for i in range(steps):
        # 梯形透明度分布：中心最亮
        frac = abs(i / steps - 0.5) * 2
        a = round(peak * max(0.0, 1 - frac) * math.sin(prog * math.pi))
        if a <= 0:
            continue
        x = center_x - band_w / 2 + band_w * i / steps
        skew = h * 0.22
        d.polygon([(x, 0), (x + band_w / steps, 0),
                   (x + band_w / steps + skew, h), (x + skew, h)],
                  fill=(*color, a))
    overlay = overlay.filter(ImageFilter.GaussianBlur(18))
    out = im.convert("RGBA")
    out.alpha_composite(overlay)
    return out.convert("RGB")


def heartbeat_pulse(im: Image.Image, t: float, beats: list[float],
                    scale_amp: float = 0.012) -> Image.Image:
    """心跳脉冲：节拍点附近整帧微缩放（0 邻近 → 1 → 0 快速衰减）。"""
    import sys
    for b in beats:
        dt = t - b
        if 0 <= dt <= 0.5:
            k = math.exp(-dt * 9) * math.sin(math.pi * min(dt / 0.28, 1.0))
            return zoom(im, 1.0 + scale_amp * k)
    return im


# ---------------------------------------------------------------- 文字层

def soft_text(base: Image.Image, text: str, xy: tuple, font, fill=(255, 255, 255),
              glow: bool = True, alpha: int = 255) -> None:
    """柔光文字：先画一层模糊的发光副本，再画实体字。直接改 base（RGBA）。"""
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text(xy, text, font=font, fill=(*fill, alpha))
    if glow:
        glow_layer = layer.filter(ImageFilter.GaussianBlur(10))
        base.alpha_composite(glow_layer)
    base.alpha_composite(layer)


def reveal_caption(base: Image.Image, text: str, revealed: int, font_path: str,
                   size: int, top: int, center_x: int, style_cfg: dict,
                   max_w: int | None = None) -> None:
    """逐字柔光字幕：先按宽度换行（大字超宽会左右出画），再跨行逐字浮现。"""
    if revealed <= 0 or not text:
        return
    font = get_font(font_path, size)
    lines = wrap(text, font, max_w or (base.size[0] - 160))
    if top + len(lines) * (size + 14) > base.height - 48:
        raise ValueError("完整标题超出安全区，请缩短后再制作")
    remaining = revealed
    y = top
    for ln in lines:
        if remaining <= 0:
            break
        part = ln[:remaining]
        remaining -= len(ln)
        wpx = font.getlength(part)
        x = round(center_x - wpx / 2)
        soft_text(base, part, (x, y), font,
                  glow=bool(style_cfg.get("glow", True)))
        y += size + 14


# ---------------------------------------------------------------- VN 感（视觉小说标志性动效）

def vn_overlay_frame(base_rgb: Image.Image, profile: dict, speaker: str, text: str,
                     t: float, font_path: str, vn_cfg: dict) -> Image.Image:
    """在无文字的 VN 底图上逐帧画：对话框滑入 + 打字机文本 + ▼ 闪烁。

    时间线：0→slide_t 对话框从底部滑入（ease-out）；t_type0 起打字机逐字；
    全部显示后 ▼ 以 1.3Hz 闪烁（视觉小说"点击继续"的标志）。"""
    from render import draw_dialogue
    rgba = base_rgb.convert("RGBA")
    slide_t = float(vn_cfg.get("box_slide", 0.28))
    per = float(vn_cfg.get("type_per_char", 0.055))
    if t < slide_t:
        k = t / slide_t
        slide = (1 - k) ** 3  # ease-out cubic
    else:
        slide = 0.0
    t_type0 = slide_t * 0.5
    chars = 0
    if t >= t_type0 and text:
        chars = min(len(text), int((t - t_type0) / per) + 1)
    if vn_cfg.get("instant"):
        chars = len(text)
    done = bool(text) and chars >= len(text)
    blink = done and ((t * 1.3) % 1.0) < 0.65
    if not text:
        return rgba.convert("RGB")
    draw_dialogue(rgba, profile, speaker, text, font_path,
                  chars=chars, slide=slide, advance=blink)
    return rgba.convert("RGB")


def fade_edges(fr: Image.Image, t: float, dur: float, f: float = 0.12) -> Image.Image:
    """句首/句尾快速压黑（视觉小说推进节奏）。f=过渡时长秒。"""
    if f <= 0 or dur <= 0:
        return fr
    if t < f:
        k = t / f
    elif dur - t < f:
        k = (dur - t) / f
    else:
        return fr
    black = Image.new("RGB", fr.size, (0, 0, 0))
    return Image.blend(black, fr, max(0.0, min(1.0, k)))


def draw_choices(rgba: Image.Image, choices: list, t: float, font_path: str,
                 profile: dict, prompt: str = "") -> None:
    """视觉小说选项界面：圆角长条按钮逐个弹出（0.3s 起每 0.3s 一个），
    顶部小字提示缓缓浮现。这是 VN 辨识度最高的画面。"""
    w, h = rgba.size
    d = ImageDraw.Draw(rgba, "RGBA")
    if prompt and t > 0.2:
        f_p = get_font(font_path, profile.get("font_body", 44))
        k = min(1.0, (t - 0.2) / 0.5)
        tw = f_p.getlength(prompt)
        soft_text(rgba, prompt, (round((w - tw) / 2), round(h * 0.14)), f_p,
                  alpha=round(210 * k), glow=False)
    if not choices:
        return
    f_btn = get_font(font_path, profile.get("font_body", 44) + 4)
    btn_w = int(w * 0.74)
    btn_h = profile.get("font_body", 44) * 2 + 36
    gap = 30
    total = len(choices) * (btn_h + gap) - gap
    y0 = (h - total) // 2 - round(h * 0.02)
    for i, opt in enumerate(choices):
        appear = 0.3 + i * 0.3
        if t < appear:
            continue
        k = min(1.0, (t - appear) / 0.32)
        ease = 1 - (1 - k) ** 3
        alpha = round(245 * ease)
        yo = round((1 - ease) * 36)
        x = (w - btn_w) // 2
        y = y0 + i * (btn_h + gap) + yo
        d.rounded_rectangle((x, y, x + btn_w, y + btn_h), radius=btn_h // 2,
                            fill=(16, 18, 30, alpha),
                            outline=(244, 228, 204, alpha), width=3)
        tw = f_btn.getlength(opt)
        d.text((round((w - tw) / 2), y + (btn_h - f_btn.size) // 2 - 6), opt,
               font=f_btn, fill=(240, 240, 246, alpha))


# ---------------------------------------------------------------- 镜头合成

def compose_frame(kind: str, base: Image.Image, t: float, dur: float,
                  style: dict, profile: dict, font_path: str,
                  caption: str = "", caption_chars: int = 0,
                  tone_rgb: tuple | None = None,
                  title: str = "", subtitle: str = "",
                  choices: list | None = None,
                  seed: int = 7) -> Image.Image:
    """按风格管线合成一帧。kind: hook / line / climax / choice / outro。
    铁律：文字层永远最后画——blur/vignette/particles 之前不许有字。"""
    p_cfg = style.get("particles", {})
    z = style.get("zoom_kbs", {})
    z0, z1 = float(z.get("start", 1.0)), float(z.get("end", 1.04))
    frac = (t / dur) if dur > 0 else 0.0

    if kind == "choice":
        # 选项界面：底图已在外部虚化压暗；按钮不参与缩放（缩放的按钮很怪）
        base = tone(base, tone_rgb)
        base = particles(base, p_cfg, t, seed)
        base = vignette(base, 0.30)
        rgba = base.convert("RGBA")
        draw_choices(rgba, choices or [], t, font_path, profile, prompt=caption)
        return rgba.convert("RGB")

    if kind == "outro":
        oc = style.get("outro", {})
        blur = oc.get("blur", 8)
        if blur:
            base = base.filter(ImageFilter.GaussianBlur(blur))
        base = tone(base, oc.get("color"), oc.get("glow_alpha", 60))
        base = vignette(base, 0.34)
        base = zoom(base, z0 + (z1 - z0) * frac)
        base = particles(base, p_cfg, t, seed)
        rgba = base.convert("RGBA")
        draw_outro_text(rgba, title, subtitle, caption, font_path, profile,
                        revealed_q=caption_chars)
        return rgba.convert("RGB")

    # 常规镜头：极慢推近
    base = zoom(base, z0 + (z1 - z0) * frac)
    # 色调分级
    base = tone(base, tone_rgb)
    # 心跳脉冲（只给 climax / hook）
    if kind in ("climax",) and style.get("heartbeat", {}).get("enabled"):
        bpm = 1.1  # 心跳间隔秒
        beats = [i * bpm for i in range(int(dur / bpm) + 1)]
        base = heartbeat_pulse(base, t, beats,
                               style["heartbeat"].get("scale", 0.012))
    # 光斑粒子
    base = particles(base, p_cfg, t, seed)
    # 漏光（只在镜头前 1.1s）
    ls = style.get("light_sweep", {})
    if kind == "hook" and ls.get("enabled"):
        base = light_sweep(base, ls, t, ls.get("seconds", 1.1))
    # 暗角
    base = vignette(base, 0.22)
    # 钩子卡：作品名小字（交代这是什么）+ 逐字大字
    if kind == "hook" and title:
        base_rgba = base.convert("RGBA")
        f_k = get_font(font_path, profile.get("font_body", 44))
        kicker = f"《{title}》 · AI 视觉小说"
        kw = f_k.getlength(kicker)
        soft_text(base_rgba, kicker, (round((profile["w"] - kw) / 2),
                  int(profile["h"] * 0.30)), f_k, fill=(244, 228, 204), alpha=230, glow=False)
        base = base_rgba.convert("RGB")
    if caption:
        reveal_cfg = style.get("text_reveal", {})
        per = reveal_cfg.get("per_char_seconds", 0.08)
        base_rgba = base.convert("RGBA")
        reveal_caption(base_rgba, caption, caption_chars, font_path,
                       profile.get("font_caption", 72),
                       top=int(profile["h"] * (0.38 if kind == "hook" else 0.12)),
                       center_x=profile["w"] // 2,
                       style_cfg=reveal_cfg)
        base = base_rgba.convert("RGB")
    return base


def eye_closeup(sprite_path: str, w: int, h: int, cfg: dict) -> Image.Image:
    """眼神特写：取立绘上部裁切放大。若裁切过小则整图 contain 放大。"""
    im = Image.open(sprite_path).convert("RGBA")
    # 先贴到深色底避免透明区
    bgc = Image.new("RGBA", (w, h), (12, 13, 20, 255))
    scale0 = h / im.height * 1.05
    im0 = im.resize((round(im.width * scale0), round(im.height * scale0)), Image.LANCZOS)
    bgc.alpha_composite(im0, ((w - im0.width) // 2, h - im0.height))
    z = cfg.get("zoom", 1.9)
    ch = round(h * cfg.get("crop_h_ratio", 0.42))
    cw = round(ch * w / h * z)
    top = round(h * cfg.get("crop_top_ratio", 0.06))
    left = max(0, (w - cw) // 2)
    region = bgc.crop((left, top, min(w, left + cw), min(h, top + round(ch * z))))
    return region.resize((w, round(w * region.height / region.width)), Image.LANCZOS)


def outro_bg(w: int, h: int) -> Image.Image:
    """落版卡底图：只有深色渐变。文字由 draw_outro_text 在全部柔焦/
    粒子效果之后画——柔焦只许糊背景，永远不许糊字（2026-11 用户抓的 bug）。"""
    card = Image.new("RGBA", (w, h), (10, 12, 20, 255))
    d = ImageDraw.Draw(card)
    for y in range(h):
        k = y / h
        c = (round(10 + 14 * k), round(12 + 10 * k), round(20 + 18 * k))
        d.line([(0, y), (w, y)], fill=(*c, 255))
    return card.convert("RGB")


def draw_outro_text(base: Image.Image, title: str, subtitle: str, question: str,
                    font_path: str, profile: dict, revealed_q: int = 0) -> None:
    """落版文字：标题/副标整行居中（超宽自动换行），提问逐字浮现。
    直接改 base（RGBA），必须在 blur/zoom/particles 之后调用。"""
    w, h = base.size
    f_title = get_font(font_path, round(profile.get("font_caption", 72) * 1.25))
    f_sub = get_font(font_path, profile.get("font_body", 44))
    y = round(h * 0.34)
    for ln in wrap(title, f_title, w - 120)[:2]:
        soft_text(base, ln, (round((w - f_title.getlength(ln)) / 2), y), f_title)
        y += f_title.size + 18
    if subtitle:
        for ln in wrap(subtitle, f_sub, w - 160)[:1]:
            soft_text(base, ln, (round((w - f_sub.getlength(ln)) / 2), y + 8),
                      f_sub, alpha=225)
            y += f_sub.size + 10
    if question:
        f_q = f_sub
        lines = wrap(question, f_q, w - 160)[:2]
        remaining = revealed_q
        qy = round(h * 0.60)
        for ln in lines:
            if remaining <= 0:
                break
            part = ln[:remaining]
            remaining -= len(ln)
            soft_text(base, part, (round((w - f_q.getlength(part)) / 2), qy),
                      f_q, alpha=235)
            qy += f_q.size + 14
