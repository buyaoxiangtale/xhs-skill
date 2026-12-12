"""Make a clean vertical poster and a small feed preview from the selected beat."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageOps

import sfx
from render import get_font


def _art(workdir, cover):
    source = workdir / cover["source"]
    if not source.is_file():
        raise ValueError(f"缺少封面素材 {source}，请准备指定底图或先生成 {cover['shot']}")
    with TemporaryDirectory() as tmp:
        if "time" in cover:
            frame = Path(tmp) / "still.png"
            sfx.run_checked(["-ss", str(cover["time"]), "-i", str(source), "-frames:v", "1",
                             str(frame)], what="抽取封面原片")
            if not frame.is_file():
                raise ValueError(f"镜头 {cover['shot']} 在所选时刻没有画面，请调整 cover.at")
            source = frame
        with Image.open(source) as image:
            return ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (1080, 1920))


def _headline(title, path):
    # Prefer a large line or a balanced pair of lines. Never drop characters.
    breaks = [i for i in range(1, len(title))
              if title[i] not in "，。！？；：、…》」”" and title[i - 1] not in "《「“"
              and not all(ch.isascii() and ch.isalnum() for ch in title[i-1:i+1])]
    for size in range(104, 69, -2):
        font = get_font(path, size)
        if font.getlength(title) <= 920:
            return font, [title]
        if size > 92:
            continue
        valid = [i for i in breaks if max(font.getlength(title[:i]), font.getlength(title[i:])) <= 920]
        if valid:
            split = min(valid, key=lambda i: (title[i-1] not in "，！？、 ", abs(i * 2 - len(title))))
            return font, [title[:split], title[split:]]
    raise ValueError("封面主标题装不进两行，请改写封面文案")


def _poster(workdir, cover, font_path):
    art = _art(workdir, cover)
    font, lines = _headline(cover["title"], font_path)
    sub = next((f for f in (get_font(font_path, n) for n in range(56, 39, -2))
                if f.getlength(cover["subtitle"]) <= 920), None)
    if sub is None:
        raise ValueError("封面副标题过长，请精简到一行")
    step = round(font.size * 1.22)
    top = 1390 - step * len(lines)
    scrim = Image.new("L", (1, 1920))
    scrim.putdata([round(228 * max(0, min(1, (y - top + 440) / 640))) for y in range(1920)])
    art.paste((9, 12, 20), (0, 0, 1080, 1920), scrim.resize(art.size))
    draw = ImageDraw.Draw(art)
    draw.rectangle((76, top - 38, 168, top - 31), fill="#f5c487")
    for i, line in enumerate(lines):
        draw.text((72, top + step * i), line, font=font, anchor="lt", fill="#fffaf1",
                  stroke_width=2, stroke_fill="#fffaf1")
    draw.text((76, 1408), cover["subtitle"], font=sub, anchor="lt", fill="#ffda9d")
    return art


def home_files(workdir, episode, font_path):
    from episode import home_review

    art = _poster(workdir, episode["cover"], font_path)
    poster, preview = BytesIO(), BytesIO()
    art.save(poster, "PNG")
    ImageOps.fit(art, (300, 400), method=Image.Resampling.LANCZOS).save(preview, "JPEG", quality=94)
    return {"covers/cover_1.png": poster.getvalue(), "covers/home.jpg": preview.getvalue(),
            "blind_review_home.md": home_review(episode, rendered=True).encode("utf-8")}


def save_home(workdir, episode, font_path, out):
    (out / "covers").mkdir(parents=True, exist_ok=True)
    for name, content in home_files(workdir, episode, font_path).items():
        (out / name).write_bytes(content)
