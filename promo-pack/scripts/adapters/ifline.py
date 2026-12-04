"""if_line 后端适配器：纯 HTTP（登录 → 列项目 → 列素材 → 下载有成品文件的资产）。

凭据来源（优先级）：命令行参数 > 环境变量 IFLINE_BASE_URL/IFLINE_EMAIL/IFLINE_PASSWORD
> 私有配置 ~/.promo-pack/private/ifline.json。凭据永远不写进本包。
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PRIVATE = Path.home() / ".promo-pack" / "private"


def _load_private() -> dict:
    f = PRIVATE / "ifline.json"
    if f.exists():
        try:
            return json.loads(f.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def resolve_conn(base: str | None = None, email: str | None = None,
                 password: str | None = None) -> tuple[str, str, str]:
    priv = _load_private()
    base = (base or os.environ.get("IFLINE_BASE_URL") or priv.get("base_url") or "").rstrip("/")
    email = email or os.environ.get("IFLINE_EMAIL") or priv.get("email") or ""
    password = (password or os.environ.get("IFLINE_PASSWORD")
                or priv.get("password") or "")
    if not (base and email and password):
        raise SystemExit(
            "缺少连接信息。三种方式任选：\n"
            "  1) 环境变量 IFLINE_BASE_URL / IFLINE_EMAIL / IFLINE_PASSWORD\n"
            "  2) ~/.promo-pack/private/ifline.json "
            '{"base_url":"http://...","email":"...","password":"..."}\n'
            "  3) 命令行 --base --email --password")
    return base, email, password


class Client:
    def __init__(self, base: str, email: str, password: str):
        self.base = base.rstrip("/")
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        code, body = self._post("/api/auth/login",
                                {"email": email, "password": password})
        if code != 200:
            hint = "密码错误/账号不存在" if code in (401, 403) else "登录接口异常（注意远程有限流，勿连试）"
            raise SystemExit(f"登录失败 HTTP {code}：{hint}")
        self.user = json.loads(body).get("user", {})

    def _req(self, method: str, path: str, body: dict | None = None,
             timeout: float = 60) -> tuple[int, bytes]:
        data = json.dumps(body).encode() if body else None
        headers = {"Content-Type": "application/json"} if body else {}
        # path 已是绝对 URL 时不再拼 base（双拼会产生畸形 URL，网关回 502）
        url = path if path.startswith("http") else self.base + path
        req = urllib.request.Request(url, data=data,
                                     headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()[:2000]

    def _post(self, path, body):
        return self._req("POST", path, body)

    def _get(self, path):
        return self._req("GET", path)

    def list_projects(self) -> list[dict]:
        code, body = self._get("/api/projects")
        if code != 200:
            raise SystemExit(f"列项目失败 HTTP {code}")
        data = json.loads(body)
        items = data if isinstance(data, list) else data.get("items", [])
        return [{"id": p.get("id"),
                 "title": p.get("title") or p.get("name") or ""} for p in items]

    def ready_assets(self, project_id: int, asset_type: str,
                     limit: int = 50) -> list[dict]:
        """只返回「已生成完成、renders 里带 media_url」的资产。pending 的跳过。"""
        code, body = self._get(
            f"/api/projects/{project_id}/assets?asset_type={asset_type}&limit={limit}")
        if code != 200:
            return []
        out = []
        for a in json.loads(body).get("items", []):
            media = None
            for r in (a.get("renders") or []):
                if r.get("media_url"):
                    media = r["media_url"]
                    break
            if not media:
                continue
            taxonomy = a.get("taxonomy") or {}
            out.append({
                "asset_id": a.get("id"),
                "type": asset_type,
                "character": a.get("target_name") or "",
                "emotion": taxonomy.get("emotion") or "",
                "logical_key": a.get("logical_key", ""),
                "media_url": media,
                "media_type": (a.get("renders") or [{}])[0].get("media_type", ""),
            })
        return out

    def _all_assets(self, project_id: int, asset_type: str) -> list[dict]:
        """翻页取全部资产（remote limit 上限 100）。"""
        out, offset = [], 0
        while True:
            code, body = self._get(
                f"/api/projects/{project_id}/assets?asset_type={asset_type}&limit=50&offset={offset}")
            if code != 200:
                break
            data = json.loads(body)
            items = data.get("items", [])
            out += items
            offset += len(items)
            if not items or offset >= int(data.get("total", 0)):
                break
        return out

    def asset_index(self, project_id: int) -> tuple[dict, dict, dict]:
        """返回 (audio: {render_id: {url,type}}, portraits: {角色: {情绪: url}},
        backgrounds: {场景名: url})。只含有成品文件的。"""
        audio: dict[str, dict] = {}
        for a in self._all_assets(project_id, "audio"):
            for r in (a.get("renders") or []):
                if r.get("media_url") and r.get("id"):
                    audio[r["id"]] = {"url": r["media_url"],
                                      "type": r.get("media_type", "")}
        portraits: dict[str, dict] = {}
        for a in self._all_assets(project_id, "portrait"):
            media = next((r for r in (a.get("renders") or [])
                          if r.get("media_url")), None)
            if not media:
                continue
            name = (a.get("target_name") or "").split("·")[0].strip()
            emo = ((a.get("taxonomy") or {}).get("emotion") or "").strip().lower()
            portraits.setdefault(name, {})[emo or "default"] = media["media_url"]
        backgrounds: dict[str, str] = {}
        for a in self._all_assets(project_id, "background"):
            media = next((r for r in (a.get("renders") or [])
                          if r.get("media_url")), None)
            if media:
                backgrounds[(a.get("target_name") or "").strip()] = media["media_url"]
        return audio, portraits, backgrounds

    def chapter_script(self, project_id: int, chapter_no: int = 0, path_id: str | None = None) -> tuple[str, list[dict]]:
        """取某章「语音+台词+说话人+表情+场景」对齐清单。

        语音清单与剧本段落一一对应（条数相同、顺序相同），返回每行：
        {order, text, kind, speaker, voice_emotion, render_id,
         facial_emotion, location}"""
        code, body = self._get(f"/api/projects/{project_id}/story-paths")
        sps = json.loads(body) if code == 200 else []
        if not sps:
            raise SystemExit("该项目没有 story-path，取不了剧本")
        ids = [route["id"] for route in sps]
        if path_id is None and len(ids) > 1:
            raise SystemExit("该作有多条路线，请按理解稿指定 --path-id：" + "、".join(map(str, ids)))
        path_id = path_id or ids[0]
        if path_id not in ids:
            raise SystemExit("指定路线不属于该项目")
        code, body = self._get(f"/api/story-paths/{path_id}/chapters")
        chs = json.loads(body) if code == 200 else []
        if not 0 <= chapter_no < len(chs):
            raise SystemExit(f"只有 {len(chs)} 章，要第 {chapter_no + 1} 章")
        pcid = chs[chapter_no]["id"]
        code, body = self._get(f"/api/path-chapters/{pcid}/voice-lines")
        if code != 200:
            raise SystemExit(f"voice-lines HTTP {code}")
        vm = json.loads(body)
        paras, scenes = [], []
        code, body = self._get(f"/api/path-chapters/{pcid}/script")
        if code == 200:
            sj = json.loads(body).get("script_json") or {}
            paras, scenes = sj.get("paragraphs") or [], sj.get("scenes") or []
        loc = {s.get("scene_id"): s.get("location") for s in scenes}
        lines = []
        for i, v in enumerate(vm.get("items", [])):
            candidates = [q for q in paras if q.get("text") == v.get("text")
                          and (not q.get("speaker_name") or q["speaker_name"] == v.get("speaker_name"))]
            occurrence = v.get("occurrence_id")
            p = next((q for q in candidates if occurrence and occurrence in
                      (q.get("occurrence_id"), q.get("paragraph_id"))), None)
            if p is None:
                if i < len(paras) and len(paras) == len(vm.get("items", [])) and paras[i] in candidates:
                    p = paras[i]
                elif len(candidates) == 1:
                    p = candidates[0]
            sc = next((x for x in scenes
                       if x.get("scene_id") == (p or {}).get("scene_id")), {})
            lines.append({
                "order": v.get("order_index", i),
                "text": v.get("text") or "",
                "kind": v.get("kind") or (p or {}).get("kind") or "narration",
                "speaker": v.get("speaker_name") or "",
                "voice_emotion": v.get("emotion") or "",
                "render_id": v.get("audio_asset_render_id") or "",
                "facial_emotion": (p or {}).get("facial_emotion") or "",
                "location": loc.get((p or {}).get("scene_id")) or "",
                "scene_title": sc.get("title") or "",
            })
        return chs[chapter_no].get("title") or f"第{chapter_no + 1}章", lines

    def project_meta(self, project_id: int) -> dict:
        """官方设定文案（零编造的钩子素材来源）。"""
        code, body = self._get(f"/api/projects/{project_id}")
        if code != 200:
            return {}
        p = json.loads(body)
        return {
            "title": p.get("title") or "",
            "story_start": p.get("story_start") or "",
            "story_end": p.get("story_end") or "",
            "characters": [
                {"name": c.get("name"), "role": c.get("role"),
                 "personality": c.get("personality") or ""}
                for c in (p.get("characters") or []) if c.get("name")
            ],
        }

    def download(self, media_url: str, dest: Path, retries: int = 2,
                 timeout: float = 30.0, min_gap: float = 2.5) -> Path:
        """下载媒体。实测远程对连续媒体请求限流（单发 200、连发 502）：
        请求间强制间隔 min_gap；失败退避重试；最终失败抛 RuntimeError。"""
        import time as _t
        url = media_url if media_url.startswith("http") else self.base + media_url
        last = ""
        for attempt in range(retries + 1):
            wait = min_gap - (_t.monotonic() - getattr(self, "_last_media_ts", 0))
            if wait > 0:
                _t.sleep(wait)
            try:
                code, blob = self._req("GET", url, timeout=timeout)
            except Exception as exc:  # noqa: BLE001  网络层异常
                code, blob, last = 0, b"", str(exc)
            self._last_media_ts = _t.monotonic()
            if code == 200 and blob:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(blob)
                return dest
            last = f"HTTP {code}" if code else last or "空响应"
            if attempt < retries:
                _t.sleep(10 + attempt * 20)  # 10s, 30s 退避（等限流窗口过去）
        raise RuntimeError(f"下载失败（{last}）：{url}")


# 戏剧性评分关键词：修仙词出现在医院语境 = 这部作品的反差卖点
_XIANWORDS = ("丹田", "灵气", "结丹", "突破", "筑基", "宗门", "师兄", "师姐",
              "符箓", "真气", "师父", "金丹", "心法")
_MEDWORDS = ("抢救", "病人", "心跳", "手术", "急诊", "夜班", "分诊", "监护",
             "医嘱", "值班", "护士", "病历")
_STRONG_EMO = ("angry", "fearful", "sad", "surprised", "happy", "excited",
               "panic", "urgent")


def drama_score(ln: dict) -> int:
    """宣发选段用：这句对路人有多少吸引力。"""
    s = 0
    text = ln.get("text") or ""
    if ln.get("kind") == "dialogue":
        s += 3
    if any(c in text for c in "！？"):
        s += 2
    has_xian = any(w in text for w in _XIANWORDS)
    has_med = any(w in text for w in _MEDWORDS)
    if has_xian and has_med:
        s += 4  # 反差同框：最大卖点
    elif has_xian or has_med:
        s += 1
    emo = (ln.get("facial_emotion") or "").lower()
    vemo = (ln.get("voice_emotion") or "")
    if any(e in emo for e in _STRONG_EMO):
        s += 2
    if vemo and not any(k in vemo for k in ("平静", "克制", "公事公办", "平稳", "冷静")):
        s += 1
    if 8 <= len(text) <= 44:
        s += 1
    if len(text) > 64:
        s -= 2  # 长旁白劝退
    return s


def pick_window(lines: list[dict], count: int = 5, budget: float = 26.0,
                max_line: float = 9.0) -> list[int]:
    """选戏剧性最高的连续窗口（每句约按 4.5s 估），旁白长句靠边。"""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
    import sfx  # noqa: F401  （时长真值在下载后校正，这里只做窗口粗选）
    best, best_score = None, -999
    n = len(lines)
    for start in range(max(0, n - 2)):
        idxs, est = [], 0.0
        for i in range(start, n):
            ln = lines[i]
            if not ln.get("render_id") or not (ln.get("text") or "").strip() \
                    or len(ln["text"]) > 64:
                continue
            if est >= budget or len(idxs) >= count:
                break
            idxs.append(i)
            est += 4.5
        if len(idxs) < 3:
            continue
        sc = sum(drama_score(lines[i]) for i in idxs)
        sc -= max(0, len(idxs) - 3) * 0.5  # 宁短勿平
        if sc > best_score:
            best, best_score = idxs, sc
    return best or list(range(min(3, n)))


def hook_candidates(meta: dict, lines: list[dict],
                    picked: list[dict] | None = None) -> list[dict]:
    """钩子句候选（全部取自官方/剧本原文，标注来源，零编造）。

    钩子不许剧透正片：与已选台词（picked）共享 ≥4 字连续片段的候选剔除。"""
    cands: list[dict] = []
    ss = (meta.get("story_start") or "")
    # 首选：身份设定句（交代"她是谁"——通常不与正片台词重复）
    first = ss.split("。")[0]
    ident = ""
    for part in first.split("，"):
        if len(ident) + len(part) > 34 and ident:
            break
        ident = f"{ident}，{part}" if ident else part
    if len(ident) >= 12:
        cands.append({"text": ident, "source": "官方设定 story_start·身份句"})
    # 次选：官方设定里的叮嘱/悬念句
    for seg in ss.replace("。", "。\n").split("\n"):
        seg = seg.strip()
        if ("别" in seg or "？" in seg) and 8 <= len(seg) <= 60:
            cands.append({"text": seg, "source": "官方设定 story_start·叮嘱句"})
            break
    # 剧本里戏剧性最高的对白
    dlg = [l for l in lines if l.get("kind") == "dialogue" and 8 <= len(l.get("text") or "") <= 40]
    for ln in sorted(dlg, key=drama_score, reverse=True)[:2]:
        cands.append({"text": f"「{ln['text']}」——{ln.get('speaker') or ''}",
                      "source": f"剧本 L{ln.get('order')}"})

    def _overlap(a: str, b: str) -> bool:
        return any(a[i:i + 4] in b for i in range(max(1, len(a) - 3)))

    joined = " ".join((r.get("text") or "") for r in (picked or []))
    if joined:
        cands = [c for c in cands if not _overlap(c["text"], joined)]
    return cands[:3]


def _ext(media_type: str, url: str) -> str:
    mt = (media_type or "").lower()
    if "png" in mt:
        return ".png"
    if "jpeg" in mt or "jpg" in mt:
        return ".jpg"
    if "mpeg" in mt or "mp3" in mt:
        return ".mp3"
    if "wav" in mt:
        return ".wav"
    if "webp" in mt:
        return ".webp"
    return Path(url.split("?")[0]).suffix or ".bin"


def _safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("._") or "x"


def fetch_script(base: str, email: str, password: str, project_id: int | None,
                 workdir: Path, chapter_no: int = 0, start: int | None = None,
                 count: int = 5, budget: float = 26.0, max_line: float = 9.0,
                 max_caption: int = 64, list_mode: bool = False, path_id: str | None = None) -> dict:
    """剧本驱动取料（声画同源的根）：按台词顺序取一段连续的戏——

    每个选中句下载：它的配音（按 render_id 精确对应）、它所在场景的背景
    （场景名=背景资产名）、说话人的立绘（表情按 facial_emotion 匹配）。
    字幕=配音=同一句台词原文。auto 模式：从第一句对白的前一句开始，
    跳过过长/过长的句，直到 count 句或 budget 秒。"""
    import time as _t

    def _dur(path: Path) -> float:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            import sfx
            return float(sfx.audio_duration(str(path)))
        except Exception:  # noqa: BLE001
            return 0.0

    cli = Client(base, email, password)
    projects = cli.list_projects()
    if project_id is None:
        raise SystemExit("请指定 --project <id>。可选项目（前 20）：\n" + "\n".join(
            f"  {p['id']}: {p['title']}" for p in projects[:20]))
    title = next((p["title"] for p in projects if p["id"] == project_id), str(project_id))

    chapter_title, lines = cli.chapter_script(project_id, chapter_no, path_id)
    meta = cli.project_meta(project_id)
    title = meta.get("title") or next(
        (p["title"] for p in projects if p["id"] == project_id), str(project_id))
    audio_idx, portraits, backgrounds = cli.asset_index(project_id)

    if list_mode:
        print(f"《{title}》{chapter_title} 全 {len(lines)} 句：")
        for i, ln in enumerate(lines):
            sc = drama_score(ln)
            star = " ★" if sc >= 6 else ""
            print(f"  [{i:>3}] {sc:>2}分{star} {ln.get('speaker') or '旁白'}："
                  f"{(ln.get('text') or '')[:34]}"
                  f"{'（有声）' if ln.get('render_id') in audio_idx else ''}")
        print("用 --start <序号> 从任意一句开始取段")
        return {"project_id": project_id, "title": title, "mode": "list",
                "chapter": chapter_title, "script": []}

    import hashlib
    # Cache within a project and chapter; identical line numbers recur on different routes.
    scope = hashlib.sha256(f"{base}|{project_id}|{path_id}|{chapter_no}".encode()).hexdigest()[:12]
    mdir = workdir / "materials" / scope
    failures: list[str] = []

    def _get_media(info: dict, dest: Path) -> Path | None:
        try:
            return cli.download(info["url"], dest)
        except RuntimeError as exc:
            failures.append(str(exc)[:120])
            return None

    # ---- 选句：start 指定；否则戏剧性窗口（宣发要名场面，不是第一章开头）
    idxs: list[int] = []
    if start is not None:
        if start < 0 or count <= 0 or start >= len(lines):
            raise ValueError("--start/--count 超出本章范围")
        idxs = list(range(start, min(len(lines), start + count)))
    else:
        idxs = pick_window(lines, count=count, budget=budget)

    # ---- 逐句下载（配音→背景→立绘），量真时长，超预算的砍
    script: list[dict] = []
    used = 0.0
    last_speaker_portrait: str | None = None
    bg_cache: dict[str, str] = {}
    por_cache: dict[tuple, str] = {}
    for n, i in enumerate(idxs):
        ln = lines[i]
        ainfo = audio_idx.get(ln["render_id"])
        if not ainfo:
            failures.append(f"L{i}: 缺少原作音频绑定")
            continue
        apath = mdir / "audios" / (
            f"L{i:03d}_{_safe_name(str(ln['render_id']))}_{_safe_name(ln['speaker'] or 'narration')}"
            f"{_ext(ainfo['type'], ainfo['url'])}")
        if not apath.exists():
            if not _get_media(ainfo, apath):
                continue
        dur = _dur(apath)
        if dur <= 0:
            failures.append(f"L{i}: 音频不可读")
            continue
        if start is None and (dur > max_line or used + dur > budget + 3):
            apath.unlink(missing_ok=True)
            continue
        used += dur
        rec = {"order": ln["order"], "render_id": ln["render_id"], "text": ln["text"], "kind": ln["kind"],
               "speaker": ln["speaker"], "facial_emotion": ln["facial_emotion"],
               "location": ln["location"], "scene_title": ln.get("scene_title", ""),
               "audio": str(apath), "seconds": dur}

        # 背景：场景名 ↔ 背景资产名（精确→包含）
        bg_key = ln["location"]
        if bg_key:
            if bg_key not in bg_cache:
                url = backgrounds.get(bg_key) or next(
                    (u for k, u in backgrounds.items()
                     if k and (k in bg_key or bg_key in k)), None)
                if url:
                    bpath = mdir / "backgrounds" / f"{_safe_name(bg_key)}{_ext('image/png', url)}"
                    if bpath.exists() or _get_media({"url": url}, bpath):
                        bg_cache[bg_key] = str(bpath)
            rec["bg"] = bg_cache.get(bg_key, "")
        rec.setdefault("bg", "")

        # 立绘：说话人 + 表情（精确 → calm/neutral → 任一）
        if ln["speaker"]:
            key = None
            pool = portraits.get(ln["speaker"]) or {}
            emo = (ln["facial_emotion"] or "").strip().lower()
            for cand in ([emo] if emo else []) + ["calm", "neutral", "default"]:
                if cand in pool:
                    key = cand
                    break
            if key is None and pool:
                key = next(iter(pool))
            if key:
                ck = (ln["speaker"], key)
                if ck not in por_cache:
                    url = pool[key]
                    ppath = mdir / "portraits" / (
                        f"{_safe_name(ln['speaker'])}_{key}{_ext('image/png', url)}")
                    if ppath.exists() or _get_media({"url": url}, ppath):
                        por_cache[ck] = str(ppath)
                rec["portrait"] = por_cache.get(ck, "")
                rec["portrait_emotion"] = key
        script.append(rec)

    if start is not None and len(script) != len(idxs):
        raise ValueError("选定镜头有缺失，请按阅读稿补齐或另选完整片段：" + "；".join(failures[:5]))
    if not script:
        raise SystemExit("一句都没选上："
                         + ("；".join(failures[:3]) if failures
                            else "该章语音没有可用的音频文件"))

    materials = {"project_id": project_id, "title": title, "base_url": base,
                 "chapter": chapter_title, "path_id": path_id, "chapter_index": chapter_no, "mode": "script",
                 "story_start": meta.get("story_start", ""),
                 "story_end": meta.get("story_end", ""),
                 "characters": meta.get("characters", []),
                 "hook_candidates": hook_candidates(meta, lines, picked=script),
                 "phone_scene": any("电话" in (r.get("scene_title") or "")
                                    or "通话" in (r.get("scene_title") or "")
                                    for r in script),
                 "script": script, "budget_used": round(used, 1),
                 "portraits": [], "backgrounds": [], "audios": []}
    for rec in script:
        materials["audios"].append({"path": rec["audio"], "text": rec["text"],
                                    "speaker": rec["speaker"]})
    if failures:
        materials["download_failures"] = failures
    (workdir / "materials.json").write_text(
        json.dumps(materials, ensure_ascii=False, indent=2), "utf-8")
    return materials
