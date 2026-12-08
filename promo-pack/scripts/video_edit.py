"""Cut a video from the shared narration with an independent visual and audio timeline."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import math
import subprocess
from tempfile import TemporaryFile

from PIL import Image, ImageDraw, ImageOps

import sfx
from render import get_font, wrap


def fields(value, allowed, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} 应是对象")
    unknown = value.keys() - allowed
    if unknown:
        raise ValueError(f"{where} 未知字段：{', '.join(sorted(unknown))}")


def number(value, low, high, where):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{where} 应在 {low}–{high} 之间")
    return value


def read_edit(path, pack):
    """Resolve local media, preserve exact dialogue and version the authored edit."""
    content = path.read_bytes()
    data = json.loads(content.decode("utf-8-sig"))
    fields(data, {"segments", "music", "accent", "theme", "sop_mode", "lang", "comment_seed"}, "剪辑稿")
    if "sop_mode" in data and data["sop_mode"] not in {"be_rewrite", "double_be_rewrite"}:
        raise ValueError("sop_mode 仅支持 be_rewrite / double_be_rewrite")
    if "lang" in data and data["lang"] not in {"zh", "en"}:
        raise ValueError("lang 仅支持 zh / en")
    if "comment_seed" in data and (not isinstance(data["comment_seed"], str) or not data["comment_seed"].strip()):
        raise ValueError("comment_seed 须为非空字符串")
    digest = hashlib.sha256(pack["story_digest"].encode() + content)
    assets = set()

    def media(value, where, stream):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{where} 缺少本地媒体路径")
        target = (path.parent / value).resolve()
        if not target.is_file():
            raise ValueError(f"{where} 找不到文件 {target}")
        assets.add((target, stream))
        return str(target)

    accent = data.get("accent", "#c3e2d6")
    if not isinstance(accent, str) or len(accent) != 7 or not accent.startswith("#"):
        raise ValueError("accent 应为 #RRGGBB")
    bytes.fromhex(accent[1:])
    music = media(data["music"], "配乐", "audio") if "music" in data else None
    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("剪辑稿需要至少一段")
    voices = {row["for_index"]: row for row in pack["audio"]}
    source = pack["images"]
    result = []
    for i, segment in enumerate(segments, 1):
        where = f"段 {i}"
        fields(segment, {"scene", "purpose", "seconds", "tail", "music", "effects", "shots", "stage"}, where)
        stage = segment.get("stage")
        if stage is not None and stage not in {"hook", "be", "be1", "be2", "rewrite", "cta"}:
            raise ValueError(f"{where}.stage 仅支持 hook / be / be1 / be2 / rewrite / cta")
        purpose = segment.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError(f"{where} 请说明这段在叙事中做什么")
        origin = {}
        voice = None
        index = None
        if "scene" in segment:
            index = segment["scene"]
            if type(index) is not int or not 1 <= index <= len(source):
                raise ValueError(f"{where} scene 必须对应介绍稿中的叙事页（从 1 开始）")
            origin = source[index - 1]
            voice = voices.get(index - 1)
        if voice and "seconds" in segment:
            raise ValueError(f"{where} 有配音，请用 tail 留停顿")
        if not voice and "tail" in segment:
            raise ValueError(f"{where} 无配音，请用 seconds 定时长")
        seconds = number(segment.get("seconds", origin.get("seconds", 1.5)), .2, 60, f"{where}.seconds")
        tail = number(segment.get("tail", .2), 0, 4, f"{where}.tail")
        bed = number(segment.get("music", 1 if music else 0), 0, 1, f"{where}.music")
        if bed and not music:
            raise ValueError(f"{where} 指定配乐电平时须提供 music 文件")
        effects = []
        for cue in segment.get("effects", []):
            fields(cue, {"path", "at", "gain"}, f"{where}.effects")
            effects.append({"path": media(cue.get("path"), f"{where}.effects", "audio"),
                            "at": number(cue.get("at", 0), 0, 60, f"{where}.effects.at"),
                            "gain": number(cue.get("gain", .4), 0, 1, f"{where}.effects.gain")})
        shots = segment.get("shots")
        if not isinstance(shots, list) or not shots:
            raise ValueError(f"{where} 缺少画面")
        cuts = []
        for shot in shots:
            fields(shot, {"at", "image", "video", "start", "camera", "caption", "headline", "fade",
                          "context_hook", "stamp", "rewind_label", "rewrite_box", "transition"}, where)
            at = number(shot.get("at", 0), 0, .99, f"{where}.at")
            if (not cuts and at != 0) or (cuts and at <= cuts[-1]["at"]):
                raise ValueError(f"{where} 首镜从 0 开始，后续画面切点须严格递增")
            if "image" in shot and "video" in shot:
                raise ValueError(f"{where} 每镜只指定一个媒体")
            still = media(shot["image"], where, "image") if "image" in shot else None
            clip = media(shot["video"], where, "video") if "video" in shot else None
            if not (still or clip or origin):
                raise ValueError(f"{where} 需要 image、video 或 scene")
            if "start" in shot and not clip:
                raise ValueError(f"{where} start 仅用于 video")
            caption = shot.get("caption", "subtitle")
            if caption not in {"subtitle", "dialogue", "none"} or (caption == "none" and origin.get("caption")):
                raise ValueError(f"{where} 有介绍词的镜头必须完整显示字幕（subtitle 或 dialogue）")
            headline = shot.get("headline", "")
            if not isinstance(headline, str):
                raise ValueError(f"{where} headline 应为文字")
            camera = shot.get("camera", [[.5, .5, 1], [.5, .5, 1]])
            if not isinstance(camera, list) or len(camera) != 2:
                raise ValueError(f"{where} camera 需要两个 [x, y, zoom]")
            for point in camera:
                if not isinstance(point, list) or len(point) != 3:
                    raise ValueError(f"{where} camera 需要 [x, y, zoom]")
                for value, limits in zip(point, ((0, 1), (0, 1), (1, 3))):
                    number(value, *limits, f"{where}.camera")
            transition = shot.get("transition", "none")
            if transition not in {"none", "flash_white", "rewind"}:
                raise ValueError(f"{where}.transition 仅支持 none / flash_white / rewind")
            stamp = shot.get("stamp")
            if stamp is not None:
                fields(stamp, {"badge", "title", "tone"}, f"{where}.stamp")
                if not isinstance(stamp.get("title"), str) or not stamp["title"].strip():
                    raise ValueError(f"{where}.stamp.title 不能为空")
            rewrite_box = shot.get("rewrite_box")
            if rewrite_box is not None:
                fields(rewrite_box, {"brand", "prompt", "status"}, f"{where}.rewrite_box")
                if not isinstance(rewrite_box.get("prompt"), str) or not rewrite_box["prompt"].strip():
                    raise ValueError(f"{where}.rewrite_box.prompt 不能为空")
            rewind_label = shot.get("rewind_label", "")
            if not isinstance(rewind_label, str):
                raise ValueError(f"{where}.rewind_label 应为文字")
            cuts.append({"at": at, "image": still, "video": clip, "camera": camera,
                         "start": number(shot.get("start", 0), 0, 3600, f"{where}.start"),
                         "fade": number(shot.get("fade", 0), 0, 1, f"{where}.fade"),
                         "caption": caption, "headline": headline,
                         "context_hook": shot.get("context_hook", ""),
                         "stamp": stamp, "rewind_label": rewind_label,
                         "rewrite_box": rewrite_box, "transition": transition})
        result.append({**origin, "kind": "edit", "scene": index, "purpose": purpose, "stage": stage,
                       "audio": voice["path"] if voice else None, "voice_text": voice["text"] if voice else "",
                       "seconds": seconds, "tail": tail, "music_level": bed, "effects": effects, "cuts": cuts})
    for target, stream in sorted(assets):
        if stream == "image":
            with Image.open(target) as im:
                im.verify()
        elif not sfx.probe(str(target)).get(stream):
            raise ValueError(f"媒体无法读取 {stream}：{target}")
        digest.update(str(target).encode())
        with target.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
    signature = digest.hexdigest()
    for segment in result:
        segment["story_digest"] = signature
    return {"story_digest": signature, "edit_segments": result, "edit_music": music,
            "edit_accent": accent, "edit_theme": data.get("theme") or pack.get("theme", "noir_cinema"),
            "sop_mode": data.get("sop_mode"), "lang": data.get("lang", "zh"),
            "comment_seed": data.get("comment_seed", "")}


def timing(shots, fps, limit):
    """Quantize once so picture, audio and storyboard share frame boundaries."""
    lengths = []
    for shot in shots:
        duration = shot["seconds"]
        voice = shot.get("audio")
        if voice:
            spoken = sfx.audio_duration(voice)
            if spoken <= 0:
                raise ValueError(f"无法读取配音：{voice}")
            duration = spoken + shot["tail"]
        count = math.ceil(duration * fps)
        if any(cue["at"] >= count / fps for cue in shot["effects"]):
            raise ValueError(f"{shot['purpose']} 的音效时间超出本段")
        cut_frames(shot, count)
        lengths.append(count)
    if sum(lengths) > limit * fps:
        raise ValueError(f"剪辑共 {sum(lengths) / fps:.1f}s，超过 {limit:g}s，请调整剪辑稿")
    return lengths


def cut_frames(shot, count):
    positions = [round(row["at"] * count) for row in shot["cuts"]] + [count]
    if any(b - a < 2 for a, b in zip(positions, positions[1:])):
        raise ValueError(f"{shot['purpose']} 的切点过密，画面不足两帧")
    return zip(shot["cuts"], positions, positions[1:])


def compose_audio(shots, counts, fps, music, tmp):
    segments = []
    elapsed = 0
    music_seconds = sfx.audio_duration(music) if music else 0
    music_db = sfx.audio_loudness(music)[1] if music else 0
    for i, (shot, count) in enumerate(zip(shots, counts)):
        duration = count / fps
        voice = shot.get("audio")
        args = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        filters = []
        lanes = ["[0:a]"]
        if voice:
            args += ["-i", voice]
            lanes.append("[1:a]")
        for cue in shot["effects"]:
            idx = len(lanes)
            args += ["-i", cue["path"]]
            filters.append(f"[{idx}:a]volume={cue['gain']},adelay={round(cue['at'] * 1000)}:all=1[a{idx}]")
            lanes.append(f"[a{idx}]")
        if music and shot["music_level"] > 0:
            if music_seconds <= 0:
                raise ValueError("无法读取配乐长度")
            gain = shot["music_level"]
            if voice:
                voice_db = sfx.audio_loudness(voice)[1]
                gain = min(gain, 10 ** ((voice_db - 16 - music_db) / 20))
            idx = len(lanes)
            args += ["-stream_loop", "-1", "-ss", f"{elapsed % music_seconds:.5f}", "-i", music]
            fade = min(.08, duration / 3)
            filters.append(f"[{idx}:a]volume={gain:.6f},atrim=duration={duration:.6f},"
                           f"afade=d={fade:.4f},afade=t=out:st={duration - fade:.5f}:d={fade:.4f}[bed]")
            lanes.append("[bed]")
        filters.append("".join(lanes) + f"amix=inputs={len(lanes)}:normalize=0,"
                       "alimiter=limit=0.95:latency=1:level=0[a]")
        dest = tmp / f"edit_{i:02d}.wav"
        sfx.run_checked([*args, "-filter_complex", ";".join(filters), "-map", "[a]", "-t", f"{duration:.6f}",
                         "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dest)], what=f"剪辑混音 {i+1}")
        segments.append(dest)
        elapsed += duration
    track = tmp / "edit_track.wav"
    sfx.mix_concat(segments, track, fades=False)
    return track


def camera_frame(image, start, end, ratio):
    if start == end == [.5, .5, 1]:
        return image
    smooth = ratio * ratio * (3 - 2 * ratio)
    x, y, zoom = (a + (b - a) * smooth for a, b in zip(start, end))
    w, h = image.size
    cw, ch = w / zoom, h / zoom
    left = min(max(0, x * w - cw / 2), w - cw)
    top = min(max(0, y * h - ch / 2), h - ch)
    return image.transform(image.size, Image.Transform.EXTENT,
                           (left, top, left + cw, top + ch), Image.Resampling.BICUBIC)


def text_layer(shot, cut, prof, font, accent, theme_id="noir_cinema"):
    w, h = prof["w"], prof["h"]
    # Validate text limits upfront so oversized headlines/captions still fail deterministically.
    left = round(w * .07)
    right = w - prof.get("safe_right", 0) - left
    width = right - left - 44
    title = cut["headline"]
    if title:
        face = get_font(font, round(w * .062))
        if len(wrap(title, face, width)) > 3:
            raise ValueError("屏幕标题太长，请缩成三行以内")
    caption = shot.get("caption")
    if caption and cut["caption"] != "dialogue":
        face = get_font(font, round(w * .045))
        lines = wrap(caption, face, width)
        step = round(face.size * 1.33)
        bottom = h - prof.get("box_bottom", round(.17 * h))
        if bottom - len(lines) * step - 32 < h * .50:
            raise ValueError("介绍词字幕太长，请在语义停顿处拆分")

    try:
        from html_overlay import render_video_text_layer
        ov = render_video_text_layer(shot, cut, prof, accent, theme_id=theme_id)
        if ov is not None:
            return ov
    except Exception:
        pass

    layer = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(layer)
    if title:
        face = get_font(font, round(w * .062))
        lines = wrap(title, face, width)
        top = round(h * .115)
        step = round(face.size * 1.32)
        draw.rounded_rectangle((left, top, right, top + step * len(lines) + 35),
                               radius=16, fill=(12, 20, 28, 210))
        for i, line in enumerate(lines):
            draw.text((left + 22, top + 13 + step * i), line, font=face, fill=accent)
    if caption and cut["caption"] == "dialogue":
        from render import draw_dialogue
        draw_dialogue(layer, prof, shot.get("speaker") or "", caption, font, advance=False, box_alpha=210)
    elif caption:
        face = get_font(font, round(w * .045))
        lines = wrap(caption, face, width)
        step = round(face.size * 1.33)
        bottom = h - prof.get("box_bottom", round(.17 * h))
        top = bottom - len(lines) * step - 32
        draw.rounded_rectangle((left, top, right, bottom), radius=16, fill=(12, 18, 24, 210))
        for i, line in enumerate(lines):
            draw.text((left + 22, top + 12 + i * step), line, font=face, fill="white")
        if shot.get("source", {}).get("role") == "quote":
            name = shot.get("speaker", "")
            tag = get_font(font, round(w * .029))
            draw.text((left + 2, top - tag.size - 14), name, font=tag, fill=accent, stroke_width=2, stroke_fill="#111722")
    if cut.get("rewind_label"):
        f_rw = get_font(font, round(w * .030))
        rw_txt = "⏪ " + cut["rewind_label"]
        draw.rounded_rectangle((left, round(h * .065), left + f_rw.getlength(rw_txt) + 32, round(h * .065) + f_rw.size + 22),
                               radius=16, fill=(24, 14, 20, 224), outline=(255, 168, 168, 160), width=2)
        draw.text((left + 16, round(h * .065) + 8), rw_txt, font=f_rw, fill=(255, 214, 214, 255))
    stamp = cut.get("stamp")
    if isinstance(stamp, dict) and stamp.get("title"):
        f_st = get_font(font, round(w * .044))
        st_txt = f"[{stamp.get('badge', 'BAD END')}] {stamp['title']}"
        sy = round(h * .52)
        draw.rounded_rectangle((left, sy, left + min(width, f_st.getlength(st_txt) + 44), sy + f_st.size + 30),
                               radius=10, fill=(24, 8, 12, 232), outline=(225, 75, 75, 255), width=3)
        draw.text((left + 20, sy + 12), st_txt, font=f_st, fill=(255, 240, 238, 255))
    rb = cut.get("rewrite_box")
    if isinstance(rb, dict) and rb.get("prompt"):
        f_rb = get_font(font, round(w * .034))
        ry = round(h * .56)
        draw.rounded_rectangle((left, ry, right, ry + f_rb.size * 2 + 44),
                               radius=14, fill=(14, 18, 28, 228), outline=accent, width=2)
        draw.text((left + 20, ry + 12), rb.get("brand", "if_line · 实时改写"), font=get_font(font, round(w * .024)), fill=accent)
        draw.text((left + 20, ry + f_rb.size + 20), rb["prompt"], font=f_rb, fill="white")
    return layer


@contextmanager
def clip_frames(cut, count, fps, size):
    """Decode only the selected frames, without keeping a raw-video file on disk."""
    w, h = size
    stride = w * h * 3
    command = [sfx.find_ffmpeg(), "-v", "error", "-nostdin", "-ss", str(cut["start"]),
               "-i", cut["video"], "-an", "-filter_threads", "1", "-vf",
               f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
               "-frames:v", str(count), "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    with TemporaryFile() as log, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log) as decoder:
        def read_frames():
            for _ in range(count):
                data = decoder.stdout.read(stride)
                if len(data) != stride:
                    log.seek(0)
                    detail = log.read().decode("utf-8", "replace")[-400:].strip()
                    raise ValueError(f"视频素材无法完整解码，请检查入点和时长：{cut['video']} {detail}")
                yield Image.frombytes("RGB", size, data)
        try:
            yield read_frames()
            if decoder.wait(timeout=15):
                raise ValueError(f"视频解码失败：{cut['video']}")
        finally:
            if decoder.poll() is None:
                decoder.kill()


def frames(shots, counts, fps, prof, font, accent, shared_art, theme_id="noir_cinema"):
    from contextlib import nullcontext
    from itertools import repeat

    size = prof["w"], prof["h"]
    black = Image.new("RGB", size)
    white = Image.new("RGB", size, (248, 245, 240))
    for shot, length in zip(shots, counts):
        for cut, begin, end in cut_frames(shot, length):
            count = end - begin
            if cut["video"]:
                opening = clip_frames(cut, count, fps, size)
            else:
                if cut["image"]:
                    with Image.open(cut["image"]) as im:
                        base = ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), size)
                else:
                    base = shared_art(shot)
                try:
                    from motion import vignette
                    base = vignette(base, 0.20)
                except Exception:
                    pass
                opening = nullcontext(repeat(base, count))
            layer = text_layer(shot, cut, prof, font, accent, theme_id=theme_id)
            alpha = layer.getchannel("A")
            color = layer.convert("RGB")
            viewport = cut["camera"]
            fade_frames = min(round(cut["fade"] * fps), count // 2)
            transition = cut.get("transition", "none")
            flash_frames = min(round(0.28 * fps), count // 2) if transition == "flash_white" else 0
            rewind_frames = min(round(0.36 * fps), count // 2) if transition == "rewind" else 0
            with opening as inputs:
                for f, image in enumerate(inputs):
                    rendered = camera_frame(image, *viewport, f / max(count - 1, 1)).copy()
                    if f < fade_frames:
                        rendered = Image.blend(black, rendered, f / fade_frames)
                    if f < flash_frames:
                        rendered = Image.blend(white, rendered, f / flash_frames)
                    elif f < rewind_frames:
                        # Subtle VHS scanline flash & slice jitter during rewind entry.
                        k = 1.0 - f / rewind_frames
                        rendered = Image.blend(rendered, white, 0.35 * k)
                        d_rw = ImageDraw.Draw(rendered)
                        for y_bar in range(0, size[1], 18):
                            if (y_bar + f * 7) % 36 == 0:
                                d_rw.line([(0, y_bar), (size[0], y_bar)], fill=(235, 210, 218), width=2)
                    rendered.paste(color, (0, 0), alpha)
                    yield rendered.tobytes()


def validate_double_be_sop(edit_segments, counts, fps) -> dict:
    """Validate timing, 3s zero-logo hook, product reveal pacing, and 1-or-2 BE progression."""
    errors: list[str] = []
    warnings: list[str] = []
    total_sec = sum(counts) / fps

    offset_sec = 0.0
    rewrite_start = None
    be_segments = 0
    be_stamps = 0
    for seg, count in zip(edit_segments, counts):
        seg_dur = count / fps
        stage = seg.get("stage")
        if stage in {"be", "be1", "be2"}:
            be_segments += 1
        for cut, begin, _ in cut_frames(seg, count):
            cut_t = offset_sec + begin / fps
            if cut.get("stamp"):
                be_stamps += 1
            if cut_t < 3.0:
                head_cap = (cut.get("headline") or "") + " " + (seg.get("caption") or "")
                if cut.get("rewrite_box") or "if_line" in head_cap.lower():
                    errors.append("前 3 秒铁律违规：前 3 秒不得露出产品名/Logo/输入框。")
            if stage == "rewrite" or cut.get("rewrite_box"):
                if rewrite_start is None:
                    rewrite_start = cut_t
            hl = cut.get("headline") or ""
            if "\n" not in hl and len(hl) > 16 and not hl.isascii():
                warnings.append(f"标题「{hl}」单行偏长（>16字），建议拆行控制在 14 字内。")
        offset_sec += seg_dur

    be_count = max(be_segments, be_stamps)
    if total_sec > 50.0:
        errors.append(f"SOP 时长超限：当前 {total_sec:.1f}s，上限 50s。")
    elif be_count >= 2 and (total_sec < 35.0 or total_sec > 45.0):
        warnings.append(f"双坏结局版本当前总时长 {total_sec:.1f}s；建议控制在 35–45s 以保证完播率。")
    elif be_count <= 1 and (total_sec < 20.0 or total_sec > 45.0):
        warnings.append(f"单坏结局版本当前总时长 {total_sec:.1f}s；建议控制在 25–38s 节奏最紧凑。")

    if rewrite_start is None:
        errors.append("缺少实时改写/好选项引导段（stage=rewrite 或 cut.rewrite_box）。")
    else:
        hard_min = 20.0 if be_count >= 2 else 12.0
        rec_min = 26.0 if be_count >= 2 else 16.0
        if rewrite_start < hard_min:
            errors.append(f"产品露出过早（{rewrite_start:.1f}s < {hard_min:.0f}s）；需先用坏结局把情绪憋屈感拉满后再亮出 if_line。")
        elif rewrite_start < rec_min:
            warnings.append(f"产品露出现在 {rewrite_start:.1f}s，建议压到 {rec_min:.0f}s 之后情绪反转更有爽感。")

    if be_count < 1:
        warnings.append("未检测到坏结局段落（建议安排 1 个或 2 个 BE，再引导用户去平台改写好结局）。")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "total_seconds": round(total_sec, 2),
            "rewrite_start_seconds": round(rewrite_start, 2) if rewrite_start is not None else None,
            "be_count": be_count,
        },
    }


validate_be_rewrite_sop = validate_double_be_sop

