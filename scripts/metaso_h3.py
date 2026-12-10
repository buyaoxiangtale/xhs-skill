"""Metaso's native MiniMax H3 video API. Downloads stay in the local project."""
from __future__ import annotations

import base64
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
import wave
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


BASE_URL = "https://metaso.cn"
MODEL = "MiniMax-H3"
GENERATE = "/api/minimax/v2/video_generation"
QUERY = "/api/minimax/v2/query/video_generation"
RESOLUTIONS = ("480p", "512p", "768P", "1080p", "2K")
IN_PROGRESS = {"processing", "queued", "running"}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGES = 9


class MetasoError(ValueError):
    pass


def _media(kind: str, role: str, path: Path, content_type: str, limit_mib: int) -> dict:
    if not path.is_file() or not 0 < path.stat().st_size <= limit_mib * 1024 * 1024:
        raise MetasoError(f"{path.name} 须为非空文件，最多 {limit_mib} MiB")
    url = f"data:{content_type};base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": kind, kind: {"url": url}, "role": role}


def _audio_seconds(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as source:
            seconds = source.getnframes() / source.getframerate()
    except (OSError, EOFError, wave.Error) as exc:
        raise MetasoError(f"无法读取配音 WAV：{path.name}") from exc
    if not 2 <= seconds <= 15:
        raise MetasoError(f"{path.name} 为 {seconds:.2f}s，秘塔音频参考须在 2–15 秒")
    return seconds


def build_request(prompt: str, image: Path | None, audio: Path | None, last_frame: Path | None,
                  *, resolution: str, seconds: float, ratio: str, context_ir: bool = True,
                  lip_sync: bool = True, generate_audio: bool = True,
                  reference_images: list[Path] | None = None) -> tuple[dict, str]:
    if resolution not in RESOLUTIONS:
        raise MetasoError(f"秘塔分辨率须为 {', '.join(RESOLUTIONS)} 之一")
    if ratio not in {"9:16", "16:9", "21:9", "4:3", "1:1", "3:4", "adaptive"}:
        raise MetasoError("秘塔 H3 不支持此画面比例")
    if not math.isfinite(seconds) or seconds <= 0:
        raise MetasoError("视频时长须为有限的正数")
    refs = reference_images or []
    if len(refs) + (image is not None) + (last_frame is not None) > MAX_IMAGES:
        raise MetasoError(f"秘塔 H3 首帧、尾帧和参考图合计最多 {MAX_IMAGES} 张")
    if audio and (not (image or refs) or last_frame):
        raise MetasoError("参考音频需要参考图，秘塔 H3 的首尾帧模式不能混用音频")
    if audio:
        seconds = max(seconds, _audio_seconds(audio))
        performance = (
            "角色以普通话对口型，口型逐字跟随原音频。对白结束后保持安静，画面不出现文字。"
            if lip_sync else "音频1是画外音。镜头中的人物只做无声反应，画面里没有角色开口或做口型，画面不出现文字。"
        )
        image_direction = "以图片1（<Picture 1>）为角色、构图、场景和画风参考。" if image and not refs else ""
        prompt = (image_direction + "完整沿用音频1（<Audio 1>）作为唯一对白音轨，保留词句、停顿和时间轴。"
                  + performance + "\n" + prompt)
    duration = max(4, math.ceil(seconds))
    if duration > (15 if resolution == "2K" else 30):
        raise MetasoError(f"秘塔 H3 {resolution} 不支持 {duration} 秒输出")
    content = [{"type": "text", "text": prompt}]
    images = [(image, "reference_image" if audio else "first_frame")]
    images.extend((ref, "reference_image") for ref in refs)
    images.append((last_frame, "last_frame"))
    for path, role in images:
        if path:
            content_type = IMAGE_TYPES.get(path.suffix.lower())
            if not content_type:
                raise MetasoError(f"{path.name} 须为 PNG、JPG 或 WebP")
            content.append(_media("image_url", role, path, content_type, 30))
    if audio:
        content.append(_media("audio_url", "reference_audio", audio, "audio/wav", 15))
    return {
        "model": MODEL, "content": content, "resolution": resolution, "duration": duration,
        "ratio": ratio, "fast_mode": False, "generate_audio": generate_audio, "context_ir_enabled": context_ir,
    }, prompt


def _write_state(path: Path, state: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        json.dump(state, file, ensure_ascii=False, indent=2)
        file.write("\n")
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class MetasoH3:
    def __init__(self, key: str):
        if not key or "${" in key:
            raise MetasoError("请在本机设置 METASO_API_KEY")
        self.key = key

    def _detail(self, error: object) -> str:
        if not isinstance(error, dict):
            return ""
        detail = str(error.get("message") or error.get("code") or error.get("type") or "")
        detail = detail.replace(self.key, "[REDACTED]")
        return re.sub(r"data:[^\s\"']+", "[DATA URI]", detail)[:300]

    def request(self, path: str, data: bytes | None = None, *, idempotency_key: str = "") -> dict:
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        request = Request(BASE_URL + path, data=data, headers=headers)
        request.add_unredirected_header("Authorization", "Bearer " + self.key)
        try:
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as exc:
            try:
                detail = self._detail(json.loads(exc.read(8192)).get("error"))
            except (ValueError, AttributeError):
                detail = ""
            raise MetasoError(f"秘塔 API HTTP {exc.code}" + (f"：{detail}" if detail else "")) from None
        except (URLError, TimeoutError) as exc:
            raise MetasoError(f"秘塔 API 连接中断（{type(exc).__name__}），可用相同参数恢复任务") from None

    def generate(self, request: dict, output: Path, *, timeout: int) -> dict:
        data = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(data) > 64 * 1024 * 1024:
            raise MetasoError("秘塔请求体超过 64 MiB")
        output.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()[:16]
        state_path = output.with_name(f"{output.stem}.{digest}.metaso.json")
        if state_path.is_file():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        else:
            idem = uuid.uuid5(uuid.NAMESPACE_URL, f"{output.resolve().as_uri()}#{digest}")
            state = {"idempotency_key": str(idem), "resolution": request["resolution"],
                     "duration": request["duration"], "ratio": request["ratio"]}
            _write_state(state_path, state)
        task_id = state.get("task_id")
        if not task_id:
            created = self.request(GENERATE, data, idempotency_key=state["idempotency_key"])
            task_id = str(created.get("task_id") or "")
            if not re.fullmatch(r"[\w-]+", task_id):
                raise MetasoError("秘塔返回了空或无效的 task_id")
            state.update(task_id=task_id, status="submitted")
            _write_state(state_path, state)
        deadline = time.monotonic() + timeout
        while True:
            task = self.request(f"{QUERY}/{task_id}?return_result_prompt=true")["task"]
            status = task["status"]
            if status != state.get("status"):
                state["status"] = status
                _write_state(state_path, state)
            if status == "succeeded":
                break
            if status not in IN_PROGRESS:
                detail = self._detail(task.get("error"))
                raise MetasoError(f"秘塔任务 {task_id}：{status}" + (f"（{detail}）" if detail else ""))
            if time.monotonic() >= deadline:
                raise MetasoError(f"秘塔任务 {task_id} 仍在 {status}，用相同参数继续查询")
            time.sleep(8)
        self._download(task.get("content", {}).get("url", ""), output)
        state["usage"] = task.get("usage", {})
        if task.get("result_prompt"):
            state["result_prompt"] = task["result_prompt"]
        _write_state(state_path, state)
        return {"task_id": task_id, "usage": state["usage"], "resolution": request["resolution"],
                "seconds": request["duration"], "ratio": request["ratio"], "receipt": str(state_path)}

    @staticmethod
    def _download(url: str, output: Path) -> None:
        if urlsplit(url).scheme != "https":
            raise MetasoError("秘塔任务未返回 HTTPS 视频下载地址")
        temp = None
        try:
            # Signed media URLs carry their own authorization. Never forward the API key.
            with urlopen(url, timeout=120) as response, tempfile.NamedTemporaryFile(
                prefix=f".{output.stem}.", suffix=".part", dir=output.parent, delete=False,
            ) as target:
                temp = Path(target.name)
                header = response.read(16)
                if header[4:8] != b"ftyp":
                    raise MetasoError("秘塔下载结果缺少 MP4 文件标识")
                target.write(header)
                shutil.copyfileobj(response, target)
            temp.replace(output)
        except (URLError, TimeoutError) as exc:
            raise MetasoError(f"秘塔视频下载失败（{type(exc).__name__}），可恢复同一任务") from None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
