#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playwright HTML/CSS cinema & editorial renderer for 1080x1440 xhs-vn-post slides."""
from __future__ import annotations

import functools
import html
import io
import math
import statistics
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageColor, ImageFont

from themes import resolve_theme

W, H = 1080, 1440

CARD_LAYOUTS = {
    "poster_cover",
    "dossier_card",
    "split_dialogue",
    "editorial_still",
    "choice_ending",
    "bad_end",
    "rewrite_demo",
}
SCENE_LAYOUTS = {"cinema_scene", "classic_vn"}
IMAGE_LAYOUTS = {"poster_cover", "editorial_still"}


@functools.lru_cache(maxsize=1)
def playwright_available() -> bool:
    """Return True if Playwright and Chromium can launch cleanly."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            browser.close()
        return True
    except Exception:
        return False


def _esc(text: str | None) -> str:
    return html.escape(text or "", quote=True).replace("\n", "<br/>")


def _rgba_css(value: str, fallback: str = "#7058a8e8") -> str:
    try:
        r, g, b, a = ImageColor.getcolor(value or fallback, "RGBA")
    except Exception:
        r, g, b, a = ImageColor.getcolor(fallback, "RGBA")
    return f"rgba({r}, {g}, {b}, {a / 255:.3f})"


def _matte_css(path: Path, explicit: str | None = None) -> str:
    if explicit:
        r, g, b, _ = ImageColor.getcolor(explicit, "RGBA")
        return f"rgb({r}, {g}, {b})"
    try:
        with Image.open(path) as orig:
            rgba = orig.convert("RGBA")
            corners = [
                rgba.getpixel(pt)
                for pt in (
                    (0, 0),
                    (rgba.width - 1, 0),
                    (0, rgba.height - 1),
                    (rgba.width - 1, rgba.height - 1),
                )
            ]
            if all(p[3] == 255 for p in corners):
                med = tuple(int(statistics.median(p[c] for p in corners)) for c in range(3))
                return f"rgb({med[0]}, {med[1]}, {med[2]})"
    except Exception:
        pass
    return "#f6f3ef"


def _object_position(centering: list[float] | tuple[float, float] | None) -> str:
    if not centering or len(centering) != 2:
        return "50% 50%"
    return f"{centering[0] * 100:.1f}% {centering[1] * 100:.1f}%"


def _prepare_sprite_asset(
    path: Path,
    height: int,
    temp_dir: Path,
    counter: int,
) -> tuple[str, int, int]:
    """Alpha-trim portrait PNG cleanly and write temp PNG for file:/// CSS rendering."""
    with Image.open(path) as orig:
        rgba = orig.convert("RGBA")
    alpha = rgba.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None:
        raise ValueError(f"立绘完全透明：{path.name}")
    trimmed = rgba.crop(bbox)
    scaled_w = max(1, round(trimmed.width * height / trimmed.height))
    out_path = temp_dir / f"sprite_{counter:03d}.png"
    trimmed.save(out_path, "PNG")
    return out_path.as_uri(), scaled_w, height


def _sprite_layers_html(
    sprites_spec: list[dict[str, Any]],
    *,
    speaker: str = "旁白",
    portraits: dict[str, Path],
    style: dict[str, Any],
    temp_dir: Path,
    counter_start: int = 1,
    feather: bool = True,
) -> tuple[str, int]:
    parts: list[str] = []
    counter = counter_start
    for sp in sprites_spec:
        name = sp["name"]
        portrait_path = portraits[name]
        speaking = sp.get("speaking", speaker == name)
        height = int(
            sp.get(
                "height",
                style["speaker_height"] if speaking else style["other_height"],
            )
        )
        uri, scaled_w, scaled_h = _prepare_sprite_asset(portrait_path, height, temp_dir, counter)
        counter += 1
        x = int(sp.get("x", (W - scaled_w) // 2))
        dy = int(sp.get("y_offset", 0))
        top = H - scaled_h + dy
        dim_filter = (
            f"brightness({max(0.25, 1.0 - float(style.get('dim_factor', 0.55)) * 0.78):.2f}) saturate(0.84)"
            if not speaking
            else "drop-shadow(0 18px 36px rgba(0,0,0,0.34))"
        )
        feather_cls = "sprite-img sprite-feathered" if feather else "sprite-img"
        parts.append(
            f'<img class="{feather_cls}" src="{uri}" alt="{_esc(name)}" '
            f'style="left:{x}px; top:{top}px; width:{scaled_w}px; height:{scaled_h}px; '
            f'filter:{dim_filter};" />'
        )
    return "\n".join(parts), counter


def _base_css(theme: dict[str, Any]) -> str:
    grain = max(0.0, min(0.18, float(theme.get("grain", 0.035))))
    grade = theme.get("grade", "rgba(0,0,0,0)")
    grade_blend = theme.get("grade_blend", "soft-light")
    vignette = max(0.0, min(0.75, float(theme.get("vignette", 0.28))))
    double_frame_css = (
        f"""
        .frame-ornament {{
          position: absolute; inset: 26px;
          border: 1px solid {theme['hairline']};
          pointer-events: none; z-index: 42;
        }}
        .frame-ornament::after {{
          content: ""; position: absolute; inset: 8px;
          border: 1px solid {theme['accent_soft']};
        }}
        """
        if theme.get("double_frame")
        else ""
    )

    return f"""
    {theme.get('font_css', '')}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {W}px; height: {H}px; overflow: hidden;
      background: {theme['bg']};
      color: {theme['ink']};
      font-family: {theme['css_body_font']};
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }}
    .canvas {{
      position: relative; width: {W}px; height: {H}px; overflow: hidden;
      background: {theme['bg']};
    }}
    .bg-cover {{
      position: absolute; inset: 0; width: 100%; height: 100%;
      object-fit: cover; z-index: 1;
    }}
    .bg-blur-fill {{
      position: absolute; inset: -40px; width: calc(100% + 80px); height: calc(100% + 80px);
      object-fit: cover; filter: blur(32px) brightness(0.76) saturate(1.08);
      z-index: 1;
    }}
    .bg-contain {{
      position: absolute; inset: 0; width: 100%; height: 100%;
      object-fit: contain; z-index: 2;
    }}
    .sprite-layer {{
      position: absolute; inset: 0; z-index: 5; pointer-events: none;
    }}
    .sprite-img {{
      position: absolute; display: block; object-fit: fill;
    }}
    .sprite-feathered {{
      -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 62%, rgba(0,0,0,0.68) 80%, rgba(0,0,0,0) 99%);
      mask-image: linear-gradient(to bottom, #000 0%, #000 62%, rgba(0,0,0,0.68) 80%, rgba(0,0,0,0) 99%);
    }}
    .grade-layer {{
      position: absolute; inset: 0; z-index: 30; pointer-events: none;
      background: {grade}; mix-blend-mode: {grade_blend};
    }}
    .vignette-layer {{
      position: absolute; inset: 0; z-index: 31; pointer-events: none;
      background: radial-gradient(ellipse at 50% 45%, rgba(0,0,0,0) 48%, rgba(4,6,10,{vignette:.2f}) 100%);
    }}
    .grain-layer {{
      position: absolute; inset: 0; z-index: 32; pointer-events: none;
      opacity: {grain:.3f}; mix-blend-mode: overlay;
      background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='220' height='220' filter='url(%23n)' opacity='1'/%3E%3C/svg%3E");
    }}
    .scrim-top {{
      position: absolute; left: 0; right: 0; top: 0; height: 420px; z-index: 12;
      background: {theme['scrim_top']}; pointer-events: none;
    }}
    .scrim-bottom {{
      position: absolute; left: 0; right: 0; bottom: 0; height: 540px; z-index: 12;
      background: {theme['scrim_bottom']}; pointer-events: none;
    }}
    .work-tag {{
      position: absolute; top: 44px; left: 56px; z-index: 40;
      display: inline-flex; align-items: center; gap: 12px;
      padding: 10px 20px; border-radius: 999px;
      background: rgba(10, 13, 20, 0.56);
      backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
      border: 1px solid {theme['hairline']};
      font-size: 24px; letter-spacing: 0.06em; color: {theme['ink_muted']};
    }}
    .work-tag-dot {{
      width: 7px; height: 7px; border-radius: 50%; background: {theme['accent']};
    }}
    .context-hook-wrap {{
      position: absolute; top: 52px; left: 56px; right: 56px; z-index: 40;
      display: flex; align-items: center; gap: 16px;
    }}
    .context-hook-pill {{
      display: inline-flex; align-items: center; gap: 16px;
      max-width: 100%; padding: 14px 24px 14px 18px;
      border-radius: {theme['card_radius']};
      background: rgba(12, 15, 22, 0.72);
      backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);
      border: 1px solid {theme['hairline']};
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.28);
    }}
    .context-hook-bar {{
      flex: 0 0 4px; align-self: stretch; min-height: 28px;
      border-radius: 2px; background: {theme['accent']};
    }}
    .context-hook-text {{
      font-size: 31px; line-height: 1.42; font-weight: 500;
      color: #f7f4ee; letter-spacing: 0.03em;
    }}
    {double_frame_css}
    """


def _wrap_html_doc(theme: dict[str, Any], extra_css: str, body_html: str) -> str:
    frame_el = '<div class="frame-ornament"></div>' if theme.get("double_frame") else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
{_base_css(theme)}
{extra_css}
</style>
</head>
<body>
  <div class="canvas">
    {body_html}
    <div class="grade-layer"></div>
    <div class="vignette-layer"></div>
    <div class="grain-layer"></div>
    {frame_el}
  </div>
</body>
</html>"""


def _bg_html(bg_path: Path | None, mode: str = "cover", centering: list[float] | None = None,
             matte: str | None = None, blur_px: int = 0) -> str:
    if bg_path is None:
        return ""
    uri = bg_path.resolve().as_uri()
    pos = _object_position(centering)
    blur_style = f"filter: blur({blur_px}px) scale(1.06);" if blur_px > 0 else ""
    if mode == "cover":
        return f'<img class="bg-cover" src="{uri}" style="object-position:{pos}; {blur_style}" />'
    if mode == "blur":
        return (
            f'<img class="bg-blur-fill" src="{uri}" />'
            f'<img class="bg-contain" src="{uri}" style="{blur_style}" />'
        )
    matte_color = _matte_css(bg_path, matte)
    return (
        f'<div style="position:absolute;inset:0;background:{matte_color};z-index:1;"></div>'
        f'<img class="bg-contain" src="{uri}" style="{blur_style}" />'
    )


def _poster_cover_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    fit: str,
    matte: str | None,
    centering: list[float] | None,
    sprites_html: str,
    title: str,
    subtitle: str,
    kicker: str,
    title_position: str,
) -> str:
    pos = title_position if title_position in {"top", "bottom", "center"} else "bottom"
    extra_css = f"""
    .poster-scrim-bottom {{
      position: absolute; left: 0; right: 0; bottom: 0; height: 700px; z-index: 15;
      background: linear-gradient(0deg, rgba(6,8,12,0.95) 0%, rgba(6,8,12,0.72) 44%, rgba(6,8,12,0.16) 78%, rgba(6,8,12,0) 100%);
    }}
    .poster-scrim-top {{
      position: absolute; left: 0; right: 0; top: 0; height: 640px; z-index: 15;
      background: linear-gradient(180deg, rgba(6,8,12,0.92) 0%, rgba(6,8,12,0.62) 48%, rgba(6,8,12,0) 100%);
    }}
    .poster-scrim-center {{
      position: absolute; inset: 0; z-index: 15;
      background: radial-gradient(circle at 50% 50%, rgba(6,8,12,0.68) 0%, rgba(6,8,12,0.34) 65%, rgba(6,8,12,0.58) 100%);
    }}
    .poster-content {{
      position: absolute; left: 68px; right: 68px; z-index: 40;
      display: flex; flex-direction: column; gap: 22px;
    }}
    .poster-content.pos-bottom {{ bottom: 88px; }}
    .poster-content.pos-top {{ top: 96px; }}
    .poster-content.pos-center {{ top: 50%; transform: translateY(-50%); align-items: center; text-align: center; }}
    .poster-kicker-row {{
      display: inline-flex; align-items: center; gap: 16px;
      font-size: 24px; letter-spacing: 0.20em; text-transform: uppercase;
      color: {theme['accent']}; font-weight: 500;
    }}
    .poster-kicker-line {{
      width: 44px; height: 2px; background: {theme['accent']};
    }}
    .poster-title {{
      font-family: {theme['css_display_font']};
      font-size: {84 if len(title) <= 10 else (72 if len(title) <= 18 else 62)}px;
      font-weight: 700; line-height: 1.20;
      letter-spacing: {theme['title_tracking']};
      color: #faf7f0;
      text-shadow: 0 8px 34px rgba(0,0,0,0.58), 0 2px 6px rgba(0,0,0,0.45);
    }}
    .poster-subtitle {{
      font-size: 34px; line-height: 1.52; font-weight: 400;
      color: rgba(246, 242, 234, 0.88);
      max-width: 880px;
      text-shadow: 0 4px 18px rgba(0,0,0,0.52);
    }}
    .poster-vertical-kicker {{
      position: absolute; top: 82px; right: 60px; z-index: 40;
      writing-mode: vertical-rl; text-orientation: mixed;
      font-family: {theme['css_accent_font']};
      font-size: 26px; letter-spacing: 0.24em;
      color: {theme['accent']}; opacity: 0.90;
      padding: 16px 10px; border-right: 1px solid {theme['hairline']};
    }}
    """
    scrim_cls = f"poster-scrim-{pos}"
    kicker_html = ""
    if kicker:
        if theme.get("vertical_kicker") and pos != "top":
            kicker_html = f'<div class="poster-vertical-kicker">{_esc(kicker)}</div>'
        else:
            kicker_html = (
                f'<div class="poster-kicker-row">'
                f'<span class="poster-kicker-line"></span><span>{_esc(kicker)}</span>'
                f'</div>'
            )
    sub_html = f'<div class="poster-subtitle">{_esc(subtitle)}</div>' if subtitle else ""
    content_kicker = "" if (theme.get("vertical_kicker") and pos != "top") else kicker_html
    floating_kicker = kicker_html if (theme.get("vertical_kicker") and pos != "top") else ""

    body = f"""
    {_bg_html(bg_path, fit, centering, matte)}
    <div class="sprite-layer">{sprites_html}</div>
    <div class="{scrim_cls}"></div>
    {floating_kicker}
    <div class="poster-content pos-{pos}">
      {content_kicker}
      <div class="poster-title">{_esc(title)}</div>
      {sub_html}
    </div>
    """
    return _wrap_html_doc(theme, extra_css, body)


def _dossier_card_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    portrait_uri: str | None,
    title: str,
    kicker: str,
    tags: list[str],
    summary: str,
    work_tag: str,
) -> str:
    light = theme.get("dossier_mode", "light") == "light"
    paper_bg = theme.get("surface_light", "#f4f0e8") if light else theme["bg"]
    ink_main = theme.get("ink_dark", "#181a20") if light else theme["ink"]
    ink_sub = theme.get("ink_dark_muted", "rgba(24,26,32,0.70)") if light else theme["ink_muted"]
    rule_color = "rgba(24,26,32,0.14)" if light else theme["hairline"]
    pill_bg = "rgba(24,26,32,0.06)" if light else "rgba(255,255,255,0.07)"
    card_bg = "rgba(255,255,255,0.72)" if light else "rgba(18,22,34,0.76)"
    extra_css = f"""
    .dossier-bg {{
      position: absolute; inset: 0; z-index: 0; background: {paper_bg};
    }}
    .dossier-bg-art {{
      position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover;
      opacity: {0.14 if light else 0.24}; filter: blur(18px) saturate(0.85); z-index: 1;
    }}
    .dossier-hero-still {{
      position: absolute; top: 120px; left: 56px; right: 56px; height: 840px; z-index: 4;
      overflow: hidden; border-radius: {theme['card_radius']};
      box-shadow: 0 24px 60px rgba(0,0,0,0.34);
    }}
    .dossier-hero-still img {{
      width: 100%; height: 100%; object-fit: cover; object-position: 50% 22%;
      -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 72%, rgba(0,0,0,0) 100%);
      mask-image: linear-gradient(to bottom, #000 0%, #000 72%, rgba(0,0,0,0) 100%);
    }}
    .dossier-portrait-wrap {{
      position: absolute; top: 96px; right: -20px; bottom: 0; width: 720px; z-index: 6;
      display: flex; align-items: flex-end; justify-content: center; pointer-events: none;
    }}
    .dossier-portrait {{
      max-height: 1260px; max-width: 100%; object-fit: contain;
      filter: drop-shadow(0 24px 48px rgba(0,0,0,{0.16 if light else 0.45}));
      -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 68%, rgba(0,0,0,0) 98%);
      mask-image: linear-gradient(to bottom, #000 0%, #000 68%, rgba(0,0,0,0) 98%);
    }}
    .dossier-header {{
      position: absolute; top: 68px; left: 64px; right: 64px; z-index: 38;
      display: flex; justify-content: space-between; align-items: center;
      padding-bottom: 20px; border-bottom: 1px solid {rule_color};
      color: {ink_sub}; font-size: 24px; letter-spacing: 0.14em;
    }}
    .dossier-kicker {{
      color: {theme['accent']}; font-weight: 600;
    }}
    .dossier-panel {{
      position: absolute; left: 56px; right: 56px; bottom: 64px; z-index: 40;
      padding: 44px 48px;
      border-radius: {theme['card_radius']};
      background: {card_bg};
      backdrop-filter: blur(22px) saturate(1.2); -webkit-backdrop-filter: blur(22px) saturate(1.2);
      border: 1px solid {rule_color};
      box-shadow: 0 24px 60px rgba(0,0,0,{0.10 if light else 0.42});
    }}
    .dossier-name {{
      font-family: {theme['css_display_font']};
      font-size: 68px; font-weight: 700; line-height: 1.15;
      letter-spacing: 0.08em; color: {ink_main}; margin-bottom: 20px;
    }}
    .dossier-tags {{
      display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 26px;
    }}
    .dossier-tag {{
      padding: 8px 18px; border-radius: 999px;
      background: {pill_bg}; border: 1px solid {rule_color};
      font-size: 25px; color: {ink_main}; letter-spacing: 0.04em;
    }}
    .dossier-divider {{
      width: 64px; height: 3px; background: {theme['accent']}; margin-bottom: 22px;
    }}
    .dossier-summary {{
      font-size: 32px; line-height: 1.62; color: {ink_main}; font-weight: 400;
    }}
    """
    bg_art = f'<img class="dossier-bg-art" src="{bg_path.resolve().as_uri()}" />' if bg_path else ""
    hero_still = (
        f'<div class="dossier-hero-still"><img src="{bg_path.resolve().as_uri()}" /></div>'
        if (bg_path and not portrait_uri)
        else ""
    )
    portrait_html = (
        f'<div class="dossier-portrait-wrap"><img class="dossier-portrait" src="{portrait_uri}" /></div>'
        if portrait_uri
        else ""
    )
    tags_html = (
        '<div class="dossier-tags">' + "".join(f'<span class="dossier-tag">{_esc(t)}</span>' for t in tags) + "</div>"
        if tags
        else ""
    )
    body = f"""
    <div class="dossier-bg"></div>
    {bg_art}
    {hero_still}
    {portrait_html}
    <div class="dossier-header">
      <span class="dossier-kicker">{_esc(kicker or 'CHARACTER DOSSIER')}</span>
      <span>{_esc(work_tag)}</span>
    </div>
    <div class="dossier-panel">
      <div class="dossier-name">{_esc(title)}</div>
      {tags_html}
      <div class="dossier-divider"></div>
      <div class="dossier-summary">{_esc(summary)}</div>
    </div>
    """
    return _wrap_html_doc(theme, extra_css, body)


def _cinema_scene_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    bg_mode: str,
    bg_blur: int,
    sprites_html: str,
    context_hook: str,
    work_tag: str,
    speaker: str,
    speaker_color: str | None,
    dialogue_text: str,
    classic_vn: bool,
    style: dict[str, Any],
) -> str:
    accent = _rgba_css(speaker_color, theme["accent"]) if speaker_color else theme["accent"]
    top_html = ""
    if context_hook:
        top_html = (
            f'<div class="scrim-top"></div>'
            f'<div class="context-hook-wrap">'
            f'<div class="context-hook-pill"><span class="context-hook-bar"></span>'
            f'<span class="context-hook-text">{_esc(context_hook)}</span></div>'
            f'</div>'
        )
    elif work_tag:
        top_html = f'<div class="work-tag"><span class="work-tag-dot"></span><span>{_esc(work_tag)}</span></div>'

    if classic_vn:
        box_bg = _rgba_css(style.get("box_color", "#0a0e18bc"))
        extra_css = f"""
        .vn-box {{
          position: absolute; left: 40px; right: 40px; bottom: 44px; z-index: 40;
          padding: 40px 44px 36px;
          border-radius: 24px;
          background: {box_bg};
          backdrop-filter: blur(22px) saturate(1.2); -webkit-backdrop-filter: blur(22px) saturate(1.2);
          border: 1px solid rgba(255,255,255,0.16);
          box-shadow: 0 24px 60px rgba(0,0,0,0.48);
        }}
        .vn-speaker {{
          position: absolute; top: -28px; left: 32px;
          padding: 10px 26px; border-radius: 12px;
          background: {accent}; color: #ffffff;
          font-size: {int(style.get('name_size', 36))}px; font-weight: 600;
          letter-spacing: 0.06em; box-shadow: 0 8px 22px rgba(0,0,0,0.32);
        }}
        .vn-text {{
          font-size: {int(style.get('text_size', 38))}px;
          line-height: 1.56; color: #f4f6fa; letter-spacing: 0.02em;
        }}
        """
        speaker_html = f'<div class="vn-speaker">{_esc(speaker)}</div>' if speaker and speaker != "旁白" else ""
        dialogue_html = (
            f'<div class="vn-box">{speaker_html}<div class="vn-text">{_esc(dialogue_text)}</div></div>'
        )
    else:
        extra_css = f"""
        .cinema-sub-wrap {{
          position: absolute; left: 64px; right: 64px; bottom: 68px; z-index: 40;
          display: flex; flex-direction: column; gap: 18px;
        }}
        .cinema-speaker-row {{
          display: inline-flex; align-items: center; gap: 14px;
        }}
        .cinema-speaker-dot {{
          width: 10px; height: 10px; border-radius: 50%; background: {accent};
          box-shadow: 0 0 12px {accent};
        }}
        .cinema-speaker-name {{
          font-size: 32px; font-weight: 600; letter-spacing: 0.12em;
          color: {accent}; text-shadow: 0 2px 10px rgba(0,0,0,0.65);
        }}
        .cinema-speaker-rule {{
          width: 56px; height: 1px; background: rgba(255,255,255,0.28);
        }}
        .cinema-dialogue {{
          font-family: {theme['css_body_font']};
          font-size: {max(36, int(style.get('text_size', 38)))}px;
          line-height: 1.62; font-weight: 500;
          color: #faf7f2; letter-spacing: 0.025em;
          text-shadow: 0 3px 16px rgba(0,0,0,0.78), 0 1px 3px rgba(0,0,0,0.85);
        }}
        """
        speaker_html = (
            f'<div class="cinema-speaker-row">'
            f'<span class="cinema-speaker-dot"></span>'
            f'<span class="cinema-speaker-name">{_esc(speaker)}</span>'
            f'<span class="cinema-speaker-rule"></span>'
            f'</div>'
            if speaker and speaker != "旁白"
            else ""
        )
        dialogue_html = (
            f'<div class="scrim-bottom"></div>'
            f'<div class="cinema-sub-wrap">{speaker_html}'
            f'<div class="cinema-dialogue">{_esc(dialogue_text)}</div></div>'
        )

    body = f"""
    {_bg_html(bg_path, bg_mode, None, None, blur_px=bg_blur)}
    <div class="sprite-layer">{sprites_html}</div>
    {top_html}
    {dialogue_html}
    """
    return _wrap_html_doc(theme, extra_css, body)


def _split_dialogue_html(
    *,
    theme: dict[str, Any],
    panels: list[dict[str, Any]],
    context_hook: str,
    speaker: str,
    speaker_color: str | None,
    dialogue_text: str,
) -> str:
    accent = _rgba_css(speaker_color, theme["accent"]) if speaker_color else theme["accent"]
    p1, p2 = panels[0], panels[1]
    extra_css = f"""
    .split-top {{
      position: absolute; inset: 0; z-index: 2;
      clip-path: polygon(0 0, 100% 0, 100% 47%, 0 56%);
      overflow: hidden; background: {theme['bg']};
    }}
    .split-bottom {{
      position: absolute; inset: 0; z-index: 2;
      clip-path: polygon(0 56%, 100% 47%, 100% 100%, 0 100%);
      overflow: hidden; background: {theme['bg']};
    }}
    .split-panel-bg {{
      position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover;
    }}
    .split-panel-sprite {{
      position: absolute; left: 50%; transform: translateX(-50%);
      max-height: 94%; object-fit: contain;
      filter: drop-shadow(0 16px 32px rgba(0,0,0,0.42));
    }}
    .split-seam {{
      position: absolute; left: -60px; right: -60px; top: 51.45%; height: 3px; z-index: 25;
      background: linear-gradient(90deg, transparent 0%, {theme['accent']} 20%, #fff 50%, {theme['accent']} 80%, transparent 100%);
      transform: rotate(-6.84deg);
      box-shadow: 0 0 18px rgba(0,0,0,0.65);
    }}
    .split-label {{
      position: absolute; z-index: 28; padding: 6px 16px; border-radius: 6px;
      background: rgba(10,13,20,0.72); border: 1px solid {theme['hairline']};
      font-size: 23px; letter-spacing: 0.08em; color: {theme['ink_muted']};
    }}
    .split-sub-wrap {{
      position: absolute; left: 64px; right: 64px; bottom: 64px; z-index: 40;
      display: flex; flex-direction: column; gap: 14px;
    }}
    .split-speaker {{
      display: inline-flex; align-items: center; gap: 12px;
      font-size: 31px; font-weight: 600; color: {accent}; letter-spacing: 0.1em;
    }}
    .split-text {{
      font-size: 39px; line-height: 1.58; font-weight: 500; color: #faf7f2;
      text-shadow: 0 3px 16px rgba(0,0,0,0.85);
    }}
    """

    def panel_inner(panel: dict[str, Any], top_half: bool) -> str:
        bg_uri = panel["bg_uri"]
        pos = _object_position(panel.get("centering"))
        sp_uri = panel.get("sprite_uri")
        sp_pos = "bottom: 43%;" if top_half else "bottom: 0;"
        sp_html = f'<img class="split-panel-sprite" src="{sp_uri}" style="{sp_pos}" />' if sp_uri else ""
        lbl = panel.get("label", "")
        lbl_pos = "top: 152px; left: 56px;" if top_half else "top: 56%; right: 56px;"
        lbl_html = f'<div class="split-label" style="{lbl_pos}">{_esc(lbl)}</div>' if lbl else ""
        return f'<img class="split-panel-bg" src="{bg_uri}" style="object-position:{pos};" />{sp_html}{lbl_html}'

    hook_html = (
        f'<div class="scrim-top"></div><div class="context-hook-wrap">'
        f'<div class="context-hook-pill"><span class="context-hook-bar"></span>'
        f'<span class="context-hook-text">{_esc(context_hook)}</span></div></div>'
        if context_hook
        else ""
    )
    sp_line = (
        f'<div class="split-speaker"><span class="work-tag-dot" style="background:{accent};"></span>'
        f'<span>{_esc(speaker)}</span></div>'
        if speaker and speaker != "旁白"
        else ""
    )
    sub_html = (
        f'<div class="scrim-bottom"></div>'
        f'<div class="split-sub-wrap">{sp_line}<div class="split-text">{_esc(dialogue_text)}</div></div>'
        if dialogue_text
        else ""
    )

    body = f"""
    <div class="split-top">{panel_inner(p1, True)}</div>
    <div class="split-bottom">{panel_inner(p2, False)}</div>
    <div class="split-seam"></div>
    {hook_html}
    {sub_html}
    """
    return _wrap_html_doc(theme, extra_css, body)


def _editorial_still_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    fit: str,
    matte: str | None,
    centering: list[float] | None,
    frame: str,
    context_hook: str,
    title: str,
    subtitle: str,
    kicker: str,
    text: str,
    speaker: str,
    work_tag: str,
) -> str:
    frame_style = frame if frame in {"full", "polaroid", "letterbox", "magazine_inset"} else "full"
    uri = bg_path.resolve().as_uri() if bg_path else ""
    pos = _object_position(centering)

    if frame_style == "polaroid":
        extra_css = f"""
        .pol-bg {{
          position: absolute; inset: -40px; width: calc(100% + 80px); height: calc(100% + 80px);
          object-fit: cover; filter: blur(38px) brightness(0.55) saturate(0.9); z-index: 1;
        }}
        .pol-card {{
          position: absolute; left: 82px; right: 82px; top: 170px; bottom: 130px; z-index: 20;
          background: #f9f6ef; padding: 34px 34px 44px;
          border-radius: 6px;
          box-shadow: 0 36px 80px rgba(0,0,0,0.48), 0 4px 12px rgba(0,0,0,0.20);
          display: flex; flex-direction: column; justify-content: space-between;
        }}
        .pol-photo-wrap {{
          width: 100%; height: 830px; overflow: hidden; background: #181a20;
        }}
        .pol-photo {{
          width: 100%; height: 100%; object-fit: cover; object-position: {pos};
        }}
        .pol-meta {{
          padding-top: 28px; color: #24211e; display: flex; flex-direction: column; gap: 12px;
        }}
        .pol-title {{
          font-family: {theme['css_display_font']};
          font-size: 46px; font-weight: 700; letter-spacing: 0.04em; color: #1c1917;
        }}
        .pol-caption {{
          font-size: 30px; line-height: 1.5; color: rgba(28, 25, 23, 0.78);
        }}
        """
        caption = subtitle or text or ""
        head = title or kicker or work_tag
        hook_html = (
            f'<div class="context-hook-wrap"><div class="context-hook-pill">'
            f'<span class="context-hook-bar"></span>'
            f'<span class="context-hook-text">{_esc(context_hook)}</span></div></div>'
            if context_hook
            else ""
        )
        body = f"""
        <img class="pol-bg" src="{uri}" />
        {hook_html}
        <div class="pol-card">
          <div class="pol-photo-wrap"><img class="pol-photo" src="{uri}" /></div>
          <div class="pol-meta">
            <div class="pol-title">{_esc(head)}</div>
            {f'<div class="pol-caption">{_esc(caption)}</div>' if caption else ''}
          </div>
        </div>
        """
        return _wrap_html_doc(theme, extra_css, body)

    if frame_style == "letterbox":
        extra_css = f"""
        .lb-backdrop {{ position: absolute; inset: 0; background: #07090d; z-index: 1; }}
        .lb-stage {{
          position: absolute; left: 0; right: 0; top: 340px; height: 610px; z-index: 5;
          overflow: hidden; border-top: 1px solid rgba(255,255,255,0.12);
          border-bottom: 1px solid rgba(255,255,255,0.12);
        }}
        .lb-img {{ width: 100%; height: 100%; object-fit: cover; object-position: {pos}; }}
        .lb-top {{
          position: absolute; top: 96px; left: 68px; right: 68px; z-index: 40;
          display: flex; flex-direction: column; gap: 14px;
        }}
        .lb-kicker {{
          font-size: 24px; letter-spacing: 0.18em; color: {theme['accent']};
        }}
        .lb-hook {{
          font-size: 34px; line-height: 1.48; color: #f5f2eb; font-weight: 500;
        }}
        .lb-bottom {{
          position: absolute; left: 68px; right: 68px; bottom: 112px; z-index: 40;
          text-align: center; display: flex; flex-direction: column; gap: 14px; align-items: center;
        }}
        .lb-speaker {{
          font-size: 27px; letter-spacing: 0.14em; color: {theme['accent']};
        }}
        .lb-sub {{
          font-family: {theme['css_display_font']};
          font-size: 40px; line-height: 1.56; color: #faf7f0; letter-spacing: 0.04em;
        }}
        """
        line = text or subtitle or title
        sp_html = f'<div class="lb-speaker">— {_esc(speaker)} —</div>' if speaker and speaker != "旁白" else ""
        body = f"""
        <div class="lb-backdrop"></div>
        <div class="lb-stage"><img class="lb-img" src="{uri}" /></div>
        <div class="lb-top">
          <div class="lb-kicker">{_esc(kicker or work_tag)}</div>
          {f'<div class="lb-hook">{_esc(context_hook)}</div>' if context_hook else ''}
        </div>
        <div class="lb-bottom">
          {sp_html}
          {f'<div class="lb-sub">{_esc(line)}</div>' if line else ''}
        </div>
        """
        return _wrap_html_doc(theme, extra_css, body)

    if frame_style == "magazine_inset":
        paper = theme.get("surface_light", "#f4f0e8")
        ink_d = theme.get("ink_dark", "#181a20")
        extra_css = f"""
        .mag-paper {{ position: absolute; inset: 0; background: {paper}; z-index: 1; }}
        .mag-top {{
          position: absolute; top: 64px; left: 64px; right: 64px; z-index: 38;
          display: flex; justify-content: space-between; align-items: baseline;
          padding-bottom: 18px; border-bottom: 1px solid rgba(24,26,32,0.16);
          color: rgba(24,26,32,0.65); font-size: 24px; letter-spacing: 0.12em;
        }}
        .mag-img-box {{
          position: absolute; top: 152px; left: 64px; right: 64px; height: 860px; z-index: 6;
          overflow: hidden; border-radius: 4px; background: #14161b;
          box-shadow: 0 24px 54px rgba(0,0,0,0.16);
        }}
        .mag-img {{ width: 100%; height: 100%; object-fit: cover; object-position: {pos}; }}
        .mag-copy {{
          position: absolute; left: 64px; right: 64px; bottom: 70px; z-index: 40;
          display: flex; flex-direction: column; gap: 16px; color: {ink_d};
        }}
        .mag-title {{
          font-family: {theme['css_display_font']};
          font-size: 54px; font-weight: 700; line-height: 1.24; letter-spacing: 0.05em; color: {ink_d};
        }}
        .mag-sub {{
          font-size: 31px; line-height: 1.56; color: rgba(24,26,32,0.78);
        }}
        """
        head = title or context_hook
        sub = subtitle or text
        body = f"""
        <div class="mag-paper"></div>
        <div class="mag-top">
          <span style="color:{theme['accent']}; font-weight:600;">{_esc(kicker or 'SCENE ARCHIVE')}</span>
          <span>{_esc(work_tag)}</span>
        </div>
        <div class="mag-img-box"><img class="mag-img" src="{uri}" /></div>
        <div class="mag-copy">
          {f'<div class="mag-title">{_esc(head)}</div>' if head else ''}
          {f'<div class="mag-sub">{_esc(sub)}</div>' if sub else ''}
        </div>
        """
        return _wrap_html_doc(theme, extra_css, body)

    # Full-bleed editorial still
    extra_css = f"""
    .still-copy {{
      position: absolute; left: 64px; right: 64px; bottom: 72px; z-index: 40;
      display: flex; flex-direction: column; gap: 14px;
    }}
    .still-title {{
      font-family: {theme['css_display_font']};
      font-size: 58px; font-weight: 700; line-height: 1.25; color: #faf7f0;
      text-shadow: 0 6px 26px rgba(0,0,0,0.65);
    }}
    .still-sub {{
      font-size: 32px; line-height: 1.54; color: rgba(248,244,236,0.90);
      text-shadow: 0 3px 14px rgba(0,0,0,0.72);
    }}
    """
    hook_html = (
        f'<div class="scrim-top"></div><div class="context-hook-wrap">'
        f'<div class="context-hook-pill"><span class="context-hook-bar"></span>'
        f'<span class="context-hook-text">{_esc(context_hook)}</span></div></div>'
        if context_hook
        else ""
    )
    bottom_copy = ""
    if title or subtitle or text:
        bottom_copy = (
            f'<div class="scrim-bottom"></div><div class="still-copy">'
            + (f'<div class="still-title">{_esc(title)}</div>' if title else "")
            + (f'<div class="still-sub">{_esc(subtitle or text)}</div>' if (subtitle or text) else "")
            + "</div>"
        )
    body = f"""
    {_bg_html(bg_path, fit, centering, matte)}
    {hook_html}
    {bottom_copy}
    """
    return _wrap_html_doc(theme, extra_css, body)


def _choice_ending_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    centering: list[float] | None,
    kicker: str,
    prompt: str,
    choices: list[str | dict[str, str]],
    footer: str,
) -> str:
    extra_css = f"""
    .choice-veil {{
      position: absolute; inset: 0; z-index: 12;
      background: radial-gradient(circle at 50% 42%, rgba(8,10,16,0.52) 0%, rgba(8,10,16,0.82) 100%);
    }}
    .choice-stage {{
      position: absolute; inset: 0; z-index: 40;
      padding: 120px 68px 92px;
      display: flex; flex-direction: column; justify-content: space-between; align-items: center;
      text-align: center;
    }}
    .choice-top {{
      display: flex; flex-direction: column; align-items: center; gap: 20px;
    }}
    .choice-kicker {{
      font-size: 24px; letter-spacing: 0.22em; color: {theme['accent']};
      padding: 8px 22px; border: 1px solid {theme['hairline']}; border-radius: 999px;
      background: rgba(12,15,24,0.48);
    }}
    .choice-prompt {{
      font-family: {theme['css_display_font']};
      font-size: 56px; font-weight: 700; line-height: 1.32;
      letter-spacing: 0.06em; color: #faf7f0; max-width: 880px;
      text-shadow: 0 6px 28px rgba(0,0,0,0.65);
    }}
    .choice-list {{
      width: 100%; display: flex; flex-direction: column; gap: 26px;
    }}
    .choice-card {{
      display: flex; align-items: center; gap: 24px;
      width: 100%; padding: 34px 38px; text-align: left;
      border-radius: {theme['card_radius']};
      background: rgba(16, 20, 30, 0.72);
      backdrop-filter: blur(22px) saturate(1.25); -webkit-backdrop-filter: blur(22px) saturate(1.25);
      border: 1px solid rgba(255,255,255,0.22);
      box-shadow: 0 18px 46px rgba(0,0,0,0.42), inset 0 1px 0 rgba(255,255,255,0.14);
    }}
    .choice-badge {{
      flex: 0 0 54px; height: 54px; border-radius: 50%;
      display: flex; align-items: center; justify-content: center;
      background: {theme['accent']}; color: #14161c;
      font-size: 28px; font-weight: 700; letter-spacing: 0;
    }}
    .choice-text {{
      font-size: 35px; line-height: 1.44; color: #faf7f2; font-weight: 500;
    }}
    .choice-footer {{
      font-size: 26px; letter-spacing: 0.12em; color: {theme['ink_muted']};
      padding-top: 18px; border-top: 1px solid {theme['hairline']};
    }}
    """
    cards_html: list[str] = []
    letters = "ABCDEFGH"
    for idx, ch in enumerate(choices):
        if isinstance(ch, dict):
            badge = ch.get("label") or letters[idx % len(letters)]
            label_text = ch.get("text", "")
        else:
            badge = letters[idx % len(letters)]
            label_text = str(ch)
        cards_html.append(
            f'<div class="choice-card"><div class="choice-badge">{_esc(badge)}</div>'
            f'<div class="choice-text">{_esc(label_text)}</div></div>'
        )
    footer_html = f'<div class="choice-footer">{_esc(footer)}</div>' if footer else "<div></div>"
    body = f"""
    {_bg_html(bg_path, 'cover', centering, None, blur_px=12)}
    <div class="choice-veil"></div>
    <div class="choice-stage">
      <div class="choice-top">
        <div class="choice-kicker">{_esc(kicker or 'YOUR CHOICE')}</div>
        <div class="choice-prompt">{_esc(prompt)}</div>
      </div>
      <div class="choice-list">{''.join(cards_html)}</div>
      {footer_html}
    </div>
    """
    return _wrap_html_doc(theme, extra_css, body)


def _bad_end_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    fit: str,
    matte: str | None,
    centering: list[float] | None,
    sprites_html: str,
    rewind_label: str,
    context_hook: str,
    selected_choice: str,
    stamp_badge: str,
    stamp_title: str,
    stamp_position: str,
    speaker: str,
    speaker_color: str | None,
    dialogue_text: str,
) -> str:
    pos = stamp_position if stamp_position in {"bottom", "center", "top_right"} else "bottom"
    accent = _rgba_css(speaker_color, theme["accent"]) if speaker_color else theme["accent"]
    stamp_pos_css = {
        "bottom": "left: 64px; right: 64px; bottom: 268px; display: flex; justify-content: flex-start;",
        "center": "left: 64px; right: 64px; top: 44%; transform: translateY(-50%); display: flex; justify-content: center;",
        "top_right": "top: 170px; right: 56px; display: flex; justify-content: flex-end;",
    }[pos]
    extra_css = f"""
    .be-crimson-wash {{
      position: absolute; inset: 0; z-index: 10; pointer-events: none;
      background: radial-gradient(circle at 50% 44%, rgba(92, 10, 18, 0.08) 28%, rgba(74, 6, 14, 0.42) 100%);
    }}
    .be-top-stack {{
      position: absolute; top: 52px; left: 56px; right: 56px; z-index: 40;
      display: flex; flex-direction: column; gap: 16px; align-items: flex-start;
    }}
    .be-rewind-pill {{
      display: inline-flex; align-items: center; gap: 12px;
      padding: 10px 22px; border-radius: 999px;
      background: rgba(18, 12, 16, 0.80);
      border: 1px solid rgba(255, 168, 168, 0.38);
      color: #ffd6d6; font-size: 27px; font-weight: 600; letter-spacing: 0.08em;
      box-shadow: 0 10px 28px rgba(0,0,0,0.42);
    }}
    .be-choice-chip {{
      display: inline-flex; align-items: center; gap: 10px;
      padding: 9px 18px; border-radius: 8px;
      background: rgba(10, 14, 22, 0.72);
      border: 1px solid {theme['hairline']};
      font-size: 25px; color: {theme['ink_muted']};
    }}
    .be-stamp-anchor {{
      position: absolute; z-index: 42; pointer-events: none;
      {stamp_pos_css}
    }}
    .be-stamp {{
      display: inline-flex; flex-direction: column; gap: 6px;
      padding: 18px 34px;
      border: 4px solid #e14b4b;
      border-radius: 10px;
      background: rgba(20, 6, 10, 0.84);
      box-shadow: 0 18px 46px rgba(0, 0, 0, 0.56), inset 0 0 0 2px rgba(255, 198, 198, 0.24);
      transform: rotate(-6.2deg);
    }}
    .be-stamp-badge {{
      font-size: 22px; font-weight: 700; letter-spacing: 0.22em;
      color: #ff9c9c; text-transform: uppercase;
    }}
    .be-stamp-title {{
      font-family: {theme['css_display_font']};
      font-size: 48px; font-weight: 700; line-height: 1.22;
      color: #fff3f0; letter-spacing: 0.06em;
      text-shadow: 0 4px 16px rgba(0,0,0,0.62);
    }}
    .be-sub-wrap {{
      position: absolute; left: 64px; right: 64px; bottom: 64px; z-index: 40;
      display: flex; flex-direction: column; gap: 14px;
    }}
    .be-speaker {{
      display: inline-flex; align-items: center; gap: 12px;
      font-size: 31px; font-weight: 600; color: {accent}; letter-spacing: 0.1em;
    }}
    .be-dialogue {{
      font-size: 38px; line-height: 1.60; font-weight: 500; color: #faf7f2;
      text-shadow: 0 3px 16px rgba(0,0,0,0.84);
    }}
    """
    top_items: list[str] = []
    if rewind_label:
        top_items.append(f'<div class="be-rewind-pill"><span>⏪</span><span>{_esc(rewind_label)}</span></div>')
    if context_hook:
        top_items.append(
            f'<div class="context-hook-pill"><span class="context-hook-bar"></span>'
            f'<span class="context-hook-text">{_esc(context_hook)}</span></div>'
        )
    if selected_choice:
        top_items.append(f'<div class="be-choice-chip">已选：{_esc(selected_choice)}</div>')
    top_html = f'<div class="scrim-top"></div><div class="be-top-stack">{"".join(top_items)}</div>' if top_items else ""

    stamp_html = (
        f'<div class="be-stamp-anchor"><div class="be-stamp">'
        f'<div class="be-stamp-badge">{_esc(stamp_badge or "BAD END")}</div>'
        f'<div class="be-stamp-title">{_esc(stamp_title)}</div>'
        f'</div></div>'
    )
    sub_html = ""
    if dialogue_text:
        sp_html = (
            f'<div class="be-speaker"><span class="work-tag-dot" style="background:{accent};"></span>'
            f'<span>{_esc(speaker)}</span></div>'
            if speaker and speaker != "旁白"
            else ""
        )
        sub_html = (
            f'<div class="scrim-bottom"></div>'
            f'<div class="be-sub-wrap">{sp_html}<div class="be-dialogue">{_esc(dialogue_text)}</div></div>'
        )
    body = f"""
    {_bg_html(bg_path, fit, centering, matte)}
    <div class="sprite-layer">{sprites_html}</div>
    <div class="be-crimson-wash"></div>
    {top_html}
    {stamp_html}
    {sub_html}
    """
    return _wrap_html_doc(theme, extra_css, body)


def _rewrite_demo_html(
    *,
    theme: dict[str, Any],
    bg_path: Path | None,
    fit: str,
    matte: str | None,
    centering: list[float] | None,
    sprites_html: str,
    context_hook: str,
    brand_label: str,
    status_label: str,
    rewrite_prompt: str,
    speaker: str,
    speaker_color: str | None,
    dialogue_text: str,
    teaser_note: str,
) -> str:
    accent = _rgba_css(speaker_color, theme["accent"]) if speaker_color else theme["accent"]
    extra_css = f"""
    .rw-veil {{
      position: absolute; inset: 0; z-index: 11; pointer-events: none;
      background: linear-gradient(180deg, rgba(8,10,16,0.34) 0%, rgba(8,10,16,0.22) 40%, rgba(8,10,16,0.88) 100%);
    }}
    .rw-card {{
      position: absolute; left: 56px; right: 56px; bottom: 300px; z-index: 40;
      padding: 28px 34px 32px;
      border-radius: {theme['card_radius']};
      background: rgba(14, 18, 28, 0.80);
      backdrop-filter: blur(22px) saturate(1.25); -webkit-backdrop-filter: blur(22px) saturate(1.25);
      border: 1px solid rgba(255, 255, 255, 0.24);
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.56), inset 0 1px 0 rgba(255, 255, 255, 0.14);
      display: flex; flex-direction: column; gap: 18px;
    }}
    .rw-header {{
      display: flex; justify-content: space-between; align-items: center; gap: 16px;
    }}
    .rw-brand {{
      display: inline-flex; align-items: center; gap: 10px;
      padding: 7px 16px; border-radius: 999px;
      background: {theme['accent_soft']}; border: 1px solid {theme['hairline']};
      color: {theme['accent']}; font-size: 24px; font-weight: 700; letter-spacing: 0.08em;
    }}
    .rw-status {{
      display: inline-flex; align-items: center; gap: 10px;
      font-size: 24px; color: {theme['ink_muted']}; letter-spacing: 0.04em;
    }}
    .rw-status-dot {{
      width: 10px; height: 10px; border-radius: 50%; background: #5eead4;
      box-shadow: 0 0 12px #5eead4;
    }}
    .rw-input-box {{
      padding: 22px 24px; border-radius: 12px;
      background: rgba(8, 10, 16, 0.72);
      border: 1px solid {theme['accent']};
      display: flex; align-items: center; gap: 12px;
    }}
    .rw-prompt {{
      font-size: 34px; line-height: 1.48; font-weight: 500; color: #ffffff;
      flex: 1;
    }}
    .rw-cursor {{
      width: 4px; height: 38px; border-radius: 2px; background: {theme['accent']}; flex: 0 0 4px;
    }}
    .rw-teaser-wrap {{
      position: absolute; left: 64px; right: 64px; bottom: 64px; z-index: 40;
      display: flex; flex-direction: column; gap: 12px;
    }}
    .rw-speaker {{
      display: inline-flex; align-items: center; gap: 12px;
      font-size: 30px; font-weight: 600; color: {accent}; letter-spacing: 0.1em;
    }}
    .rw-dialogue {{
      font-size: 36px; line-height: 1.56; color: #faf7f2; font-weight: 500;
      text-shadow: 0 3px 16px rgba(0,0,0,0.85);
    }}
    .rw-note {{
      font-size: 24px; color: {theme['accent']}; letter-spacing: 0.08em;
    }}
    """
    hook_html = (
        f'<div class="scrim-top"></div><div class="context-hook-wrap">'
        f'<div class="context-hook-pill"><span class="context-hook-bar"></span>'
        f'<span class="context-hook-text">{_esc(context_hook)}</span></div></div>'
        if context_hook
        else ""
    )
    teaser_parts: list[str] = []
    if dialogue_text:
        if speaker and speaker != "旁白":
            teaser_parts.append(
                f'<div class="rw-speaker"><span class="work-tag-dot" style="background:{accent};"></span>'
                f'<span>{_esc(speaker)}</span></div>'
            )
        teaser_parts.append(f'<div class="rw-dialogue">{_esc(dialogue_text)}</div>')
    if teaser_note:
        teaser_parts.append(f'<div class="rw-note">{_esc(teaser_note)}</div>')
    teaser_html = f'<div class="rw-teaser-wrap">{"".join(teaser_parts)}</div>' if teaser_parts else ""

    body = f"""
    {_bg_html(bg_path, fit, centering, matte)}
    <div class="sprite-layer">{sprites_html}</div>
    <div class="rw-veil"></div>
    {hook_html}
    <div class="rw-card">
      <div class="rw-header">
        <div class="rw-brand">{_esc(brand_label or 'if_line · 实时改写')}</div>
        <div class="rw-status"><span class="rw-status-dot"></span><span>{_esc(status_label or 'AI 实时改写中…')}</span></div>
      </div>
      <div class="rw-input-box">
        <div class="rw-prompt">{_esc(rewrite_prompt)}</div>
        <div class="rw-cursor"></div>
      </div>
    </div>
    {teaser_html}
    """
    return _wrap_html_doc(theme, extra_css, body)


class HtmlRenderer:
    """Reusable Chromium HTML->PNG renderer for a full carousel batch."""

    def __init__(self) -> None:
        self._pw_cm = None
        self._browser = None
        self._page = None
        self._temp_dir_obj: tempfile.TemporaryDirectory[str] | None = None
        self._counter = 0

    def __enter__(self) -> "HtmlRenderer":
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError("未安装 playwright，请安装 playwright 并配置 Chromium") from exc
        self._temp_dir_obj = tempfile.TemporaryDirectory(prefix="xhs_html_")
        self._pw_cm = sync_playwright()
        self._pw = self._pw_cm.__enter__()
        self._browser = self._pw.chromium.launch()
        self._page = self._browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._page is not None:
            self._page.close()
        if self._browser is not None:
            self._browser.close()
        if self._pw_cm is not None:
            self._pw_cm.__exit__(exc_type, exc, tb)
        if self._temp_dir_obj is not None:
            self._temp_dir_obj.cleanup()

    @property
    def temp_dir(self) -> Path:
        assert self._temp_dir_obj is not None
        return Path(self._temp_dir_obj.name)

    def render_html(self, html_doc: str) -> Image.Image:
        assert self._page is not None
        self._counter += 1
        html_file = self.temp_dir / f"slide_{self._counter:03d}.html"
        html_file.write_text(html_doc, encoding="utf-8")
        self._page.goto(html_file.as_uri(), wait_until="load")
        self._page.evaluate("() => document.fonts.ready")
        png_bytes = self._page.screenshot(type="png")
        with Image.open(io.BytesIO(png_bytes)) as im:
            return im.convert("RGB")


def estimate_wrap_lines(text: str, font_path: str, font_size: int, max_width: int = 948) -> list[tuple[str, int, int]]:
    """Deterministic line wrap using Pillow metrics so pagination preserves every character."""
    font = ImageFont.truetype(font_path, font_size)
    lines: list[tuple[str, int, int]] = []
    current, start = "", 0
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


def _resolve_local(base: Path, raw: str, label: str) -> Path:
    p = Path(raw).expanduser()
    resolved = (p if p.is_absolute() else base / p).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"{label} 文件不存在：{resolved}")
    return resolved


def _choice_printed_lines(choices: list[Any]) -> list[str]:
    letters = "ABCDEFGH"
    out: list[str] = []
    for idx, ch in enumerate(choices):
        if isinstance(ch, dict):
            lbl = ch.get("label") or letters[idx % len(letters)]
            txt = ch.get("text", "")
        else:
            lbl = letters[idx % len(letters)]
            txt = str(ch)
        if txt:
            out.append(f"{lbl}. {txt}")
    return out


def build_item_specs(
    item: dict[str, Any],
    *,
    config: dict[str, Any],
    base: Path,
    style: dict[str, Any],
    font_path: str,
    input_index: int,
    temp_dir: Path,
    sprite_counter_start: int = 1,
    warnings: list[str] | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """Build [(html_doc, meta), ...] for a scene, image, or card item without side effects."""
    kind = item["kind"]
    portraits_cfg = config.get("portraits", {})
    portraits = {
        name: _resolve_local(base, rel, f"portraits.{name}")
        for name, rel in portraits_cfg.items()
    }
    theme_spec = item.get("theme", config.get("theme"))
    theme = resolve_theme(
        theme_spec,
        base=base,
        custom_font=config.get("font"),
        grain_override=item.get("grain"),
        grade_override=item.get("grade"),
    )
    show_tag = item.get("show_tag", True)
    work_tag = (
        " ".join(filter(None, [config.get("work_title", ""), config.get("chapter_tag", "")]))
        if show_tag
        else ""
    )
    counter = sprite_counter_start
    specs: list[tuple[str, dict[str, Any]]] = []

    if kind == "scene":
        text = item["text"]
        speaker = item.get("speaker", "旁白")
        layout = item.get("layout", "cinema_scene")
        if layout not in SCENE_LAYOUTS:
            raise ValueError(f"images[{input_index}].layout 仅支持 cinema_scene / classic_vn")
        context_hook = item.get("context_hook", "")
        bg_raw = item.get("background", config.get("background"))
        if not bg_raw:
            raise ValueError(f"images[{input_index}] 缺 background（可在顶层设置默认背景）")
        bg_path = _resolve_local(base, bg_raw, f"images[{input_index}].background")
        bg_mode = item.get("background_mode", "cover")
        if bg_mode not in {"cover", "blur", "solid"}:
            raise ValueError("background_mode 仅支持 cover / blur / solid")

        sprites_spec = item.get("sprites", [])
        inputs = [str(bg_path)]
        for sp in sprites_spec:
            name = sp["name"]
            if name not in portraits:
                raise ValueError(f"portraits 中缺少角色：{name}")
            p_path = portraits[name]
            if warnings is not None:
                with Image.open(p_path) as orig:
                    alpha = orig.convert("RGBA").getchannel("A")
                    if alpha.getextrema()[0] == 255:
                        warnings.append(f"立绘「{name}」没有透明像素，请确认使用了原始透明 PNG。")
            inputs.append(str(p_path))

        sprites_html, counter = _sprite_layers_html(
            sprites_spec,
            speaker=speaker,
            portraits=portraits,
            style=style,
            temp_dir=temp_dir,
            counter_start=counter,
            feather=True,
        )

        lines = estimate_wrap_lines(text, font_path, style["text_size"], W - 128)
        if len(lines) > 3 and config.get("text_overflow", "error") == "error":
            raise ValueError(
                f"images[{input_index}] 台词需 {len(lines)} 行，超过 3 行；"
                "请选更短原句或设置 text_overflow=paginate，禁止静默截断"
            )
        page_groups = [lines[i : i + 3] for i in range(0, len(lines), 3)]
        speaker_color = style.get("name_colors", {}).get(speaker)
        bg_blur = int(item.get("bg_blur", 0))
        for page, group in enumerate(page_groups, 1):
            page_text = text[group[0][1] : group[-1][2]]
            html_doc = _cinema_scene_html(
                theme=theme,
                bg_path=bg_path,
                bg_mode=bg_mode,
                bg_blur=bg_blur,
                sprites_html=sprites_html,
                context_hook=context_hook,
                work_tag=work_tag if not context_hook else "",
                speaker=speaker,
                speaker_color=speaker_color,
                dialogue_text=page_text,
                classic_vn=(layout == "classic_vn"),
                style=style,
            )
            printed = list(
                filter(
                    None,
                    [
                        context_hook,
                        work_tag if not context_hook else "",
                        speaker if speaker != "旁白" else "",
                        page_text,
                    ],
                )
            )
            specs.append(
                (
                    html_doc,
                    {
                        "kind": "composite",
                        "renderer": "html",
                        "layout": layout,
                        "input_index": input_index,
                        "speaker": speaker,
                        "text": page_text,
                        "source_text": text,
                        "printed_text": printed,
                        "art_text": item.get("art_text"),
                        "page": page,
                        "pages": len(page_groups),
                        "inputs": inputs,
                        "source": item.get("source", {}),
                    },
                )
            )
        return specs, counter

    if kind == "image":
        layout = item.get("layout", "editorial_still")
        if layout not in IMAGE_LAYOUTS:
            raise ValueError(f"images[{input_index}].layout 仅支持 poster_cover / editorial_still")
        path = _resolve_local(base, item["path"], f"images[{input_index}].path")
        fit = item.get("fit", "blur")
        centering = item.get("centering")
        matte = item.get("matte")
        title = item.get("title", "")
        subtitle = item.get("subtitle", "")
        kicker = item.get("kicker", "")
        context_hook = item.get("context_hook", "")
        title_pos = item.get("title_position", "bottom")
        frame = item.get("frame", "full")
        if layout == "poster_cover":
            html_doc = _poster_cover_html(
                theme=theme,
                bg_path=path,
                fit=fit,
                matte=matte,
                centering=centering,
                sprites_html="",
                title=title or config.get("work_title", ""),
                subtitle=subtitle,
                kicker=kicker,
                title_position=title_pos,
            )
            printed = list(filter(None, [kicker, title or config.get("work_title", ""), subtitle]))
        else:
            html_doc = _editorial_still_html(
                theme=theme,
                bg_path=path,
                fit=fit,
                matte=matte,
                centering=centering,
                frame=frame,
                context_hook=context_hook,
                title=title,
                subtitle=subtitle,
                kicker=kicker,
                text="",
                speaker="",
                work_tag=work_tag,
            )
            printed = list(filter(None, [kicker, context_hook, title, subtitle, work_tag if frame in {"polaroid", "letterbox", "magazine_inset"} and not kicker else ""]))
        specs.append(
            (
                html_doc,
                {
                    "kind": "image",
                    "renderer": "html",
                    "layout": layout,
                    "input_index": input_index,
                    "fit": fit,
                    "inputs": [str(path)],
                    "source": item.get("source", {}),
                    "printed_text": printed,
                    "art_text": item.get("art_text"),
                },
            )
        )
        return specs, counter

    if kind == "card":
        layout = item.get("layout")
        if layout not in CARD_LAYOUTS:
            raise ValueError(
                f"images[{input_index}].layout 必须是 {', '.join(sorted(CARD_LAYOUTS))} 之一"
            )
        inputs: list[str] = []
        raw_bg = item.get("path") or item.get("background") or config.get("background")
        bg_path = _resolve_local(base, raw_bg, f"images[{input_index}]") if raw_bg else None
        if bg_path:
            inputs.append(str(bg_path))

        sprites_spec = item.get("sprites", [])
        for sp in sprites_spec:
            name = sp["name"]
            if name not in portraits:
                raise ValueError(f"portraits 中缺少角色：{name}")
            inputs.append(str(portraits[name]))

        title = item.get("title", "")
        subtitle = item.get("subtitle", "")
        kicker = item.get("kicker", "")
        context_hook = item.get("context_hook", "")
        speaker = item.get("speaker", "旁白")
        text = item.get("text", "")

        if layout == "poster_cover":
            if not title:
                raise ValueError(f"images[{input_index}] poster_cover 必须提供 title")
            sprites_html, counter = _sprite_layers_html(
                sprites_spec,
                speaker=speaker,
                portraits=portraits,
                style=style,
                temp_dir=temp_dir,
                counter_start=counter,
                feather=True,
            )
            html_doc = _poster_cover_html(
                theme=theme,
                bg_path=bg_path,
                fit=item.get("fit", "cover"),
                matte=item.get("matte"),
                centering=item.get("centering"),
                sprites_html=sprites_html,
                title=title,
                subtitle=subtitle,
                kicker=kicker,
                title_position=item.get("title_position", "bottom"),
            )
            printed = list(filter(None, [kicker, title, subtitle]))
        elif layout == "dossier_card":
            if not title:
                raise ValueError(f"images[{input_index}] dossier_card 必须提供 title")
            portrait_uri = None
            if sprites_spec:
                sp = sprites_spec[0]
                p_path = portraits[sp["name"]]
                portrait_uri, _, _ = _prepare_sprite_asset(
                    p_path, int(sp.get("height", 1220)), temp_dir, counter
                )
                counter += 1
            elif bg_path and item.get("fit") == "solid":
                portrait_uri = bg_path.as_uri()
                bg_path = None
            tags = [str(t) for t in item.get("tags", [])]
            summary = item.get("summary", "") or text
            html_doc = _dossier_card_html(
                theme=theme,
                bg_path=bg_path,
                portrait_uri=portrait_uri,
                title=title,
                kicker=kicker,
                tags=tags,
                summary=summary,
                work_tag=work_tag,
            )
            printed = list(filter(None, [kicker or "CHARACTER DOSSIER", work_tag, title, *tags, summary]))
        elif layout == "split_dialogue":
            panels_raw = item.get("panels")
            if not isinstance(panels_raw, list) or len(panels_raw) != 2:
                raise ValueError(f"images[{input_index}] split_dialogue 必须提供恰好 2 个 panels")
            panels_built: list[dict[str, Any]] = []
            panel_labels: list[str] = []
            for idx_p, p in enumerate(panels_raw, 1):
                p_bg_raw = p.get("image") or p.get("background") or raw_bg
                if not p_bg_raw:
                    raise ValueError(f"images[{input_index}].panels[{idx_p}] 缺少背景图")
                p_bg = _resolve_local(base, p_bg_raw, f"images[{input_index}].panels[{idx_p}]")
                inputs.append(str(p_bg))
                sp_uri = None
                if p.get("sprite"):
                    sp_name = p["sprite"]
                    if sp_name not in portraits:
                        raise ValueError(f"portraits 中缺少角色：{sp_name}")
                    sp_path = portraits[sp_name]
                    inputs.append(str(sp_path))
                    sp_uri, _, _ = _prepare_sprite_asset(sp_path, 960, temp_dir, counter)
                    counter += 1
                lbl = p.get("label", "")
                if lbl:
                    panel_labels.append(lbl)
                panels_built.append(
                    {
                        "bg_uri": p_bg.as_uri(),
                        "centering": p.get("centering"),
                        "sprite_uri": sp_uri,
                        "label": lbl,
                    }
                )
            html_doc = _split_dialogue_html(
                theme=theme,
                panels=panels_built,
                context_hook=context_hook,
                speaker=speaker,
                speaker_color=style.get("name_colors", {}).get(speaker),
                dialogue_text=text,
            )
            printed = list(
                filter(
                    None,
                    [context_hook, *panel_labels, speaker if speaker != "旁白" else "", text],
                )
            )
        elif layout == "editorial_still":
            html_doc = _editorial_still_html(
                theme=theme,
                bg_path=bg_path,
                fit=item.get("fit", "cover"),
                matte=item.get("matte"),
                centering=item.get("centering"),
                frame=item.get("frame", "full"),
                context_hook=context_hook,
                title=title,
                subtitle=subtitle,
                kicker=kicker,
                text=text,
                speaker=speaker,
                work_tag=work_tag,
            )
            printed = list(filter(None, [kicker, context_hook, title, subtitle, speaker if speaker != "旁白" else "", text, work_tag]))
        elif layout == "bad_end":
            stamp_title = item.get("stamp_title", "")
            if not stamp_title:
                raise ValueError(f"images[{input_index}] bad_end 必须提供 stamp_title")
            stamp_badge = item.get("stamp_badge", "BAD END")
            rewind_label = item.get("rewind_label", "")
            selected_choice = item.get("selected_choice", "")
            sprites_html, counter = _sprite_layers_html(
                sprites_spec,
                speaker=speaker,
                portraits=portraits,
                style=style,
                temp_dir=temp_dir,
                counter_start=counter,
                feather=True,
            )
            html_doc = _bad_end_html(
                theme=theme,
                bg_path=bg_path,
                fit=item.get("fit", "cover"),
                matte=item.get("matte"),
                centering=item.get("centering"),
                sprites_html=sprites_html,
                rewind_label=rewind_label,
                context_hook=context_hook,
                selected_choice=selected_choice,
                stamp_badge=stamp_badge,
                stamp_title=stamp_title,
                stamp_position=item.get("stamp_position", "bottom"),
                speaker=speaker,
                speaker_color=style.get("name_colors", {}).get(speaker),
                dialogue_text=text,
            )
            printed = list(
                filter(
                    None,
                    [
                        rewind_label,
                        context_hook,
                        selected_choice,
                        stamp_badge,
                        stamp_title,
                        speaker if speaker != "旁白" else "",
                        text,
                    ],
                )
            )
        elif layout == "rewrite_demo":
            rewrite_prompt = item.get("rewrite_prompt", "")
            if not rewrite_prompt:
                raise ValueError(f"images[{input_index}] rewrite_demo 必须提供 rewrite_prompt")
            brand_label = item.get("brand_label", "if_line · 实时改写")
            status_label = item.get("status_label", "AI 实时改写中…")
            teaser_note = item.get("teaser_note", "")
            sprites_html, counter = _sprite_layers_html(
                sprites_spec,
                speaker=speaker,
                portraits=portraits,
                style=style,
                temp_dir=temp_dir,
                counter_start=counter,
                feather=True,
            )
            html_doc = _rewrite_demo_html(
                theme=theme,
                bg_path=bg_path,
                fit=item.get("fit", "cover"),
                matte=item.get("matte"),
                centering=item.get("centering"),
                sprites_html=sprites_html,
                context_hook=context_hook,
                brand_label=brand_label,
                status_label=status_label,
                rewrite_prompt=rewrite_prompt,
                speaker=speaker,
                speaker_color=style.get("name_colors", {}).get(speaker),
                dialogue_text=text,
                teaser_note=teaser_note,
            )
            printed = list(
                filter(
                    None,
                    [
                        context_hook,
                        brand_label,
                        status_label,
                        rewrite_prompt,
                        speaker if speaker != "旁白" else "",
                        text,
                        teaser_note,
                    ],
                )
            )
        else:  # choice_ending
            choices = item.get("choices") or []
            if not isinstance(choices, list) or not choices:
                raise ValueError(f"images[{input_index}] choice_ending 必须提供非空 choices 数组")
            prompt = item.get("prompt", "如果是你，你会怎么选？")
            footer = item.get("footer", config.get("work_title", ""))
            html_doc = _choice_ending_html(
                theme=theme,
                bg_path=bg_path,
                centering=item.get("centering"),
                kicker=kicker,
                prompt=prompt,
                choices=choices,
                footer=footer,
            )
            printed = list(filter(None, [kicker, prompt, *_choice_printed_lines(choices), footer]))

        specs.append(
            (
                html_doc,
                {
                    "kind": "card",
                    "renderer": "html",
                    "layout": layout,
                    "input_index": input_index,
                    "inputs": list(dict.fromkeys(inputs)),
                    "source": item.get("source", {}),
                    "printed_text": printed,
                    "art_text": item.get("art_text"),
                },
            )
        )
        return specs, counter

    raise ValueError(f"未知的 item kind：{kind}")

