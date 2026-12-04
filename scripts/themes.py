#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Curated aesthetic themes and local CJK @font-face builder for xhs-vn-post."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any


SERIF_CANDIDATES = (
    "C:/Windows/Fonts/NotoSerifSC-VF.ttf",
    "C:/Windows/Fonts/STZHONGS.TTF",
    "C:/Windows/Fonts/STSONG.TTF",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    "/System/Library/Fonts/Songti.ttc",
)

SANS_CANDIDATES = (
    "C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf",
    "C:/Windows/Fonts/HarmonyOS_Sans_SC_Medium.ttf",
    "C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

ACCENT_CANDIDATES = (
    "C:/Windows/Fonts/STKAITI.TTF",
    "C:/Windows/Fonts/SIMYOU.TTF",
    "C:/Windows/Fonts/FZYTK.TTF",
    "C:/Windows/Fonts/simkai.ttf",
)

THEMES: dict[str, dict[str, Any]] = {
    "noir_cinema": {
        "id": "noir_cinema",
        "label": "暗夜电影 · 悬疑宿命",
        "bg": "#090c12",
        "surface": "rgba(13, 18, 28, 0.80)",
        "surface_light": "#121722",
        "ink": "#f4efe6",
        "ink_muted": "rgba(244, 239, 230, 0.72)",
        "ink_dark": "#191c22",
        "accent": "#d4b88c",
        "accent_soft": "rgba(212, 184, 140, 0.24)",
        "hairline": "rgba(244, 239, 230, 0.18)",
        "grade": "rgba(14, 30, 48, 0.16)",
        "grade_blend": "soft-light",
        "scrim_top": "linear-gradient(180deg, rgba(7, 10, 16, 0.82) 0%, rgba(7, 10, 16, 0.36) 58%, rgba(7, 10, 16, 0) 100%)",
        "scrim_bottom": "linear-gradient(0deg, rgba(7, 10, 16, 0.94) 0%, rgba(7, 10, 16, 0.72) 48%, rgba(7, 10, 16, 0.18) 82%, rgba(7, 10, 16, 0) 100%)",
        "vignette": 0.38,
        "grain": 0.045,
        "display_family": "serif",
        "body_family": "sans",
        "title_tracking": "0.14em",
        "dossier_mode": "dark",
        "double_frame": False,
        "vertical_kicker": False,
        "card_radius": "10px",
    },
    "warm_healing": {
        "id": "warm_healing",
        "label": "暖调治愈 · 日常心动",
        "bg": "#f8f3eb",
        "surface": "rgba(255, 252, 247, 0.82)",
        "surface_light": "#fcf8f2",
        "ink": "#fdfaf4",
        "ink_muted": "rgba(253, 250, 244, 0.82)",
        "ink_dark": "#2a2420",
        "ink_dark_muted": "rgba(42, 36, 32, 0.68)",
        "accent": "#c97a63",
        "accent_soft": "rgba(201, 122, 99, 0.20)",
        "hairline": "rgba(42, 36, 32, 0.14)",
        "grade": "rgba(255, 222, 184, 0.14)",
        "grade_blend": "soft-light",
        "scrim_top": "linear-gradient(180deg, rgba(28, 20, 16, 0.66) 0%, rgba(28, 20, 16, 0.24) 60%, rgba(28, 20, 16, 0) 100%)",
        "scrim_bottom": "linear-gradient(0deg, rgba(26, 18, 14, 0.88) 0%, rgba(26, 18, 14, 0.56) 52%, rgba(26, 18, 14, 0) 100%)",
        "vignette": 0.18,
        "grain": 0.025,
        "display_family": "serif",
        "body_family": "sans",
        "title_tracking": "0.08em",
        "dossier_mode": "light",
        "double_frame": False,
        "vertical_kicker": False,
        "card_radius": "22px",
    },
    "editorial_magazine": {
        "id": "editorial_magazine",
        "label": "独立杂志 · 群像叙事",
        "bg": "#121418",
        "surface": "rgba(18, 20, 24, 0.78)",
        "surface_light": "#f4f0e8",
        "ink": "#f5f2eb",
        "ink_muted": "rgba(245, 242, 235, 0.74)",
        "ink_dark": "#16181d",
        "ink_dark_muted": "rgba(22, 24, 29, 0.65)",
        "accent": "#c85a44",
        "accent_soft": "rgba(200, 90, 68, 0.22)",
        "hairline": "rgba(245, 242, 235, 0.20)",
        "grade": "rgba(240, 228, 212, 0.08)",
        "grade_blend": "soft-light",
        "scrim_top": "linear-gradient(180deg, rgba(12, 14, 18, 0.80) 0%, rgba(12, 14, 18, 0.30) 60%, rgba(12, 14, 18, 0) 100%)",
        "scrim_bottom": "linear-gradient(0deg, rgba(12, 14, 18, 0.92) 0%, rgba(12, 14, 18, 0.66) 50%, rgba(12, 14, 18, 0) 100%)",
        "vignette": 0.26,
        "grain": 0.035,
        "display_family": "serif",
        "body_family": "sans",
        "title_tracking": "0.10em",
        "dossier_mode": "light",
        "double_frame": False,
        "vertical_kicker": False,
        "card_radius": "8px",
    },
    "ethereal_fantasy": {
        "id": "ethereal_fantasy",
        "label": "月色幻想 · 古风仙侠",
        "bg": "#0f1322",
        "surface": "rgba(16, 21, 38, 0.76)",
        "surface_light": "#161c30",
        "ink": "#f5f2eb",
        "ink_muted": "rgba(245, 242, 235, 0.76)",
        "ink_dark": "#15192a",
        "accent": "#e2cda0",
        "accent_soft": "rgba(226, 205, 160, 0.22)",
        "hairline": "rgba(226, 205, 160, 0.28)",
        "grade": "rgba(148, 174, 230, 0.14)",
        "grade_blend": "soft-light",
        "scrim_top": "linear-gradient(180deg, rgba(11, 14, 28, 0.80) 0%, rgba(11, 14, 28, 0.34) 60%, rgba(11, 14, 28, 0) 100%)",
        "scrim_bottom": "linear-gradient(0deg, rgba(11, 14, 28, 0.94) 0%, rgba(11, 14, 28, 0.68) 52%, rgba(11, 14, 28, 0) 100%)",
        "vignette": 0.34,
        "grain": 0.03,
        "display_family": "serif",
        "body_family": "sans",
        "title_tracking": "0.16em",
        "dossier_mode": "dark",
        "double_frame": True,
        "vertical_kicker": True,
        "card_radius": "14px",
    },
    "cyber_pop": {
        "id": "cyber_pop",
        "label": "冷冽怪谈 · 都市赛博",
        "bg": "#0b0d13",
        "surface": "rgba(13, 17, 26, 0.84)",
        "surface_light": "#131824",
        "ink": "#f5f7fa",
        "ink_muted": "rgba(245, 247, 250, 0.72)",
        "ink_dark": "#0f131c",
        "accent": "#5eead4",
        "accent_soft": "rgba(94, 234, 212, 0.20)",
        "hairline": "rgba(94, 234, 212, 0.24)",
        "grade": "rgba(56, 189, 248, 0.10)",
        "grade_blend": "soft-light",
        "scrim_top": "linear-gradient(180deg, rgba(8, 10, 16, 0.86) 0%, rgba(8, 10, 16, 0.38) 60%, rgba(8, 10, 16, 0) 100%)",
        "scrim_bottom": "linear-gradient(0deg, rgba(8, 10, 16, 0.95) 0%, rgba(8, 10, 16, 0.72) 50%, rgba(8, 10, 16, 0) 100%)",
        "vignette": 0.32,
        "grain": 0.04,
        "display_family": "sans",
        "body_family": "sans",
        "title_tracking": "0.09em",
        "dossier_mode": "dark",
        "double_frame": False,
        "vertical_kicker": False,
        "card_radius": "4px",
    },
}


def _first_existing(candidates: tuple[str, ...]) -> Path | None:
    for raw in candidates:
        path = Path(raw)
        if path.is_file():
            return path.resolve()
    return None


def _resolve_custom_font(custom_font: str | None, base: Path | None) -> Path | None:
    if not custom_font:
        return None
    raw = Path(custom_font).expanduser()
    resolved = (raw if raw.is_absolute() else (base or Path.cwd()) / raw).resolve()
    return resolved if resolved.is_file() else None


def discover_font_paths(
    *,
    base: Path | None = None,
    custom_font: str | None = None,
) -> dict[str, Path | None]:
    """Locate local serif, sans, and accent font files without network calls."""
    custom = _resolve_custom_font(custom_font, base)
    serif = _first_existing(SERIF_CANDIDATES)
    sans_regular = _first_existing(SANS_CANDIDATES)
    sans_medium = _first_existing(("C:/Windows/Fonts/HarmonyOS_Sans_SC_Medium.ttf",)) or sans_regular
    sans_bold = _first_existing((
        "C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf",
        "C:/Windows/Fonts/NotoSansSC-VF.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
    )) or sans_regular
    accent = _first_existing(ACCENT_CANDIDATES)
    return {
        "custom": custom,
        "serif": serif or custom or sans_regular,
        "sans_regular": custom or sans_regular or serif,
        "sans_medium": custom or sans_medium or sans_regular or serif,
        "sans_bold": custom or sans_bold or sans_regular or serif,
        "accent": accent or serif or sans_regular,
    }


def _font_format(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".otf":
        return "opentype"
    if ext == ".woff2":
        return "woff2"
    return "truetype"


def build_font_face_css(font_paths: dict[str, Path | None]) -> str:
    """Build local @font-face CSS rules using file:/// URIs."""
    rules: list[str] = []

    def add_rule(family: str, path: Path | None, weight: str = "400") -> None:
        if path is None:
            return
        uri = path.as_uri()
        fmt = _font_format(path)
        rules.append(
            f"@font-face {{ font-family: '{family}'; src: url('{uri}') format('{fmt}'); "
            f"font-weight: {weight}; font-style: normal; font-display: block; }}"
        )

    serif = font_paths.get("serif")
    if serif is not None:
        if "VF" in serif.name:
            add_rule("VNSerif", serif, "100 900")
        else:
            add_rule("VNSerif", serif, "400")
            add_rule("VNSerif", serif, "600")
            add_rule("VNSerif", serif, "700")

    sans_reg = font_paths.get("sans_regular")
    sans_med = font_paths.get("sans_medium") or sans_reg
    sans_bold = font_paths.get("sans_bold") or sans_reg
    if sans_reg is not None:
        if "VF" in sans_reg.name:
            add_rule("VNSans", sans_reg, "100 900")
        else:
            add_rule("VNSans", sans_reg, "400")
            if sans_med is not None:
                add_rule("VNSans", sans_med, "500")
            if sans_bold is not None:
                add_rule("VNSans", sans_bold, "700")

    accent = font_paths.get("accent")
    if accent is not None:
        add_rule("VNAccent", accent, "400")
        add_rule("VNAccent", accent, "700")

    if font_paths.get("custom") is not None:
        add_rule("VNCustom", font_paths["custom"], "100 900")

    return "\n".join(rules)


def resolve_theme(
    theme_spec: str | dict[str, Any] | None = None,
    *,
    base: Path | None = None,
    custom_font: str | None = None,
    grain_override: float | None = None,
    grade_override: str | None = None,
) -> dict[str, Any]:
    """Resolve a theme name or override dict into full palette, grain, and fonts."""
    if isinstance(theme_spec, str):
        if theme_spec not in THEMES:
            valid = ", ".join(sorted(THEMES))
            raise ValueError(f"未知审美主题「{theme_spec}」，可选：{valid}")
        theme = deepcopy(THEMES[theme_spec])
    elif isinstance(theme_spec, dict):
        base_id = theme_spec.get("base", "editorial_magazine")
        if base_id not in THEMES:
            valid = ", ".join(sorted(THEMES))
            raise ValueError(f"未知基础审美主题「{base_id}」，可选：{valid}")
        theme = deepcopy(THEMES[base_id])
        for key, value in theme_spec.items():
            if key != "base" and value is not None:
                theme[key] = value
    elif theme_spec is None:
        theme = deepcopy(THEMES["editorial_magazine"])
    else:
        raise ValueError("theme 必须是主题名字符串或主题配置对象")

    if grain_override is not None:
        theme["grain"] = float(grain_override)
    if grade_override is not None:
        theme["grade"] = grade_override

    font_paths = discover_font_paths(base=base, custom_font=custom_font)
    theme["font_css"] = build_font_face_css(font_paths)

    custom_prefix = "'VNCustom', " if font_paths.get("custom") else ""
    theme["css_display_font"] = (
        f"{custom_prefix}'VNSerif', 'Noto Serif CJK SC', 'Songti SC', serif"
        if theme.get("display_family", "serif") == "serif"
        else f"{custom_prefix}'VNSans', 'HarmonyOS Sans SC', 'Noto Sans CJK SC', sans-serif"
    )
    theme["css_body_font"] = (
        f"{custom_prefix}'VNSans', 'HarmonyOS Sans SC', 'Noto Sans CJK SC', 'PingFang SC', sans-serif"
    )
    theme["css_accent_font"] = (
        f"{custom_prefix}'VNAccent', 'VNSerif', 'KaiTi', serif"
    )
    theme.setdefault("ink_dark_muted", "rgba(22, 24, 29, 0.66)")
    return theme
