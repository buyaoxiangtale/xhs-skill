#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Private-config media client for xhs-vn-post & promo-pack (t2i / edit / video).

Keeps all server addresses, SSH targets, and remote paths strictly outside the git
repository (~/.xhs-vn-post/media.local.json) and redacts secrets from all outputs.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import uuid

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CONFIG = REPO_ROOT / "config" / "media.example.json"
STYLES_PATH = REPO_ROOT / "config" / "visual_styles.json"
OPENAI_SIZES = {"1024x1024", "1024x1536", "1536x1024", "auto"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".gif"}
_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class MediaGenError(ValueError):
    """Sanitized operational error."""


def default_private_config_path() -> Path:
    return Path.home() / ".xhs-vn-post" / "media.local.json"


def load_dotenv_map(*paths: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines from one or more .env files without third-party libs."""
    env_map: dict[str, str] = {}
    for p in paths:
        if not p or not p.is_file():
            continue
        for raw_line in p.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1]
            if key:
                env_map[key] = val
    return env_map


def expand_placeholders(obj: Any, env_map: dict[str, str]) -> Any:
    """Recursively expand ${VAR} using os.environ first, then dotenv map."""
    if isinstance(obj, dict):
        return {k: expand_placeholders(v, env_map) for k, v in obj.items()}
    if isinstance(obj, list):
        return [expand_placeholders(v, env_map) for v in obj]
    if isinstance(obj, str):
        def _sub(match: re.Match[str]) -> str:
            var = match.group(1)
            val = os.environ.get(var)
            if val is None:
                val = env_map.get(var)
            if val is None or not str(val).strip():
                raise MediaGenError(f"私有配置引用了环境变量 ${{{var}}}，但当前未设置该变量")
            return str(val).strip()
        return _PLACEHOLDER_RE.sub(_sub, obj)
    return obj


def find_config_path(explicit: Path | None = None, repo_root: Path | None = None) -> Path:
    if explicit is not None:
        p = Path(explicit).expanduser().resolve()
        if not p.is_file():
            raise MediaGenError("指定的私有媒体配置文件不存在")
        return p
    env_cfg = os.environ.get("XHS_MEDIA_CONFIG")
    if env_cfg and env_cfg.strip():
        p = Path(env_cfg.strip()).expanduser().resolve()
        if not p.is_file():
            raise MediaGenError("环境变量 XHS_MEDIA_CONFIG 指向的配置文件不存在")
        return p
    root = repo_root or REPO_ROOT
    candidates = [
        default_private_config_path(),
        root / "media.local.json",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    raise MediaGenError(
        "未找到私有媒体配置文件；请运行 `python scripts/media_gen.py init-private` "
        "在 ~/.xhs-vn-post/media.local.json 创建外置配置（不会进入 Git 仓库）。"
    )


def collect_secrets(cfg: dict[str, Any]) -> list[str]:
    """Collect sensitive strings that must never appear in doctor output or errors."""
    secrets: list[str] = []
    ssh = cfg.get("ssh") or {}
    for key in ("target", "remote_app_dir", "identity_file"):
        val = ssh.get(key)
        if isinstance(val, str) and val.strip():
            secrets.append(val.strip())
            if "@" in val:
                user, host = val.strip().split("@", 1)
                if user:
                    secrets.append(user)
                if host:
                    secrets.append(host)
    http = cfg.get("http") or {}
    for key in ("image_base_url", "video_base_url", "local_workflows_dir"):
        val = http.get(key)
        if isinstance(val, str) and val.strip():
            parsed = urlsplit(val.strip())
            if parsed.hostname and parsed.hostname not in {"127.0.0.1", "localhost"}:
                secrets.append(parsed.hostname)
            if parsed.username:
                secrets.append(parsed.username)
            if parsed.password:
                secrets.append(parsed.password)
    openai = ((cfg.get("image") or {}).get("openai") or {})
    key = openai.get("api_key")
    if isinstance(key, str) and key.strip():
        secrets.append(key.strip())
    metaso_key = ((cfg.get("video") or {}).get("metaso") or {}).get("api_key")
    if isinstance(metaso_key, str) and metaso_key.strip():
        secrets.append(metaso_key.strip())
    return sorted({s for s in secrets if len(s) >= 3}, key=len, reverse=True)


def redact_text(text: str, secrets: list[str]) -> str:
    out = text
    for sec in secrets:
        out = out.replace(sec, "[REDACTED]")
    return out


def load_private_config(explicit: Path | None = None, repo_root: Path | None = None) -> tuple[Path, dict[str, Any], list[str]]:
    cfg_path = find_config_path(explicit, repo_root=repo_root)
    raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise MediaGenError("媒体配置文件根必须是 JSON 对象")
    root = repo_root or REPO_ROOT
    env_map = load_dotenv_map(
        root / ".env",
        root / ".env.local",
        cfg_path.parent / ".env",
    )
    cfg = expand_placeholders(raw, env_map)
    if env_map.get("METASO_API_KEY") and isinstance(cfg.get("video"), dict):
        metaso = cfg["video"].setdefault("metaso", {})
        if not metaso.get("api_key"):
            metaso["api_key"] = env_map["METASO_API_KEY"]
    transport = cfg.get("transport", "ssh")
    if transport not in {"ssh", "http"}:
        raise MediaGenError("配置 transport 仅支持 ssh 或 http")
    secrets = collect_secrets(cfg)
    return cfg_path, cfg, secrets


def validate_multiple_of_32(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value % 32 != 0:
        raise MediaGenError(f"{label} 必须是 32 的正整数倍（当前：{value}）")
    return value


def validate_seed(value: int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MediaGenError(f"seed 必须是非负整数（当前：{value}）")
    return value


def _apply_seed(wf: dict[str, Any], spec: dict[str, Any], seed: int | None, default_node: str, default_field: str) -> None:
    if validate_seed(seed) is None:
        return
    seed_node = str(spec.get("seed_node", default_node))
    seed_field = str(spec.get("seed_field", default_field))
    if seed_node not in wf or not isinstance(wf[seed_node].get("inputs"), dict):
        raise MediaGenError(f"workflow 缺少种子节点 {seed_node}")
    wf[seed_node]["inputs"][seed_field] = seed


def unwrap_prompt_graph(raw_wf: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw_wf, dict):
        raise MediaGenError("ComfyUI workflow JSON 必须是对象")
    graph = raw_wf.get("prompt", raw_wf)
    if not isinstance(graph, dict) or not graph:
        raise MediaGenError("ComfyUI workflow 缺少节点图")
    return deepcopy(graph)


def patch_t2i_workflow(
    raw_wf: dict[str, Any],
    *,
    prompt: str,
    width: int,
    height: int,
    prefix: str,
    spec: dict[str, Any],
    seed: int | None = None,
) -> dict[str, Any]:
    validate_multiple_of_32(width, "width")
    validate_multiple_of_32(height, "height")
    wf = unwrap_prompt_graph(raw_wf)
    p_node = str(spec.get("prompt_node", "4"))
    p_field = str(spec.get("prompt_field", "text"))
    s_node = str(spec.get("size_node", "6"))
    out_node = str(spec.get("save_node", "9"))
    for nid in (p_node, s_node, out_node):
        if nid not in wf or not isinstance(wf[nid].get("inputs"), dict):
            raise MediaGenError(f"文生图 workflow 缺少节点 {nid}")
    wf[p_node]["inputs"][p_field] = prompt
    wf[s_node]["inputs"].update(width=width, height=height)
    wf[out_node]["inputs"]["filename_prefix"] = prefix
    _apply_seed(wf, spec, seed, "7", "seed")
    return {"prompt": wf}


def patch_edit_workflow(
    raw_wf: dict[str, Any],
    *,
    prompt: str,
    ref_name: str,
    width: int,
    height: int,
    prefix: str,
    spec: dict[str, Any],
    seed: int | None = None,
) -> dict[str, Any]:
    validate_multiple_of_32(width, "width")
    validate_multiple_of_32(height, "height")
    wf = unwrap_prompt_graph(raw_wf)
    p_node = str(spec.get("prompt_node", "49"))
    p_field = str(spec.get("prompt_field", "prompt"))
    r_node = str(spec.get("ref_node", "54"))
    r_field = str(spec.get("ref_field", "image"))
    s_node = str(spec.get("size_node", "55"))
    out_node = str(spec.get("save_node", "9"))
    for nid in (p_node, r_node, s_node, out_node):
        if nid not in wf or not isinstance(wf[nid].get("inputs"), dict):
            raise MediaGenError(f"改图 workflow 缺少节点 {nid}")
    wf[p_node]["inputs"][p_field] = prompt
    wf[r_node]["inputs"][r_field] = ref_name
    wf[s_node]["inputs"].update(width=width, height=height)
    wf[out_node]["inputs"]["filename_prefix"] = prefix
    _apply_seed(wf, spec, seed, "7", "seed")
    return {"prompt": wf}


def seconds_to_frames(seconds: float, spec: dict[str, Any]) -> int:
    """Convert target clip seconds into a valid workflow frame count with safety margin."""
    fps = float(spec.get("fps") or 24)
    step = max(1, int(spec.get("frame_step") or 4))
    offset = int(spec.get("frame_offset") or 0)
    margin = float(spec.get("length_margin_sec", 0.25))
    min_len = max(1, int(spec.get("min_length") or 32))
    max_len = max(min_len, int(spec.get("max_length") or 160))
    raw = math.ceil(max(0.1, float(seconds) + margin) * fps)
    rem = (raw - offset) % step
    aligned = raw if rem == 0 else raw + (step - rem)
    return max(min_len, min(max_len, aligned))


def patch_video_workflow(
    raw_wf: dict[str, Any],
    *,
    prompt: str,
    width: int,
    height: int,
    length: int,
    prefix: str,
    spec: dict[str, Any],
    first_frame_name: str | None = None,
    last_frame_name: str | None = None,
    audio_name: str | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    validate_multiple_of_32(width, "width")
    validate_multiple_of_32(height, "height")
    if isinstance(length, bool) or not isinstance(length, int) or length <= 0:
        raise MediaGenError(f"length 必须是正整数（当前：{length}）")
    wf = unwrap_prompt_graph(raw_wf)
    p_node = str(spec.get("prompt_node", "5"))
    p_field = str(spec.get("prompt_field", "prompt"))
    out_node = str(spec.get("save_node", "14"))
    ff_node = str(spec.get("first_frame_node", "15"))
    ff_field = str(spec.get("first_frame_field", "first_frame"))
    for nid in (p_node, out_node):
        if nid not in wf or not isinstance(wf[nid].get("inputs"), dict):
            raise MediaGenError(f"视频 workflow 缺少节点 {nid}")
    wf[p_node]["inputs"][p_field] = prompt
    wf[p_node]["inputs"].update(width=width, height=height, length=length)
    if first_frame_name:
        wf[ff_node] = {"class_type": "LoadImage", "inputs": {"image": first_frame_name}}
        wf[p_node]["inputs"][ff_field] = [ff_node, 0]
    if last_frame_name:
        lf_node = spec.get("last_frame_node")
        if not lf_node:
            raise MediaGenError("当前视频工作流未配置 last_frame_node，无法使用 --last-frame")
        lf_node = str(lf_node)
        lf_field = str(spec.get("last_frame_field", "last_frame"))
        wf[lf_node] = {"class_type": "LoadImage", "inputs": {"image": last_frame_name}}
        wf[p_node]["inputs"][lf_field] = [lf_node, 0]
    if audio_name:
        aud_node = spec.get("audio_node")
        if not aud_node:
            raise MediaGenError("当前视频工作流未配置 audio_node，无法使用 --audio")
        aud_node = str(aud_node)
        aud_field = str(spec.get("audio_field", "audio"))
        aud_class = str(spec.get("audio_loader_class", "LoadAudio"))
        aud_input_key = str(spec.get("audio_loader_field", "audio"))
        wf[aud_node] = {"class_type": aud_class, "inputs": {aud_input_key: audio_name}}
        wf[p_node]["inputs"][aud_field] = [aud_node, 0]
    wf[out_node]["inputs"]["filename_prefix"] = prefix
    _apply_seed(wf, spec, seed, "9", "noise_seed")
    return {"prompt": wf}


def extract_output_file(
    history: dict[str, Any],
    prompt_id: str,
    *,
    media_kind: str = "image",
) -> tuple[str, str, str] | None:
    """Parse ComfyUI /history/<id> response; return (filename, subfolder, type) or None while pending."""
    entry = history.get(prompt_id)
    if entry is None:
        return None
    status = entry.get("status") or {}
    if status.get("status_str") == "error":
        raise MediaGenError("ComfyUI 执行失败，请检查远端服务日志与参数")
    outputs = entry.get("outputs") or {}
    preferred_exts = VIDEO_EXTS if media_kind == "video" else IMAGE_EXTS
    buckets = ("videos", "gifs", "images") if media_kind == "video" else ("images", "gifs", "videos")

    candidates: list[tuple[int, str, str, str]] = []
    for node_out in outputs.values():
        if not isinstance(node_out, dict):
            continue
        for b_idx, bucket in enumerate(buckets):
            rows = node_out.get(bucket)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict) or not row.get("filename"):
                    continue
                fname = str(row["filename"])
                ext = Path(fname).suffix.lower()
                ext_rank = 0 if ext in preferred_exts else 1
                candidates.append((ext_rank * 10 + b_idx, fname, str(row.get("subfolder", "")), str(row.get("type", "output"))))
    if candidates:
        candidates.sort(key=lambda item: item[0])
        _, fname, subfolder, ftype = candidates[0]
        return fname, subfolder, ftype
    if status.get("completed"):
        raise MediaGenError("ComfyUI 任务已完成，但 history 中未找到输出文件")
    return None


def _audio_upload_target(endpoint: str | None) -> tuple[str, str]:
    """ComfyUI 默认走 /upload/image；路径里带 audio 时改用音频表单字段。"""
    path = str(endpoint or "/upload/image").strip() or "/upload/image"
    if not path.startswith("/"):
        path = "/" + path
    field = "audio" if "audio" in path else "image"
    return path, field


def _encode_multipart(field_name: str, file_path: Path) -> tuple[bytes, str]:
    boundary = f"----xhsMediaGen{uuid.uuid4().hex}"
    ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    file_bytes = file_path.read_bytes()
    parts = [
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{file_path.name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n".encode("utf-8"),
        file_bytes,
        b"\r\n",
        f'--{boundary}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'.encode("utf-8"),
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class HttpComfyTransport:
    """Talks directly to local or SSH-tunneled ComfyUI HTTP endpoints."""

    def __init__(self, cfg: dict[str, Any], cfg_path: Path, secrets: list[str]) -> None:
        self.cfg = cfg
        self.cfg_path = cfg_path
        self.secrets = secrets
        http_cfg = cfg.get("http") or {}
        img_port = int((cfg.get("image") or {}).get("port", 8188))
        vid_port = int((cfg.get("video") or {}).get("port", 8189))
        self.base_urls = {
            "image": str(http_cfg.get("image_base_url") or f"http://127.0.0.1:{img_port}").rstrip("/"),
            "video": str(http_cfg.get("video_base_url") or f"http://127.0.0.1:{vid_port}").rstrip("/"),
        }
        wf_dir = http_cfg.get("local_workflows_dir")
        self.wf_dir = Path(wf_dir).expanduser().resolve() if wf_dir else cfg_path.parent

    def _req(self, service: str, path: str, *, data: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 30) -> bytes:
        url = self.base_urls[service] + path
        req = Request(url, data=data, headers=headers or {})
        try:
            with urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (HTTPError, URLError, OSError) as exc:
            raise MediaGenError(redact_text(f"HTTP 请求失败（{service}）：{exc}", self.secrets)) from exc

    def health(self, service: str) -> dict[str, Any]:
        try:
            raw = self._req(service, "/system_stats", timeout=5)
            data = json.loads(raw.decode("utf-8"))
            ver = (data.get("system") or {}).get("comfyui_version") or "unknown"
            return {"ok": True, "comfyui_version": ver}
        except Exception as exc:
            return {"ok": False, "error": redact_text(str(exc), self.secrets)}

    def load_workflow(self, rel_path: str) -> dict[str, Any]:
        p = Path(rel_path)
        target = p if p.is_absolute() else (self.wf_dir / p)
        if not target.is_file():
            raise MediaGenError(f"找不到工作流文件：{p.name}")
        return json.loads(target.read_text(encoding="utf-8-sig"))

    def upload_image(self, service: str, local_path: Path) -> str:
        body, content_type = _encode_multipart("image", local_path)
        raw = self._req(service, "/upload/image", data=body, headers={"Content-Type": content_type}, timeout=60)
        res = json.loads(raw.decode("utf-8"))
        if not res.get("name"):
            raise MediaGenError("上传参考图未返回文件名")
        return str(res["name"])

    def upload_audio(self, service: str, local_path: Path, *, endpoint: str = "/upload/image") -> str:
        path, field = _audio_upload_target(endpoint)
        body, content_type = _encode_multipart(field, local_path)
        raw = self._req(service, path, data=body, headers={"Content-Type": content_type}, timeout=60)
        res = json.loads(raw.decode("utf-8"))
        if not res.get("name"):
            raise MediaGenError("上传音频未返回文件名")
        return str(res["name"])

    def submit_prompt(self, service: str, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw = self._req(service, "/prompt", data=body, headers={"Content-Type": "application/json"}, timeout=30)
        res = json.loads(raw.decode("utf-8"))
        pid = res.get("prompt_id")
        if not pid:
            raise MediaGenError("ComfyUI 未返回 prompt_id")
        return str(pid)

    def get_history(self, service: str, prompt_id: str) -> dict[str, Any]:
        raw = self._req(service, f"/history/{prompt_id}", timeout=15)
        return json.loads(raw.decode("utf-8"))

    def download_output(self, service: str, filename: str, subfolder: str, file_type: str, dest: Path) -> None:
        query = urlencode({"filename": filename, "subfolder": subfolder, "type": file_type})
        data = self._req(service, f"/view?{query}", timeout=120)
        if not data:
            raise MediaGenError("下载生成结果为空文件")
        _atomic_write_bytes(dest, data)


class SshComfyTransport:
    """Runs ComfyUI requests over direct SSH without requiring a manual port tunnel."""

    def __init__(self, cfg: dict[str, Any], secrets: list[str]) -> None:
        self.cfg = cfg
        self.secrets = secrets
        ssh_cfg = cfg.get("ssh") or {}
        target = str(ssh_cfg.get("target") or "").strip()
        if not target:
            raise MediaGenError("SSH 模式缺少 ssh.target 配置")
        self.target = target
        self.port = int(ssh_cfg.get("port", 22))
        self.identity_file = str(ssh_cfg.get("identity_file") or "").strip()
        self.remote_app_dir = str(ssh_cfg.get("remote_app_dir") or "").strip()
        if not self.remote_app_dir:
            raise MediaGenError("SSH 模式缺少 ssh.remote_app_dir 配置")
        self.service_ports = {
            "image": int((cfg.get("image") or {}).get("port", 8188)),
            "video": int((cfg.get("video") or {}).get("port", 8189)),
        }

    def _ssh_cmd(self, remote_cmd: str) -> list[str]:
        exe = shutil.which("ssh")
        if not exe:
            raise MediaGenError("未找到 ssh 客户端；请安装 OpenSSH 或改用 http 隧道模式")
        cmd = [exe, "-o", "BatchMode=yes", "-o", "ConnectTimeout=12"]
        if self.port != 22:
            cmd += ["-p", str(self.port)]
        if self.identity_file:
            cmd += ["-i", str(Path(self.identity_file).expanduser())]
        cmd += [self.target, remote_cmd]
        return cmd

    def _run_ssh(self, remote_cmd: str, *, stdin_bytes: bytes | None = None, timeout: int = 60) -> bytes:
        res = subprocess.run(self._ssh_cmd(remote_cmd), input=stdin_bytes, capture_output=True, timeout=timeout)
        if res.returncode != 0:
            err = (res.stderr or b"").decode("utf-8", "replace").strip()
            raise MediaGenError(redact_text(f"SSH 执行失败（rc={res.returncode}）：{err[-240:]}", self.secrets))
        return res.stdout

    def health(self, service: str) -> dict[str, Any]:
        port = self.service_ports[service]
        try:
            out = self._run_ssh(f"curl -s -f -m 4 http://127.0.0.1:{port}/system_stats", timeout=15)
            data = json.loads(out.decode("utf-8"))
            ver = (data.get("system") or {}).get("comfyui_version") or "unknown"
            return {"ok": True, "comfyui_version": ver}
        except Exception as exc:
            return {"ok": False, "error": redact_text(str(exc), self.secrets)}

    def load_workflow(self, rel_path: str) -> dict[str, Any]:
        r_path = rel_path if rel_path.startswith("/") else f"{self.remote_app_dir.rstrip('/')}/{rel_path}"
        out = self._run_ssh(f"cat -- {shlex.quote(r_path)}", timeout=20)
        return json.loads(out.decode("utf-8-sig"))

    def load_workflows_batch(self, rel_paths: list[str]) -> dict[str, dict[str, Any]]:
        """Fetch multiple workflow JSONs in one SSH round-trip to avoid handshake throttling."""
        resolved = {
            rp: (rp if rp.startswith("/") else f"{self.remote_app_dir.rstrip('/')}/{rp}")
            for rp in rel_paths
        }
        py_script = (
            "import json, sys; from pathlib import Path; "
            "items = json.loads(sys.stdin.read()); "
            "print(json.dumps({k: Path(v).read_text(encoding='utf-8-sig') for k, v in items.items()}))"
        )
        out = self._run_ssh(
            f"python3 -c {shlex.quote(py_script)}",
            stdin_bytes=json.dumps(resolved).encode("utf-8"),
            timeout=30,
        )
        raw_map = json.loads(out.decode("utf-8"))
        return {k: json.loads(v) for k, v in raw_map.items()}

    def upload_image(self, service: str, local_path: Path) -> str:
        return self._upload_file(service, local_path, endpoint="/upload/image", missing="远端上传参考图未返回文件名")

    def upload_audio(self, service: str, local_path: Path, *, endpoint: str = "/upload/image") -> str:
        return self._upload_file(service, local_path, endpoint=endpoint, missing="远端上传音频未返回文件名")

    def _upload_file(self, service: str, local_path: Path, *, endpoint: str, missing: str) -> str:
        port = self.service_ports[service]
        path, field = _audio_upload_target(endpoint)
        ext = local_path.suffix or (".wav" if field == "audio" else ".png")
        remote_cmd = (
            f"tmp=$(mktemp /tmp/xhs_ref_XXXXXX{shlex.quote(ext)}) && "
            f"trap 'rm -f \"$tmp\"' EXIT && "
            f"cat > \"$tmp\" && "
            f"curl -s -f -F \"{field}=@$tmp\" -F \"overwrite=true\" http://127.0.0.1:{port}{path}"
        )
        out = self._run_ssh(remote_cmd, stdin_bytes=local_path.read_bytes(), timeout=90)
        res = json.loads(out.decode("utf-8"))
        if not res.get("name"):
            raise MediaGenError(missing)
        return str(res["name"])

    def submit_prompt(self, service: str, payload: dict[str, Any]) -> str:
        port = self.service_ports[service]
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        out = self._run_ssh(
            f"curl -s -f -X POST http://127.0.0.1:{port}/prompt -H 'Content-Type: application/json' --data-binary @-",
            stdin_bytes=body,
            timeout=30,
        )
        res = json.loads(out.decode("utf-8"))
        pid = res.get("prompt_id")
        if not pid:
            raise MediaGenError("ComfyUI 未返回 prompt_id")
        return str(pid)

    def get_history(self, service: str, prompt_id: str) -> dict[str, Any]:
        port = self.service_ports[service]
        out = self._run_ssh(f"curl -s -f http://127.0.0.1:{port}/history/{shlex.quote(prompt_id)}", timeout=20)
        return json.loads(out.decode("utf-8"))

    def download_output(self, service: str, filename: str, subfolder: str, file_type: str, dest: Path) -> None:
        port = self.service_ports[service]
        query = urlencode({"filename": filename, "subfolder": subfolder, "type": file_type})
        data = self._run_ssh(f"curl -s -f {shlex.quote(f'http://127.0.0.1:{port}/view?{query}')}", timeout=180)
        if not data:
            raise MediaGenError("下载生成结果为空文件")
        _atomic_write_bytes(dest, data)


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".part_", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        tmp_path.replace(dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_transport(cfg: dict[str, Any], cfg_path: Path, secrets: list[str]):
    if cfg.get("transport", "ssh") == "http":
        return HttpComfyTransport(cfg, cfg_path, secrets)
    return SshComfyTransport(cfg, secrets)


def _ensure_output_writable(output: Path, overwrite: bool) -> Path:
    dest = output.resolve()
    if dest.exists() and not overwrite:
        raise MediaGenError(f"输出文件已存在，跳过覆盖（传 --overwrite 可覆盖）：{dest.name}")
    return dest


def _poll_until_ready(transport, service: str, prompt_id: str, *, media_kind: str, timeout: int, interval: float) -> tuple[str, str, str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        history = transport.get_history(service, prompt_id)
        found = extract_output_file(history, prompt_id, media_kind=media_kind)
        if found is not None:
            return found
        time.sleep(interval)
    raise MediaGenError(f"{media_kind} 生成超时（>{timeout}s），请先检查远端服务状态后再决定是否重试")


def _video_workflow_warnings(transport, spec: dict[str, Any]) -> list[str]:
    """Warn when a configured lip-sync node is absent. Never fail t2i or edit."""
    rel = str((spec or {}).get("workflow") or "").strip()
    if not rel:
        return []
    try:
        graph = unwrap_prompt_graph(transport.load_workflow(rel))
    except Exception:
        return []
    prompt_id = str(spec.get("prompt_node") or "5")
    prompt_node = graph.get(prompt_id)
    prompt_inputs = prompt_node.get("inputs") if isinstance(prompt_node, dict) else {}
    if not isinstance(prompt_inputs, dict):
        prompt_inputs = {}
    warnings: list[str] = []
    checks = (
        ("last_frame_node", "last_frame_field", "last_frame"),
        ("audio_node", "audio_field", "audio"),
    )
    for node_key, field_key, default_field in checks:
        node_id = str(spec.get(node_key) or "").strip()
        if not node_id:
            continue
        field = str(spec.get(field_key) or default_field)
        node = graph.get(node_id)
        node_inputs = node.get("inputs") if isinstance(node, dict) else None
        node_has_field = isinstance(node_inputs, dict) and field in node_inputs
        if node_id in graph or field in prompt_inputs or node_has_field:
            continue
        warnings.append(f"video.t2v.{node_key}={node_id} 与字段 {field} 都不在视频工作流里")
    return warnings


def run_doctor(cfg: dict[str, Any], cfg_path: Path, secrets: list[str], transport=None) -> dict[str, Any]:
    tr = transport or build_transport(cfg, cfg_path, secrets)
    if video_provider(cfg) == "metaso":
        from metaso_h3 import MetasoError

        try:
            _metaso_client(cfg).request("/api/minimax/v1/models")
            video = {"ok": True, "provider": "metaso", "resolution": _metaso_settings(cfg).get("resolution", "480p")}
        except MetasoError as exc:
            video = {"ok": False, "provider": "metaso", "error": str(exc)}
    else:
        video = dict(tr.health("video"))
        warnings = _video_workflow_warnings(tr, (cfg.get("video") or {}).get("t2v") or {})
        if warnings:
            video["warnings"] = warnings
    return {
        "status": "ok",
        "config_location": "external_private" if cfg_path.parent == default_private_config_path().parent else "local_ignored",
        "transport": cfg.get("transport", "ssh"),
        "services": {
            "image": tr.health("image"),
            "video": video,
        },
        "capabilities": {
            "t2i": bool((cfg.get("image") or {}).get("t2i")),
            "edit": bool((cfg.get("image") or {}).get("edit")),
            "video": video_provider(cfg) == "metaso" or bool((cfg.get("video") or {}).get("t2v")),
        },
    }


def image_provider(cfg: dict[str, Any]) -> str:
    provider = str((cfg.get("image") or {}).get("provider") or "comfyui")
    if provider not in {"comfyui", "openai"}:
        raise MediaGenError("image.provider 仅支持 comfyui 或 openai")
    return provider


def load_visual_styles(path: Path | None = None) -> dict[str, Any]:
    target = path or STYLES_PATH
    if not target.is_file():
        raise MediaGenError("找不到画风预设 config/visual_styles.json")
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data:
        raise MediaGenError("画风预设必须是非空对象")
    return data


def dialogue_sha256(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _forbidden_style_hits(prompt: str, words: list) -> list[str]:
    """Match forbidden style terms on word boundaries, and allow an explicit negation."""
    hits = []
    for word in words:
        term = str(word).strip()
        if not term:
            continue
        pattern = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(prompt):
            prefix = prompt[:match.start()].rstrip().split()
            if prefix and prefix[-1].lower() in {"no", "not", "without"}:
                continue
            hits.append(term)
            break
    return hits


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def apply_style_lock(prompt: str, style_id: str | None, *, kind: str, chinese_video: bool = False) -> str:
    """Prepend the work's single style lock. Reject cross-style words in the shot prompt."""
    if not style_id:
        return prompt
    styles = load_visual_styles()
    style = styles.get(style_id)
    if not isinstance(style, dict):
        raise MediaGenError(f"未知画风 style_id：{style_id}")
    hits = _forbidden_style_hits(prompt, style.get("forbidden_in_prompt") or [])
    if hits:
        raise MediaGenError(f"分镜 Prompt 混入了与画风 {style_id} 冲突的词：{', '.join(hits)}")
    if kind == "video" and chinese_video:
        return str(style.get("video_prefix_zh") or "") + prompt
    positive = str(style.get("positive_lock") or "").strip()
    negative = str(style.get("negative_lock") or "").strip()
    if kind == "video":
        negative = re.sub(r"\btext\b", "added captions and titles", negative)
    if not positive and not negative:
        return prompt
    prefix = str(style.get("video_prefix") or "") if kind == "video" else ""
    locked = f"{prefix}{positive}. {prompt}"
    if negative:
        locked += f". Avoid: {negative}."
    return locked


def _append_ledger(dest: Path, row: dict[str, Any]) -> Path:
    ledger = dest.parent / "generation_ledger.jsonl"
    line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return ledger


def _record_generation(
    dest: Path,
    *,
    cmd: str,
    prompt_sent: str,
    provider: str,
    model: str,
    refs: list[Path],
    style_id: str | None,
    shot_id: str | None,
    dialogue: str,
    seed: int | None,
) -> dict[str, Any]:
    spoken = dialogue.strip()
    row = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "cmd": cmd,
        "shot_id": shot_id or "",
        "provider": provider,
        "model": model,
        "style_id": style_id or "",
        "refs": [{"path": str(path), "sha256": file_sha256(path)} for path in refs if path.is_file()],
        "prompt_sent": prompt_sent,
        "dialogue": spoken,
        "dialogue_sha256": dialogue_sha256(spoken) if spoken else "",
        "seed": seed,
        "output": str(dest),
        "output_sha256": file_sha256(dest),
    }
    _append_ledger(dest, row)
    return row


def _openai_settings(cfg: dict[str, Any]) -> dict[str, str]:
    block = ((cfg.get("image") or {}).get("openai") or {})
    key = str(block.get("api_key") or "").strip()
    if not key:
        raise MediaGenError("OpenAI 生图缺少 image.openai.api_key")
    return {
        "base_url": str(block.get("base_url") or "https://api.openai.com").rstrip("/"),
        "api_key": key,
        "model": str(block.get("default_model") or "gpt-image-2.6-sunburst"),
        "draft_model": str(block.get("draft_model") or "gpt-image-2.6-flare"),
        "size": str(block.get("default_size") or "1024x1536"),
        "quality": str(block.get("default_quality") or "high"),
        "complexity": str(block.get("default_complexity") or "").strip() if "default_complexity" in block else "medium",
    }


def openai_image_endpoint(base_url: str, action: str) -> str:
    """Join an OpenAI-compatible base. A base that already ends in /v1 is not doubled."""
    base = base_url.rstrip("/")
    suffix = f"/images/{action}"
    if base.endswith("/v1"):
        return base + suffix
    return base + "/v1" + suffix


def _optional_complexity(explicit: str | None, default: str) -> str:
    if explicit is not None:
        return explicit.strip()
    return default.strip()


def _openai_size(width: int | None, height: int | None, default_size: str) -> str:
    if width is None and height is None:
        size = default_size
    else:
        size = f"{int(width)}x{int(height)}"
    if size not in OPENAI_SIZES:
        raise MediaGenError(f"OpenAI 生图尺寸仅支持 {', '.join(sorted(OPENAI_SIZES))}（当前：{size}）")
    return size


def build_openai_multipart(fields: list[tuple[str, str]], files: list[tuple[str, Path]]) -> tuple[bytes, str]:
    boundary = f"----xhsOpenAI{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )
    for name, path in files:
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
        )
        chunks.append(path.read_bytes())
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _openai_request(url: str, api_key: str, *, data: bytes, content_type: str, secrets: list[str], timeout: int) -> bytes:
    req = Request(url, data=data, headers={"Authorization": f"Bearer {api_key}", "Content-Type": content_type})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except (HTTPError, URLError, OSError) as exc:
        raise MediaGenError(redact_text(f"OpenAI 生图请求失败：{exc}", secrets)) from exc


def _fetch_bytes(url: str, secrets: list[str], *, headers: dict[str, str] | None = None, timeout: int = 120) -> bytes:
    req = Request(url, headers=headers or {})
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except (HTTPError, URLError, OSError) as exc:
        raise MediaGenError(redact_text(f"下载图片失败：{exc}", secrets)) from exc
    if not data:
        raise MediaGenError("下载图片为空")
    return data


def _write_openai_image(raw: bytes, dest: Path, secrets: list[str]) -> None:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise MediaGenError("OpenAI 生图返回的不是 JSON") from exc
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise MediaGenError("OpenAI 生图响应缺少 data")
    import base64
    row = rows[0]
    b64 = row.get("b64_json")
    if isinstance(b64, str) and b64.strip():
        _atomic_write_bytes(dest, base64.b64decode(b64))
        return
    url = row.get("url")
    if isinstance(url, str) and url.strip():
        # CDN 地址不携带 API Key。
        _atomic_write_bytes(dest, _fetch_bytes(url.strip(), secrets))
        return
    raise MediaGenError("OpenAI 生图响应缺少 b64_json 和图片地址")


def _resolve_refs(ref_image: Path | None, refs: list[Path] | None) -> list[Path]:
    ordered: list[Path] = []
    if ref_image is not None:
        ordered.append(Path(ref_image))
    ordered.extend(Path(item) for item in (refs or []))
    unique: list[Path] = []
    seen: set[str] = set()
    for item in ordered:
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    if not unique:
        raise MediaGenError("edit 至少需要一张 --ref")
    for item in unique:
        if not item.is_file():
            raise MediaGenError(f"参考图不存在：{item}")
    return unique


def _ref_role_prefix(refs: list[Path]) -> str:
    if len(refs) < 2:
        return ""
    roles = " ".join(f"Image {index} is the reference file {path.name}." for index, path in enumerate(refs, 1))
    return roles + " "


def _ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise MediaGenError("未找到 ffmpeg，无法抽帧")
    return exe


def _ffprobe_duration(video: Path) -> float:
    exe = shutil.which("ffprobe") or _ffmpeg_bin()
    if Path(exe).name.startswith("ffmpeg") and not shutil.which("ffprobe"):
        raise MediaGenError("未找到 ffprobe，无法读取视频时长")
    probe = shutil.which("ffprobe")
    if not probe:
        raise MediaGenError("未找到 ffprobe，无法读取视频时长")
    res = subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True, timeout=30,
    )
    if res.returncode != 0:
        raise MediaGenError(f"无法读取视频时长：{video.name}")
    try:
        return max(0.0, float(res.stdout.strip()))
    except ValueError as exc:
        raise MediaGenError(f"无法读取视频时长：{video.name}") from exc


def extract_frame(video: Path, at: str, output: Path, *, overwrite: bool = False) -> dict[str, Any]:
    src = video.resolve()
    if not src.is_file():
        raise MediaGenError(f"视频不存在：{src.name}")
    dest = _ensure_output_writable(output, overwrite)
    duration = _ffprobe_duration(src)
    if at == "tail":
        stamp = max(0.0, duration - 0.15)
    elif at == "head":
        stamp = min(0.2, max(0.0, duration - 0.05))
    else:
        try:
            stamp = float(at)
        except ValueError as exc:
            raise MediaGenError("--at 只能是 head、tail 或秒数") from exc
        if stamp < 0 or stamp > duration:
            raise MediaGenError(f"抽帧时间超出视频时长（{duration:.2f}s）")
    subprocess.run(
        [_ffmpeg_bin(), "-y", "-ss", f"{stamp:.3f}", "-i", str(src), "-frames:v", "1", str(dest)],
        check=True, capture_output=True, timeout=60,
    )
    if not dest.is_file() or dest.stat().st_size == 0:
        raise MediaGenError("抽帧没有写出图片")
    return {"output": str(dest), "at": round(stamp, 3), "video": str(src)}


def audit_clips(directory: Path, output: Path, *, overwrite: bool = False) -> dict[str, Any]:
    from PIL import Image, ImageDraw
    folder = directory.resolve()
    if not folder.is_dir():
        raise MediaGenError(f"抽帧目录不存在：{folder}")
    clips = sorted(folder.glob("clip_*.mp4"))
    if not clips:
        raise MediaGenError("目录里没有 clip_*.mp4")
    dest = _ensure_output_writable(output, overwrite)
    thumb_w, thumb_h = 360, 640
    labels = ("0.2s", "50%", "tail")
    sheet = Image.new("RGB", (thumb_w * 3 + 24, thumb_h * len(clips) + 28 * len(clips)), (18, 18, 18))
    draw = ImageDraw.Draw(sheet)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for row, clip in enumerate(clips):
            duration = _ffprobe_duration(clip)
            stamps = [min(0.2, max(0.0, duration - 0.05)), duration * 0.5, max(0.0, duration - 0.2)]
            draw.text((8, row * (thumb_h + 28) + 4), f"{clip.name}", fill=(230, 210, 170))
            for col, (stamp, label) in enumerate(zip(stamps, labels)):
                frame = tmp_dir / f"{clip.stem}_{col}.png"
                subprocess.run(
                    [_ffmpeg_bin(), "-y", "-ss", f"{stamp:.3f}", "-i", str(clip), "-frames:v", "1", str(frame)],
                    check=True, capture_output=True, timeout=60,
                )
                with Image.open(frame) as im:
                    tile = im.convert("RGB").resize((thumb_w, thumb_h))
                x = 8 + col * thumb_w
                y = row * (thumb_h + 28) + 24
                sheet.paste(tile, (x, y))
                draw.text((x + 6, y + 6), label, fill=(255, 255, 255))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=90)
    return {"output": str(dest), "clips": [path.name for path in clips]}


def run_t2i(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    prompt: str,
    output: Path,
    width: int | None = None,
    height: int | None = None,
    prefix: str | None = None,
    seed: int | None = None,
    overwrite: bool = False,
    timeout: int = 180,
    transport=None,
    style_id: str | None = None,
    shot_id: str | None = None,
    dialogue: str = "",
    quality: str | None = None,
    complexity: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    dest = _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    sent = apply_style_lock(prompt, style_id, kind="image")
    provider = image_provider(cfg)
    if provider == "openai":
        settings = _openai_settings(cfg)
        size = _openai_size(width, height, settings["size"])
        chosen = model or settings["model"]
        payload = {
            "model": chosen,
            "prompt": sent,
            "size": size,
            "quality": quality or settings["quality"],
            "n": 1,
        }
        chosen_complexity = _optional_complexity(complexity, settings["complexity"])
        if chosen_complexity:
            payload["complexity"] = chosen_complexity
        raw = _openai_request(
            openai_image_endpoint(settings["base_url"], "generations"), settings["api_key"],
            data=json.dumps(payload).encode("utf-8"), content_type="application/json",
            secrets=secrets, timeout=timeout,
        )
        _write_openai_image(raw, dest, secrets)
        res = {"kind": "t2i", "output": str(dest), "provider": "openai", "model": chosen, "size": size}
    else:
        spec = (cfg.get("image") or {}).get("t2i") or {}
        w = int(width or spec.get("default_width", 864))
        h = int(height or spec.get("default_height", 1536))
        pfx = prefix or spec.get("default_prefix", "bg/gen")
        tr = transport or build_transport(cfg, cfg_path, secrets)
        wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/flux3_klein_t2i.json")))
        payload = patch_t2i_workflow(wf_raw, prompt=sent, width=w, height=h, prefix=pfx, spec=spec, seed=seed)
        pid = tr.submit_prompt("image", payload)
        fname, sub, ftype = _poll_until_ready(tr, "image", pid, media_kind="image", timeout=timeout, interval=2.0)
        tr.download_output("image", fname, sub, ftype, dest)
        res = {"kind": "t2i", "output": str(dest), "provider": "comfyui", "model": "comfyui_t2i", "size": [w, h], "prompt_id": pid}
    if seed is not None:
        res["seed"] = seed
    ledger = _record_generation(
        dest, cmd="t2i", prompt_sent=sent, provider=res["provider"], model=str(res["model"]),
        refs=[], style_id=style_id, shot_id=shot_id, dialogue=dialogue, seed=seed,
    )
    res["dialogue_sha256"] = ledger["dialogue_sha256"]
    res["ledger"] = str(dest.parent / "generation_ledger.jsonl")
    return res


def run_edit(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    ref_image: Path | None = None,
    refs: list[Path] | None = None,
    prompt: str,
    output: Path,
    width: int | None = None,
    height: int | None = None,
    prefix: str | None = None,
    seed: int | None = None,
    overwrite: bool = False,
    timeout: int = 240,
    transport=None,
    style_id: str | None = None,
    shot_id: str | None = None,
    dialogue: str = "",
    quality: str | None = None,
    complexity: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    dest = _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    images = _resolve_refs(ref_image, refs)
    sent = _ref_role_prefix(images) + apply_style_lock(prompt, style_id, kind="image")
    provider = image_provider(cfg)
    if provider == "openai":
        settings = _openai_settings(cfg)
        size = _openai_size(width, height, settings["size"])
        chosen = model or settings["model"]
        fields = [
            ("model", chosen),
            ("prompt", sent),
            ("size", size),
            ("quality", quality or settings["quality"]),
        ]
        chosen_complexity = _optional_complexity(complexity, settings["complexity"])
        if chosen_complexity:
            fields.append(("complexity", chosen_complexity))
        body, content_type = build_openai_multipart(fields, [("image[]", path) for path in images])
        raw = _openai_request(
            openai_image_endpoint(settings["base_url"], "edits"), settings["api_key"],
            data=body, content_type=content_type, secrets=secrets, timeout=timeout,
        )
        _write_openai_image(raw, dest, secrets)
        res = {"kind": "edit", "output": str(dest), "provider": "openai", "model": chosen, "size": size, "refs": len(images)}
    else:
        if len(images) != 1:
            raise MediaGenError("ComfyUI edit 目前只接受一张 --ref；多图参考请把 image.provider 设为 openai")
        spec = (cfg.get("image") or {}).get("edit") or {}
        w = int(width or spec.get("default_width", 1024))
        h = int(height or spec.get("default_height", 1024))
        pfx = prefix or spec.get("default_prefix", "diff/edit")
        tr = transport or build_transport(cfg, cfg_path, secrets)
        ref_name = tr.upload_image("image", images[0])
        wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/flux3_klein_edit_expression.json")))
        payload = patch_edit_workflow(
            wf_raw, prompt=sent, ref_name=ref_name, width=w, height=h, prefix=pfx, spec=spec, seed=seed,
        )
        pid = tr.submit_prompt("image", payload)
        fname, sub, ftype = _poll_until_ready(tr, "image", pid, media_kind="image", timeout=timeout, interval=3.0)
        tr.download_output("image", fname, sub, ftype, dest)
        res = {"kind": "edit", "output": str(dest), "provider": "comfyui", "model": "comfyui_edit", "size": [w, h], "prompt_id": pid}
    if seed is not None:
        res["seed"] = seed
    ledger = _record_generation(
        dest, cmd="edit", prompt_sent=sent, provider=res["provider"], model=str(res["model"]),
        refs=images, style_id=style_id, shot_id=shot_id, dialogue=dialogue, seed=seed,
    )
    res["dialogue_sha256"] = ledger["dialogue_sha256"]
    res["ledger"] = str(dest.parent / "generation_ledger.jsonl")
    return res


def video_provider(cfg: dict[str, Any]) -> str:
    provider = (cfg.get("video") or {}).get("provider", "comfyui")
    if provider not in {"comfyui", "metaso"}:
        raise MediaGenError("video.provider 仅支持 comfyui 或 metaso")
    return provider


def _metaso_settings(cfg: dict[str, Any]) -> dict:
    return (cfg.get("video") or {}).get("metaso") or {}


def _metaso_client(cfg: dict[str, Any]):
    from metaso_h3 import MetasoH3

    key = os.environ.get("METASO_API_KEY") or _metaso_settings(cfg).get("api_key") or ""
    return MetasoH3(str(key).strip())


def run_video(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    prompt: str,
    output: Path,
    first_frame: Path | None = None,
    preset: str = "final",
    width: int | None = None,
    height: int | None = None,
    length: int | None = None,
    prefix: str | None = None,
    seed: int | None = None,
    overwrite: bool = False,
    timeout: int = 600,
    transport=None,
    last_frame: Path | None = None,
    audio: Path | None = None,
    style_id: str | None = None,
    shot_id: str | None = None,
    dialogue: str = "",
    resolution: str | None = None,
    seconds: float | None = None,
    lip_sync: bool = True,
    generate_audio: bool = True,
    reference_images: list[Path] | None = None,
    speaker: str = "",
    silent_on_screen: list[str] | None = None,
    preview_only: bool = False,
) -> dict[str, Any]:
    dest = output.resolve() if preview_only else _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    if video_provider(cfg) == "metaso":
        from metaso_h3 import MODEL, build_request, is_chinese_prompt

        if any(value is not None for value in (width, height, length)):
            raise MediaGenError("秘塔视频使用 --resolution、--duration 与配置中的画面比例")
        settings = _metaso_settings(cfg)
        context_ir = settings.get("context_ir", True)
        if not isinstance(context_ir, bool):
            raise MediaGenError("video.metaso.context_ir 须为布尔值")
        chinese = is_chinese_prompt(prompt)
        sent = apply_style_lock(prompt, style_id, kind="video", chinese_video=chinese)
        request, sent = build_request(
            sent, first_frame, audio, last_frame, resolution=resolution or settings.get("resolution", "480p"),
            seconds=seconds if seconds is not None else 5, ratio=settings.get("ratio", "9:16"), context_ir=context_ir,
            lip_sync=lip_sync, generate_audio=generate_audio, reference_images=reference_images,
            chinese=chinese, dialogue=dialogue, speaker=speaker, silent_on_screen=silent_on_screen,
        )
        if preview_only:
            # Read the final request, including the real input order, without persisting
            # base64 media, constructing a client or creating any remote task.
            return {
                "provider": "metaso", "prompt": sent,
                "settings": {k: v for k, v in request.items() if k != "content"},
                "roles": [item["role"] for item in request["content"][1:]],
            }
        res = _metaso_client(cfg).generate(request, dest, timeout=timeout)
        kind = "t2v"
        if first_frame or last_frame:
            kind = "i2v"
        if audio or reference_images:
            kind = "r2v"
        res.update(kind=kind,
                   output=str(dest), provider="metaso", model=MODEL)
        inputs = (first_frame, *(reference_images or []), last_frame, audio)
        refs = [path.resolve() for path in inputs if path is not None]
        row = _record_generation(dest, cmd="video", prompt_sent=sent, provider="metaso", model=MODEL,
                                 refs=refs, style_id=style_id, shot_id=shot_id, dialogue=dialogue, seed=None)
        res["dialogue_sha256"] = row["dialogue_sha256"]
        return res
    if reference_images:
        raise MediaGenError("视频多参考图须使用秘塔 H3（--provider metaso）")
    if resolution is not None or seconds is not None:
        raise MediaGenError("--resolution 与 --duration 用于秘塔视频，ComfyUI 请使用帧数和像素尺寸")
    sent = apply_style_lock(prompt, style_id, kind="video")
    spec = (cfg.get("video") or {}).get("t2v") or {}
    presets = spec.get("presets") or {}
    p_vals = presets.get(preset) or {}
    w = int(width or p_vals.get("width", 768))
    h = int(height or p_vals.get("height", 1344))
    frames = int(length or p_vals.get("length", 124))
    if preview_only:
        return {
            "provider": "comfyui", "prompt": sent,
            "settings": {"width": w, "height": h, "frames": frames, "seed": seed},
            "roles": [role for role, path in (("first_frame", first_frame), ("last_frame", last_frame),
                                               ("audio", audio)) if path],
        }
    pfx = prefix or spec.get("default_prefix", "cg/gen")
    tr = transport or build_transport(cfg, cfg_path, secrets)
    ff_name = None
    if first_frame is not None:
        ff = first_frame.resolve()
        if not ff.is_file():
            raise MediaGenError(f"首帧参考图不存在：{ff}")
        ff_name = tr.upload_image("video", ff)
    lf_name = None
    lf_path = None
    if last_frame is not None:
        lf_path = last_frame.resolve()
        if not lf_path.is_file():
            raise MediaGenError(f"尾帧参考图不存在：{lf_path.name}")
        lf_name = tr.upload_image("video", lf_path)
    audio_name = None
    audio_path = None
    if audio is not None:
        audio_path = audio.resolve()
        if not audio_path.is_file():
            raise MediaGenError(f"驱动音频不存在：{audio_path.name}")
        endpoint = str(spec.get("audio_upload_endpoint") or "/upload/image")
        upload_audio = getattr(tr, "upload_audio", None)
        if upload_audio is not None:
            audio_name = upload_audio("video", audio_path, endpoint=endpoint)
        else:
            audio_name = tr.upload_image("video", audio_path)
    wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/h3_t2v.json")))
    payload = patch_video_workflow(
        wf_raw, prompt=sent, width=w, height=h, length=frames, prefix=pfx, spec=spec,
        first_frame_name=ff_name, last_frame_name=lf_name, audio_name=audio_name, seed=seed,
    )
    pid = tr.submit_prompt("video", payload)
    fname, sub, ftype = _poll_until_ready(tr, "video", pid, media_kind="video", timeout=timeout, interval=5.0)
    tr.download_output("video", fname, sub, ftype, dest)
    res: dict[str, Any] = {
        "kind": "i2v" if ff_name else "t2v", "output": str(dest), "provider": "comfyui",
        "model": str(spec.get("workflow") or "h3_t2v"), "size": [w, h], "length": frames, "prompt_id": pid,
    }
    if seed is not None:
        res["seed"] = seed
    ref_paths = [path for path in (first_frame.resolve() if first_frame else None, lf_path, audio_path) if path is not None]
    ledger = _record_generation(
        dest, cmd="video", prompt_sent=sent, provider="comfyui", model=str(res["model"]),
        refs=ref_paths, style_id=style_id, shot_id=shot_id, dialogue=dialogue, seed=seed,
    )
    res["dialogue_sha256"] = ledger["dialogue_sha256"]
    res["ledger"] = str(dest.parent / "generation_ledger.jsonl")
    return res


def run_sync_workflows(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    dest_dir: Path | None = None,
    transport=None,
) -> dict[str, Any]:
    """Sync configured remote workflow JSON files into a local directory outside the repo."""
    target_root = (dest_dir or cfg_path.parent).expanduser().resolve()
    candidates = [
        str(((cfg.get("image") or {}).get("t2i") or {}).get("workflow") or "workflows/flux3_klein_t2i.json"),
        str(((cfg.get("image") or {}).get("edit") or {}).get("workflow") or "workflows/flux3_klein_edit_expression.json"),
        str(((cfg.get("video") or {}).get("t2v") or {}).get("workflow") or "workflows/h3_t2v.json"),
    ]
    rel_paths = list(dict.fromkeys(p for p in candidates if p))
    if transport is None:
        # Always pull remote workflows via SSH regardless of active transport.
        ssh_cfg = cfg.get("ssh") or {}
        if not str(ssh_cfg.get("target") or "").strip():
            raise MediaGenError("sync-workflows 需要配置 ssh.target 与 ssh.remote_app_dir")
        tr = SshComfyTransport(cfg, secrets)
    else:
        tr = transport
    if hasattr(tr, "load_workflows_batch"):
        loaded = tr.load_workflows_batch(rel_paths)
    else:
        loaded = {rp: tr.load_workflow(rp) for rp in rel_paths}
    synced: list[str] = []
    for rp in rel_paths:
        rel_clean = Path(rp).name if Path(rp).is_absolute() else rp
        out_path = (target_root / rel_clean).resolve()
        if not out_path.is_relative_to(target_root):
            raise MediaGenError(f"非法 workflow 路径：{rp}")
        _atomic_write_bytes(out_path, (json.dumps(loaded[rp], ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        synced.append(Path(rel_clean).as_posix())
    return {
        "status": "ok",
        "target_dir": str(target_root),
        "synced": synced,
    }


def _job_seed(row: dict[str, Any], key: str) -> int | None:
    if key not in row or row[key] in (None, ""):
        return None
    value = row[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise MediaGenError(f"{key} 必须是非负整数")
    return validate_seed(value)


def _frame_output_for(video_rel: str) -> str:
    path = Path(video_rel)
    stem = path.stem
    name = ("frame_" + stem[len("clip_"):] + ".png") if stem.startswith("clip_") else (stem + "_frame.png")
    return path.with_name(name).as_posix()


def _end_frame_output_for(video_rel: str) -> str:
    frame = Path(_frame_output_for(video_rel))
    return frame.with_name(f"{frame.stem}_end.png").as_posix()


def _edit_end_frame(
    cfg: dict, cfg_path: Path, secrets: list[str], *, first: Path, prompt: str, output: Path, **options,
) -> None:
    from PIL import Image

    provider = image_provider(cfg)
    anchor = "Image 1" if provider == "openai" else "<ref_image_0>"
    with Image.open(first) as image:
        width, height = image.size
    exact_size = (
        f"{width}x{height}" in OPENAI_SIZES if provider == "openai" else width % 32 == height % 32 == 0
    )
    prompt = (
        f"Keep the exact camera angle, lens framing, background furniture, lighting, hair and outfit from {anchor}. "
        f"Only update the end-of-action state: {prompt}\nNo camera shift, no new objects, no text."
    )
    run_edit(
        cfg, cfg_path, secrets, refs=[first], prompt=prompt, output=output,
        width=width if exact_size else None, height=height if exact_size else None, **options,
    )


def run_jobs(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    jobs_path: Path,
    shot_id: str | None = None,
    overwrite: bool = False,
    transport=None,
    resolution: str | None = None,
    through: str = "video",
    require_input_review: bool = False,
) -> dict[str, Any]:
    """Run media_jobs.json. style_id and dialogue always come from the job, not from the caller."""
    source = jobs_path.resolve()
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    rows = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise MediaGenError("media_jobs.json 缺少 jobs")
    root = source.parent
    if through not in {"first-frame", "end-frame", "review", "check-review", "video"}:
        raise MediaGenError("不支持的 run-jobs 阶段")
    if require_input_review and through != "video":
        raise MediaGenError("--require-input-review 仅用于提交视频")
    review_dir = root / "ai_review" / "video"
    guarded = through == "video" and (require_input_review or review_dir.exists())
    inspecting = guarded or through in {"review", "check-review"}
    selected = rows
    if shot_id:
        selected = [row for row in rows if row.get("shot_id") == shot_id]
        if not selected:
            raise MediaGenError(f"media_jobs 里没有镜头 {shot_id}")
    by_id = {row.get("shot_id"): row for row in rows}
    metaso = video_provider(cfg) == "metaso"
    if inspecting:
        import video_inputs

        if data.get("provider") and data["provider"] != video_provider(cfg):
            raise MediaGenError("视频服务与编译稿不符，请核对 --provider 和分镜配置")
        if len(by_id) != len(rows):
            raise MediaGenError("镜号重复，无法核对逐镜视频输入")
        video_inputs.validate_paths(root, selected, by_id)
        source_notes = video_inputs.source_notes(root, data, selected)
        if guarded:
            generating = {row["shot_id"] for row in selected if overwrite or not (root / row["video"]).is_file()}
            if any(by_id[sid].get("last_frame_from") in generating for sid in generating):
                raise MediaGenError("前镜将重做，需用 --shot 分别提交，更新尾帧后再审后镜")
    spec = (cfg.get("video") or {}).get("t2v") or {}
    from metaso_h3 import IMAGE_TYPES, audio_seconds, check_image_numbers, image_inputs

    video_refs_by_shot = {}
    for row in selected:
        if through == "video" and (root / str(row["video"])).is_file() and not overwrite:
            continue
        shot = row.get("shot_id")
        end_prompt = row.get("prompt_end_frame")
        end_rel = row.get("end_frame")
        has_first = bool(str(row.get("frame_prompt") or "").strip() or row.get("last_frame_from"))
        if end_prompt and (end_rel or not has_first):
            raise MediaGenError(f"{shot} 的 prompt_end_frame 需要首帧，并且不能同时填写 end_frame")
        if (inspecting or through == "video") and end_prompt and not (metaso or spec.get("last_frame_node")):
            raise MediaGenError(f"{shot} 的尾帧需要配置 ComfyUI last_frame_node")
        if through != "first-frame" and end_rel and (metaso or spec.get("last_frame_node")):
            if not (root / end_rel).is_file():
                raise MediaGenError(f"{shot} 的 end_frame 不存在：{end_rel}")
        raw_refs = row.get("video_refs", [])
        if not isinstance(raw_refs, list) or any(not isinstance(item, str) or not item.strip() for item in raw_refs):
            raise MediaGenError(f"{shot} 的 video_refs 须为相对图片路径数组")
        if raw_refs:
            if not metaso:
                raise MediaGenError(f"{shot} 的 video_refs 须使用秘塔 H3（--provider metaso）")
            refs = []
            for item in raw_refs:
                rel = Path(item.strip())
                ref = (root / rel).resolve()
                if rel.anchor or ".." in rel.parts or not ref.is_relative_to(root) or ref.suffix.lower() not in IMAGE_TYPES:
                    raise MediaGenError(f"{shot} 的 video_refs 须为工作目录内的 PNG、JPG 或 WebP 相对路径")
                if not ref.is_file():
                    raise MediaGenError(f"{shot} 的视频参考图不存在：{item}")
                refs.append(ref)
            video_refs_by_shot[shot] = refs
        if not metaso:
            continue
        audio = str(row.get("audio") or "").strip()
        if row.get("dialogue") and row.get("clip_audio") is False and not audio:
            raise MediaGenError(f"{shot} 缺少独立配音，配完并重编译后再生成")
        if audio and not (root / audio).is_file():
            raise MediaGenError(f"{shot} 的 audio 不存在：{audio}")
        uses_audio = bool(audio) and row.get("lip_sync") is True
        if uses_audio:
            if end_rel or end_prompt or row.get("last_frame_from"):
                raise MediaGenError(f"{shot} 的秘塔口型参考不能与 last_frame_from 或尾帧同用，请改为画外音或另切镜头")
            if not (has_first or raw_refs):
                raise MediaGenError(f"{shot} 的秘塔口型镜需要首帧或 video_refs")
            audio_seconds(root / audio, allow_short=True)
        count = len(image_inputs(has_first, raw_refs, end_rel or end_prompt, has_audio=uses_audio))
        check_image_numbers(str(row.get("video_prompt") or ""), count)
    results = []
    pending = []
    for row in selected:
        shot = str(row.get("shot_id") or "")
        style_id = str(row.get("style_id") or "")
        dialogue = str(row.get("dialogue") or "")
        if not shot or not style_id:
            raise MediaGenError("每个任务都要有 shot_id 和 style_id")
        video_prompt = str(row.get("video_prompt") or "").strip()
        if not video_prompt:
            raise MediaGenError(f"{shot} 缺少 video_prompt")
        video_out = (root / str(row["video"])).resolve()
        if through == "video" and video_out.is_file() and not overwrite:
            results.append({"shot_id": shot, "step": "video", "status": "skipped", "output": str(video_out)})
            continue
        frame_rel = str(row.get("frame") or _frame_output_for(str(row["video"])))
        frame_out = (root / frame_rel).resolve()
        refs = [(root / str(item)).resolve() for item in (row.get("refs") or [])]
        frame_prompt = str(row.get("frame_prompt") or "").strip()
        complexity = None if "complexity" not in row or row.get("complexity") is None else str(row.get("complexity"))
        frame_seed = _job_seed(row, "frame_seed")
        video_seed = _job_seed(row, "video_seed")
        refresh_first = overwrite and through != "end-frame" and not inspecting
        tail = None
        if row.get("last_frame_from"):
            prev = by_id.get(row["last_frame_from"])
            if not isinstance(prev, dict) or not prev.get("video"):
                raise MediaGenError(f"{shot} 的 last_frame_from 找不到对应镜头")
            prev_video = (root / str(prev["video"])).resolve()
            tail = prev_video.with_name(prev_video.stem + "_tail.png")
            if inspecting and (not tail.is_file() or
                               (prev_video.is_file() and tail.stat().st_mtime_ns < prev_video.stat().st_mtime_ns)):
                raise MediaGenError(f"{shot} 前镜尾帧缺失或过期，先更新并复核首帧")
            if inspecting or (tail.exists() and not refresh_first):
                results.append({"shot_id": shot, "step": "tail", "status": "skipped", "output": str(tail)})
            else:
                extract_frame(prev_video, "tail", tail, overwrite=True)
                results.append({"shot_id": shot, "step": "tail", "status": "ran", "output": str(tail)})
        if frame_prompt:
            if inspecting and not frame_out.is_file():
                raise MediaGenError(f"{shot} 缺少首帧 {frame_out.name}，审查阶段不会生成素材")
            edit_refs = list(refs)
            if tail is not None and all(path != tail for path in edit_refs):
                edit_refs.append(tail)
            if inspecting or (frame_out.exists() and not refresh_first):
                results.append({"shot_id": shot, "step": "frame", "status": "skipped", "output": str(frame_out)})
            elif edit_refs:
                run_edit(
                    cfg, cfg_path, secrets, refs=edit_refs, prompt=frame_prompt, output=frame_out,
                    style_id=style_id, shot_id=shot, dialogue=dialogue, overwrite=refresh_first,
                    transport=transport, complexity=complexity, seed=frame_seed,
                )
                results.append({"shot_id": shot, "step": "frame", "status": "ran", "output": str(frame_out)})
            else:
                run_t2i(
                    cfg, cfg_path, secrets, prompt=frame_prompt, output=frame_out,
                    style_id=style_id, shot_id=shot, dialogue=dialogue, overwrite=refresh_first,
                    transport=transport, complexity=complexity, seed=frame_seed,
                )
                results.append({"shot_id": shot, "step": "frame", "status": "ran", "output": str(frame_out)})
        first = frame_out if frame_prompt else tail
        if through == "first-frame":
            continue
        end_rel = str(row.get("end_frame") or "").strip()
        end_prompt = str(row.get("prompt_end_frame") or "").strip()
        last_frame = None
        if end_prompt:
            if first is None or not first.is_file():
                raise MediaGenError(f"{shot} 缺少用于生成尾帧的首帧")
            last_frame = root / _end_frame_output_for(str(row["video"]))
            cached = last_frame.is_file() and last_frame.stat().st_mtime_ns >= first.stat().st_mtime_ns
            if inspecting and not cached:
                raise MediaGenError(f"{shot} 尾帧缺失或过期，先更新并复核尾帧")
            regenerate_end = not inspecting and (overwrite or not cached)
            if regenerate_end:
                _edit_end_frame(
                    cfg, cfg_path, secrets, first=first, prompt=end_prompt, output=last_frame,
                    style_id=style_id, shot_id=shot, dialogue=dialogue, overwrite=True,
                    transport=transport, complexity=complexity, seed=frame_seed,
                )
            results.append({
                "shot_id": shot, "step": "end_frame", "status": "ran" if regenerate_end else "skipped",
                "output": str(last_frame),
            })
        elif end_rel:
            if metaso or spec.get("last_frame_node"):
                last_frame = (root / end_rel).resolve()
                if not last_frame.is_file():
                    raise MediaGenError(f"{shot} 的 end_frame 不存在：{last_frame.name}")
            else:
                results.append({"shot_id": shot, "step": "end_frame", "status": "skipped", "reason": "未配置 last_frame_node"})
        if through == "end-frame":
            continue
        audio_rel = str(row.get("audio") or "").strip()
        audio_path = None
        lip_sync = row.get("lip_sync") is True
        if audio_rel and (not metaso or lip_sync):
            if metaso or spec.get("audio_node"):
                audio_path = (root / audio_rel).resolve()
                if not audio_path.is_file():
                    raise MediaGenError(f"{shot} 的 audio 不存在：{audio_path.name}")
            else:
                results.append({"shot_id": shot, "step": "audio", "status": "skipped", "reason": "未配置 audio_node"})
        raw_sec = row.get("clip_seconds") if row.get("clip_seconds") not in (None, "") else row.get("seconds")
        length = None
        video_options = {"resolution": resolution}
        if metaso:
            video_options.update(
                lip_sync=lip_sync,
                generate_audio=bool(audio_path or row.get("clip_audio")),
                speaker=str(row.get("speaker") or "").strip(),
                silent_on_screen=row.get("silent_on_screen") or None,
            )
        if shot in video_refs_by_shot:
            video_options["reference_images"] = video_refs_by_shot[shot]
        if raw_sec not in (None, ""):
            if metaso:
                video_options["seconds"] = float(raw_sec)
            else:
                length = seconds_to_frames(float(raw_sec), spec)
        options = dict(
            prompt=video_prompt, output=video_out, first_frame=first,
            last_frame=last_frame, audio=audio_path, length=length, seed=video_seed,
            style_id=style_id, shot_id=shot, dialogue=dialogue, overwrite=overwrite, transport=transport,
            **video_options,
        )
        if inspecting:
            preview = run_video(cfg, cfg_path, secrets, preview_only=True, **options)
            item = video_inputs.inspect_job(root, row, options, preview, source_notes.get(shot))
            pending.append((options, item))
            continue
        run_video(cfg, cfg_path, secrets, **options)
        results.append({"shot_id": shot, "step": "video", "status": "ran", "output": str(video_out)})
    if inspecting and pending:
        review = video_inputs.review_packet(review_dir, [item for _, item in pending], write=through == "review")
        if through != "review" and review["issues"]:
            raise MediaGenError("视频输入尚未验收。请先运行 --through review。 " + " / ".join(review["issues"]))
        if not guarded:
            return review
        # Check all shots before spending quota. A previous shot can take minutes,
        # so recheck file contents just before each submission as well.
        for options, item in pending:
            video_inputs.check_files(root, item)
            run_video(cfg, cfg_path, secrets, **options)
            results.append({"shot_id": item["shot_id"], "step": "video", "status": "ran", "output": str(options["output"])})
    return {"jobs": results}


def _read_prompt_arg(prompt: str | None, prompt_file: Path | None) -> str:
    if bool(prompt) == bool(prompt_file):
        raise MediaGenError("请二选一提供 --prompt 或 --prompt-file")
    text = prompt_file.read_text(encoding="utf-8-sig") if prompt_file else (prompt or "")
    text = text.strip()
    if not text:
        raise MediaGenError("提示词不能为空")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="私有媒体配置文件路径；默认读取 ~/.xhs-vn-post/media.local.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-private", help="在 ~/.xhs-vn-post/media.local.json 初始化外置私有配置模板")
    p_init.add_argument("--path", type=Path, default=default_private_config_path())

    sub.add_parser("doctor", help="检查私有配置与生图/视频服务健康状态（输出已脱敏）")

    p_sync = sub.add_parser("sync-workflows", help="单次 SSH 批量同步远端工作流 JSON 到本机外置配置目录")
    p_sync.add_argument("--dest", type=Path, help="本地缓存根目录；默认写入私有配置同级目录")

    def _generation_flags(parser: argparse.ArgumentParser, *, timeout: int) -> None:
        parser.add_argument("--prompt")
        parser.add_argument("--prompt-file", type=Path)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--style-id")
        parser.add_argument("--shot-id")
        parser.add_argument("--dialogue", default="")
        parser.add_argument("--seed", type=int)
        parser.add_argument("--overwrite", action="store_true")
        parser.add_argument("--timeout", type=int, default=timeout)

    p_t2i = sub.add_parser("t2i", help="文生图（ComfyUI 或 OpenAI）")
    _generation_flags(p_t2i, timeout=180)
    p_t2i.add_argument("--width", type=int)
    p_t2i.add_argument("--height", type=int)
    p_t2i.add_argument("--prefix")
    p_t2i.add_argument("--quality")
    p_t2i.add_argument("--complexity")
    p_t2i.add_argument("--model")

    p_edit = sub.add_parser("edit", help="参考图编辑；--ref 可重复，OpenAI 按顺序上传 image[]")
    _generation_flags(p_edit, timeout=240)
    p_edit.add_argument("--ref", type=Path, action="append", required=True)
    p_edit.add_argument("--width", type=int)
    p_edit.add_argument("--height", type=int)
    p_edit.add_argument("--prefix")
    p_edit.add_argument("--quality")
    p_edit.add_argument("--complexity")
    p_edit.add_argument("--model")

    p_vid = sub.add_parser("video", help="有声视频生成（ComfyUI 或秘塔 H3）")
    _generation_flags(p_vid, timeout=600)
    p_vid.add_argument("--first-frame", type=Path)
    p_vid.add_argument("--last-frame", type=Path)
    p_vid.add_argument("--ref", type=Path, action="append", help="秘塔视频参考图，可按提示词编号顺序重复传入")
    p_vid.add_argument("--audio", type=Path, help="验收后的 WAV。秘塔以图片加音频参考生成")
    p_vid.add_argument("--provider", choices=["comfyui", "metaso"])
    p_vid.add_argument("--resolution", help="秘塔 H3 分辨率，例如 480p、768P、1080p、2K")
    p_vid.add_argument("--duration", type=float, help="秘塔最短目标时长，自动向上取整")
    p_vid.add_argument("--preset", choices=["draft", "final"], default="final")
    p_vid.add_argument("--width", type=int)
    p_vid.add_argument("--height", type=int)
    p_vid.add_argument("--length", type=int)
    p_vid.add_argument("--prefix")

    p_frame = sub.add_parser("extract-frame", help="从视频抽取首帧、尾帧或指定秒")
    p_frame.add_argument("--video", type=Path, required=True)
    p_frame.add_argument("--at", required=True, help="head、tail 或秒数")
    p_frame.add_argument("--output", type=Path, required=True)
    p_frame.add_argument("--overwrite", action="store_true")

    p_audit = sub.add_parser("audit-clips", help="抽取每个 clip 的首/中/尾帧并拼成审查总览")
    p_audit.add_argument("--dir", type=Path, required=True)
    p_audit.add_argument("--output", type=Path, required=True)
    p_audit.add_argument("--overwrite", action="store_true")

    p_jobs = sub.add_parser("run-jobs", help="按 media_jobs.json 生成首帧、尾帧和视频")
    p_jobs.add_argument("--jobs", type=Path, required=True)
    p_jobs.add_argument("--shot", help="只重跑一个镜头，例如 V5")
    p_jobs.add_argument("--overwrite", action="store_true")
    p_jobs.add_argument("--provider", choices=["comfyui", "metaso"])
    p_jobs.add_argument("--resolution", help="秘塔 H3 分辨率覆盖")
    p_jobs.add_argument("--through", choices=["first-frame", "end-frame", "review", "check-review", "video"],
                        default="video", help="首帧、尾帧、本地预览输入、只读核对验收，或生成视频")
    p_jobs.add_argument("--require-input-review", action="store_true", help="仅提交已逐镜验收且内容未变化的视频输入")

    args = parser.parse_args(argv)
    try:
        if args.command == "init-private":
            dest = args.path.expanduser().resolve()
            if dest.exists():
                raise MediaGenError(f"配置文件已存在，未覆盖：{dest}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(EXAMPLE_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
            print(json.dumps({"created": str(dest), "note": "请填入本机私有服务器配置，切勿提交到 Git"}, ensure_ascii=False, indent=2))
            return 0
        if args.command == "extract-frame":
            res = extract_frame(args.video, args.at, args.output, overwrite=args.overwrite)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.command == "audit-clips":
            res = audit_clips(args.dir, args.output, overwrite=args.overwrite)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        offline = args.command == "run-jobs" and args.through in {"review", "check-review"}
        if offline and not (args.config or os.environ.get("XHS_MEDIA_CONFIG") or default_private_config_path().is_file()
                            or (REPO_ROOT / "media.local.json").is_file()):
            provider = json.loads(args.jobs.read_text(encoding="utf-8-sig")).get("provider") or "comfyui"
            cfg_path, cfg, secrets = args.jobs, {"video": {"provider": provider}}, []
        else:
            cfg_path, cfg, secrets = load_private_config(args.config)
        if getattr(args, "provider", None):
            cfg.setdefault("video", {})["provider"] = args.provider
        if args.command == "doctor":
            res = run_doctor(cfg, cfg_path, secrets)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if (res["services"]["image"].get("ok") or res["services"]["video"].get("ok")) else 1
        if args.command == "sync-workflows":
            res = run_sync_workflows(cfg, cfg_path, secrets, dest_dir=args.dest)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.command == "run-jobs":
            res = run_jobs(
                cfg, cfg_path, secrets, jobs_path=args.jobs, shot_id=args.shot,
                overwrite=args.overwrite, resolution=args.resolution, through=args.through,
                require_input_review=args.require_input_review,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        prompt_text = _read_prompt_arg(args.prompt, args.prompt_file)
        job = {"style_id": args.style_id, "shot_id": args.shot_id, "dialogue": args.dialogue}
        if args.command == "t2i":
            res = run_t2i(
                cfg, cfg_path, secrets,
                prompt=prompt_text, output=args.output,
                width=args.width, height=args.height, prefix=args.prefix,
                seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
                quality=args.quality, complexity=args.complexity, model=args.model, **job,
            )
        elif args.command == "edit":
            res = run_edit(
                cfg, cfg_path, secrets,
                refs=args.ref, prompt=prompt_text, output=args.output,
                width=args.width, height=args.height, prefix=args.prefix,
                seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
                quality=args.quality, complexity=args.complexity, model=args.model, **job,
            )
        else:
            res = run_video(
                cfg, cfg_path, secrets,
                prompt=prompt_text, output=args.output, first_frame=args.first_frame,
                last_frame=args.last_frame, audio=args.audio, reference_images=args.ref, preset=args.preset,
                width=args.width, height=args.height, length=args.length,
                prefix=args.prefix, seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
                resolution=args.resolution, seconds=args.duration,
                **job,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (MediaGenError, OSError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
