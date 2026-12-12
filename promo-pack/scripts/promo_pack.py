#!/usr/bin/env python3
"""promo-pack 主入口：多平台宣发发布包工厂。

铁律：本工具永不执行发布动作，只产出文件夹里的图/视频/文案。

子命令：
  doctor        环境体检（Pillow/ffmpeg/字体/配置）
  init          初始化工作目录（pack.json 模板）
  plan          生成 shots.json 镜头清单草稿
  cover         单独预览短剧封面与首页文案
  images        渲染各平台画布图 + preview.jpg
  video         合成竖版/横版 mp4 + 候选封面 + storyboard
  copy          四平台文案（默认模板；--llm 用大模型，先确认配额）
  check         分平台机检（字数/尺寸/视频/落款/标点）
  run           一条龙（plan→images→video→copy[模板]→check）
  fetch-ifline  从 if_line 后端拉素材（纯 HTTP）
  make-dist     打包分发（强制排除私有内容）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

from render import (blur_fill_cover, compose_screen, find_font, get_font,  # noqa: E402
                    load_cover, load_profiles, make_card, make_preview)
from copywriter import build_copy  # noqa: E402
from story_input import read_pack
from episode_cover import home_files, save_home
import motion  # noqa: E402
import sfx  # noqa: E402


# ---------------------------------------------------------------- 小工具

def say(msg: str) -> None:
    print(msg, flush=True)


def load_json(p: Path, default=None):
    if p.exists():
        return json.loads(p.read_text("utf-8"))
    if default is not None:
        return default
    raise SystemExit(f"缺少文件：{p}（先跑 init / plan）")


def load_configs():
    cfg_dir = SKILL_DIR / "config"
    defaults = load_json(cfg_dir / "default.json")
    profiles = load_json(cfg_dir / "profiles.json")
    platforms = {}
    for f in (cfg_dir / "platforms").glob("*.json"):
        d = load_json(f)
        platforms[d.get("id") or f.stem] = d
    styles = {}
    for f in (cfg_dir / "styles").glob("*.json"):
        d = load_json(f)
        styles[d.get("id") or f.stem] = d
    return defaults, profiles, platforms, styles


def workdir_out(workdir: Path, pack: dict) -> Path:
    suffix = "-" + pack["story_digest"][:10] if pack.get("story_digest") else ""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", pack.get("project", "pack"))
    out = workdir / f"{name}_{date.today():%Y%m%d}{suffix}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def font_path(defaults: dict) -> str:
    fp = find_font(defaults.get("font_candidates", []))
    if not fp:
        raise SystemExit("找不到中文字体：请在 config/default.json 的 "
                         "font_candidates 里加一条你机器上的字体路径")
    return fp


# ---------------------------------------------------------------- doctor

def cmd_doctor(args) -> int:
    ok = True
    say("[1] Python " + sys.version.split()[0])
    try:
        import PIL  # noqa: F401
        say(f"[2] Pillow {PIL.__version__}  ✅")
    except ImportError:
        ok = False
        say("[2] Pillow 未安装  ❌  → pip install Pillow")
    try:
        exe = sfx.find_ffmpeg()
        ver = sfx.run(["-version"]).stdout.splitlines()[0][:60]
        say(f"[3] ffmpeg {ver}  ✅  ({exe})")
    except Exception as exc:  # noqa: BLE001
        ok = False
        say(f"[3] ffmpeg 不可用  ❌  → {exc}")
    defaults, *_ = load_configs()
    fp = find_font(defaults.get("font_candidates", []))
    if fp:
        say(f"[4] 中文字体  ✅  {fp}")
    else:
        ok = False
        say("[4] 中文字体未找到  ❌  → 在 config/default.json 加字体路径")
    say("[5] 配置文件  " + ("✅" if (SKILL_DIR / "config" / "profiles.json").exists()
                          else "❌"))
    say("[6] 私有凭据目录 ~/.promo-pack/private/  " +
        ("（存在）" if (Path.home() / ".promo-pack" / "private").exists()
         else "（不存在，用 fetch-ifline/copy --llm 时才需要）"))
    say("结论：" + ("✅ 环境就绪" if ok else "❌ 有缺项，按上面提示补"))
    return 0 if ok else 1


# ---------------------------------------------------------------- init

PACK_TEMPLATE = {
    "project": "我的作品",
    "tagline": "一句话简介（钩子句）",
    "audience": "乙游/二创同人",
    "brand": {"name": "", "url": "", "attribution": "", "required": False},
    "style": "otome",
    "template": "auto",
    "images": [{"path": "materials/01.png", "caption": "这张图讲什么",
                "character": "角色A", "tone": "warm",
                "sprites": [], "speaker": "", "bg": ""}],
    "audio": [{"path": "materials/audios/a1.mp3", "for_index": 0}],
    "platforms": ["xhs"],
    "tag_pool": ["AI创作", "视觉小说", "galgame", "AI", "独立游戏"],
    "notes": "补充背景：这作品的梗/看点/发布时机",
}


def cmd_init(args) -> int:
    wd = Path(args.workdir).resolve()
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "materials").mkdir(exist_ok=True)
    pk = wd / "pack.json"
    if pk.exists() and not args.force:
        say(f"已存在 {pk}（--force 覆盖）")
    else:
        pk.write_text(json.dumps(PACK_TEMPLATE, ensure_ascii=False, indent=2), "utf-8")
        say(f"已生成 {pk}——把图片放进 materials/，填好路径/简介/受众后跑 plan")
    return 0


# ---------------------------------------------------------------- plan

def plan_shots(pack):
    if pack.get("edit_segments"):
        return pack["edit_segments"]
    shots = []
    hook = (pack.get("tagline") or "").strip()
    if hook:  # tagline 留空 = 不出钩子卡（不硬编一句）
        shots.append({"kind": "hook", "caption": hook, "title": pack.get("project", ""),
                      "seconds": max(2.5, min(6.0, len(hook) * 0.13 + 0.8)),
                      "audio": None})
    for i, im in enumerate(pack.get("images", [])):
        aud = next((a for a in pack.get("audio", [])
                    if a.get("for_index") == i), None)
        shots.append({
            "kind": "climax" if im.get("climax") else "line", "index": i, "src": im.get("path"),
            "caption": im.get("caption", ""), "speaker": im.get("speaker", ""),
            "character": im.get("character", ""), "tone": im.get("tone", "neutral"),
            "sprites": im.get("sprites", []), "bg": im.get("bg", ""),
            "audio": aud["path"] if aud else None,
            # 配音原文：check 用它校验「字幕=配音」，视频用它给打字机配速
            "voice_text": (aud or {}).get("text", ""),
            "seconds": im.get("seconds"), "source": im.get("source", {}),
        })
    brand = pack.get("brand") or {}
    question = (pack.get("question") or "").strip()  # 空=不问（问句必须与片中内容匹配）
    # 视觉小说选项界面（VN 辨识度最高的画面）：pack.choice 配了就插在落版前
    choice = pack.get("choice")
    if choice and choice.get("options"):
        last_bg = next((s.get("bg") or s.get("src") for s in reversed(shots)
                        if s.get("bg") or s.get("src")), "")
        shots.append({"kind": "choice", "caption": choice.get("prompt", "你的选择是？"),
                      "choices": choice["options"], "bg": last_bg,
                      "seconds": float(choice.get("seconds", 3.2)), "audio": None})
    shots.append({"kind": "outro", "caption": question,
                  "title": pack.get("project", ""),
                  # 视频落版：产品说明 + 品牌名（不写网址——网址放文案与置顶评论）
                  "subtitle": " · ".join(x for x in (
                      "可在线游玩的 AI 视觉小说",
                      brand.get("display") or brand.get("name") or "") if x),
                  "seconds": 3.5, "audio": None})
    if pack.get("story_digest"):
        for shot in shots:
            shot["story_digest"] = pack["story_digest"]
    return shots


def cmd_plan(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd)
    shots = plan_shots(pack)
    (wd / "shots.json").write_text(json.dumps(shots, ensure_ascii=False, indent=2),
                                   "utf-8")
    if pack.get("edit_segments"):
        cuts = sum(len(shot["cuts"]) for shot in shots)
        say(f"已生成 {wd/'shots.json'}（{len(shots)} 段、{cuts} 个画面）")
    else:
        say(f"已生成 {wd/'shots.json'}（{len(shots)} 镜头）")
        if pack.get("story_post"):
            say("当前按原图文页序合成。新推荐视频可按 references/directing.md 编写 video-edit.json。")
    return 0


# ---------------------------------------------------------------- images

def cmd_cover(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd, include_edit=False)
    if not pack.get("episode"):
        raise ValueError("cover 需要带 episode 的 storyboard.json 和同版编译稿")
    out = wd / "out" / "home"
    save_home(wd, pack["episode"], font_path(load_configs()[0]), out)
    say(f"[cover] 本地首页预览 → {out/'blind_review_home.md'}")
    return 0


def pack_cover(pack, width, height):
    source = pack["cover"]
    if pack.get("cover_layout"):
        from compose_screens import find_font as story_font, image_frame
        base = Path(pack["story_post"]).parent
        source, _ = image_frame(pack["cover_layout"], base, story_font(base, pack.get("cover_font")), 1)
    return blur_fill_cover(source, width, height)


def cmd_images(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd, images_only=True)
    defaults, profiles, platforms, _ = load_configs()
    fp = font_path(defaults)
    out = workdir_out(wd, pack)
    tag = f"《{pack.get('project','')}》"
    if pack.get("story_post"):
        from compose_screens import compose
        result = compose(pack["story_post"], output=out / "图文审核包")
        folder = Path(result["package"])
        manifest = load_json(folder / "manifest.json")
        files = [str(folder / row["path"]) for row in manifest["images"]]
        (out / "images_manifest.json").write_text(json.dumps({"xhs_34": files}, ensure_ascii=False, indent=2), "utf-8")
        say(f"[images] 顺序预览与审核单 → {folder}")
        return 0
    want = set(getattr(args, "profiles", None) or pack.get("profiles") or defaults.get("profiles"))
    images = pack.get("images", [])
    made_all: dict[str, list[str]] = {}
    for pname in sorted(want & set(profiles)):
        prof = profiles[pname]
        folder = out / ("images_34" if prof["w"] * 4 == prof["h"] * 3
                        else ("images_169" if prof["w"] * 9 == prof["h"] * 16
                              else "images_916"))
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.png"):  # 清掉上一轮，避免新旧混排
            old.unlink()
        made = []
        for i, im in enumerate(images, 1):
            shot = {**im, "tag": tag, "text": im.get("caption", "")}
            if shot.get("sprites"):
                img = compose_screen(prof, shot, fp)
            else:
                # 成品图模式：模糊铺底到画布 + caption 对话框
                base = {"bg": shot.get("bg") or shot.get("path"), "tag": tag,
                        "speaker": shot.get("speaker", ""),
                        "text": shot.get("caption", "")}
                img = compose_screen(prof, base, fp)
            name = f"{i:02d}_{(shot.get('character') or '画面')}.png"
            dest = folder / name
            img.save(dest)
            made.append(str(dest))
        # 角色卡（按立绘文件名分组，旁白等非角色不生成）
        seen: set[str] = set()
        for im in ([] if pack.get("story_digest") else images):
            for sp in im.get("sprites", []):
                stem = Path(sp["path"]).stem
                cname = sp.get("name") or stem.rsplit("_", 1)[0].split("·")[0].strip()
                if not cname or cname in ("旁白", "narration") or cname in seen:
                    continue
                seen.add(cname)
                card_dest = folder / f"card_{cname}.png"
                quote = next((row["caption"] for row in images if row.get("speaker") == cname
                              and row.get("caption") and row.get("source", {}).get("role", "quote") == "quote"), "")
                make_card(prof, sp["path"], cname, quote, fp).save(card_dest)
                made.append(str(card_dest))
        pv = out / f"preview_{pname}.jpg"
        make_preview(made, str(pv))
        made_all[pname] = made
        say(f"[images] {pname}: {len(made)} 张 → {folder}（拼贴自检 {pv}）")
    pack_out = out / "images_manifest.json"
    pack_out.write_text(json.dumps(made_all, ensure_ascii=False, indent=2), "utf-8")
    return 0


# ---------------------------------------------------------------- video

def _shot_seconds(shot, vcfg) -> float:
    if shot.get("audio"):
        if not Path(shot["audio"]).is_file():
            raise ValueError(f"缺少配音：{shot['audio']}")
        d = sfx.audio_duration(shot["audio"])
        if d <= 0:
            raise ValueError(f"无法读取配音时长：{shot['audio']}")
        return d + vcfg.get("tail_pad", 0.35)
    return shot.get("seconds") or 2.8


def _shot_base(shot, prof, fp, style, tag: str = "") -> "object":
    kind = shot["kind"]
    if kind == "hook":
        w, h = prof["w"], prof["h"]
        return Image.new("RGB", (w, h), (8, 9, 16))
    if kind == "outro":
        return motion.outro_bg(prof["w"], prof["h"])
    if kind == "choice":
        # 选项界面底：背景重度虚化+压暗（按钮才是主角）
        w, h = prof["w"], prof["h"]
        bgp = shot.get("bg") or ""
        if bgp and Path(bgp).exists():
            im = load_cover(bgp, w, h).filter(ImageFilter.GaussianBlur(20))
            shade = Image.new("RGBA", (w, h), (8, 10, 18, 140))
            rgba = im.convert("RGBA")
            rgba.alpha_composite(shade)
            return rgba.convert("RGB")
        return Image.new("RGB", (w, h), (10, 12, 20))
    # line/climax：VN 合成或成品图（with_text=False——打字机由逐帧覆盖层画）
    if shot.get("sprites"):
        return compose_screen(prof, {**shot, "tag": tag}, fp, with_text=False)
    base = {"bg_cover": shot.get("bg") or shot.get("src") or "", "tag": "",
            "speaker": shot.get("speaker", ""), "text": shot.get("caption", "")}
    return compose_screen(prof, {**base, "tag": tag}, fp, with_text=False)


def video_seconds_limit(vcfg, sop_mode):
    return 75 if sop_mode in {"story_be_cta", "story_cta"} else float(vcfg.get("max_seconds", 60))


def render_directed_video(pack, shots, prof, fp, style, vcfg, out, cache):
    from tempfile import TemporaryDirectory
    from video_edit import compose_audio, cut_frames, frames, timing, validate_double_be_sop

    fps = int(vcfg.get("fps", 30))
    sop_mode = pack.get("sop_mode")
    counts = timing(shots, fps, video_seconds_limit(vcfg, sop_mode))
    sop_report = None
    if sop_mode in {"be_rewrite", "double_be_rewrite", "story_be_cta", "story_cta"}:
        sop_report = validate_double_be_sop(shots, counts, fps, sop_mode=sop_mode)
        if not sop_report["ok"]:
            raise ValueError(f"{sop_mode} SOP 校验未通过：" + "；".join(sop_report["errors"]))
    cache.mkdir(parents=True, exist_ok=True)
    mp4 = out / "video" / "promo.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="cut-", dir=cache) as folder:
        tmp = Path(folder)
        track = compose_audio(shots, counts, fps, pack["edit_music"], tmp)
        staged = tmp / "promo.mp4"
        stream = frames(shots, counts, fps, prof, fp, pack["edit_accent"],
                        lambda shot: _shot_base(shot, prof, fp, style),
                        theme_id=pack.get("edit_theme") or pack.get("theme", "noir_cinema"))
        sfx.encode_frames_pipe(stream, prof["w"], prof["h"], fps, track, staged,
                               crf=int(vcfg.get("crf", 20)), total_frames=sum(counts))
        images = []
        offset = 0
        timeline = ["# 剪辑时间表", "",
                    "| 画面时间（秒） | 这一镜的任务 | 图像 | 字幕 | 配乐 |",
                    "| --- | --- | --- | --- | --- |"]
        for shot, length in zip(shots, counts):
            purpose = shot["purpose"].replace("|", "｜").replace("\n", " ")
            for cut, start, end in cut_frames(shot, length):
                a, b = (offset + start) / fps, (offset + end) / fps
                preview = tmp / f"frame-{len(images):02d}.jpg"
                sfx.run_checked(["-ss", f"{(a+b)/2:.5f}", "-i", str(staged), "-frames:v", "1",
                                 "-vf", "scale=440:-2", str(preview)], what="剪辑分镜预览")
                images.append(str(preview))
                media = cut["video"] or cut["image"]
                label = Path(media).stem if media else "对应叙事页"
                timeline.append(f"| {a:.2f}–{b:.2f} | {purpose} | {label.replace('|', '｜')} | "
                                f"{cut['caption']} | {shot['music_level']:.2f} |")
            offset += length
        make_preview(images, str(out / "storyboard.jpg"), thumb_w=270, cols=4)
        if sop_report is not None:
            if sop_mode == "story_cta":
                timeline += ["", "## 线性短剧", "",
                             f"- 本集时长 {sop_report['metrics']['total_seconds']} 秒",
                             f"- 片尾引导从 {sop_report['metrics']['cta_start_seconds']} 秒开始",
                             "- [ ] 遮住片尾也能讲清人物的行动、后果和反应；引导接在结果之后。",
                             *(f"- ⚠️ {warn}" for warn in sop_report["warnings"])]
            elif sop_mode == "story_be_cta":
                timeline += [
                    "", "## 全视频故事 → 坏结局 → 平台弹窗 SOP 质检", "",
                    f"- 总时长：{sop_report['metrics']['total_seconds']}s（推荐 45–65s，上限 75s）",
                    f"- 切镜密度：{sop_report['metrics'].get('total_cuts', 0)} 刀（平均 {sop_report['metrics'].get('avg_cut_seconds', 0)}s/刀）",
                    f"- 真实画面切镜：{sop_report['metrics'].get('visual_cuts', 0)} 刀（平均 {sop_report['metrics'].get('avg_visual_cut_seconds', 0)}s/刀；伪切 {sop_report['metrics'].get('fake_cuts', 0)} 处）",
                    f"- 无对白静默占比：{sop_report['metrics'].get('silent_seconds', 0)}s（{round(sop_report['metrics'].get('silent_ratio', 0) * 100)}%，建议 ≤ 25%）",
                    f"- 全视频片段占比：{round(sop_report['metrics']['video_cut_ratio'] * 100)}%",
                    f"- 选项露出时刻：{sop_report['metrics']['choice_start_seconds']}s",
                    f"- 互动选错时刻：{sop_report['metrics']['choice_selected_seconds']}s",
                    f"- 坏结局爆发时刻：{sop_report['metrics']['be_start_seconds']}s（坏结局数量：{sop_report['metrics']['be_count']} 个）",
                    f"- 结尾平台弹窗露出时刻：{sop_report['metrics']['cta_start_seconds']}s",
                ]
                for warn in sop_report["warnings"]:
                    timeline.append(f"- ⚠️ {warn}")
                if pack.get("comment_seed"):
                    timeline += ["", "### 评论区冷启动置顶话术", "", pack["comment_seed"]]
                timeline += [
                    "", "### 上线前必查清单", "",
                    "- [ ] 前 3 秒无片头、无 Logo、无平台弹窗，直接进入故事表演",
                    "- [ ] 关键转折处 `choice_overlay` 选项字号清晰、故意选错点击反馈明确",
                    "- [ ] 坏结局之前故事因果完整，观众能共情为何憋屈",
                    "- [ ] 结尾 `cta_card` 避开底部 22% 与右侧 15% 平台 UI 遮挡区",
                    "- [ ] 引导回到本集抉择；若承诺直达、重选或改写，已实测对应入口。",
                ]
            else:
                timeline += [
                    "", "## 坏结局 + 平台改写 SOP 质检", "",
                    f"- 总时长：{sop_report['metrics']['total_seconds']}s（单BE推荐 25–38s，双BE推荐 35–45s，上限 50s）",
                    f"- 实时改写/好选项引导露出时刻：{sop_report['metrics']['rewrite_start_seconds']}s",
                    f"- 坏结局数量：{sop_report['metrics']['be_count']} 个",
                ]
                for warn in sop_report["warnings"]:
                    timeline.append(f"- ⚠️ {warn}")
                if pack.get("comment_seed"):
                    timeline += ["", "### 评论区冷启动置顶话术", "", pack["comment_seed"]]
                timeline += [
                    "", "### 上线前 8 项必查", "",
                    "- [ ] 前 3 秒无片头、无 Logo，第一眼看懂危机",
                    "- [ ] 总时长 <= 45 秒，无超过 2 秒的静音或静态冷场",
                    "- [ ] 坏结局（1 个高冲击或 2 个递进）憋屈/意难平情绪充分",
                    "- [ ] `if_line` 输入框/好选项引导在手机竖屏清晰可读",
                    "- [ ] 实时改写新结局只演反转起势，把做出好结局的机会留给平台用户",
                    "- [ ] 核心字幕、选项与输入框避开底部 22% 与右侧 15% 平台 UI 遮挡区",
                    "- [ ] 手机实测点击主页链接 3 秒直达同款节点且免登录首体验",
                    "- [ ] 评论区已备好置顶互动引导评论",
                ]
        (out / "剪辑时间表.md").write_text("\n".join(timeline) + "\n", "utf-8")
        if not pack.get("episode"):
            cover_dir = out / "covers"
            cover_dir.mkdir(exist_ok=True)
            if pack.get("cover"):
                cover = pack_cover(pack, prof["w"], prof["h"])
            else:
                from render import draw_cover
                original = next((shot for shot in shots if shot.get("scene")), pack["images"][0])
                cover = draw_cover(_shot_base({**original, "kind": "line"}, prof, fp, style), pack["project"], fp)
            cover.save(cover_dir / "cover_1.png")
        import os
        # Publish the rendered file only after all cuts and previews were generated.
        os.replace(staged, mp4)
    say(f"[video] {mp4} · {len(images)} 个画面 · {sum(counts) / fps:.1f}s")
    return 0


def _animatic_placeholder(dest: Path, w: int, h: int, label: str, purpose: str, fp: str) -> str:
    from PIL import ImageDraw, ImageFont
    from render import get_font, wrap

    im = Image.new("RGB", (w, h), (16, 20, 30))
    draw = ImageDraw.Draw(im)
    try:
        title_font = get_font(fp, max(28, w // 22)) if fp else ImageFont.load_default()
        body_font = get_font(fp, max(22, w // 28)) if fp else ImageFont.load_default()
    except OSError:
        title_font = body_font = ImageFont.load_default()
    draw.text((w // 12, h // 4), f"ANIMATIC · {label}", fill=(212, 184, 140), font=title_font)
    y = h // 4 + max(56, w // 14)
    for line in wrap(purpose or "待生成视频片段", body_font, int(w * 0.82))[:6]:
        draw.text((w // 12, y), line, fill=(226, 232, 240), font=body_font)
        y += max(36, w // 20)
    im.save(dest)
    return str(dest)


def build_animatic_edit(workdir: Path, edit_data: dict, storyboard_data: dict | None,
                        tmp: Path, *, w: int = 720, h: int = 1280, fp: str = "") -> dict:
    """Use shot-specific art only. A face, swatch or background is not a storyboard frame."""
    boards = {}
    if isinstance(storyboard_data, dict):
        for row in storyboard_data.get("shots") or []:
            if not isinstance(row, dict):
                continue
            vid = str(row.get("video") or "").strip().replace("\\", "/")
            if not vid:
                continue
            boards[vid] = row

    out_data = json.loads(json.dumps(edit_data, ensure_ascii=False))
    placeholder_idx = 0
    for seg_idx, seg in enumerate(out_data.get("segments") or [], 1):
        for cut_idx, cut in enumerate(seg.get("shots") or [], 1):
            vid = str(cut.get("video") or "").strip()
            if not vid:
                continue
            vid_path = (workdir / vid).resolve()
            if vid_path.is_file():
                continue
            norm = vid.replace("\\", "/")
            row = boards.get(norm, {})
            v_p = Path(norm)
            name = "frame_" + v_p.stem[5:] if v_p.stem.startswith("clip_") else v_p.stem + "_frame"
            derived = (workdir / v_p.with_name(name + ".png")).resolve()
            still_path = str(derived) if derived.is_file() and (not row or row.get("prompt_frame")) else None
            if still_path is None and row.get("animatic_frame"):
                preview = (workdir / row["animatic_frame"]).resolve()
                if not preview.is_file():
                    raise ValueError(f"找不到预演分镜图 {preview}")
                still_path = str(preview)
            if still_path is None:
                placeholder_idx += 1
                ph = tmp / f"animatic_ph_{placeholder_idx:02d}.png"
                # A shot synopsis can give away the answer before the selection lights up.
                action = row.get("on_screen")
                if seg.get("stage") == "choice" or cut.get("choice_overlay"):
                    action = row.get("choice_setup")
                label = f"S{seg_idx}.{cut_idx} 占位"
                still_path = _animatic_placeholder(ph, w, h, label, action or "待补分镜图，仅供试时长", fp)
            cut.pop("video", None)
            cut.pop("start", None)
            cut.pop("clip_gain", None)
            cut["clip_audio"] = False
            cut["image"] = still_path
    if placeholder_idx:
        say(f"[animatic] {placeholder_idx} 处缺少镜头画面，已标注占位。请在素材到位后复核实际动作和遮挡。")
    return out_data


def cmd_animatic(args) -> int:
    """用静图+真实配音+字幕+选项卡快速导出 Animatic 节奏预演片（out/video/animatic.mp4）。"""
    from tempfile import TemporaryDirectory
    from video_edit import compose_audio, frames, read_edit, timing

    wd = Path(args.workdir).resolve()
    edit_file = wd / "video-edit.json"
    if not edit_file.is_file():
        raise ValueError(f"缺少 {edit_file}，请先运行 compile_storyboard.py")
    edit_raw = load_json(edit_file)
    sb_file = wd / "storyboard.json"
    sb_raw = load_json(sb_file) if sb_file.is_file() else None

    defaults, profiles, _platforms, styles = load_configs()
    fp = font_path(defaults)
    vcfg = defaults.get("video", {})
    prof = profiles[getattr(args, "profile", None) or "vertical_916"]
    fps = int(vcfg.get("fps", 30))
    # Minimal pack shim so animatic can run even before post.json/images are ready.
    pack = read_pack(wd, images_only=True, include_edit=False) if (wd / "post.json").is_file() or "episode" in edit_raw else {
        "project": wd.name, "style": "otome", "theme": edit_raw.get("theme", "noir_cinema"),
        "story_digest": "animatic", "images": [], "audio": [],
    }
    style = styles.get(pack.get("style", "otome"), styles["otome"])
    out = wd / "out"
    cache = wd / ".promo-cache" / "animatic"
    cache.mkdir(parents=True, exist_ok=True)
    mp4 = out / "video" / "animatic.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="animatic-", dir=cache) as folder:
        tmp = Path(folder)
        anim_edit = build_animatic_edit(wd, edit_raw, sb_raw, tmp, w=prof["w"], h=prof["h"], fp=fp)
        anim_json = tmp / "animatic-edit.json"
        # Resolve relative asset paths against workdir before writing into tmp
        if anim_edit.get("music") and not Path(anim_edit["music"]).is_absolute():
            anim_edit["music"] = str((wd / anim_edit["music"]).resolve())
        for seg in anim_edit.get("segments") or []:
            if seg.get("audio") and not Path(seg["audio"]).is_absolute():
                seg["audio"] = str((wd / seg["audio"]).resolve())
            for cue in seg.get("effects") or []:
                if cue.get("path") and not Path(cue["path"]).is_absolute():
                    cue["path"] = str((wd / cue["path"]).resolve())
            for cut in seg.get("shots") or []:
                for k in ("image", "video"):
                    if cut.get(k) and not Path(cut[k]).is_absolute():
                        cut[k] = str((wd / cut[k]).resolve())
        anim_json.write_text(json.dumps(anim_edit, ensure_ascii=False, indent=2), encoding="utf-8")
        parsed = read_edit(anim_json, pack)
        shots = plan_shots({**pack, **parsed})
        counts = timing(shots, fps, video_seconds_limit(vcfg, parsed.get("sop_mode")))
        track = compose_audio(shots, counts, fps, parsed["edit_music"], tmp)
        staged = tmp / "animatic.mp4"
        stream = frames(shots, counts, fps, prof, fp, parsed["edit_accent"],
                        lambda shot: _shot_base(shot, prof, fp, style),
                        theme_id=parsed.get("edit_theme") or pack.get("theme", "noir_cinema"))
        sfx.encode_frames_pipe(stream, prof["w"], prof["h"], fps, track, staged,
                               crf=int(vcfg.get("crf", 24)), total_frames=sum(counts))
        import os
        os.replace(staged, mp4)
    say(f"[animatic] {mp4} · {len(shots)} 段 · {sum(counts) / fps:.1f}s")
    return 0


def cmd_video(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd)
    shots = load_json(wd / "shots.json")
    defaults, profiles, platforms, styles = load_configs()
    fp = font_path(defaults)
    vcfg = defaults.get("video", {})
    style = styles.get(pack.get("style", "otome"), styles["otome"])
    prof = profiles[getattr(args, "profile", None) or "vertical_916"]
    out = workdir_out(wd, pack)
    tmp = wd / ".promo-cache" / out.name
    tmp.mkdir(parents=True, exist_ok=True)

    fps = int(vcfg.get("fps", 30))
    total_cap = float(vcfg.get("max_seconds", 60))

    if pack.get("story_digest") and shots != plan_shots(pack):
        raise ValueError("介绍稿已修改，请重新执行 plan")
    if pack.get("episode"):
        save_home(wd, pack["episode"], fp, out)
    if pack.get("edit_segments"):
        return render_directed_video(pack, shots, prof, fp, style, vcfg, out, tmp)
    # 保留原句及反应镜头的完整时长。
    durs = []
    for s in shots:
        d = _shot_seconds(s, vcfg)
        durs.append(d)
    if sum(durs) > total_cap:
        raise ValueError(f"介绍词共 {sum(durs):.1f}s，超过 {total_cap}s。请选完整短句或缩编解说后重新 plan")

    # ---- 音轨：逐镜生成段（配音混到新文件——ffmpeg 就地读写同一文件会被截断成静音）
    seg_files: list[Path] = []
    sfx_heart = sfx_chime = sfx_drum = None
    try:
        sfx_chime = sfx.sfx_chime(tmp)
        sfx_heart = sfx.sfx_heartbeat(tmp)
        sfx_drum = sfx.sfx_drum(tmp)
    except Exception as exc:  # noqa: BLE001
        say(f"[video] ⚠️ 音效合成失败（跳过音效）：{exc}")

    for i, (shot, dur) in enumerate(zip(shots, durs)):
        seg = tmp / f"seg_{i:02d}.wav"
        voice = shot.get("audio")
        if voice and Path(voice).exists():
            base_seg = tmp / f"seg_base_{i:02d}.wav"
            sfx.silence(base_seg, dur)
            comp = ["-i", str(base_seg), "-i", str(voice)]
            fc = ("[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"apad=whole_dur={dur:.3f}[v];"
                  "[0:a][v]amix=inputs=2:duration=first:normalize=0[a]")
            if shot["kind"] == "climax" and sfx_heart:
                comp += ["-i", str(sfx_heart)]
                fc = ("[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"apad=whole_dur={dur:.3f}[v];"
                      "[2:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"volume=0.4,apad=whole_dur={dur:.3f}[h];"
                      "[0:a][v][h]amix=inputs=3:duration=first:normalize=0[a]")
            sfx.run_checked([*comp, "-filter_complex", fc, "-map", "[a]",
                             "-t", f"{dur:.3f}", "-c:a", "pcm_s16le", str(seg)],
                            what=f"配音混合 seg{i}")
            base_seg.unlink(missing_ok=True)
        else:
            src = None
            if shot["kind"] in ("hook", "choice") and sfx_chime:
                src = sfx_chime
            elif shot["kind"] == "outro" and sfx_drum:
                src = sfx_drum
            if src:
                sfx.run_checked(["-i", str(src), "-af",
                                 f"aresample=48000,aformat=channel_layouts=stereo,apad=whole_dur={dur:.3f},volume=0.9",
                                 "-t", f"{dur:.3f}", "-c:a", "pcm_s16le", str(seg)],
                                what=f"音效段 seg{i}")
            else:
                sfx.silence(seg, dur)
        seg_files.append(seg)

    # ---- 拼接 + 响度验证（旧 track 先删，防复用陈旧文件）
    audio_track = tmp / "track.wav"
    audio_track.unlink(missing_ok=True)
    sfx.mix_concat(seg_files, audio_track)
    loud_ok, mean_db = sfx.audio_loudness(audio_track)
    if not loud_ok:
        raise RuntimeError(f"音轨近乎静音（mean {mean_db} dB）——配音链路有 bug，拒绝出片")
    say(f"[video] 音轨响度 mean {mean_db} dB ✅（含配音/音效）")

    # ---- BGM：合成 pad 循环垫底（自产音源无版权），配音不衰减
    mix_in = audio_track
    if vcfg.get("bgm", True):
        try:
            bgm_vol = float(vcfg.get("bgm_volume", 0.45))
            total = sum(durs)
            loop = sfx.make_bgm_loop(tmp)
            bgm_full = tmp / "bgm_full.wav"
            fade_st = max(0.0, total - 1.5)
            sfx.run_checked(
                ["-stream_loop", "-1", "-i", str(loop), "-t", f"{total:.3f}",
                 "-af", f"aresample=48000,aformat=channel_layouts=stereo,"
                        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_st:.2f}:d=1.5,"
                        f"volume={bgm_vol}",
                 "-c:a", "pcm_s16le", str(bgm_full)], what="BGM 全长生成")
            final_track = tmp / "track_final.wav"
            gain = sfx.mix_under_voice(audio_track, bgm_full, [s["audio"] for s in shots if s.get("audio")], final_track)
            loud_ok2, mean_db2 = sfx.audio_loudness(final_track)
            if loud_ok2:
                mix_in = final_track
                say(f"[video] BGM 已垫底（音量 {bgm_vol}，人声混音补偿 {gain:.1f} dB）✅")
            else:
                say(f"[video] ⚠️ BGM 混音后异常静音，退回纯配音轨")
        except Exception as exc:  # noqa: BLE001
            say(f"[video] ⚠️ BGM 生成失败（跳过，仅配音）：{exc}")

    # ---- 帧生成 + 编码（管道）
    w, h = prof["w"], prof["h"]
    tones = style.get("color_tones", {})
    frames_total = int(sum(durs) * fps)
    say(f"[video] {frames_total} 帧 @ {fps}fps，总长 {sum(durs):.1f}s → 编码中…")

    def frame_iter():
        vn_cfg = style.get("vn", {})
        fade = float(vn_cfg.get("fade", 0.12))
        for si, (shot, dur) in enumerate(zip(shots, durs)):
            kind = shot["kind"]
            caption = shot.get("caption", "") if kind in ("hook", "outro", "choice") else ""
            per = style.get("text_reveal", {}).get("per_char_seconds", 0.08)
            n = max(1, round(dur * fps))
            # line/climax：底图不带字，逐帧画对话框滑入+打字机+▼（VN 标志动效）
            if kind in ("line", "climax"):
                base = _shot_base(shot, prof, fp, style)
                from render import compose_overlay
                tag_layer = compose_overlay(prof, {"tag": f"《{pack.get('project', '')}》"}, fp)
                cfg = dict(vn_cfg)
                cfg["instant"] = shot.get("source", {}).get("role") == "commentary"
                vtxt = shot.get("voice_text") or shot.get("caption", "")
                # 打字机配速贴着配音走：说完时字也打完（声画同步的"字随声动"）
                if shot.get("audio") and vtxt:
                    vdur = dur - float(vcfg.get("tail_pad", 0.35))
                    if vdur > 0.5:
                        cfg["type_per_char"] = max(0.001, min(0.2, vdur * 0.9 / len(vtxt)))
                for f in range(n):
                    t = f / fps
                    art = motion.compose_frame(kind, base, t, dur, style, prof, fp,
                                               tone_rgb=tones.get(shot.get("tone", "neutral")), seed=7 + si)
                    art = art.convert("RGBA")
                    art.alpha_composite(tag_layer)
                    fr = motion.vn_overlay_frame(art, prof, shot.get("speaker", ""),
                                                 shot.get("caption", ""), t, fp, cfg)
                    fr = motion.fade_edges(fr, t, dur, fade)
                    if fr.size != (w, h):
                        fr = fr.resize((w, h))
                    yield fr.tobytes()
                continue
            # 其余 kind：整帧底图 + compose_frame（outro 文字层最后画）
            base = _shot_base(shot, prof, fp, style,
                              tag=f"《{pack.get('project', '')}》")
            for f in range(n):
                t = f / fps
                chars = min(len(caption), int(t / per) + (1 if caption else 0)) \
                    if caption else 0
                fr = motion.compose_frame(
                    kind, base, t, dur, style, prof, fp,
                    caption=caption, caption_chars=chars,
                    tone_rgb=tones.get(shot.get("tone", "neutral")),
                    title=shot.get("title", ""),
                    subtitle=shot.get("subtitle", shot.get("url", "")),
                    choices=shot.get("choices"), seed=7 + si)
                if kind == "choice":
                    fr = motion.fade_edges(fr, t, dur, fade)
                if fr.size != (w, h):
                    fr = fr.resize((w, h))
                yield fr.tobytes()

    mp4 = out / "video" / "promo.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    sfx.encode_frames_pipe(frame_iter(), w, h, fps, mix_in, mp4,
                           crf=int(vcfg.get("crf", 20)), total_frames=frames_total)
    say(f"[video] ✅ {mp4}（{time.time()-t0:.0f}s）")

    # ---- 封面三选 + storyboard
    covers = out / "covers"
    covers.mkdir(exist_ok=True)
    info = sfx.probe(str(mp4))
    # 静态封面始终排完整标题，绝不从正在打字的画面截半句话。
    from render import draw_cover
    candidates = [s for s in shots if s["kind"] in {"line", "climax"}]
    for old in covers.glob("cover_*.png"):
        old.unlink()
    cover_count = 0
    if pack.get("cover"):
        pack_cover(pack, w, h).save(covers / "cover_1.png")
        cover_count = 1
    else:
        for i in dict.fromkeys([0, len(candidates) // 2, len(candidates) - 1]):
            if not candidates:
                break
            art = _shot_base(candidates[i], prof, fp, style)
            title = pack.get("tagline") or pack["project"]
            cover_count += 1
            draw_cover(art, title, fp).save(covers / f"cover_{cover_count}.png")
    # storyboard：每镜取一帧拼贴
    sb_imgs = []
    for i, (shot, dur) in enumerate(zip(shots, durs)):
        tt = sum(durs[:i]) + max(0, dur - min(0.22, dur / 3))
        p = tmp / f"sb_{i:02d}.png"
        sfx.run(["-ss", f"{tt:.2f}", "-i", str(mp4), "-frames:v", "1", str(p)])
        if p.exists():
            sb_imgs.append(str(p))
    if sb_imgs:
        make_preview(sb_imgs, str(out / "storyboard.jpg"), thumb_w=270, cols=4)
    say(f"[video] 封面 {cover_count} 张 → {covers}；分镜表 → storyboard.jpg")
    say(f"[video] 规格：{info.get('size')} {info.get('video')} / "
        f"音频 {info.get('audio')} / 时长 {info.get('duration') and round(info['duration'],1)}s")
    # 清理临时段（保留 track 备用）
    for f in seg_files:
        f.unlink(missing_ok=True)
    return 0


# ---------------------------------------------------------------- copy

def episode_invitation(pack):
    card = pack["edit_segments"][-1]["cuts"][-1]["cta_card"]
    return " / ".join(card[k] for k in ("brand", "title", "subtitle", "prompt", "button") if card[k])


def cmd_copy(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd)
    defaults, profiles, platforms, _ = load_configs()
    out = workdir_out(wd, pack)
    if args.llm and not pack.get("post"):
        say("⚠️ copy --llm 会调用大模型（花配额）。开始…")
    if pack.get("post"):
        post = pack["post"]
        results = {pack["platforms"][0]: {"source": "作品介绍定稿", "titles": [post["title"]],
                   "body": post["note"], "tags": post["tags"]}}
    else:
        results = build_copy(pack, defaults.get("llm", {}), platforms, dry_run=not args.llm)
    folder = out / "copy"
    folder.mkdir(parents=True, exist_ok=True)
    drafts = []
    for pid, data in results.items():
        pcfg = platforms.get(pid, {})
        lines = [f"# {pcfg.get('label', pid)}文案（来源：{data['source']}）", ""]
        for j, t in enumerate(data.get("titles", []), 1):
            mark = "（推荐）" if j == 1 else f"（备选{j}）"
            lines.append(f"## 标题{mark}　{len(t)}字")
            lines.append(t)
            lines.append("")
        lines += ["## 正文（直接整段复制）", "", "```", data.get("body", ""), "```", "",
                  "## 话题", " ".join(f"#{t}" for t in data.get("tags", []))]
        target = folder / f"{pid}.md"
        if data["source"].startswith("template"):
            target = wd / "文案草稿" / f"{pid}.md"
            target.parent.mkdir(exist_ok=True)
            drafts.append(pid)
        target.write_text("\n".join(lines), "utf-8")
        say(f"[copy] {pid} → {target}（{data['source']}）")
    if drafts:
        say("模板仅存工作目录。请在 pack.json 的 final_copy 填各平台成稿，再运行 copy、check。")
        return 1
    # 发布单骨架
    pub = [f"# 发布单 · {pack.get('project','')} · {date.today():%Y-%m-%d}", "",
           "[打开成片](video/promo.mp4) · [查看封面](covers/cover_1.png) · [查看分镜](storyboard.jpg)", ""]
    if pack.get("edit_segments"):
        pub += ["[查看剪辑时间表](剪辑时间表.md)", ""]
    if pack.get("episode"):
        pub += ["[只看首页](blind_review_home.md) · [手机缩略图](covers/home.jpg)", "",
                "片尾引导　" + episode_invitation(pack), "",
                "- [ ] 只看封面和标题，能说出谁遇到了什么事。",
                "- [ ] 展开简介，知道主角想保住什么、难在哪里、想看什么结果。",
                "- [ ] 成片演出了标题承诺的事，未把其他路线写成这集结局。",
                "- [ ] 片尾和正文推荐的 if_line 体验与实际入口相符。",
                "", "本地待审。机检不代表盲审通过或用户授权发布。", ""]
    manifest_file = out / "images_manifest.json"
    if manifest_file.is_file():
        grouped = load_json(manifest_file)
        if pack.get("story_post") and grouped.get("xhs_34"):
            carousel = Path(grouped["xhs_34"][0]).parent.parent.relative_to(out).as_posix()
            pub += [f"[图文顺序预览](<{carousel}/preview.jpg>) · [图文发布审核单](<{carousel}/发布审核单.md>)", ""]
        else:
            pub += ["[图片顺序与文件清单](images_manifest.json)", ""]
    brand = pack.get("brand") or {}
    if brand.get("url"):
        pub += [f"- 置顶自评（发布后手动评论并置顶）：{brand.get('pinned_comment') or '在线试玩：' + brand['url']}", ""]
    pub += ["## 发布前审核", "", "请核对封面、完整成片、图序、标题、正文、话题和目标账号。任何修改后须重新审核。"]
    for pid in results:
        pub += ["", f"### {platforms.get(pid, {}).get('label', pid)}", "",
                f"目标账号：{(pack.get('post') or {}).get('account') or '待用户核对'}", "",
                (folder / f"{pid}.md").read_text("utf-8")]
    pub += ["", "## 机检结果", "", "（跑 check 回填）"]
    (out / "发布单.md").write_text("\n".join(pub), "utf-8")
    say(f"[copy] 发布单骨架 → {out/'发布单.md'}")
    return 0


# ---------------------------------------------------------------- check

PAIRS = [("「", "」"), ("『", "』"), ("《", "》"), ("（", "）"), ("(", ")")]


def text_checks(text: str) -> list[str]:
    issues = []
    for a, b in PAIRS:
        if text.count(a) != text.count(b):
            issues.append(f"括号不配对：{a}…{b}（{text.count(a)} vs {text.count(b)}）")
    bad = [c for c in text if ord(c) < 32 and c != "\n"]
    if bad:
        issues.append(f"含控制字符 {len(bad)} 个")
    return issues


def video_public_text(shots):
    for i, shot in enumerate(shots, 1):
        where = f"视频第 {i} 段"
        for key in ("caption", "title", "subtitle"):
            if shot.get(key):
                yield where, shot[key]
        if shot.get("caption") and shot.get("speaker"):
            yield where, shot["speaker"]
        for choice in shot.get("choices", []):
            yield where, choice
        for j, cut in enumerate(shot.get("cuts", []), 1):
            cut_where = f"{where}第 {j} 镜"
            if cut.get("headline"):
                yield f"{cut_where}题字", cut["headline"]
            if cut.get("subtitle"):
                yield f"{cut_where}字幕", cut["subtitle"]
            if cut.get("speaker"):
                yield f"{cut_where}说话人", cut["speaker"]
            if cut.get("context_hook"):
                yield f"{cut_where}导读", cut["context_hook"]
            if cut.get("rewind_label"):
                yield f"{cut_where}倒带标签", cut["rewind_label"]
            stamp = cut.get("stamp")
            if isinstance(stamp, dict):
                for key in ("badge", "title"):
                    if stamp.get(key):
                        yield f"{cut_where}印章", stamp[key]
            rb = cut.get("rewrite_box")
            if isinstance(rb, dict):
                for key in ("brand", "prompt", "status"):
                    if rb.get(key):
                        yield f"{cut_where}改写框", rb[key]
            co = cut.get("choice_overlay")
            if isinstance(co, dict):
                for key in ("prompt", "badge"):
                    if co.get(key):
                        yield f"{cut_where}选项框", co[key]
                for opt in co.get("options", []):
                    if isinstance(opt, dict) and opt.get("text"):
                        yield f"{cut_where}选项", opt["text"]
            cc = cut.get("cta_card")
            if isinstance(cc, dict):
                for key in ("brand", "title", "subtitle", "prompt", "button"):
                    if cc.get(key):
                        yield f"{cut_where}弹窗", cc[key]


def ledger_dialogue_issues(wd: Path, shots: list) -> list[str]:
    """Fail when a burned subtitle no longer matches the clip's generation ledger."""
    import hashlib
    ledger = wd / "assets" / "generation_ledger.jsonl"
    latest: dict[str, dict] = {}
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            name = Path(str(row.get("output") or "")).name
            if name:
                latest[name] = row
    issues = []
    seen: set[str] = set()
    for shot in shots:
        for cut in shot.get("cuts") or []:
            subtitle = (cut.get("subtitle") or "").strip()
            video = cut.get("video")
            if not subtitle or not video or not cut.get("clip_audio"):
                continue
            name = Path(str(video)).name
            if name in seen:
                continue
            seen.add(name)
            row = latest.get(name)
            if row is None:
                issues.append(f"{name} 没有生成账本")
                continue
            expect = hashlib.sha256(subtitle.encode("utf-8")).hexdigest()
            if row.get("dialogue_sha256") != expect:
                issues.append(f"{name} 字幕与生成时台词不一致")
    return issues


def cmd_check(args) -> int:
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd)
    defaults, profiles, platforms, _ = load_configs()
    out = workdir_out(wd, pack)
    results: list[tuple[str, bool, str]] = []

    def chk(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    video_only = getattr(args, "video_only", False)
    manifest = out / "images_manifest.json"
    made = {}
    if not video_only and not pack.get("episode"):
        made = load_json(manifest, default={}) if manifest.exists() else {}
        chk("图片清单", bool(made), "缺少图片清单" if not made else "")
    for pname, files in made.items():
        prof = profiles.get(pname, {})
        n = len(files)
        if pack.get("story_post") and n:
            from compose_screens import verify_package
            folder = Path(files[0]).parent.parent
            verify_package(folder)
            original = load_json(folder / "manifest.json")
            ordered = [str(folder / row["path"]) for row in original["images"]]
            chk(f"图片[{pname}] 与图文审核包同序", files == ordered, f"{n} 张")
        elif pack.get("story_post"):
            chk(f"图片[{pname}] 与图文审核包同序", False, "缺少已渲染的图文页")
        else:
            chk(f"图片[{pname}] 数量 3-18", 3 <= n <= 18, f"{n} 张")
        from PIL import Image
        bad = 0
        for f in files:
            with Image.open(f) as im:
                if im.size != (prof.get("w"), prof.get("h")):
                    bad += 1
        chk(f"图片[{pname}] 尺寸 {prof.get('w')}x{prof.get('h')}", bad == 0,
            f"{bad} 张不符")

    mp4 = out / "video" / "promo.mp4"
    if mp4.exists():
        info = sfx.probe(str(mp4))
        vprof = profiles.get("vertical_916", {})
        chk("视频分辨率 1080x1920", info.get("size") == "1080x1920",
            str(info.get("size")))
        chk("视频编码 h264", "h264" in (info.get("video") or "").lower(),
            str(info.get("video")))
        chk("视频有 AAC 音轨", "aac" in (info.get("audio") or "").lower(),
            str(info.get("audio")))
        d = info.get("duration") or 0
        mode = pack.get("sop_mode")
        limit = video_seconds_limit(defaults["video"], mode)
        tolerance = 1 / defaults["video"].get("fps", 30) if mode in {"story_be_cta", "story_cta"} else 1
        chk(f"视频时长 ≤{limit:g}s", d <= limit + tolerance,
            f"{d:.1f}s")
        # 自审（满屏率/亮度/动态感/文字可读性）红灯直接拦交付
        say("[check] 跑成片自审…")
        rc = cmd_review(args)
        chk("成片自审 review", rc == 0, "指标红灯见 审查报告.md")
    else:
        chk("视频", False, "未生成（跑 video）")

    copy_dir = out / "copy"
    brand = pack.get("brand") or {}
    # 声画同步：有配音原文的镜头，字幕必须就是配音那句
    shots = load_json(wd / "shots.json", default=[]) if (wd / "shots.json").exists() else []
    if pack.get("sop_mode") in {"story_be_cta", "story_cta"}:
        issues = ledger_dialogue_issues(wd, shots)
        chk("台词账本 dialogue_sha256", not issues, " / ".join(issues))
    if pack.get("story_digest"):
        chk("分镜与剪辑计划版本一致", shots == plan_shots(pack))
    if pack.get("story_post") or pack.get("episode"):
        from copy_review import review_surfaces
        issues = review_surfaces(video_public_text(shots), pack["number_notes"])["issues"]
        chk("视频字幕与镜内题字已核对数字和模板", not issues, " / ".join(issues))
    synced = [s for s in shots if s.get("audio")]
    if synced:
        bad = []
        for shot in synced:
            spoken = (shot.get("voice_text") or "").strip()
            captions = {(cut.get("subtitle") or "").strip() for cut in shot.get("cuts", [])}
            captions.discard("")
            if not captions and shot.get("caption"):
                captions.add(shot["caption"].strip())
            if not spoken or captions != {spoken}:
                bad.append(shot)
        chk("字幕与配音文本一致", not bad,
            f"{len(synced)} 句中 {len(bad)} 句不符"
            + (f"：{(bad[0].get('voice_text') or bad[0].get('purpose') or bad[0].get('caption', ''))[:14]}…" if bad else ""))
    pub = out / "发布单.md"
    if pack.get("episode") and not video_only:
        for name, expected in home_files(wd, pack["episode"], font_path(defaults)).items():
            file = out / name
            chk(f"首页同版 {name}", file.is_file() and file.read_bytes() == expected, "核对本集选帧与排字")
        for name in ("剪辑时间表.md", "storyboard.jpg"):
            chk(name, (out / name).is_file())
        sheet = pub.read_text("utf-8").split("## 机检结果", 1)[0] if pub.is_file() else ""
        account = pack["post"].get("account") or "待用户核对"
        chk("发布单与本集账号、片尾一致",
            f"目标账号：{account}\n" in sheet and f"片尾引导　{episode_invitation(pack)}\n" in sheet)
    for pid in [] if video_only else pack.get("platforms", ["xhs"]):
        f = copy_dir / f"{pid}.md"
        if not f.exists():
            chk(f"文案[{pid}]", False, "未生成（跑 copy）")
            continue
        text = f.read_text("utf-8")
        if pack.get("episode"):
            chk("发布单包含本集完整文案", text.strip() in sheet)
        draft = re.search(r"来源：template|【(?:开头钩子|中间两三段|结尾互动提问)", text)
        chk(f"文案[{pid}] 已定稿", not draft, "尚含草稿模板" if draft else "")
        m = re.search(r"## 标题（推荐）　(\d+)字\n(.+)", text)
        title = m.group(2).strip() if m else ""
        pcfg = platforms.get(pid, {})
        tmax = int(pcfg.get("title_max", 20))
        chk(f"文案[{pid}] 标题≤{tmax}字", 0 < len(title) <= tmax, f"{len(title)}字：{title[:24]}")
        bm = re.search(r"```\n([\s\S]*?)```", text)
        body = bm.group(1).strip() if bm else ""
        bmax = int(pcfg.get("body_max", 1000))
        if pack.get("post"):
            expected = pack["post"]
            chk(f"文案[{pid}] 同一份介绍定稿", title == expected["title"] and body == expected["note"].strip()
                and text.rstrip().endswith(("## 话题\n" + " ".join("#" + t for t in expected["tags"])).rstrip()))
        chk(f"文案[{pid}] 正文≤{bmax}字", 0 < len(body) <= bmax, f"{len(body)}字")
        for issue in text_checks(body):
            chk(f"文案[{pid}] 标点", False, issue)
        if pcfg.get("attribution_required") and brand.get("required", True):
            attr = brand.get("attribution", "")
            chk(f"文案[{pid}] 署名", attr and attr in body, attr or "brand.attribution 未填")

    passed = all(ok for _, ok, _ in results)
    lines = ["## 机检结果（check）", ""]
    for name, ok, detail in results:
        lines.append(f"- {'✅' if ok else '❌'} {name}" + (f"　{detail}" if detail else ""))
    if pub.exists() and not video_only:
        old = pub.read_text("utf-8")
        old = old.split("## 机检结果", 1)[0]
        pub.write_text(old.rstrip() + "\n\n" + "\n".join(lines), "utf-8")
    say("\n".join(lines))
    success = "✅ 仅视频机检通过，未验收首页和发布文案" if video_only else "✅ 本地机检通过，待人工审核"
    say("结论：" + (success if passed else "❌ 有红灯，先修再交"))
    return 0 if passed else 1


# ---------------------------------------------------------------- fetch-ifline

def cmd_read(args):
    import os
    from adapters import ifline, reading

    if args.release:
        base = args.base or os.environ.get("IFLINE_BASE_URL") or "http://127.0.0.1:56666"
        get = reading.public_reader(base)
    else:
        client = ifline.Client(*ifline.resolve_conn(args.base, args.email, args.password))
        get = client._get
    data = reading.collect(get, release=args.release, project=args.project)
    out = Path(args.workdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    target = out / "阅读材料.json"
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile("w", encoding="utf-8", dir=out, delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    Path(handle.name).replace(target)
    say(f"已取 {len(data['routes'])} 条路线，缺失 {len(data['missing'])} 处。阅读范围和缺口见 {target}")
    return 0


def cmd_fetch_ifline(args) -> int:
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    from adapters import ifline as il
    base, email, password = il.resolve_conn(args.base, args.email, args.password)
    wd = Path(args.workdir).resolve()
    wd.mkdir(parents=True, exist_ok=True)
    m = il.fetch_script(base, email, password, args.project, wd,
                        chapter_no=args.chapter, start=args.start,
                        count=args.count, list_mode=args.list, path_id=args.path_id)
    if m.get("mode") == "list":
        return 0
    say(f"[fetch-ifline] 《{m['title']}》{m.get('chapter','')}：取 {len(m['script'])} 句"
        f"（共 {m.get('budget_used', 0)}s 配音）→ materials/")
    for rec in m["script"]:
        who = rec["speaker"] or "旁白"
        say(f"    L{rec['order']:>3} {who}：{rec['text'][:30]}")
    # 钩子句：默认取官方设定候选（标注来源，零编造；用户可从 hook_candidates 换）
    hooks = m.get("hook_candidates") or []
    tagline, hook_source = "", ""
    for h in hooks:
        if h.get("source", "").startswith("官方"):
            tagline, hook_source = h["text"], h["source"]
            break
    if not tagline and hooks:
        tagline, hook_source = hooks[0]["text"], hooks[0]["source"]
    if tagline:
        say(f"[fetch-ifline] 开场钩子（取自 {hook_source}）：{tagline}")
    # pack 草稿：字幕=配音=同一句台词原文；立绘=说话人本人（表情按剧本）
    # 电话戏（场景标题含「电话/通话」）：画面保持接电话的主角，对方只出声音+名牌
    phone = bool(m.get("phone_scene"))
    lead = next((c["name"] for c in m.get("characters", [])
                 if "主角" in (c.get("role") or "")), "")
    lead_portrait = next((r["portrait"] for r in m["script"]
                          if r["speaker"] == lead and r.get("portrait")), "")
    if phone and lead_portrait:
        say(f"[fetch-ifline] 检测到电话戏：画面保持「{lead}」，对方只出声音与名牌")
    imgs = []
    audios = []
    for i, rec in enumerate(m["script"]):
        is_dlg = rec["kind"] == "dialogue" and rec["speaker"]
        sprites = []
        if phone and lead_portrait and is_dlg:
            path = rec["portrait"] if (rec["speaker"] == lead and rec.get("portrait")) \
                else lead_portrait
            sprites = [{"path": path, "name": lead, "x_ratio": 0.5, "speaking": rec["speaker"] == lead}]
        elif rec.get("portrait"):
            sprites = [{"path": rec["portrait"], "name": rec["speaker"], "x_ratio": 0.5, "speaking": True}]
        imgs.append({
            "bg": rec.get("bg", ""), "caption": rec["text"],
            "speaker": rec["speaker"] if is_dlg else "",
            "character": rec["speaker"] or "",
            "tone": ["warm", "cool", "violet", "neutral"][i % 4],
            "sprites": sprites,
        })
        audios.append({"path": rec["audio"], "for_index": i, "text": rec["text"]})
    pk = {
        "project": m["title"].split("（")[0].split("(")[0].strip() or m["title"],
        "full_title": m["title"], "tagline": tagline, "hook_source": hook_source,
        "audience": "",
        "brand": {"name": "if_line", "display": "ifline", "url": "https://ifline.net",
                  "attribution": "图文由 if_line 制作", "required": False},
        "style": "otome", "template": "auto",
        "images": imgs, "audio": audios, "platforms": ["xhs"],
        "tag_pool": ["AI创作", "视觉小说", "galgame", "AI"],
        "notes": "素材按剧本取戏剧性段落：每镜字幕=配音=台词原文，立绘=说话人本人"
                 "（表情按剧本）、背景=所在场景、画面常驻作品名角标。开场钩子取自 "
                 f"{hook_source or '官方设定'}；question 留空=结尾不问句（想问须与片中内容"
                 "匹配）；更多钩子候选见 materials.json 的 hook_candidates；全章台词清单"
                 "跑 fetch-ifline --list 后用 --start 指定",
    }
    (wd / "pack.json").write_text(json.dumps(pk, ensure_ascii=False, indent=2), "utf-8")
    say("[fetch-ifline] pack.json 已生成（声画同源+钩子有出处）——跑 plan → images → video")
    return 0


# ---------------------------------------------------------------- make-dist

def cmd_make_dist(args) -> int:
    import zipfile
    dist = Path(args.out or (SKILL_DIR.parent / f"promo-pack-dist-{date.today():%Y%m%d}.zip"))
    banned = re.compile(r"private|\.env|cookie|\.log|__pycache__|\.pyc|materials/|"
                        r"pack\.json|shots\.json|images_|video/|copy/|covers/|_tmp")
    with zipfile.ZipFile(dist, "w", zipfile.ZIP_DEFLATED) as z:
        for p in SKILL_DIR.rglob("*"):
            rel = p.relative_to(SKILL_DIR).as_posix()
            if p.is_dir():
                continue
            if rel.startswith("examples/demo/"):
                # The demo can be rebuilt from these two inputs, even after a local trial run.
                if rel not in {"examples/demo/pack.json", "examples/demo/make_demo_images.py"}:
                    continue
            elif banned.search(rel):
                continue
            if p.suffix in {".png", ".jpg", ".wav", ".mp3", ".mp4"} and "examples" not in rel:
                continue
            z.write(p, f"promo-pack/{rel}")
    say(f"[make-dist] ✅ {dist}（已排除私有配置/素材/日志）")
    return 0


# ---------------------------------------------------------------- review

LAPLACIAN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1)
THEME_BRIGHTNESS_FLOOR = {
    "noir_cinema": 38,
    "warm_healing": 55,
    "editorial_magazine": 48,
    "ethereal_fantasy": 46,
    "cyber_pop": 42,
}


def _edge_fill_score(gray: "Image.Image") -> float:
    """模糊补边检测（v3）：逐行清晰度剖面。补边的特征是画面上部存在
    清晰度「突变」（contain 图边界），而景深虚化/正常画面是渐变。
    返回上半画面的行清晰度之比（顶部 60 行均值 / 60-160 行均值），
    补边 ≈ 0.02-0.08，虚化 ≈ 0.3+，正常 ≈ 0.8+。"""
    g = gray.resize((180, 320))
    lap = g.filter(LAPLACIAN).tobytes()
    rows = []
    for y in range(320):
        row = lap[y * 180:(y + 1) * 180]
        mean = sum(row) / 180
        rows.append(sum((b - mean) ** 2 for b in row) / 180)
    mid = sum(rows[60:160]) / 100 or 1e-6
    return (sum(rows[:60]) / 60) / mid


def _frame_metrics(im: "Image.Image", prof: dict) -> dict:
    """单帧审美指标：模糊边检测（行剖面）、亮度、对比度、对话框文字对比度。"""
    w, h = im.size
    gray = im.convert("L")
    fullness = _edge_fill_score(gray)
    st = ImageStat.Stat(gray)
    # 对话框文字区：底部（box_bottom 起、box 高度内）
    scale = h / prof["h"]
    box_bottom = round(prof.get("box_bottom", 300) * scale)
    box_h = round(prof.get("box_h", 280) * scale)
    y0 = max(0, h - box_bottom - box_h + 20)
    y1 = h - box_bottom - 10
    text_contrast = 0.0
    if y1 > y0 + 10:
        box = gray.crop((int(w * 0.08), y0, int(w * 0.92), y1))
        hist = box.histogram()
        total = sum(hist)
        dark = sum(hist[:85]) / total
        bright = sum(hist[170:]) / total
        text_contrast = dark + bright  # 双峰=文字清晰
    sw, sh = gray.size
    subject = gray.crop((int(sw * 0.18), int(sh * 0.16), int(sw * 0.82), int(sh * 0.70)))
    return {"fullness": fullness, "brightness": st.mean[0],
            "subject_brightness": ImageStat.Stat(subject).mean[0],
            "contrast": st.stddev[0], "text_contrast": text_contrast}


def cmd_review(args) -> int:
    """成片自审：抽帧打分 + 审查拼图 + 报告。红灯会被 check 拦截。"""
    wd = Path(args.workdir).resolve()
    pack = read_pack(wd)
    defaults, profiles, _, _ = load_configs()
    out = workdir_out(wd, pack)
    mp4 = out / "video" / "promo.mp4"
    if not mp4.exists():
        say("[review] ❌ 没有成片（先跑 video）")
        return 1
    prof = profiles[getattr(args, "profile", None) or "vertical_916"]
    info = sfx.probe(str(mp4))
    dur = info.get("duration") or 0
    rf = out / "review_frames"
    rf.mkdir(exist_ok=True)
    say(f"[review] 抽帧分析 {dur:.0f}s 成片…")
    times = [dur * k / 10 for k in range(1, 10)]  # 9 帧
    frames = []
    for i, tt in enumerate(times):
        p = rf / f"r{i}.png"
        p.unlink(missing_ok=True)
        sfx.run_checked(["-ss", f"{tt:.2f}", "-i", str(mp4), "-frames:v", "1",
                         "-vf", f"scale={prof['w']//2}:{prof['h']//2}", str(p)], what="成片抽帧")
        if p.exists():
            frames.append(Image.open(p).convert("RGB"))
    if len(frames) != len(times):
        say(f"[review] 仅能读取 {len(frames)}/{len(times)} 个抽帧，请重新渲染")
        return 1
    metrics = [_frame_metrics(f, prof) for f in frames]
    # 动态量：相邻帧差
    diffs = []
    for a, b in zip(frames, frames[1:]):
        from PIL import ImageChops
        d = ImageChops.difference(a, b).convert("L")
        diffs.append(ImageStat.Stat(d).mean[0])
    motion_score = sum(diffs) / len(diffs) if diffs else 0
    avg = lambda k: sum(m[k] for m in metrics) / len(metrics) if metrics else 0
    theme_id = pack.get("edit_theme") or pack.get("theme") or "noir_cinema"
    if isinstance(theme_id, dict):
        theme_id = theme_id.get("id") or "noir_cinema"
    bright_floor = THEME_BRIGHTNESS_FLOOR.get(str(theme_id), 55)
    checks = [
        ("满屏率（顶部行清晰度比，补边突变检测）", avg("fullness"),
         0.22, "画面顶部像补的模糊边：成品图镜头改 bg_cover 满屏，或换竖版素材"),
        ("画面亮度", avg("brightness"), bright_floor, f"整体低于 {theme_id} 的亮度线：提亮主体或降低暗角"),
        ("画面主体亮度", avg("subject_brightness"), bright_floor, "人物和动作所在的中部区域太暗"),
        ("画面对比度", avg("contrast"), 26, "画面发灰：背景图本身对比不足，或雾化效果过头"),
        ("对话框文字双峰（可读性）", avg("text_contrast"), 0.12, "字幕不清晰：字号/对比不足，检查对话框底色透明度"),
        ("动态感（相邻帧差）", motion_score, 1.2, "像 PPT：检查 pan/粒子/心跳是否生效，或镜头全是静态"),
    ]
    lines = ["# 成片自审报告（review）", "",
             f"- 成片：{mp4.name}　{info.get('size')}　{dur:.1f}s",
             f"- 抽帧：{len(frames)} 张 → review_frames/，拼图 review_sheet.jpg",
             "", "| 指标 | 实测 | 及格线 | 判定 |", "|---|---|---|---|"]
    red = []
    for name, val, floor, fix in checks:
        ok = val >= floor
        if not ok:
            red.append((name, fix))
        lines.append(f"| {name} | {val:.2f} | ≥{floor} | {'✅' if ok else '❌'} |")
    if pack.get("edit_segments"):
        lines += ["", f"亮度按 theme={theme_id} 分档，及格线 {bright_floor}。查看 storyboard.jpg 与剪辑时间表逐镜复核。"]
    if red:
        lines += ["", "## 红灯与修复建议", ""]
        lines += [f"- ❌ **{n}**：{f}" for n, f in red]
    else:
        lines += ["", "结论：✅ 审查通过（程序指标；画面美感请人眼看 review_sheet.jpg 终审）"]
    make_preview([str(p) for p in sorted(rf.glob("r*.png"))],
                 str(out / "review_sheet.jpg"), thumb_w=360, cols=3)
    (out / "审查报告.md").write_text("\n".join(lines), "utf-8")
    say("\n".join(lines[-6:]))
    say(f"[review] 报告 → {out/'审查报告.md'}；拼图 → {out/'review_sheet.jpg'}")
    return 0 if not red else 1


# ---------------------------------------------------------------- styles

CAP_SKILL_DIRS = [
    Path.home() / ".agents" / "skills" / "code-animation-prompts",
    Path.home() / ".claude" / "skills" / "code-animation-prompts",
]


def _cap_styles_py() -> Path | None:
    for d in CAP_SKILL_DIRS:
        p = d / "scripts" / "styles.py"
        if p.exists():
            return p
    return None


def cmd_styles(args) -> int:
    """检索已安装的 code-animation-prompts 风格资料。"""
    py = _cap_styles_py()
    if not py:
        say("未找到 code-animation-prompts skill（预期在 ~/.agents/skills/）。"
            "装好后即可用：styles search 粒子 / styles show B2")
        return 1
    import subprocess
    return subprocess.call([sys.executable, str(py), args.action, *args.rest])




def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workdir", default=".", help="发布包工作目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    p = sub.add_parser("init"); p.add_argument("--force", action="store_true")
    sub.add_parser("plan")
    sub.add_parser("cover", help="只用选定镜头或底图预览短剧封面和文案")
    p = sub.add_parser("images"); p.add_argument("--profiles", nargs="*")
    p = sub.add_parser("video"); p.add_argument("--profile",
                                                default="vertical_916")
    p = sub.add_parser("animatic", help="用静图+真实配音+字幕快速导出节奏预演片")
    p.add_argument("--profile", default="vertical_916")
    p = sub.add_parser("copy"); p.add_argument("--llm", action="store_true",
                                               help="用大模型生成（花配额，先确认）")
    p = sub.add_parser("check"); p.add_argument("--profile", default="vertical_916")
    p.add_argument("--video-only", action="store_true", help="仅验收视频、分镜与配音，供本地审片")
    p = sub.add_parser("read-ifline", help="读取全路线剧本或指定发布快照")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--release"); target.add_argument("--project", type=int)
    p.add_argument("--base"); p.add_argument("--email"); p.add_argument("--password")
    p = sub.add_parser("fetch-ifline")
    p.add_argument("--path-id", help="理解稿选中的路线 ID，多路线必填")
    p.add_argument("--base"); p.add_argument("--email"); p.add_argument("--password")
    p.add_argument("--project", type=int)
    p.add_argument("--chapter", type=int, default=0, help="第几章（0 起）")
    p.add_argument("--start", type=int, default=None,
                   help="从第几句开始（0 起；默认自动：第一句对白的前一句）")
    p.add_argument("--count", type=int, default=5, help="取几句")
    p.add_argument("--list", action="store_true",
                   help="打印全章台词清单（带戏剧性评分）后退出")
    p = sub.add_parser("make-dist"); p.add_argument("--out")
    p = sub.add_parser("review"); p.add_argument("--profile", default="vertical_916")
    p = sub.add_parser("styles"); p.add_argument("action", choices=["search", "show", "list"])
    p.add_argument("rest", nargs="*")
    p = sub.add_parser("run")
    p.add_argument("--all", action="store_true")
    p.add_argument("--llm", action="store_true")
    args = ap.parse_args()
    if args.cmd in {"plan", "cover", "images", "video", "animatic", "copy", "check", "review", "run"}:
        # Existing pack.json and hand-edited shots.json can both contain relative assets.
        workdir = Path(args.workdir).resolve()
        previous = Path.cwd()
        os.chdir(workdir)
        try:
            args.workdir = str(workdir)
            return dispatch(args)
        finally:
            os.chdir(previous)
    return dispatch(args)


def dispatch(args) -> int:
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "cover":
        return cmd_cover(args)
    if args.cmd == "images":
        return cmd_images(args)
    if args.cmd == "video":
        return cmd_video(args)
    if args.cmd == "animatic":
        return cmd_animatic(args)
    if args.cmd == "copy":
        return cmd_copy(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "read-ifline":
        return cmd_read(args)
    if args.cmd == "fetch-ifline":
        return cmd_fetch_ifline(args)
    if args.cmd == "make-dist":
        return cmd_make_dist(args)
    if args.cmd == "review":
        return cmd_review(args)
    if args.cmd == "styles":
        return cmd_styles(args)
    if args.cmd == "run":
        rc = cmd_plan(args)
        if rc != 0:
            return rc
        pack = read_pack(Path(args.workdir).resolve())
        if not pack.get("episode"):
            rc = cmd_images(args)
            if rc != 0:
                return rc
        if pack.get("audio") or pack.get("story_digest"):
            rc = cmd_video(args)
            if rc != 0:
                return rc
        else:
            say("[run] pack.audio 为空，video 跳过")
        rc = cmd_copy(args)
        if rc != 0:
            return rc
        return cmd_check(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
