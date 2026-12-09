#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Private-config ComfyUI client for xhs-vn-post & promo-pack (t2i / edit / video).

Keeps all server addresses, SSH targets, and remote paths strictly outside the git
repository (~/.xhs-vn-post/media.local.json) and redacts secrets from all outputs.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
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
        port = self.service_ports[service]
        ext = local_path.suffix or ".png"
        remote_cmd = (
            f"tmp=$(mktemp /tmp/xhs_ref_XXXXXX{shlex.quote(ext)}) && "
            f"trap 'rm -f \"$tmp\"' EXIT && "
            f"cat > \"$tmp\" && "
            f"curl -s -f -F \"image=@$tmp\" -F \"overwrite=true\" http://127.0.0.1:{port}/upload/image"
        )
        out = self._run_ssh(remote_cmd, stdin_bytes=local_path.read_bytes(), timeout=90)
        res = json.loads(out.decode("utf-8"))
        if not res.get("name"):
            raise MediaGenError("远端上传参考图未返回文件名")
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


def run_doctor(cfg: dict[str, Any], cfg_path: Path, secrets: list[str], transport=None) -> dict[str, Any]:
    tr = transport or build_transport(cfg, cfg_path, secrets)
    return {
        "status": "ok",
        "config_location": "external_private" if cfg_path.parent == default_private_config_path().parent else "local_ignored",
        "transport": cfg.get("transport", "ssh"),
        "services": {
            "image": tr.health("image"),
            "video": tr.health("video"),
        },
        "capabilities": {
            "t2i": bool((cfg.get("image") or {}).get("t2i")),
            "edit": bool((cfg.get("image") or {}).get("edit")),
            "video": bool((cfg.get("video") or {}).get("t2v")),
        },
    }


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
) -> dict[str, Any]:
    dest = _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    spec = (cfg.get("image") or {}).get("t2i") or {}
    w = int(width or spec.get("default_width", 864))
    h = int(height or spec.get("default_height", 1536))
    pfx = prefix or spec.get("default_prefix", "bg/gen")
    tr = transport or build_transport(cfg, cfg_path, secrets)
    wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/flux3_klein_t2i.json")))
    payload = patch_t2i_workflow(wf_raw, prompt=prompt, width=w, height=h, prefix=pfx, spec=spec, seed=seed)
    pid = tr.submit_prompt("image", payload)
    fname, sub, ftype = _poll_until_ready(tr, "image", pid, media_kind="image", timeout=timeout, interval=2.0)
    tr.download_output("image", fname, sub, ftype, dest)
    res: dict[str, Any] = {"kind": "t2i", "output": str(dest), "size": [w, h], "prompt_id": pid}
    if seed is not None:
        res["seed"] = seed
    return res


def run_edit(
    cfg: dict[str, Any],
    cfg_path: Path,
    secrets: list[str],
    *,
    ref_image: Path,
    prompt: str,
    output: Path,
    width: int | None = None,
    height: int | None = None,
    prefix: str | None = None,
    seed: int | None = None,
    overwrite: bool = False,
    timeout: int = 240,
    transport=None,
) -> dict[str, Any]:
    dest = _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    ref = ref_image.resolve()
    if not ref.is_file():
        raise MediaGenError(f"参考图不存在：{ref}")
    spec = (cfg.get("image") or {}).get("edit") or {}
    w = int(width or spec.get("default_width", 1024))
    h = int(height or spec.get("default_height", 1024))
    pfx = prefix or spec.get("default_prefix", "diff/edit")
    tr = transport or build_transport(cfg, cfg_path, secrets)
    ref_name = tr.upload_image("image", ref)
    wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/flux3_klein_edit_expression.json")))
    payload = patch_edit_workflow(wf_raw, prompt=prompt, ref_name=ref_name, width=w, height=h, prefix=pfx, spec=spec, seed=seed)
    pid = tr.submit_prompt("image", payload)
    fname, sub, ftype = _poll_until_ready(tr, "image", pid, media_kind="image", timeout=timeout, interval=3.0)
    tr.download_output("image", fname, sub, ftype, dest)
    res: dict[str, Any] = {"kind": "edit", "output": str(dest), "size": [w, h], "prompt_id": pid}
    if seed is not None:
        res["seed"] = seed
    return res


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
) -> dict[str, Any]:
    dest = _ensure_output_writable(output, overwrite)
    validate_seed(seed)
    spec = (cfg.get("video") or {}).get("t2v") or {}
    presets = spec.get("presets") or {}
    p_vals = presets.get(preset) or {}
    w = int(width or p_vals.get("width", 768))
    h = int(height or p_vals.get("height", 1344))
    frames = int(length or p_vals.get("length", 124))
    pfx = prefix or spec.get("default_prefix", "cg/gen")
    tr = transport or build_transport(cfg, cfg_path, secrets)
    ff_name = None
    if first_frame is not None:
        ff = first_frame.resolve()
        if not ff.is_file():
            raise MediaGenError(f"首帧参考图不存在：{ff}")
        ff_name = tr.upload_image("video", ff)
    wf_raw = tr.load_workflow(str(spec.get("workflow", "workflows/h3_t2v.json")))
    payload = patch_video_workflow(
        wf_raw, prompt=prompt, width=w, height=h, length=frames, prefix=pfx, spec=spec,
        first_frame_name=ff_name, seed=seed,
    )
    pid = tr.submit_prompt("video", payload)
    fname, sub, ftype = _poll_until_ready(tr, "video", pid, media_kind="video", timeout=timeout, interval=5.0)
    tr.download_output("video", fname, sub, ftype, dest)
    res: dict[str, Any] = {"kind": "i2v" if ff_name else "t2v", "output": str(dest), "size": [w, h], "length": frames, "prompt_id": pid}
    if seed is not None:
        res["seed"] = seed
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

    p_t2i = sub.add_parser("t2i", help="文生图（8188 端口）")
    p_t2i.add_argument("--prompt")
    p_t2i.add_argument("--prompt-file", type=Path)
    p_t2i.add_argument("--output", type=Path, required=True)
    p_t2i.add_argument("--width", type=int)
    p_t2i.add_argument("--height", type=int)
    p_t2i.add_argument("--prefix")
    p_t2i.add_argument("--seed", type=int)
    p_t2i.add_argument("--overwrite", action="store_true")
    p_t2i.add_argument("--timeout", type=int, default=180)

    p_edit = sub.add_parser("edit", help="参考图差分/换装（8188 端口，<ref_image_0>）")
    p_edit.add_argument("--ref", type=Path, required=True)
    p_edit.add_argument("--prompt")
    p_edit.add_argument("--prompt-file", type=Path)
    p_edit.add_argument("--output", type=Path, required=True)
    p_edit.add_argument("--width", type=int)
    p_edit.add_argument("--height", type=int)
    p_edit.add_argument("--prefix")
    p_edit.add_argument("--seed", type=int)
    p_edit.add_argument("--overwrite", action="store_true")
    p_edit.add_argument("--timeout", type=int, default=240)

    p_vid = sub.add_parser("video", help="9:16 有声视频生成（8189 端口，支持纯文生或首帧驱动）")
    p_vid.add_argument("--prompt")
    p_vid.add_argument("--prompt-file", type=Path)
    p_vid.add_argument("--first-frame", type=Path)
    p_vid.add_argument("--preset", choices=["draft", "final"], default="final")
    p_vid.add_argument("--output", type=Path, required=True)
    p_vid.add_argument("--width", type=int)
    p_vid.add_argument("--height", type=int)
    p_vid.add_argument("--length", type=int)
    p_vid.add_argument("--prefix")
    p_vid.add_argument("--seed", type=int)
    p_vid.add_argument("--overwrite", action="store_true")
    p_vid.add_argument("--timeout", type=int, default=600)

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

        cfg_path, cfg, secrets = load_private_config(args.config)
        if args.command == "doctor":
            res = run_doctor(cfg, cfg_path, secrets)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if (res["services"]["image"].get("ok") or res["services"]["video"].get("ok")) else 1
        if args.command == "sync-workflows":
            res = run_sync_workflows(cfg, cfg_path, secrets, dest_dir=args.dest)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        prompt_text = _read_prompt_arg(args.prompt, args.prompt_file)
        if args.command == "t2i":
            res = run_t2i(
                cfg, cfg_path, secrets,
                prompt=prompt_text, output=args.output,
                width=args.width, height=args.height, prefix=args.prefix,
                seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
            )
        elif args.command == "edit":
            res = run_edit(
                cfg, cfg_path, secrets,
                ref_image=args.ref, prompt=prompt_text, output=args.output,
                width=args.width, height=args.height, prefix=args.prefix,
                seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
            )
        else:
            res = run_video(
                cfg, cfg_path, secrets,
                prompt=prompt_text, output=args.output, first_frame=args.first_frame,
                preset=args.preset, width=args.width, height=args.height, length=args.length,
                prefix=args.prefix, seed=args.seed, overwrite=args.overwrite, timeout=args.timeout,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (MediaGenError, OSError, ValueError, KeyError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
