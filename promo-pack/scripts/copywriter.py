"""文案生成：四平台标题/正文/话题。优先 LLM（OpenAI 兼容端点，默认 DeepSeek），
无 key 或调用失败时降级为结构模板。密钥只从环境变量或私有配置读。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

PRIVATE_DIR = Path.home() / ".promo-pack" / "private"

PLATFORM_BRIEF = {
    "xhs": "小红书笔记。标题≤{title_max}字（一个字都不能超），正文≤{body_max}字。"
           "首句必须是钩子；用 emoji 或空行分段；结尾留互动问题；话题以 #话题 形式内联在正文末尾，3-6 个。",
    "xhh": "小黑盒文章。标题可以长；正文分段加小标题；末尾必须带署名「{attribution}」；话题 # 形式放文末。",
    "douyin": "抖音视频文案。第一行前 30 字决定完播率，必须是钩子；正文≤{body_max}字；话题 3-5 个内联文末。",
    "bilibili": "B站投稿简介。标题≤{title_max}字，建议「作品名 | 钩子」；简介说清这是什么、怎么玩；话题内联文末。",
}

REDLINES = [
    "不得编造话题名：只允许使用给定的话题池，或标注（需在平台搜索确认）",
    "不得使用「多agent/多个AI智能体」表述；如需提 AI，说「agent 自动完成」",
    "语气贴近目标受众（见受众说明），不写营销腔",
]


def load_private_llm(defaults: dict) -> tuple[str | None, str, str, str]:
    """返回 (api_key, base_url, model, fallback)。key 优先级：私有配置 > 环境变量。"""
    key = None
    pj = PRIVATE_DIR / "llm.json"
    if pj.exists():
        try:
            cfg = json.loads(pj.read_text("utf-8"))
            key = cfg.get("api_key")
        except Exception:  # noqa: BLE001
            pass
    if not key:
        env_key = defaults.get("api_key_env", "OPENAI_API_KEY")
        key = os.environ.get(env_key)
    base = os.environ.get(defaults.get("base_url_env", "OPENAI_BASE_URL")) \
        or defaults.get("base_url", "https://api.deepseek.com")
    return key, base, defaults.get("model", "deepseek-flash"), \
        defaults.get("fallback_model", "deepseek-v4-pro")


def chat(base_url: str, api_key: str, model: str, system: str, user: str,
         max_tokens: int = 3000, temperature: float = 0.8, timeout: int = 180) -> str:
    body = json.dumps({
        "model": model, "temperature": temperature, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    if data.get("choices"):
        return data["choices"][0]["message"].get("content") or ""
    raise RuntimeError(f"LLM 返回无 choices：{str(data)[:300]}")


def _extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    raw = m.group(1) if m else text
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start:end + 1]
    return json.loads(raw)


def build_copy(pack: dict, llm_cfg: dict, platforms_cfg: dict,
               confirmed_tags: list[str] | None = None,
               dry_run: bool = False) -> dict:
    """生成所有平台文案。返回 {platform: {title, body, tags, source}}。"""
    brand = pack.get("brand") or {}
    attribution = brand.get("attribution") or f"图文由 {brand.get('name', '')} 制作".strip()
    tag_pool = confirmed_tags or pack.get("tag_pool") or [
        "AI创作", "视觉小说", "galgame", "AI", "独立游戏", "乙女游戏"]
    results: dict[str, dict] = {}
    targets = pack.get("platforms") or ["xhs"]
    for pid in targets:
        final = (pack.get("final_copy") or {}).get(pid)
        if final is not None:
            if not isinstance(final, dict) or not all(isinstance(final.get(k), str) and final[k].strip()
                                                      for k in ("title", "body")):
                raise ValueError(f"final_copy.{pid} 请填写最终 title 和 body")
            tags = final.get("tags", [])
            if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
                raise ValueError(f"final_copy.{pid}.tags 应为话题名数组")
            results[pid] = {"titles": [final["title"]], "body": final["body"], "tags": tags, "source": "编辑定稿"}
            continue
        pcfg = platforms_cfg.get(pid, {})
        brief = PLATFORM_BRIEF[pid].format(
            title_max=pcfg.get("title_max", 20), body_max=pcfg.get("body_max", 1000),
            attribution=attribution)
        if dry_run:
            results[pid] = template_copy(pack, pid, pcfg, tag_pool, attribution)
            results[pid]["source"] = "template"
            continue
        try:
            out = _llm_copy(pack, llm_cfg, pid, brief, pcfg, tag_pool, attribution)
            out["source"] = "llm"
        except Exception as exc:  # noqa: BLE001
            tpl = template_copy(pack, pid, pcfg, tag_pool, attribution)
            tpl["source"] = f"template（LLM 失败：{type(exc).__name__}）"
            out = tpl
        results[pid] = out
    return results


def _llm_copy(pack, llm_cfg, pid, brief, pcfg, tag_pool, attribution) -> dict:
    import time
    key, base, model, fallback = load_private_llm(llm_cfg)
    if not key:
        raise RuntimeError("无 API key")
    caps = "\n".join(f"- {im.get('caption') or '（看图描述）'}"
                     for im in pack.get("images", [])[:12])
    brand_line = ""
    if (pack.get("brand") or {}).get("required"):
        brand_line = f"正文必须自然地带上：{attribution}；并附「{pack['brand'].get('url','')}」"
    system = ("你是资深社媒运营，擅长给视觉小说/游戏/二创内容写爆款文案。"
              "只输出 JSON，不要解释。" + "；".join(REDLINES))
    user = f"""作品：{pack.get('project')}
一句话简介：{pack.get('tagline')}
受众：{pack.get('audience') or '泛兴趣用户'}
图片内容（按发布顺序）：
{caps}
补充说明：{pack.get('notes') or '无'}
{brand_line}
平台要求：{brief}
话题池（只能用这些，或标注需搜索确认）：{json.dumps(tag_pool, ensure_ascii=False)}

输出 JSON：{{"titles": ["推荐标题", "备选1", "备选2"], "body": "正文全文", "tags": ["话题1", "话题2"]}}
其中 body 里的 tags 要同时以 #话题 形式内联在正文末尾。标题字数严格遵守平台限制。"""
    last_err = None
    for m in (model, fallback):
        if not m:
            continue
        try:
            text = chat(base, key, m, system, user,
                        max_tokens=int(llm_cfg.get("max_tokens", 3000)),
                        temperature=float(llm_cfg.get("temperature", 0.8)))
            data = _extract_json(text)
            titles = [t for t in data.get("titles", []) if t]
            body = data.get("body", "")
            tags = data.get("tags", [])
            if titles and body:
                return {"titles": titles[:3], "body": body, "tags": tags}
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(1.5)
    raise RuntimeError(f"LLM 均失败：{last_err}")


def template_copy(pack: dict, pid: str, pcfg: dict, tag_pool: list,
                  attribution: str) -> dict:
    """无 LLM 时的结构模板：占位符清晰，用户填空即可。"""
    title = f"{pack.get('project', '作品名')}｜{pack.get('tagline', '一句话简介')[:14]}"
    title = title[:pcfg.get("title_max", 999)]
    brand = pack.get("brand") or {}
    tagline = pack.get("tagline", "")
    lines = [
        f"【开头钩子：一句话让人停下，例如「{tagline[:18]}」】",
        "",
        f"《{pack.get('project', '作品名')}》——{tagline}",
        "",
        "【中间两三段：作品看点/角色/名场面，用 emoji 分段】",
        "",
        "【结尾互动提问】你会选谁？评论区告诉我👇",
    ]
    if brand.get("required") and brand.get("url"):
        lines += ["", f"在线试玩：{brand['url']}"]
        lines += ["", attribution]
    body = "\n".join(lines)
    inline = " ".join(f"#{t}" for t in tag_pool[:5])
    body = f"{body}\n\n{inline}"
    return {"titles": [title, f"关于{pack.get('project', '它')}，说点心里话",
                       f"{tagline[:16]}？"], "body": body, "tags": tag_pool[:5]}
