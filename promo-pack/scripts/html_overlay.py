#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playwright HTML/CSS transparent RGBA overlay renderer for promo-pack video & covers."""
from __future__ import annotations

import atexit
import functools
import html
import io
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

SERIF_CANDIDATES = (
    "C:/Windows/Fonts/NotoSerifSC-VF.ttf",
    "C:/Windows/Fonts/STZHONGS.TTF",
    "C:/Windows/Fonts/STSONG.TTF",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/System/Library/Fonts/Songti.ttc",
)

SANS_CANDIDATES = (
    "C:/Windows/Fonts/HarmonyOS_Sans_SC_Medium.ttf",
    "C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

THEME_TOKENS: dict[str, dict[str, str]] = {
    "noir_cinema": {"accent": "#d4b88c", "ink": "#f6f2ea", "glass": "rgba(10, 14, 22, 0.72)"},
    "warm_healing": {"accent": "#e49d85", "ink": "#fdfaf4", "glass": "rgba(24, 18, 16, 0.64)"},
    "editorial_magazine": {"accent": "#e07a5f", "ink": "#f5f2eb", "glass": "rgba(16, 18, 22, 0.72)"},
    "ethereal_fantasy": {"accent": "#e2cda0", "ink": "#f5f2eb", "glass": "rgba(14, 18, 34, 0.72)"},
    "cyber_pop": {"accent": "#5eead4", "ink": "#f5f7fa", "glass": "rgba(10, 14, 24, 0.78)"},
}


def _esc(text: str | None) -> str:
    return html.escape(text or "", quote=True).replace("\n", "<br/>")


@functools.lru_cache(maxsize=1)
def _font_css() -> str:
    rules: list[str] = []
    for family, cands in (("PVSerif", SERIF_CANDIDATES), ("PVSans", SANS_CANDIDATES)):
        for raw in cands:
            p = Path(raw)
            if p.is_file():
                fmt = "opentype" if p.suffix.lower() == ".otf" else "truetype"
                wt = "100 900" if "VF" in p.name else "400"
                rules.append(
                    f"@font-face {{ font-family:'{family}'; src:url('{p.resolve().as_uri()}') format('{fmt}'); "
                    f"font-weight:{wt}; font-style:normal; font-display:block; }}"
                )
                break
    return "\n".join(rules)


class _OverlayBrowser:
    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._counter = 0
        self._unavailable = False

    def render(self, html_doc: str, w: int, h: int) -> Image.Image | None:
        if self._unavailable:
            return None
        try:
            if self._browser is None:
                from playwright.sync_api import sync_playwright
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch()
                self._tmp = tempfile.TemporaryDirectory(prefix="pv_overlay_")
            assert self._tmp is not None
            self._counter += 1
            page = self._browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            try:
                html_path = Path(self._tmp.name) / f"ov_{self._counter:04d}.html"
                html_path.write_text(html_doc, encoding="utf-8")
                page.goto(html_path.as_uri(), wait_until="load")
                page.evaluate("() => document.fonts.ready")
                raw = page.screenshot(type="png", omit_background=True)
                with Image.open(io.BytesIO(raw)) as im:
                    return im.convert("RGBA")
            finally:
                page.close()
        except Exception:
            self._unavailable = True
            return None

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
            if self._pw is not None:
                self._pw.stop()
            if self._tmp is not None:
                self._tmp.cleanup()
        except Exception:
            pass
        self._browser = None
        self._pw = None
        self._tmp = None


_BROWSER = _OverlayBrowser()
atexit.register(_BROWSER.close)


def _doc(w: int, h: int, css: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8" /><style>
{_font_css()}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {w}px; height: {h}px; overflow: hidden; background: transparent;
  font-family: 'PVSans', 'HarmonyOS Sans SC', 'Noto Sans CJK SC', 'PingFang SC', sans-serif;
  -webkit-font-smoothing: antialiased;
}}
.stage {{ position: relative; width: {w}px; height: {h}px; background: transparent; }}
{css}
</style></head>
<body><div class="stage">{body}</div></body></html>"""


def render_video_text_layer(
    shot: dict[str, Any],
    cut: dict[str, Any],
    prof: dict[str, Any],
    accent: str,
    theme_id: str = "noir_cinema",
    *,
    isolate: str | None = None,
    hide: str | None = None,
) -> Image.Image | None:
    """Render cinema-grade transparent RGBA text overlay for a 9:16 or 16:9 video cut."""
    w, h = prof["w"], prof["h"]
    # Respect SOP safe zones in 9:16 portrait video: bottom 22% and right 15%.
    is_portrait = h > w
    safe_r = max(prof.get("safe_right", 0), round(w * 0.15) if is_portrait else 0)
    box_bottom = max(prof.get("box_bottom", round(h * 0.17)), round(h * 0.22) if is_portrait else 0)
    tokens = THEME_TOKENS.get(theme_id, THEME_TOKENS["noir_cinema"])
    accent_color = accent or tokens["accent"]
    left = round(w * 0.06)
    right = max(left + 200, w - safe_r - round(w * 0.04))

    title = cut.get("headline") or ""
    hook = cut.get("context_hook") or shot.get("context_hook") or ""
    rewind_label = cut.get("rewind_label") or ""
    stamp = cut.get("stamp")
    rewrite_box = cut.get("rewrite_box")
    choice_overlay = cut.get("choice_overlay")
    cta_card = cut.get("cta_card")
    is_dialogue = cut.get("caption") == "dialogue"
    caption = "" if cut.get("caption") == "none" else (cut.get("subtitle") or shot.get("caption") or "")
    speaker = cut.get("speaker") or shot.get("speaker") or ""
    role = (shot.get("source") or {}).get("role")
    has_speaker_tag = (role == "quote" or bool(cut.get("speaker"))) and speaker and speaker != "旁白"

    top_scrim = (
        '<div class="top-scrim"></div>'
        if (title or hook or rewind_label)
        else ""
    )
    bottom_scrim = (
        '<div class="bottom-scrim"></div>'
        if (caption and not is_dialogue) or rewrite_box or choice_overlay or cta_card
        else ""
    )

    head_parts: list[str] = []
    if rewind_label:
        head_parts.append(
            f'<div class="rewind-pill"><span>⏪</span><span>{_esc(rewind_label)}</span></div>'
        )
    if hook:
        head_parts.append(
            f'<div class="hook-pill"><span class="hook-bar"></span><span>{_esc(hook)}</span></div>'
        )
    if title:
        head_parts.append(
            f'<div class="headline-wrap"><div class="headline-bar"></div>'
            f'<div class="headline-text">{_esc(title)}</div></div>'
        )
    top_html = f'<div class="top-zone">{"".join(head_parts)}</div>' if head_parts else ""

    stamp_html = ""
    if isinstance(stamp, dict) and stamp.get("title"):
        badge = stamp.get("badge") or "BAD END"
        tone = stamp.get("tone", "crimson")
        border_c = "#e14b4b" if tone == "crimson" else accent_color
        badge_c = "#ff9c9c" if tone == "crimson" else accent_color
        stamp_html = (
            f'<div class="stamp-anchor"><div class="stamp-seal" style="border-color:{border_c};">'
            f'<div class="stamp-badge" style="color:{badge_c};">{_esc(badge)}</div>'
            f'<div class="stamp-title">{_esc(stamp["title"])}</div>'
            f'</div></div>'
        )

    rewrite_html = ""
    if isinstance(rewrite_box, dict) and rewrite_box.get("prompt"):
        brand = rewrite_box.get("brand") or "if_line · 实时改写"
        status = rewrite_box.get("status") or "AI 实时改写中…"
        rewrite_html = (
            f'<div class="rewrite-card">'
            f'<div class="rewrite-head"><span class="rewrite-brand">{_esc(brand)}</span>'
            f'<span class="rewrite-status"><span class="rewrite-dot"></span><span>{_esc(status)}</span></span></div>'
            f'<div class="rewrite-input"><span>{_esc(rewrite_box["prompt"])}</span>'
            f'<span class="rewrite-cursor"></span></div></div>'
        )

    choice_html = ""
    if isinstance(choice_overlay, dict) and choice_overlay.get("options"):
        sel_idx = choice_overlay.get("selected")
        co_prompt = choice_overlay.get("prompt") or ""
        co_badge = choice_overlay.get("badge") or "已选择"
        prompt_html = f'<div class="choice-ov-prompt">{_esc(co_prompt)}</div>' if co_prompt else ""
        rows: list[str] = []
        letters = "ABCD"
        for idx, opt in enumerate(choice_overlay["options"]):
            is_sel = sel_idx == idx
            is_dim = sel_idx is not None and not is_sel
            cls = "choice-ov-item selected" if is_sel else ("choice-ov-item dimmed" if is_dim else "choice-ov-item")
            badge_html = f'<span class="choice-ov-badge">{_esc(co_badge)}</span>' if is_sel else ""
            if isinstance(opt, dict):
                opt_label = opt.get("label") or letters[idx % len(letters)]
                opt_text = opt.get("text", "")
            else:
                opt_label = letters[idx % len(letters)]
                opt_text = str(opt)
            rows.append(
                f'<div class="{cls}">'
                f'<span class="choice-ov-key">{_esc(opt_label)}</span>'
                f'<span class="choice-ov-txt">{_esc(opt_text)}</span>'
                f'{badge_html}</div>'
            )
        choice_html = f'<div class="choice-ov-wrap">{prompt_html}<div class="choice-ov-list">{"".join(rows)}</div></div>'

    cta_html = ""
    if isinstance(cta_card, dict) and cta_card.get("title"):
        c_brand = cta_card.get("brand") or "if_line · AI 互动视觉小说"
        c_title = cta_card["title"]
        c_sub = cta_card.get("subtitle") or ""
        c_prompt = cta_card.get("prompt") or ""
        c_btn = cta_card.get("button") or "去 if_line 改写剧情"
        c_sub_html = f'<div class="cta-sub">{_esc(c_sub)}</div>' if c_sub else ""
        c_prompt_html = (
            f'<div class="cta-input"><span>{_esc(c_prompt)}</span><span class="rewrite-cursor"></span></div>'
            if c_prompt
            else ""
        )
        cta_html = (
            f'<div class="cta-card">'
            f'<div class="cta-brand"><span class="rewrite-dot"></span><span>{_esc(c_brand)}</span></div>'
            f'<div class="cta-title">{_esc(c_title)}</div>'
            f'{c_sub_html}{c_prompt_html}'
            f'<div class="cta-btn">{_esc(c_btn)}</div>'
            f'</div>'
        )

    bottom_html = ""
    if caption:
        if is_dialogue:
            sp_html = f'<div class="vn-speaker">{_esc(speaker)}</div>' if speaker and speaker != "旁白" else ""
            bottom_html = (
                f'<div class="vn-box">{sp_html}<div class="vn-text">{_esc(caption)}</div></div>'
            )
        else:
            sp_row = (
                f'<div class="sub-speaker"><span class="sub-dot"></span><span>{_esc(speaker)}</span>'
                f'<span class="sub-rule"></span></div>'
                if has_speaker_tag
                else ""
            )
            bottom_html = (
                f'<div class="sub-zone">{sp_row}<div class="sub-text">{_esc(caption)}</div></div>'
            )

    css = f"""
    .top-scrim {{
      position: absolute; left: 0; right: 0; top: 0; height: {round(h * 0.22)}px;
      background: linear-gradient(180deg, rgba(5,7,12,0.72) 0%, rgba(5,7,12,0.24) 58%, rgba(5,7,12,0) 100%);
    }}
    .bottom-scrim {{
      position: absolute; left: 0; right: 0; bottom: 0; height: {round(h * 0.34)}px;
      background: linear-gradient(0deg, rgba(5,7,12,0.86) 0%, rgba(5,7,12,0.46) 52%, rgba(5,7,12,0) 100%);
    }}
    .top-zone {{
      position: absolute; top: {round(h * 0.056)}px; left: {left}px; right: {w - right}px;
      display: flex; flex-direction: column; gap: 12px; align-items: flex-start;
    }}
    .hook-pill {{
      display: inline-flex; align-items: center; gap: 12px;
      padding: 9px 18px 9px 13px; border-radius: 4px;
      background: linear-gradient(90deg, rgba(8,10,16,0.58) 0%, rgba(8,10,16,0.28) 100%);
      border-bottom: 1px solid rgba(255,255,255,0.14);
      font-size: {round(w * 0.028)}px; line-height: 1.4; letter-spacing: 0.06em; color: #f6f3ec;
      text-shadow: 0 2px 10px rgba(0,0,0,0.72);
    }}
    .hook-bar {{
      flex: 0 0 4px; align-self: stretch; min-height: 24px;
      border-radius: 2px; background: {accent_color};
    }}
    .headline-wrap {{
      display: flex; align-items: stretch; gap: 18px;
    }}
    .headline-bar {{
      width: 5px; border-radius: 3px; background: {accent_color};
      box-shadow: 0 0 14px rgba(0,0,0,0.55);
    }}
    .headline-text {{
      font-family: 'PVSerif', 'PVSans', serif;
      font-size: {round(w * 0.058)}px; font-weight: 700; line-height: 1.28;
      letter-spacing: 0.08em; color: #faf7f0;
      text-shadow: 0 4px 22px rgba(0,0,0,0.78), 0 1px 4px rgba(0,0,0,0.85);
    }}
    .sub-zone {{
      position: absolute; bottom: {box_bottom}px; left: {left}px; right: {w - right}px;
      display: flex; flex-direction: column; gap: 14px;
    }}
    .sub-speaker {{
      display: inline-flex; align-items: center; gap: 12px;
      font-size: {round(w * 0.030)}px; font-weight: 600; letter-spacing: 0.12em;
      color: {accent_color}; text-shadow: 0 2px 10px rgba(0,0,0,0.72);
    }}
    .sub-dot {{
      width: 9px; height: 9px; border-radius: 50%; background: {accent_color};
    }}
    .sub-rule {{
      width: 44px; height: 1px; background: rgba(255,255,255,0.28);
    }}
    .sub-text {{
      font-size: {round(w * 0.044)}px; line-height: 1.54; font-weight: 500;
      color: #faf7f2; letter-spacing: 0.02em;
      text-shadow: 0 3px 16px rgba(0,0,0,0.82), 0 1px 3px rgba(0,0,0,0.90);
    }}
    .vn-box {{
      position: absolute; bottom: {box_bottom}px; left: {left}px; right: {w - right}px;
      padding: 36px 38px 32px; border-radius: 22px;
      background: {tokens['glass']};
      border: 1px solid rgba(255,255,255,0.18);
      box-shadow: 0 20px 48px rgba(0,0,0,0.48);
    }}
    .vn-speaker {{
      position: absolute; top: -24px; left: 26px;
      padding: 8px 22px; border-radius: 10px;
      background: {accent_color}; color: #16181e;
      font-size: {prof.get('font_name', 42)}px; font-weight: 700;
    }}
    .vn-text {{
      font-size: {prof.get('font_body', 40)}px; line-height: 1.50; color: #f6f7fa;
    }}
    .rewind-pill {{
      display: inline-flex; align-items: center; gap: 10px;
      padding: 9px 20px; border-radius: 999px;
      background: rgba(20, 12, 18, 0.84);
      border: 1px solid rgba(255, 168, 168, 0.42);
      color: #ffd6d6; font-size: {round(w * 0.028)}px; font-weight: 700; letter-spacing: 0.08em;
    }}
    .stamp-anchor {{
      position: absolute; bottom: {box_bottom + ((max(1, (len(caption) + 12) // 13) * round(w * 0.068) + (68 if has_speaker_tag else 16) + 56) if caption else 32)}px;
      left: {left}px; right: {w - right}px;
      display: flex; justify-content: flex-start; pointer-events: none;
    }}
    .stamp-seal {{
      display: inline-flex; flex-direction: column; gap: 6px;
      padding: 16px 32px 18px; border: 1.5px solid rgba(235, 72, 78, 0.92); border-radius: 3px;
      background: linear-gradient(135deg, rgba(32, 6, 12, 0.74) 0%, rgba(12, 4, 8, 0.62) 100%);
      box-shadow: 0 18px 46px rgba(0,0,0,0.62), 0 0 38px rgba(220, 48, 56, 0.34), inset 0 0 0 4px rgba(14,4,8,0.65), inset 0 0 0 5px rgba(255,180,180,0.26);
      transform: rotate(-4.5deg);
    }}
    .stamp-badge {{
      font-size: {round(w * 0.021)}px; font-weight: 700; letter-spacing: 0.28em; text-transform: uppercase;
    }}
    .stamp-title {{
      font-family: 'PVSerif', 'PVSans', serif;
      font-size: {round(w * 0.048)}px; font-weight: 700; line-height: 1.24; letter-spacing: 0.12em; color: #fff5f2;
      text-shadow: 0 3px 18px rgba(0,0,0,0.72);
    }}
    .rewrite-card {{
      position: absolute; bottom: {box_bottom + ((max(1, (len(caption) + 12) // 13) * round(w * 0.068) + (68 if has_speaker_tag else 16) + 56) if caption else 24)}px;
      left: {left}px; right: {w - right}px;
      padding: 22px 26px 24px; border-radius: 16px;
      background: rgba(14, 18, 28, 0.84);
      border: 1px solid rgba(255,255,255,0.24);
      box-shadow: 0 20px 52px rgba(0,0,0,0.56);
      display: flex; flex-direction: column; gap: 14px;
    }}
    .rewrite-head {{
      display: flex; justify-content: space-between; align-items: center; gap: 12px;
    }}
    .rewrite-brand {{
      padding: 6px 14px; border-radius: 999px;
      background: rgba(212, 184, 140, 0.20); border: 1px solid rgba(212, 184, 140, 0.35);
      color: {accent_color}; font-size: {round(w * 0.023)}px; font-weight: 700;
    }}
    .rewrite-status {{
      display: inline-flex; align-items: center; gap: 8px;
      font-size: {round(w * 0.023)}px; color: rgba(244, 239, 230, 0.78);
    }}
    .rewrite-dot {{
      width: 9px; height: 9px; border-radius: 50%; background: #5eead4;
      box-shadow: 0 0 10px #5eead4; flex: 0 0 9px;
    }}
    .rewrite-input {{
      padding: 16px 18px; border-radius: 10px;
      background: rgba(8, 10, 16, 0.76); border: 1px solid {accent_color};
      display: flex; align-items: center; gap: 10px;
      font-size: {round(w * 0.033)}px; line-height: 1.44; font-weight: 500; color: #ffffff;
    }}
    .rewrite-cursor {{
      width: 4px; height: 32px; border-radius: 2px; background: {accent_color}; flex: 0 0 4px;
    }}
    .choice-ov-wrap {{
      position: absolute; bottom: {box_bottom + (140 if caption else 22)}px;
      left: {left}px; right: {w - right}px;
      display: flex; flex-direction: column; gap: 14px;
    }}
    .choice-ov-prompt {{
      align-self: flex-start;
      padding: 8px 18px; border-radius: 999px;
      background: rgba(12, 15, 22, 0.78);
      border: 1px solid rgba(255,255,255,0.18);
      font-size: {round(w * 0.026)}px; font-weight: 600; letter-spacing: 0.08em; color: {accent_color};
    }}
    .choice-ov-list {{
      display: flex; flex-direction: column; gap: 14px;
    }}
    .choice-ov-item {{
      display: flex; align-items: center; gap: 16px;
      padding: 17px 22px; border-radius: 8px;
      background: linear-gradient(135deg, rgba(12, 15, 24, 0.64) 0%, rgba(8, 10, 18, 0.56) 100%);
      border: 1px solid rgba(255,255,255,0.16);
      box-shadow: 0 14px 36px rgba(0,0,0,0.42), inset 0 1px 0 rgba(255,255,255,0.14);
    }}
    .choice-ov-item.selected {{
      background: linear-gradient(135deg, rgba(58, 12, 20, 0.82) 0%, rgba(28, 8, 14, 0.76) 100%);
      border: 1.5px solid rgba(238, 82, 88, 0.92);
      box-shadow: 0 16px 44px rgba(225, 65, 75, 0.38), inset 0 1px 0 rgba(255,190,190,0.22);
    }}
    .choice-ov-item.dimmed {{
      opacity: 0.48;
    }}
    .choice-ov-key {{
      flex: 0 0 42px; height: 42px; border-radius: 50%;
      display: flex; align-items: center; justify-content: center;
      background: rgba(255,255,255,0.12); color: {accent_color};
      border: 1px solid rgba(255,255,255,0.24);
      font-size: {round(w * 0.025)}px; font-weight: 700;
    }}
    .choice-ov-item.selected .choice-ov-key {{
      background: #e14b4b; color: #fff6f4; border-color: #ff9c9c;
    }}
    .choice-ov-txt {{
      flex: 1; font-size: {round(w * 0.032)}px; line-height: 1.42; font-weight: 500; color: #faf7f2;
    }}
    .choice-ov-badge {{
      flex: 0 0 auto; padding: 5px 12px; border-radius: 999px;
      background: rgba(225, 75, 75, 0.24); border: 1px solid rgba(255, 168, 168, 0.45);
      color: #ffd0d0; font-size: {round(w * 0.021)}px; font-weight: 700; letter-spacing: 0.06em;
    }}
    .cta-card {{
      position: absolute; bottom: {box_bottom + (140 if caption else 24)}px;
      left: {left}px; right: {w - right}px;
      padding: 26px 28px 28px; border-radius: 10px;
      background: linear-gradient(160deg, rgba(14, 18, 28, 0.72) 0%, rgba(8, 10, 18, 0.66) 100%);
      border: 1px solid rgba(212, 184, 140, 0.28);
      box-shadow: 0 26px 60px rgba(0,0,0,0.58), inset 0 1px 0 rgba(255,255,255,0.16);
      display: flex; flex-direction: column; gap: 16px;
    }}
    .cta-brand {{
      display: inline-flex; align-items: center; gap: 10px; align-self: flex-start;
      padding: 6px 16px; border-radius: 999px;
      background: rgba(212, 184, 140, 0.18); border: 1px solid rgba(212, 184, 140, 0.36);
      color: {accent_color}; font-size: {round(w * 0.023)}px; font-weight: 700; letter-spacing: 0.06em;
    }}
    .cta-title {{
      font-family: 'PVSerif', 'PVSans', serif;
      font-size: {round(w * 0.048)}px; line-height: 1.28; font-weight: 700; color: #faf7f0;
      letter-spacing: 0.04em;
    }}
    .cta-sub {{
      font-size: {round(w * 0.030)}px; line-height: 1.48; color: rgba(244, 239, 230, 0.86);
    }}
    .cta-input {{
      padding: 14px 18px; border-radius: 10px;
      background: rgba(7, 9, 14, 0.78); border: 1px solid {accent_color};
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
      font-size: {round(w * 0.029)}px; line-height: 1.44; color: #ffffff;
    }}
    .cta-btn {{
      padding: 15px 22px; border-radius: 6px; text-align: center;
      background: linear-gradient(135deg, {accent_color} 0%, #ebd6b0 100%); color: #14161c;
      font-size: {round(w * 0.031)}px; font-weight: 700; letter-spacing: 0.10em;
      box-shadow: 0 10px 28px rgba(212,184,140,0.26), inset 0 1px 0 rgba(255,255,255,0.45);
    }}
    """
    if isolate:
        css += f"body * {{ visibility: hidden; }} {isolate}, {isolate} * {{ visibility: visible; }}"
    elif hide:
        css += f"{hide}, {hide} * {{ visibility: hidden; }}"
    return _BROWSER.render(
        _doc(w, h, css, top_scrim + bottom_scrim + top_html + stamp_html + rewrite_html + choice_html + cta_html + bottom_html),
        w, h,
    )


def render_cover_overlay(
    w: int,
    h: int,
    title: str,
    subtitle: str = "",
    theme_id: str = "noir_cinema",
) -> Image.Image | None:
    """Render movie-poster cover typography overlay."""
    tokens = THEME_TOKENS.get(theme_id, THEME_TOKENS["noir_cinema"])
    css = f"""
    .cover-scrim {{
      position: absolute; left: 0; right: 0; bottom: 0; height: {round(h * 0.48)}px;
      background: linear-gradient(0deg, rgba(6,8,14,0.94) 0%, rgba(6,8,14,0.68) 48%, rgba(6,8,14,0) 100%);
    }}
    .cover-copy {{
      position: absolute; left: {round(w * 0.07)}px; right: {round(w * 0.07)}px; bottom: {round(h * 0.14)}px;
      display: flex; flex-direction: column; gap: 18px;
    }}
    .cover-kicker {{
      display: inline-flex; align-items: center; gap: 14px;
      font-size: {round(w * 0.024)}px; letter-spacing: 0.22em; color: {tokens['accent']};
    }}
    .cover-line {{ width: 40px; height: 2px; background: {tokens['accent']}; }}
    .cover-title {{
      font-family: 'PVSerif', 'PVSans', serif;
      font-size: {max(44, round(w * 0.068))}px; font-weight: 700; line-height: 1.24;
      letter-spacing: 0.10em; color: #faf7f0;
      text-shadow: 0 6px 28px rgba(0,0,0,0.72);
    }}
    .cover-sub {{
      font-size: {round(w * 0.032)}px; line-height: 1.5; color: rgba(248,244,236,0.86);
    }}
    """
    sub_html = f'<div class="cover-sub">{_esc(subtitle)}</div>' if subtitle else ""
    body = (
        '<div class="cover-scrim"></div>'
        '<div class="cover-copy">'
        '<div class="cover-kicker"><span class="cover-line"></span><span>VISUAL NOVEL</span></div>'
        f'<div class="cover-title">{_esc(title)}</div>{sub_html}</div>'
    )
    return _BROWSER.render(_doc(w, h, css, body), w, h)
