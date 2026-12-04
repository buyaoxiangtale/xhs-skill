#!/usr/bin/env python3
"""生成 examples/demo 的示例素材：5 张渐变+剪影图 + 一段 2 秒提示音。

独立可跑：只依赖 Pillow 与（音频部分）imageio-ffmpeg/ffmpeg；音频失败不影响出图。
用法：python make_demo_images.py
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
W, H = 1080, 1440

SCENES = [
    {"name": "01_hook", "top": (28, 30, 52), "bottom": (8, 9, 16), "accent": (255, 214, 160)},
    {"name": "02_meet", "top": (52, 36, 60), "bottom": (20, 14, 30), "accent": (230, 126, 162)},
    {"name": "03_rain", "top": (30, 44, 66), "bottom": (10, 14, 24), "accent": (108, 152, 232)},
    {"name": "04_climax", "top": (66, 30, 44), "bottom": (24, 10, 18), "accent": (240, 148, 128)},
    {"name": "05_end", "top": (40, 46, 60), "bottom": (12, 14, 22), "accent": (196, 148, 240)},
]


def lerp(a, b, k):
    return tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3))


def human_silhouette(d, cx, base_y, height, color):
    """简笔人物剪影：头 + 身。"""
    r = height * 0.16
    d.ellipse((cx - r, base_y - height, cx + r, base_y - height + 2 * r), fill=color)
    d.rounded_rectangle((cx - r * 1.4, base_y - height + 2 * r - 6,
                         cx + r * 1.4, base_y), radius=int(r * 0.9), fill=color)


def make(sc):
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=lerp(sc["top"], sc["bottom"], y / H))
    # 光斑
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    import random
    rng = random.Random(sc["name"])
    for _ in range(14):
        x, y = rng.randint(0, W), rng.randint(0, H)
        r = rng.randint(14, 60)
        gd.ellipse((x - r, y - r, x + r, y + r),
                   fill=lerp(sc["accent"], (0, 0, 0), 0.35))
    im = Image.composite(im, im, Image.new("L", (W, H), 255))
    glow = glow.filter(ImageFilter.GaussianBlur(30))
    from PIL import ImageChops
    im = ImageChops.screen(im, glow)
    d = ImageDraw.Draw(im)
    # 地平线 + 人物剪影
    gy = int(H * 0.18)
    d.rectangle((0, 0, W, gy), fill=lerp(sc["bottom"], (0, 0, 0), 0.2))
    human_silhouette(d, int(W * 0.34), gy, int(H * 0.52), (10, 10, 16))
    human_silhouette(d, int(W * 0.66), gy, int(H * 0.58), (16, 16, 24))
    # 底部渐隐
    fade = Image.new("L", (1, H), 0)
    for y in range(H):
        fade.putpixel((0, y), round(255 * min(1, max(0, (y - H * 0.7) / (H * 0.3)))))
    dark = Image.new("RGB", (W, H), (6, 7, 12))
    im = Image.composite(dark, im, fade.resize((W, H)))
    out = HERE / "materials" / f"{sc['name']}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    return out


def make_tone():
    try:
        sys.path.insert(0, str(HERE.parent.parent / "scripts"))
        import sfx
        sfx._sine(HERE / "materials" / "voice_demo.wav", 440, 2.0, vol=0.3)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"音频生成跳过：{exc}")
        return False


if __name__ == "__main__":
    for sc in SCENES:
        print("made", make(sc))
    print("tone:", make_tone())
