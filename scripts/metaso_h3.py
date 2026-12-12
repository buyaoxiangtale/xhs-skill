"""Metaso's native MiniMax H3 video API. Downloads stay in the local project."""
from __future__ import annotations

import base64
import hashlib
import io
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
MIN_AUDIO_SECONDS = 2
PADDED_AUDIO_SECONDS = 2.1
_IMAGE_NUMBER_RE = re.compile(r"图片\s*(\d+)|<Picture\s+(\d+)>", re.IGNORECASE)
_HAN_RE = re.compile(r"[\u3400-\u9fff]")


class MetasoError(ValueError):
    pass


def _media(kind: str, role: str, path: Path, content_type: str, limit_mib: int) -> dict:
    if not path.is_file() or not 0 < path.stat().st_size <= limit_mib * 1024 * 1024:
        raise MetasoError(f"{path.name} 须为非空文件，最多 {limit_mib} MiB")
    url = f"data:{content_type};base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": kind, kind: {"url": url}, "role": role}


def is_chinese_prompt(prompt: str) -> bool:
    return bool(_HAN_RE.search(prompt))


def image_inputs(first, refs, last, *, has_audio: bool) -> list[tuple]:
    """The request and its storyboard map must use the same order and roles."""
    inputs = [(first, "reference_image" if has_audio else "first_frame")]
    inputs.extend((ref, "reference_image") for ref in refs)
    inputs.append((last, "last_frame"))
    images = [(path, role) for path, role in inputs if path]
    if len(images) > MAX_IMAGES:
        raise MetasoError(f"秘塔 H3 首帧、尾帧和参考图合计最多 {MAX_IMAGES} 张")
    return images


def check_image_numbers(prompt: str, count: int) -> set[int]:
    numbers = {int(zh or tag) for zh, tag in _IMAGE_NUMBER_RE.findall(prompt)}
    invalid = sorted(number for number in numbers if not 1 <= number <= count)
    if invalid:
        listed = "、".join(f"图片{number}" for number in invalid)
        raise MetasoError(f"prompt_video 引用了不存在的 {listed}，实际共 {count} 张图片")
    return numbers


def audio_seconds(path: Path, *, allow_short: bool = False) -> float:
    try:
        with wave.open(str(path), "rb") as source:
            seconds = source.getnframes() / source.getframerate()
    except (OSError, EOFError, wave.Error) as exc:
        raise MetasoError(f"无法读取配音 WAV：{path.name}") from exc
    lower = 0 if allow_short else MIN_AUDIO_SECONDS
    if not 0 < seconds <= 15 or seconds < lower:
        raise MetasoError(f"{path.name} 为 {seconds:.2f}s，秘塔音频参考须在 2–15 秒")
    return seconds


def _audio_input(path: Path, *, pad_short: bool) -> tuple[dict, float]:
    seconds = audio_seconds(path, allow_short=pad_short)
    if seconds >= MIN_AUDIO_SECONDS:
        return _media("audio_url", "reference_audio", path, "audio/wav", 15), seconds
    with wave.open(str(path), "rb") as source:
        params = source.getparams()
        raw = source.readframes(params.nframes)
    frame_size = params.nchannels * params.sampwidth
    if len(raw) != params.nframes * frame_size:
        raise MetasoError(f"配音 WAV 数据不完整：{path.name}")
    padded_frames = math.ceil(PADDED_AUDIO_SECONDS * params.framerate)
    silence = b"\x80" if params.sampwidth == 1 else b"\0"
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setparams(params)
        target.writeframes(raw + silence * ((padded_frames - params.nframes) * frame_size))
    if buffer.getbuffer().nbytes > 15 * 1024 * 1024:
        raise MetasoError(f"{path.name} 补齐后超过 15 MiB")
    url = "data:audio/wav;base64," + base64.b64encode(buffer.getbuffer()).decode("ascii")
    return {"type": "audio_url", "audio_url": {"url": url}, "role": "reference_audio"}, padded_frames / params.framerate


def _format_h3_prompt(
    prompt: str,
    *,
    has_audio: bool,
    has_first: bool,
    has_refs: bool,
    use_chinese: bool,
    lip_sync: bool,
    dialogue: str,
    speaker: str = "",
    silent_on_screen: list[str] | None = None,
) -> str:
    """Wrap raw shot motion text in MiniMax-H3 native 3-part or 6-part dialect."""
    body = prompt.strip()
    if any(tag in body for tag in ("subject_definitions:", "integrated_multimodal_description:")):
        return body

    silent = [name.strip() for name in (silent_on_screen or []) if isinstance(name, str) and name.strip()]
    spoken = dialogue.strip()
    # A voice-over can belong to someone entirely outside the picture.
    # Neither the voice track nor the first reference identifies a visible actor.
    speaker_name = speaker.strip() if has_audio and lip_sync else ""

    # Full-reference mode (audio and/or reference_images) -> 6-part H3 dialect
    if has_audio or has_refs:
        if use_chinese:
            subj_parts = []
            if speaker_name:
                subj_parts.append(f"<Subject 1>（{speaker_name}，S1）是开口者，按本镜标明的图号和站位辨认。")
            elif has_first and not has_refs:
                subj_parts.append("以图片1为角色、构图、场景和画风参考。")
            else:
                subj_parts.append("严格按提示词中图片1起顺序锁定各角色五官、服装与场景光影。")
            if silent:
                names = "、".join(silent)
                subj_parts.append(f"出镜但不说话的角色（{names}）全程闭嘴（lips remain closed），按本镜描述行动。")

            summary_parts = []
            if has_audio:
                summary_parts.append("完整沿用音频1（<Audio 1>）为唯一人声音轨，保留词句、停顿和时间轴。")
                if lip_sync:
                    summary_parts.append("角色逐字跟随原音频对口型，对白结束后保持安静，画面不出现文字。")
                else:
                    summary_parts.append("音频1是画外音。画面按本镜动作表演，不跟读，画面不出现文字。")
            else:
                summary_parts.append("无对白，按本镜描述呈现动作，画面不出现文字。")

            detail_parts = []
            if has_audio and spoken:
                role = "对白" if lip_sync else "画外音"
                transcript = f"音频1的{role}原文是『{spoken}』。"
                if transcript not in body:
                    detail_parts.append(transcript)
                if lip_sync:
                    who = f"<Subject 1>（{speaker_name}，S1）" if speaker_name else "<Subject 1>"
                    detail_parts.append(f"{who}张嘴说：<d>[Chinese] {spoken}</d>")
            detail_parts.append(body)

            soundscape = (
                "清晰呈现音频1原声，环境声与动作声匹配本镜场景。"
                if has_audio else "微弱自然环境底噪与细微动作接触声，无任何说话人声。"
            )
            return "\n".join([
                f"subject_definitions: {' '.join(subj_parts)}",
                f"summary: {' '.join(summary_parts)}",
                "retention_analysis: 锁定角色脸部比例、发型、服装与道具外观不漂移；画面不出现文字、字幕或水印。",
                "detailed_description: " + "\n".join(detail_parts),
                f"overall_soundscape: {soundscape}",
                "non_diegetic_music: N/A",
            ])

        subj_parts = []
        if speaker_name:
            subj_parts.append(
                f"<Subject 1> ({speaker_name}, S1) speaks. Follow the reference assignments and blocking in this shot."
            )
        elif has_first and not has_refs:
            subj_parts.append("Use <Picture 1> for identity, composition, setting, and style.")
        else:
            subj_parts.append("Follow <Picture 1> and subsequent references strictly for identity, outfit, and setting.")
        if silent:
            subj_parts.append(
                f"Silent on-screen characters ({', '.join(silent)}): lips remain closed; follow the actions described for this shot."
            )

        summary_parts = []
        if has_audio:
            summary_parts.append("Use <Audio 1> as the only voice track and preserve its words, pauses, and timing.")
            if lip_sync:
                summary_parts.append("Match the mouth to the spoken line and hold it still after the line ends. No on-screen text.")
            else:
                summary_parts.append("Use the line as voiceover. Perform the described action without mouthing the line. No on-screen text.")
        else:
            summary_parts.append("Perform the described action without spoken dialogue. No on-screen text.")

        detail_parts = []
        if has_audio and spoken:
            role = "dialogue" if lip_sync else "voiceover"
            transcript = f'The {role} is “{spoken}”.'
            if transcript not in body:
                detail_parts.append(transcript)
            if lip_sync:
                who = f"<Subject 1> ({speaker_name}, S1)" if speaker_name else "<Subject 1>"
                detail_parts.append(f"{who} opens mouth and says: <d>[English] {spoken}</d>")
        detail_parts.append(body)

        soundscape = (
            "Preserve <Audio 1> cleanly with ambience and foley matching the scene."
            if has_audio else "Scene-appropriate ambience and natural foley; no speech."
        )
        return "\n".join([
            f"subject_definitions: {' '.join(subj_parts)}",
            f"summary: {' '.join(summary_parts)}",
            "retention_analysis: Preserve facial proportions, hair, outfit, lighting, and props; no on-screen text or watermarks.",
            "detailed_description: " + "\n".join(detail_parts),
            f"overall_soundscape: {soundscape}",
            "non_diegetic_music: N/A",
        ])

    # First-frame / first-last-frame / t2v mode -> 3-part H3 dialect
    if use_chinese:
        silent_note = f"（出镜角色{'、'.join(silent)}全程闭嘴，lips remain closed。）" if silent else ""
        return "\n".join([
            f"integrated_multimodal_description: {body}{silent_note}",
            "overall_soundscape: 自然环境底噪与细微动作接触声，无人声对白。",
            "non_diegetic_music: N/A",
        ])
    silent_note = f" ({', '.join(silent)}: lips remain closed.)" if silent else ""
    return "\n".join([
        f"integrated_multimodal_description: {body}{silent_note}",
        "overall_soundscape: Scene-appropriate ambience and natural foley; no spoken dialogue.",
        "non_diegetic_music: N/A",
    ])


def build_request(prompt: str, image: Path | None, audio: Path | None, last_frame: Path | None,
                  *, resolution: str, seconds: float, ratio: str, context_ir: bool = True,
                  lip_sync: bool = True, generate_audio: bool = True,
                  reference_images: list[Path] | None = None,
                  chinese: bool | None = None, dialogue: str = "",
                  speaker: str = "", silent_on_screen: list[str] | None = None) -> tuple[dict, str]:
    if resolution not in RESOLUTIONS:
        raise MetasoError(f"秘塔分辨率须为 {', '.join(RESOLUTIONS)} 之一")
    if ratio not in {"9:16", "16:9", "21:9", "4:3", "1:1", "3:4", "adaptive"}:
        raise MetasoError("秘塔 H3 不支持此画面比例")
    if not math.isfinite(seconds) or seconds <= 0:
        raise MetasoError("视频时长须为有限的正数")
    refs = reference_images or []
    images = image_inputs(image, refs, last_frame, has_audio=audio is not None)
    check_image_numbers(prompt, len(images))
    if audio and (not (image or refs) or last_frame):
        raise MetasoError("参考音频需要参考图，秘塔 H3 的首尾帧模式不能混用音频")
    audio_item = None
    if audio:
        audio_item, upload_seconds = _audio_input(audio, pad_short=lip_sync)
        seconds = max(seconds, upload_seconds)
    use_chinese = is_chinese_prompt(prompt) if chinese is None else chinese
    prompt = _format_h3_prompt(
        prompt,
        has_audio=audio is not None,
        has_first=image is not None,
        has_refs=bool(refs),
        use_chinese=use_chinese,
        lip_sync=lip_sync,
        dialogue=dialogue,
        speaker=speaker,
        silent_on_screen=silent_on_screen,
    )
    duration = max(4, math.ceil(seconds))
    if duration > (15 if resolution == "2K" else 30):
        raise MetasoError(f"秘塔 H3 {resolution} 不支持 {duration} 秒输出")
    content = [{"type": "text", "text": prompt}]
    for path, role in images:
        content_type = IMAGE_TYPES.get(path.suffix.lower())
        if not content_type:
            raise MetasoError(f"{path.name} 须为 PNG、JPG 或 WebP")
        content.append(_media("image_url", role, path, content_type, 30))
    if audio_item:
        content.append(audio_item)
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
