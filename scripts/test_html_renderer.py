#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for aesthetic themes, HTML/CSS card layouts, and Playwright integration."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compose_screens as composer  # noqa: E402
from html_renderer import (  # noqa: E402
    build_item_specs,
    playwright_available,
)
from themes import THEMES, resolve_theme  # noqa: E402
from vn_editorial import read_editorial, video_pack  # noqa: E402


def _make_sample_assets(root: Path) -> None:
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    bg = Image.new("RGB", (1200, 900), (22, 34, 52))
    bg.save(assets / "bg.png")
    bg2 = Image.new("RGB", (1200, 900), (64, 38, 44))
    bg2.save(assets / "bg2.png")
    portrait = Image.new("RGBA", (600, 1000), (0, 0, 0, 0))
    for y in range(120, 960):
        for x in range(180, 420):
            portrait.putpixel((x, y), (225, 198, 178, 255))
    portrait.save(assets / "hero.png")
    (root / "作品理解稿.md").write_text("# 理解稿\n\n主角想弄清三年前的真相。\n", encoding="utf-8")


class HtmlThemeAndSpecTests(unittest.TestCase):
    def test_all_curated_themes_resolve_cleanly(self):
        for theme_id in THEMES:
            resolved = resolve_theme(theme_id)
            self.assertEqual(resolved["id"], theme_id)
            self.assertIn("css_display_font", resolved)
            self.assertIn("css_body_font", resolved)
        custom = resolve_theme({"base": "noir_cinema", "accent": "#ffffff", "grain": 0.02})
        self.assertEqual(custom["accent"], "#ffffff")
        self.assertAlmostEqual(custom["grain"], 0.02)
        with self.assertRaises(ValueError):
            resolve_theme("nonexistent_theme")

    def test_all_layouts_generate_html_and_audit_printed_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_assets(root)
            font_path = composer.find_font(root, None)
            config = {
                "version": 1,
                "work_title": "《雨夜便利店》",
                "chapter_tag": "第一章",
                "theme": "noir_cinema",
                "renderer": "html",
                "editorial_brief": "作品理解稿.md",
                "text_overflow": "paginate",
                "background": "assets/bg.png",
                "portraits": {"林见": "assets/hero.png"},
                "style": {**composer.STYLE, "name_colors": {"林见": "#d4b88ce8"}},
                "post": {
                    "platform": "xiaohongshu",
                    "account": "测试账号",
                    "title": "三年前消失的他站在雨里",
                    "note": "雨夜重逢，你会选哪一个？",
                    "tags": ["视觉小说"],
                },
                "images": [
                    {
                        "kind": "card",
                        "layout": "poster_cover",
                        "path": "assets/bg.png",
                        "kicker": "VISUAL NOVEL",
                        "title": "雨夜重逢",
                        "subtitle": "失踪三年的人站在灯下",
                        "art_text": "",
                        "source": {"locator": "序章", "visual": "雨夜便利店门口"},
                    },
                    {
                        "kind": "card",
                        "layout": "dossier_card",
                        "title": "林见",
                        "tags": ["夜班店员", "守秘人"],
                        "summary": "她守着只开到凌晨的店，等一个不该回来的人。",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"locator": "人物卡", "visual": "林见立绘档案"},
                    },
                    {
                        "kind": "scene",
                        "layout": "cinema_scene",
                        "context_hook": "推门风铃响起的那一秒",
                        "speaker": "林见",
                        "text": "好久不见。\n\n这句台词要完整保留。",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"role": "quote", "locator": "第一章1-1", "visual": "林见抬头"},
                    },
                    {
                        "kind": "card",
                        "layout": "split_dialogue",
                        "context_hook": "电话两端沉默了两秒",
                        "panels": [
                            {"image": "assets/bg.png", "sprite": "林见", "label": "便利店"},
                            {"image": "assets/bg2.png", "label": "雨夜街头"},
                        ],
                        "speaker": "林见",
                        "text": "你为什么现在才出现？",
                        "art_text": "",
                        "source": {"locator": "第一章1-2", "visual": "双人斜切分屏"},
                    },
                    {
                        "kind": "card",
                        "layout": "editorial_still",
                        "frame": "polaroid",
                        "path": "assets/bg2.png",
                        "title": "未寄出的伞",
                        "subtitle": "三年前留在门后的旧伞",
                        "art_text": "",
                        "source": {"locator": "第一章1-3", "visual": "拍立得道具剧照"},
                    },
                    {
                        "kind": "card",
                        "layout": "choice_ending",
                        "background": "assets/bg.png",
                        "prompt": "如果是你，你会怎么选？",
                        "choices": ["假装不认识他", "追出去问清楚"],
                        "footer": "《雨夜便利店》 · 第一章",
                        "art_text": "",
                        "source": {"locator": "第一章结尾", "visual": "分支选择界面"},
                    },
                ],
            }
            temp_assets = root / "_tmp"
            temp_assets.mkdir()
            all_meta = []
            counter = 1
            for idx, item in enumerate(config["images"], 1):
                specs, counter = build_item_specs(
                    item,
                    config=config,
                    base=root,
                    style=config["style"],
                    font_path=font_path,
                    input_index=idx,
                    temp_dir=temp_assets,
                    sprite_counter_start=counter,
                )
                for html_doc, meta in specs:
                    self.assertIn("<!DOCTYPE html>", html_doc)
                    self.assertIn("grain-layer", html_doc)
                    all_meta.append(meta)

            self.assertEqual(len(all_meta), 6)
            self.assertIn("推门风铃响起的那一秒", all_meta[2]["printed_text"])
            self.assertIn("A. 假装不认识他", all_meta[5]["printed_text"])
            self.assertIn("B. 追出去问清楚", all_meta[5]["printed_text"])

            # Verify editorial contract and video_pack passthrough work with card + theme + context_hook.
            cfg_path = root / "post.json"
            cfg_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            brief, scenes = read_editorial(config, root)
            self.assertTrue(brief.is_file())
            self.assertEqual(len(scenes), 1)
            vpack = video_pack(cfg_path)
            self.assertEqual(vpack["theme"], "noir_cinema")
            self.assertEqual(vpack["images"][0]["context_hook"], "推门风铃响起的那一秒")

    @unittest.skipUnless(playwright_available(), "Playwright Chromium not available")
    def test_playwright_renders_and_passes_verify_and_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_assets(root)
            config = {
                "version": 1,
                "work_title": "《雨夜便利店》",
                "chapter_tag": "第一章",
                "theme": "warm_healing",
                "renderer": "html",
                "editorial_brief": "作品理解稿.md",
                "background": "assets/bg.png",
                "portraits": {"林见": "assets/hero.png"},
                "post": {
                    "platform": "xiaohongshu",
                    "account": "测试账号",
                    "title": "风铃响起时",
                    "note": "把这一幕翻给没玩过的人看。",
                    "tags": ["视觉小说"],
                },
                "images": [
                    {
                        "kind": "card",
                        "layout": "poster_cover",
                        "path": "assets/bg.png",
                        "title": "风铃响起时",
                        "subtitle": "灯还亮着，门外站着旧友",
                        "art_text": "",
                        "source": {"locator": "序章", "visual": "暖色封面"},
                    },
                    {
                        "kind": "scene",
                        "layout": "cinema_scene",
                        "context_hook": "雨停前，他先开口打招呼",
                        "speaker": "林见",
                        "text": "进来避避雨吧。",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"role": "quote", "locator": "第一章", "visual": "对话"},
                    },
                    {
                        "kind": "card",
                        "layout": "choice_ending",
                        "background": "assets/bg2.png",
                        "prompt": "你会递出热茶吗？",
                        "choices": ["递一杯热茶", "沉默看雨"],
                        "art_text": "",
                        "source": {"locator": "第一章结尾", "visual": "选择"},
                    },
                ],
            }
            cfg_path = root / "post.json"
            cfg_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            result = composer.compose(cfg_path)
            pkg = Path(result["package"])
            self.assertEqual(result["image_count"], 3)
            for idx in range(1, 4):
                with Image.open(pkg / f"images/{idx:02d}.png") as im:
                    self.assertEqual(im.size, (1080, 1440))
            preflight = composer.verify_package(pkg, preflight=True)
            self.assertEqual(preflight["status"], "ready_for_user_review")

    def test_double_be_sop_specs_and_review_checklist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_assets(root)
            font_path = composer.find_font(root, None)
            config = {
                "version": 1,
                "work_title": "《夜班值守》",
                "theme": "noir_cinema",
                "renderer": "html",
                "sop_mode": "double_be_rewrite",
                "comment_seed": "如果是你，这一秒你会输入什么指令破局？",
                "editorial_brief": "作品理解稿.md",
                "background": "assets/bg.png",
                "portraits": {"林见": "assets/hero.png"},
                "post": {
                    "platform": "xiaohongshu",
                    "account": "测试账号",
                    "title": "连选两次都寄了？我自己写结局！",
                    "note": "两个结局都太憋屈了，来写你的反转结局。",
                    "tags": ["互动小说"],
                },
                "images": [
                    {
                        "kind": "card",
                        "layout": "bad_end",
                        "selected_choice": "选项 A · 顺从签字",
                        "stamp_badge": "BAD END 01",
                        "stamp_title": "结局一：草率顶罪",
                        "speaker": "林见",
                        "text": "签完字门就从外面反锁了。",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"locator": "BE1", "visual": "盖章页"},
                    },
                    {
                        "kind": "card",
                        "layout": "bad_end",
                        "rewind_label": "不服，重来！",
                        "selected_choice": "选项 B · 当面硬刚",
                        "stamp_badge": "BAD END 02",
                        "stamp_title": "结局二：挚友替罪",
                        "speaker": "林见",
                        "text": "他替你拦下了保安，自己留在了走廊。",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"locator": "BE2", "visual": "倒带盖章页"},
                    },
                    {
                        "kind": "card",
                        "layout": "rewrite_demo",
                        "context_hook": "两个官方结局都不服？",
                        "brand_label": "if_line · 实时改写",
                        "status_label": "AI 实时改写中…",
                        "rewrite_prompt": "假装签字拖三秒，反手按响内线免提！",
                        "speaker": "林见",
                        "text": "走廊灯光骤然亮起——",
                        "teaser_note": "反转刚起势 · 后续留给你写",
                        "sprites": [{"name": "林见"}],
                        "art_text": "",
                        "source": {"locator": "实时改写", "visual": "改写输入框"},
                    },
                ],
            }
            temp_assets = root / "_tmp"
            temp_assets.mkdir()
            records = []
            counter = 1
            for idx, item in enumerate(config["images"], 1):
                specs, counter = build_item_specs(
                    item,
                    config=config,
                    base=root,
                    style={**composer.STYLE},
                    font_path=font_path,
                    input_index=idx,
                    temp_dir=temp_assets,
                    sprite_counter_start=counter,
                )
                for html_doc, meta in specs:
                    self.assertIn("<!DOCTYPE html>", html_doc)
                    records.append({"order": len(records) + 1, "path": f"images/{len(records)+1:02d}.png", **meta})

            self.assertIn("结局一：草率顶罪", records[0]["printed_text"])
            self.assertIn("不服，重来！", records[1]["printed_text"])
            self.assertIn("假装签字拖三秒，反手按响内线免提！", records[2]["printed_text"])
            md = composer.review_markdown(
                config["post"], records, [], {"issues": [], "retained": []},
                sop_mode="double_be_rewrite", comment_seed=config["comment_seed"],
            ).decode("utf-8")
            self.assertIn("评论区冷启动置顶话术", md)
            self.assertIn("坏结局 + 平台改写 SOP 必查清单", md)
            self.assertIn("如果是你，这一秒你会输入什么指令破局？", md)

            # Single-BE (1 bad_end + choice_ending) under sop_mode="be_rewrite" should also pass cleanly.
            single_cfg = json.loads(json.dumps(config))
            single_cfg["sop_mode"] = "be_rewrite"
            single_cfg["images"] = [
                single_cfg["images"][0],
                {
                    "kind": "card",
                    "layout": "choice_ending",
                    "prompt": "太憋屈了？来平台自己做一个好结局",
                    "choices": ["去 if_line 选更好的一步", "自己写一句反转指令"],
                    "art_text": "",
                    "source": {"locator": "结尾引导", "visual": "互动页"},
                },
            ]
            single_cfg_path = root / "single_post.json"
            single_cfg_path.write_text(json.dumps(single_cfg, ensure_ascii=False), encoding="utf-8")
            val_res = composer.compose(single_cfg_path, validate_only=True)
            sop_warns = [w for w in val_res["warnings"] if "bad_end" in w or "rewrite_demo" in w]
            self.assertEqual(sop_warns, [])


if __name__ == "__main__":
    unittest.main()
