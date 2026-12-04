"""通用图片目录适配器：任意文件夹的图片 + 可选 caps.txt → pack.json 草稿。"""
from __future__ import annotations

import json
from pathlib import Path

EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def scan(folder: str | Path) -> list[dict]:
    folder = Path(folder)
    imgs = sorted((p for p in folder.iterdir()
                   if p.suffix.lower() in EXTS and p.is_file()),
                  key=lambda p: p.name)
    caps: list[str] = []
    caps_file = folder / "caps.txt"
    if caps_file.exists():
        caps = [ln.strip() for ln in caps_file.read_text("utf-8").splitlines()
                if ln.strip()]
    out = []
    for i, p in enumerate(imgs):
        out.append({
            "path": str(p.resolve()),
            "caption": caps[i] if i < len(caps) else "",
        })
    return out


def build_pack(folder: str | Path, project: str, tagline: str,
               audience: str = "", notes: str = "") -> dict:
    return {
        "project": project,
        "tagline": tagline,
        "audience": audience,
        "brand": {"name": "", "url": "", "attribution": "", "required": False},
        "style": "otome",
        "template": "auto",
        "images": scan(folder),
        "audio": [],
        "platforms": ["xhs"],
        "notes": notes,
        "tag_pool": ["AI创作", "视觉小说", "galgame", "AI", "独立游戏"],
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--project", default="我的作品")
    ap.add_argument("--tagline", default="")
    args = ap.parse_args()
    print(json.dumps(build_pack(args.folder, args.project, args.tagline),
                     ensure_ascii=False, indent=2))
