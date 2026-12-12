"""Cut a video from the shared narration with an independent visual and audio timeline."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import math
import subprocess
from tempfile import TemporaryFile

from PIL import Image, ImageDraw, ImageFilter, ImageOps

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


def _parse_choice_overlay(raw, where):
    if raw is None:
        return None
    fields(raw, {"prompt", "options", "selected", "badge"}, where)
    options = raw.get("options")
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        raise ValueError(f"{where}.options 须为 2–4 项数组")
    norm_options = []
    letters = "ABCD"
    for idx, opt in enumerate(options):
        if isinstance(opt, str):
            if not opt.strip():
                raise ValueError(f"{where}.options[{idx}] 不能为空")
            norm_options.append({"label": letters[idx], "text": opt})
        elif isinstance(opt, dict):
            fields(opt, {"label", "text"}, f"{where}.options[{idx}]")
            text = opt.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{where}.options[{idx}].text 不能为空")
            label = opt.get("label", letters[idx])
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"{where}.options[{idx}].label 不能为空")
            norm_options.append({"label": label, "text": text})
        else:
            raise ValueError(f"{where}.options[{idx}] 须为字符串或对象")
    selected = raw.get("selected")
    if selected is not None:
        if type(selected) is not int or not 0 <= selected < len(norm_options):
            raise ValueError(f"{where}.selected 须为有效选项索引 0–{len(norm_options) - 1}")
    prompt = raw.get("prompt", "")
    badge = raw.get("badge", "")
    if not isinstance(prompt, str) or not isinstance(badge, str):
        raise ValueError(f"{where}.prompt / badge 应为字符串")
    return {"prompt": prompt, "options": norm_options, "selected": selected, "badge": badge}


def _parse_cta_card(raw, where):
    if raw is None:
        return None
    fields(raw, {"brand", "title", "subtitle", "prompt", "button"}, where)
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{where}.title 不能为空")
    for key in ("brand", "subtitle", "prompt", "button"):
        val = raw.get(key, "")
        if not isinstance(val, str):
            raise ValueError(f"{where}.{key} 应为字符串")
    return {
        "brand": raw.get("brand", "if_line · AI 互动视觉小说"),
        "title": title,
        "subtitle": raw.get("subtitle", ""),
        "prompt": raw.get("prompt", ""),
        "button": raw.get("button", "去 if_line 改写剧情"),
    }


def _continue_same_clip(cuts, seconds):
    """Keep a later cut of the same file from playing earlier than the previous cut ended."""
    consumed = {}
    for index, cut in enumerate(cuts):
        video = cut.get("video")
        if not video:
            continue
        nxt = cuts[index + 1]["at"] if index + 1 < len(cuts) else 1.0
        speed = float(cut.get("speed") or 1.0)
        span = max(0.0, (nxt - cut["at"]) * seconds * speed)
        previous = consumed.get(video)
        if previous is not None and cut["start"] + 0.02 < previous:
            cut["start"] = round(previous, 3)
        consumed[video] = cut["start"] + span


def _guard_source_length(cuts, seconds):
    """Reject a cut whose sped-up playback would run past the source and freeze."""
    for index, cut in enumerate(cuts):
        video = cut.get("video")
        if not video:
            continue
        nxt = cuts[index + 1]["at"] if index + 1 < len(cuts) else 1.0
        cut_dur = max(0.0, (nxt - cut["at"]) * seconds)
        speed = float(cut.get("speed") or 1.0)
        needed = float(cut.get("start") or 0) + cut_dur * speed
        duration = float(sfx.probe(str(video)).get("duration") or 0)
        if duration <= 0:
            raise ValueError(f"无法读取视频时长：{Path(video).name}")
        if needed > duration + 0.05:
            raise ValueError(
                f"{Path(video).name} 从 {float(cut.get('start') or 0):.2f}s 按 {speed:g} 倍速播放 {cut_dur:.2f}s，"
                f"用到素材 {needed:.2f}s，超出 {duration:.2f}s"
            )


def _shifted_crop(image, scale, dx, dy):
    """Scale up, then crop. The offset stays inside the enlarged frame."""
    width, height = image.size
    scaled = image.resize(
        (max(width + 1, round(width * scale)), max(height + 1, round(height * scale))),
        Image.Resampling.BICUBIC,
    )
    sw, sh = scaled.size
    left = min(max(0, (sw - width) / 2 + dx), sw - width)
    top = min(max(0, (sh - height) / 2 + dy), sh - height)
    return scaled.crop((round(left), round(top), round(left) + width, round(top) + height))


def read_edit(path, pack):
    """Resolve local media, preserve exact dialogue and version the authored edit."""
    content = path.read_bytes()
    data = json.loads(content.decode("utf-8-sig"))
    fields(data, {"segments", "music", "accent", "theme", "sop_mode", "lang", "comment_seed", "episode"}, "剪辑稿")
    if "episode" in data and data["episode"] != pack.get("episode"):
        raise ValueError("短剧首页与分镜不一致，请用同一版 storyboard.json 重新编译")
    if "sop_mode" in data and data["sop_mode"] not in {"be_rewrite", "double_be_rewrite", "story_be_cta", "story_cta"}:
        raise ValueError("sop_mode 仅支持 be_rewrite / double_be_rewrite / story_be_cta / story_cta")
    if "lang" in data and data["lang"] not in {"zh", "en"}:
        raise ValueError("lang 仅支持 zh / en")
    if "comment_seed" in data and (not isinstance(data["comment_seed"], str) or not data["comment_seed"].strip()):
        raise ValueError("comment_seed 须为非空字符串")
    digest = hashlib.sha256(pack["story_digest"].encode() + content)
    assets = set()
    clip_audio_assets = set()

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
        fields(segment, {"scene", "purpose", "seconds", "tail", "music", "effects", "shots", "stage",
                         "audio_lead_in", "audio_tail", "music_drop", "audio", "voice_text"}, where)
        stage = segment.get("stage")
        if stage is not None and stage not in {"hook", "story", "choice", "be", "be1", "be2", "rewrite", "cta"}:
            raise ValueError(f"{where}.stage 仅支持 hook / story / choice / be / be1 / be2 / rewrite / cta")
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
        if segment.get("audio"):
            audio_path = media(segment["audio"], where, "audio")
            voice_text = segment.get("voice_text", "")
            if not isinstance(voice_text, str):
                raise ValueError(f"{where}.voice_text 应为文字")
            voice = {"path": audio_path, "text": voice_text}
        elif "voice_text" in segment:
            raise ValueError(f"{where}.voice_text 须对应本段的 audio")
        if voice and "seconds" in segment and index is not None:
            raise ValueError(f"{where} 有配音，请用 tail 留停顿")
        if not voice and "tail" in segment:
            raise ValueError(f"{where} 无配音，请用 seconds 定时长")
        seconds = number(segment.get("seconds", origin.get("seconds", 1.5)), .2, 60, f"{where}.seconds")
        raw_drop = segment.get("music_drop", False)
        if raw_drop is True:
            music_drop = 0.0
        elif raw_drop in (False, None):
            music_drop = False
        elif type(raw_drop) in (int, float):
            music_drop = number(float(raw_drop), 0, seconds, f"{where}.music_drop")
        else:
            raise ValueError(f"{where}.music_drop 须为布尔值或秒数")
        tail = number(segment.get("tail", .2), 0, 4, f"{where}.tail")
        audio_lead_in = number(segment.get("audio_lead_in", 0), 0, 1.5, f"{where}.audio_lead_in")
        audio_tail = number(segment.get("audio_tail", 0), 0, 1.5, f"{where}.audio_tail")
        if audio_lead_in and i == 1:
            raise ValueError(f"{where} 是第一段，不能设置 audio_lead_in")
        if audio_tail and i == len(segments):
            raise ValueError(f"{where} 是最后一段，不能设置 audio_tail")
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
                          "context_hook", "stamp", "rewind_label", "rewrite_box", "transition",
                          "clip_audio", "clip_gain", "subtitle", "speaker", "choice_overlay", "cta_card",
                          "speed", "motion"}, where)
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
            clip_audio = shot.get("clip_audio", False)
            if not isinstance(clip_audio, bool):
                raise ValueError(f"{where}.clip_audio 须为布尔值")
            if clip_audio and not clip:
                raise ValueError(f"{where}.clip_audio 仅用于 video")
            if "clip_gain" in shot and not clip:
                raise ValueError(f"{where}.clip_gain 仅用于 video")
            clip_gain = number(shot.get("clip_gain", 1.0), 0, 2, f"{where}.clip_gain")
            if clip_audio and clip:
                clip_audio_assets.add(Path(clip))
            subtitle = shot.get("subtitle", "")
            if not isinstance(subtitle, str):
                raise ValueError(f"{where}.subtitle 应为文字")
            speaker = shot.get("speaker", "")
            if not isinstance(speaker, str):
                raise ValueError(f"{where}.speaker 应为文字")
            caption = shot.get("caption", "subtitle")
            if caption not in {"subtitle", "dialogue", "none"} or (caption == "none" and (origin.get("caption") or subtitle.strip())):
                raise ValueError(f"{where} 有介绍词或字幕的镜头必须完整显示字幕（subtitle 或 dialogue）")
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
            if transition not in {"none", "flash_white", "rewind", "flash_black", "whip_pan", "crossfade"}:
                raise ValueError(f"{where}.transition 仅支持 none / flash_white / flash_black / whip_pan / rewind / crossfade")
            speed = number(shot.get("speed", 1), 1, 1.5, f"{where}.speed")
            motion = shot.get("motion", "none")
            if motion not in {"none", "shake"}:
                raise ValueError(f"{where}.motion 仅支持 none / shake")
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
            choice_overlay = _parse_choice_overlay(shot.get("choice_overlay"), f"{where}.choice_overlay")
            cta_card = _parse_cta_card(shot.get("cta_card"), f"{where}.cta_card")
            rewind_label = shot.get("rewind_label", "")
            if not isinstance(rewind_label, str):
                raise ValueError(f"{where}.rewind_label 应为文字")
            cuts.append({"at": at, "image": still, "video": clip, "camera": camera,
                         "start": number(shot.get("start", 0), 0, 3600, f"{where}.start"),
                         "fade": number(shot.get("fade", 0), 0, 1, f"{where}.fade"),
                         "clip_audio": clip_audio, "clip_gain": clip_gain,
                         "subtitle": subtitle, "speaker": speaker,
                         "caption": caption, "headline": headline,
                         "context_hook": shot.get("context_hook", ""),
                         "stamp": stamp, "rewind_label": rewind_label,
                         "rewrite_box": rewrite_box, "choice_overlay": choice_overlay,
                         "cta_card": cta_card, "transition": transition,
                         "speed": speed, "motion": motion})
        _continue_same_clip(cuts, seconds)
        _guard_source_length(cuts, seconds)
        result.append({**origin, "kind": "edit", "scene": index, "purpose": purpose, "stage": stage,
                       "audio": voice["path"] if voice else None, "voice_text": voice["text"] if voice else "",
                       "seconds": seconds, "tail": tail, "music_level": bed, "effects": effects, "cuts": cuts,
                       "audio_lead_in": audio_lead_in, "audio_tail": audio_tail,
                       "music_drop": music_drop,
                       "voice_sets_duration": index is not None and bool(voice)})
    for target, stream in sorted(assets):
        if stream == "image":
            with Image.open(target) as im:
                im.verify()
        elif not sfx.probe(str(target)).get(stream):
            raise ValueError(f"媒体无法读取 {stream}：{target}")
        if target in clip_audio_assets and not sfx.probe(str(target)).get("audio"):
            raise ValueError(f"视频缺少原生音轨，无法启用 clip_audio：{target}")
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
        if voice and shot.get("voice_sets_duration"):
            spoken = sfx.audio_duration(voice)
            if spoken <= 0:
                raise ValueError(f"无法读取配音：{voice}")
            duration = spoken + shot["tail"]
        elif voice and sfx.audio_duration(voice) <= 0:
            raise ValueError(f"无法读取配音：{voice}")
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


def _ensure_clip_covers(path, needed: float) -> None:
    target = Path(path)
    if not target.is_file():
        return
    duration = float(sfx.probe(str(target)).get("duration") or 0)
    if duration <= 0:
        raise ValueError(f"无法读取视频时长：{target.name}")
    if needed > duration + 0.05:
        raise ValueError(f"{target.name} 音频切到 {needed:.2f}s，超出片段 {duration:.2f}s")


def clip_audio_placements(shots, counts, fps):
    """Place clip audio. J-cut uses only the first audible cut; L-cut uses only the last."""
    durations = [count / fps for count in counts]
    placements = [[] for _ in shots]
    for index, shot in enumerate(shots):
        lead = float(shot.get("audio_lead_in") or 0)
        tail = float(shot.get("audio_tail") or 0)
        audible = [
            (cut, begin, end)
            for cut, begin, end in cut_frames(shot, counts[index])
            if cut.get("video") and cut.get("clip_audio")
        ]
        has_voice_wav = bool(shot.get("audio"))
        if lead and (index == 0 or lead >= durations[index - 1]):
            raise ValueError("audio_lead_in 必须短于上一段，且不能用于第一段")
        if lead and not audible and not has_voice_wav:
            raise ValueError("audio_lead_in 需要原声视频或独立配音 audio")
        if tail and not audible:
            raise ValueError("audio_tail 需要至少一条原声视频")
        for nth, (cut, begin, end) in enumerate(audible):
            local_start = begin / fps
            local_dur = (end - begin) / fps
            gain = cut.get("clip_gain", 1.0)
            ss0 = float(cut.get("start") or 0)
            own_lead = lead if nth == 0 else 0
            own_tail = tail if nth == len(audible) - 1 else 0
            _ensure_clip_covers(cut["video"], ss0 + own_lead + local_dur + own_tail)
            placements[index].append({
                "video": cut["video"], "ss": ss0 + own_lead, "dur": local_dur,
                "delay": local_start, "gain": gain,
            })
            if own_lead > 0:
                prev = durations[index - 1]
                placements[index - 1].append({
                    "video": cut["video"], "ss": ss0, "dur": own_lead,
                    "delay": prev - own_lead, "gain": gain,
                })
            if own_tail > 0:
                placements[index + 1].append({
                    "video": cut["video"], "ss": ss0 + local_dur, "dur": own_tail,
                    "delay": 0, "gain": gain,
                })
    return placements


def _voice_gain(mean_db: float, *, target_db: float = -16.0, max_delta_db: float = 8.0) -> float:
    """Clamp per-line voice normalization gain to +/-max_delta_db around target_db."""
    delta = max(-max_delta_db, min(max_delta_db, target_db - mean_db))
    return round(10 ** (delta / 20.0), 4)


def _music_gain_expr(plan: list[dict]) -> str:
    """Piecewise bed gain on the global timeline with 20ms anti-click ramps around 0.35s drops."""
    expr = "0"
    for item in reversed(plan):
        start = item["start"]
        end = start + item["duration"]
        expr = f"if(between(t,{start:.3f},{end:.3f}),{item['gain']:.6f},{expr})"
    ramp = 0.020
    for item in plan:
        drop = item["drop"]
        if drop is False:
            continue
        seg_start = item["start"]
        seg_end = seg_start + item["duration"]
        drop_at = seg_start + (0.0 if drop is True else float(drop))
        drop_end = min(seg_end, drop_at + 0.35)
        if drop_end <= drop_at:
            continue
        in_start = max(seg_start, drop_at - ramp)
        out_end = min(seg_end, drop_end + ramp)
        gain = item["gain"]
        drop_expr = f"if(between(t,{drop_at:.3f},{drop_end:.3f}),0,{expr})"
        if drop_at > in_start + 1e-4:
            span_in = drop_at - in_start
            drop_expr = (
                f"if(between(t,{in_start:.3f},{drop_at:.3f}),"
                f"{gain:.6f}*(({drop_at:.3f}-t)/{span_in:.3f}),{drop_expr})"
            )
        if out_end > drop_end + 1e-4:
            span_out = out_end - drop_end
            drop_expr = (
                f"if(between(t,{drop_end:.3f},{out_end:.3f}),"
                f"{gain:.6f}*((t-{drop_end:.3f})/{span_out:.3f}),{drop_expr})"
            )
        expr = drop_expr
    return expr


def _mix_global_bed(foreground: Path, music, plan: list[dict], total: float, dest: Path) -> None:
    fade = min(0.08, total / 3)
    fade_out = max(0.0, total - fade)
    volume = f"volume='{_music_gain_expr(plan)}':eval=frame"
    graph = (
        f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={total:.6f},{volume},"
        f"afade=t=in:d={fade:.4f},afade=t=out:st={fade_out:.5f}:d={fade:.4f}[bed];"
        "[0:a]asplit=2[sc1][sc2];"
        "[bed][sc1]sidechaincompress=threshold=0.08:ratio=2.5:attack=40:release=400[duck];"
        "[duck][sc2]amix=inputs=2:normalize=0,alimiter=limit=0.95:latency=1:level=0[a]"
    )
    sfx.run_checked([
        "-i", str(foreground), "-stream_loop", "-1", "-i", str(music),
        "-filter_complex", graph, "-map", "[a]", "-t", f"{total:.6f}",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dest),
    ], what="全片配乐侧链")


def compose_audio(shots, counts, fps, music, tmp):
    foregrounds = []
    plan = []
    elapsed = 0.0
    music_seconds = sfx.audio_duration(music) if music else 0
    music_db = sfx.audio_loudness(music)[1] if music else 0
    clip_db_cache = {}
    placements = clip_audio_placements(shots, counts, fps)
    wav_leads = []
    for shot in shots:
        has_clip_audio = any(cut.get("video") and cut.get("clip_audio") for cut in shot["cuts"])
        lead = float(shot.get("audio_lead_in") or 0) if shot.get("audio") and not has_clip_audio else 0.0
        if lead and lead >= sfx.audio_duration(shot["audio"]):
            raise ValueError("audio_lead_in 必须短于独立配音")
        wav_leads.append(lead)

    for i, (shot, count) in enumerate(zip(shots, counts)):
        duration = count / fps
        voice = shot.get("audio")
        args = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        filters = []
        lanes = ["[0:a]"]
        spoken_levels = []
        if voice:
            args += ["-i", voice]
            has_snd, mean_db = sfx.audio_loudness(voice)
            trim_head = wav_leads[i]
            trim_clause = f"atrim=start={trim_head:.5f},asetpts=PTS-STARTPTS," if trim_head > 0 else ""
            if has_snd:
                v_gain = _voice_gain(mean_db)
                filters.append(f"[1:a]{trim_clause}aresample=48000,aformat=channel_layouts=stereo,volume={v_gain:.4f}[v1]")
                lanes.append("[v1]")
                spoken_levels.append(mean_db + 20.0 * math.log10(v_gain))
            elif trim_clause:
                filters.append(f"[1:a]{trim_clause}aresample=48000,aformat=channel_layouts=stereo[v1]")
                lanes.append("[v1]")
                spoken_levels.append(mean_db)
            else:
                lanes.append("[1:a]")
                spoken_levels.append(mean_db)
        if i + 1 < len(shots) and (lead := wav_leads[i + 1]):
            next_voice = shots[i + 1]["audio"]
            in_idx = sum(1 for tok in args if tok == "-i")
            args += ["-i", next_voice]
            audible, mean_db = sfx.audio_loudness(next_voice)
            gain = _voice_gain(mean_db) if audible else 1.0
            fade = min(.015, lead / 4)
            delay_samples = round((duration - lead) * 48000)
            filters.append(
                f"[{in_idx}:a]atrim=end={lead:.5f},asetpts=PTS-STARTPTS,"
                f"aresample=48000,aformat=channel_layouts=stereo,volume={gain:.4f},"
                f"afade=t=in:d={fade:.4f},adelay={delay_samples}S:all=1[jw{in_idx}]"
            )
            lanes.append(f"[jw{in_idx}]")
            spoken_levels.append(mean_db + 20.0 * math.log10(gain))
        for piece in placements[i]:
            cut_dur = piece["dur"]
            fade_c = min(0.025, cut_dur / 4)
            delay_ms = round(piece["delay"] * 1000)
            in_idx = sum(1 for tok in args if tok == "-i")
            args += ["-ss", f"{piece['ss']:.5f}", "-t", f"{cut_dur:.6f}", "-i", piece["video"]]
            fade_out_st = max(0.0, cut_dur - fade_c)
            filters.append(
                f"[{in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"volume={piece['gain']:.4f},"
                f"afade=t=in:st=0:d={fade_c:.4f},"
                f"afade=t=out:st={fade_out_st:.5f}:d={fade_c:.4f},"
                f"adelay={delay_ms}|{delay_ms}[ca{in_idx}]"
            )
            lanes.append(f"[ca{in_idx}]")
            vpath = piece["video"]
            if vpath not in clip_db_cache:
                has_snd, mean_db = sfx.audio_loudness(vpath)
                clip_db_cache[vpath] = mean_db if has_snd else -24.0
            spoken_levels.append(clip_db_cache[vpath])
        for cue in shot["effects"]:
            in_idx = sum(1 for tok in args if tok == "-i")
            args += ["-i", cue["path"]]
            filters.append(f"[{in_idx}:a]volume={cue['gain']},adelay={round(cue['at'] * 1000)}:all=1[a{in_idx}]")
            lanes.append(f"[a{in_idx}]")
        filters.append("".join(lanes) + f"amix=inputs={len(lanes)}:normalize=0,"
                       "alimiter=limit=0.95:latency=1:level=0[a]")
        dest = tmp / f"fg_{i:02d}.wav"
        sfx.run_checked([*args, "-filter_complex", ";".join(filters), "-map", "[a]", "-t", f"{duration:.6f}",
                         "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dest)], what=f"前景混音 {i+1}")
        foregrounds.append(dest)
        gain = float(shot["music_level"]) if music else 0.0
        if music and gain > 0:
            if music_seconds <= 0:
                raise ValueError("无法读取配乐长度")
            if spoken_levels:
                ref_db = min(spoken_levels)
                gain = min(gain, 10 ** ((ref_db - 16 - music_db) / 20))
        plan.append({
            "start": elapsed,
            "duration": duration,
            "gain": gain,
            "drop": shot.get("music_drop", False),
        })
        elapsed += duration
    foreground = tmp / "foreground_track.wav"
    sfx.mix_concat(foregrounds, foreground, fades=False)
    track = tmp / "edit_track.wav"
    if music and any(item["gain"] > 0 for item in plan):
        _mix_global_bed(foreground, music, plan, elapsed, track)
    else:
        foreground.replace(track)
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
    caption = "" if cut["caption"] == "none" else (cut.get("subtitle") or shot.get("caption") or "")
    speaker = cut.get("speaker") or shot.get("speaker") or ""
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
        draw_dialogue(layer, prof, speaker, caption, font, advance=False, box_alpha=210)
    elif caption:
        face = get_font(font, round(w * .045))
        lines = wrap(caption, face, width)
        step = round(face.size * 1.33)
        bottom = h - prof.get("box_bottom", round(.17 * h))
        top = bottom - len(lines) * step - 32
        draw.rounded_rectangle((left, top, right, bottom), radius=16, fill=(12, 18, 24, 210))
        for i, line in enumerate(lines):
            draw.text((left + 22, top + 12 + i * step), line, font=face, fill="white")
        if (shot.get("source", {}).get("role") == "quote" or cut.get("speaker")) and speaker and speaker != "旁白":
            tag = get_font(font, round(w * .029))
            draw.text((left + 2, top - tag.size - 14), speaker, font=tag, fill=accent, stroke_width=2, stroke_fill="#111722")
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
    co = cut.get("choice_overlay")
    if isinstance(co, dict) and co.get("options"):
        f_co = get_font(font, round(w * .030))
        sel = co.get("selected")
        cy = round(h * .46)
        for idx, opt in enumerate(co["options"]):
            is_sel = sel == idx
            fill_c = (48, 14, 20, 235) if is_sel else (12, 16, 26, 216)
            out_c = (225, 75, 75, 255) if is_sel else (180, 180, 195, 120)
            draw.rounded_rectangle((left, cy, right, cy + f_co.size + 32), radius=12, fill=fill_c, outline=out_c, width=2)
            draw.text((left + 18, cy + 12), f"{opt['label']}. {opt['text']}", font=f_co, fill="white")
            cy += f_co.size + 44
    cc = cut.get("cta_card")
    if isinstance(cc, dict) and cc.get("title"):
        f_ct = get_font(font, round(w * .040))
        f_cs = get_font(font, round(w * .026))
        rows = []
        for key in ("brand", "title", "subtitle", "prompt", "button"):
            face = f_ct if key == "title" else f_cs
            color = accent if key in {"brand", "button"} else "white"
            rows.extend((line, face, color) for line in wrap(cc.get(key, ""), face, width))
        bottom = round(h * .77)
        cy = bottom - 32 - sum(round(face.size * 1.45) for _, face, _ in rows)
        if cy < h * .10:
            raise ValueError("片尾引导卡内容超出画面，请精简文案")
        draw.rounded_rectangle((left, cy, right, bottom), radius=16, fill=(14, 18, 28, 232), outline=accent, width=2)
        for line, face, color in rows:
            draw.text((left + 20, cy + 16), line, font=face, fill=color, anchor="lt")
            cy += round(face.size * 1.45)
    return layer


@contextmanager
def clip_frames(cut, count, fps, size):
    """Decode only the selected frames, without keeping a raw-video file on disk."""
    w, h = size
    stride = w * h * 3
    speed = float(cut.get("speed") or 1)
    video_filter = f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    if abs(speed - 1) > 1e-3:
        video_filter = f"setpts=PTS/{speed:.4f},{video_filter}"
    command = [sfx.find_ffmpeg(), "-v", "error", "-nostdin", "-ss", str(cut["start"]),
               "-i", cut["video"], "-an", "-filter_threads", "1", "-vf", video_filter,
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


def _overlay_motion_params(cut: dict, frame_idx: int, fps: int) -> tuple[float, float, int]:
    """Return (alpha_mult, scale, offset_y) for cinema UI entrance animations."""
    has_stamp = isinstance(cut.get("stamp"), dict) and bool(cut["stamp"].get("title"))
    choice = cut.get("choice_overlay")
    is_choice_selected = isinstance(choice, dict) and choice.get("selected") is not None
    has_card = bool(
        (isinstance(choice, dict) and choice.get("options"))
        or (isinstance(cut.get("cta_card"), dict) and cut["cta_card"].get("title"))
        or (isinstance(cut.get("rewrite_box"), dict) and cut["rewrite_box"].get("prompt"))
    )
    if has_stamp:
        slam_n = max(4, round(0.22 * fps))
        if frame_idx < slam_n:
            t = frame_idx / max(1, slam_n - 1)
            # 1.36x -> 0.96x overshoot -> 1.0x settle
            if t < 0.72:
                k = t / 0.72
                scale = 1.36 - 0.40 * (k * k)
            else:
                k = (t - 0.72) / 0.28
                scale = 0.96 + 0.04 * k
            return min(1.0, t * 2.2), round(scale, 4), 0
        return 1.0, 1.0, 0
    if is_choice_selected:
        pulse_n = max(3, round(0.16 * fps))
        if frame_idx < pulse_n:
            t = frame_idx / max(1, pulse_n - 1)
            scale = 0.985 + 0.015 * (1.0 - (1.0 - t) ** 2)
            return 1.0, round(scale, 4), 0
        return 1.0, 1.0, 0
    if has_card:
        enter_n = max(4, round(0.22 * fps))
        if frame_idx < enter_n:
            t = frame_idx / max(1, enter_n - 1)
            ease = 1.0 - (1.0 - t) ** 3
            return round(ease, 4), 1.0, round(22 * (1.0 - ease))
        return 1.0, 1.0, 0
    # Subtle float-in for subtitles/hooks
    sub_n = max(3, round(0.14 * fps))
    if frame_idx < sub_n:
        t = frame_idx / max(1, sub_n - 1)
        ease = 1.0 - (1.0 - t) ** 2
        return round(ease, 4), 1.0, round(10 * (1.0 - ease))
    return 1.0, 1.0, 0


def _paste_animated_overlay(rendered: Image.Image, layer: Image.Image, color: Image.Image,
                            alpha: Image.Image, cut: dict, frame_idx: int, fps: int) -> None:
    alpha_mult, scale, offset_y = _overlay_motion_params(cut, frame_idx, fps)
    if alpha_mult >= 0.999 and abs(scale - 1.0) < 1e-3 and offset_y == 0:
        rendered.paste(color, (0, 0), alpha)
        return
    if alpha_mult <= 0.01:
        return
    w, h = rendered.size
    if abs(scale - 1.0) >= 1e-3:
        bounds = alpha.getbbox()
        if bounds is None:
            return
        left, top, right, bottom = bounds
        crop_w, crop_h = right - left, bottom - top
        nw, nh = max(1, round(crop_w * scale)), max(1, round(crop_h * scale))
        scaled = layer.crop(bounds).resize((nw, nh), Image.Resampling.BILINEAR)
        x = max(0, min(w - nw, left + (crop_w - nw) // 2))
        y = top + (crop_h - nh) // 2 + offset_y
        ov_alpha = scaled.getchannel("A").point(lambda value: round(value * alpha_mult))
        rendered.paste(scaled.convert("RGB"), (x, y), ov_alpha)
        return
    elif offset_y != 0:
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        canvas.paste(layer, (0, offset_y))
        ov_color = canvas.convert("RGB")
        ov_alpha = canvas.getchannel("A")
    else:
        ov_color, ov_alpha = color, alpha
    if alpha_mult < 0.999:
        ov_alpha = ov_alpha.point(lambda p: round(p * alpha_mult))
    rendered.paste(ov_color, (0, 0), ov_alpha)


def _camera_runs(shot, length):
    """Ease a subdivided move once, including the frame on which a UI state changes."""
    cuts = list(cut_frames(shot, length))
    i = 0
    while i < len(cuts):
        first, start, _ = cuts[i]
        a, b = first["camera"]
        j = i + 1
        while j < len(cuts):
            prev, cur = cuts[j - 1][0], cuts[j][0]
            if (not _is_ui_state_change(prev, cur) or cur.get("transition", "none") != "none"
                    or prev.get("video") != cur.get("video") or prev.get("image") != cur.get("image")
                    or cur["camera"][0] != b):
                break
            # An explicit bend or hold is its own move. Only join collinear, time-proportional spans.
            stop = cuts[j + 1][0]["at"] if j + 1 < len(cuts) else 1
            ratio = (cur["at"] - first["at"]) / (stop - first["at"])
            nxt = cur["camera"][1]
            if any(abs(x + (z - x) * ratio - y) > 1e-6 for x, y, z in zip(a, b, nxt)):
                break
            b = nxt
            j += 1
        for cut, begin, end in cuts[i:j]:
            yield cut, begin, end, (a, b), start, cuts[j - 1][2]
        i = j


def frames(shots, counts, fps, prof, font, accent, shared_art, theme_id="noir_cinema"):
    from contextlib import nullcontext
    from itertools import repeat

    size = prof["w"], prof["h"]
    black = Image.new("RGB", size)
    white = Image.new("RGB", size, (248, 245, 240))
    prev_tail = None
    prev_overlay = None
    for shot, length in zip(shots, counts):
        for cut, begin, end, viewport, move_start, move_end in _camera_runs(shot, length):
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
            overlay = tuple(cut.get(key) or shot.get(key) for key in (
                "headline", "context_hook", "rewind_label", "stamp", "rewrite_box", "choice_overlay", "cta_card",
            )) + (cut.get("caption"), cut.get("subtitle") or shot.get("caption"), cut.get("speaker") or shot.get("speaker"))
            is_entrance = overlay != prev_overlay
            prev_overlay = overlay
            alpha = layer.getchannel("A")
            color = layer.convert("RGB")
            fade_frames = min(round(cut["fade"] * fps), count // 2)
            transition = cut.get("transition", "none")
            flash_frames = min(round(0.28 * fps), count // 2) if transition == "flash_white" else 0
            black_frames = min(round(0.12 * fps), count // 2) if transition == "flash_black" else 0
            whip_frames = min(round(0.16 * fps), count // 2) if transition == "whip_pan" else 0
            rewind_frames = min(round(0.36 * fps), count // 2) if transition == "rewind" else 0
            xfade_frames = min(round(0.28 * fps), count // 2) if (transition == "crossfade" and prev_tail is not None) else 0
            has_stamp = isinstance(cut.get("stamp"), dict) and bool(cut["stamp"].get("title"))
            auto_shake = cut.get("motion") == "shake" or (has_stamp and is_entrance)
            choice = cut.get("choice_overlay")
            target = (".stamp-anchor" if has_stamp else
                      ".choice-ov-item.selected" if choice and choice.get("selected") is not None else None)
            stable = moving = None
            if target and is_entrance:
                from html_overlay import render_video_text_layer
                stable = render_video_text_layer(shot, cut, prof, accent, theme_id, hide=target)
                moving = render_video_text_layer(shot, cut, prof, accent, theme_id, isolate=target)
            if stable is not None and moving is not None:
                stable_color, stable_alpha = stable.convert("RGB"), stable.getchannel("A")
                moving_color, moving_alpha = moving.convert("RGB"), moving.getchannel("A")
            with opening as inputs:
                for f, image in enumerate(inputs):
                    progress = (begin + f - move_start) / max(move_end - move_start - 1, 1)
                    rendered = camera_frame(image, *viewport, progress).copy()
                    if f < xfade_frames and prev_tail is not None:
                        rendered = Image.blend(prev_tail, rendered, (f + 1) / max(xfade_frames, 1))
                    if f < fade_frames:
                        rendered = Image.blend(black, rendered, f / fade_frames)
                    if f < black_frames:
                        rendered = Image.blend(black, rendered, f / max(black_frames, 1))
                    if f < flash_frames:
                        rendered = Image.blend(white, rendered, f / flash_frames)
                    if auto_shake and f < 8:
                        amp = max(2, int((10 if has_stamp and cut.get("motion") != "shake" else 14) * (1 - f / 8)))
                        rendered = _shifted_crop(
                            rendered, 1.06,
                            amp if f % 2 == 0 else -amp,
                            amp // 2 if (f // 2) % 2 == 0 else -(amp // 2),
                        )
                    if f < whip_frames:
                        progress = 1 - f / max(whip_frames, 1)
                        travel = (max(size[0] + 1, round(size[0] * 1.22)) - size[0]) / 2
                        rendered = _shifted_crop(rendered, 1.22, travel * progress, 0)
                        softened = rendered.filter(ImageFilter.GaussianBlur(radius=max(0.4, 1.4 * progress)))
                        rendered = Image.blend(rendered, softened, 0.35 * progress)
                    elif f < rewind_frames:
                        # Subtle VHS scanline flash & slice jitter during rewind entry.
                        k = 1.0 - f / rewind_frames
                        rendered = Image.blend(rendered, white, 0.35 * k)
                        d_rw = ImageDraw.Draw(rendered)
                        for y_bar in range(0, size[1], 18):
                            if (y_bar + f * 7) % 36 == 0:
                                d_rw.line([(0, y_bar), (size[0], y_bar)], fill=(235, 210, 218), width=2)
                    if f == count - 1:
                        prev_tail = rendered.copy()
                    if stable is not None and moving is not None:
                        rendered.paste(stable_color, (0, 0), stable_alpha)
                        _paste_animated_overlay(rendered, moving, moving_color, moving_alpha, cut, f, fps)
                    elif is_entrance:
                        _paste_animated_overlay(rendered, layer, color, alpha, cut, f, fps)
                    else:
                        rendered.paste(color, (0, 0), alpha)
                    yield rendered.tobytes()


def _cut_cam_pts(cut):
    cam = cut.get("camera")
    if isinstance(cam, list) and len(cam) == 2:
        try:
            return (
                (float(cam[0][0]), float(cam[0][1]), float(cam[0][2])),
                (float(cam[1][0]), float(cam[1][1]), float(cam[1][2])),
            )
        except (TypeError, ValueError, IndexError):
            pass
    return (0.5, 0.5, 1.0), (0.5, 0.5, 1.0)


def _is_ui_state_change(prev_cut, cur_cut) -> bool:
    for key in ("choice_overlay", "stamp", "cta_card", "rewrite_box", "headline"):
        if prev_cut.get(key) != cur_cut.get(key):
            return True
    return False


def _is_visual_cut(prev_cut, cur_cut) -> bool:
    if (prev_cut.get("video") or "", prev_cut.get("image") or "") != (
        cur_cut.get("video") or "",
        cur_cut.get("image") or "",
    ):
        return True
    if str(cur_cut.get("transition") or "none") in {"whip_pan", "flash_white", "flash_black", "rewind"}:
        return True
    _, prev_end = _cut_cam_pts(prev_cut)
    cur_start, _ = _cut_cam_pts(cur_cut)
    return (
        abs(cur_start[2] - prev_end[2]) >= 0.28
        or math.hypot(cur_start[0] - prev_end[0], cur_start[1] - prev_end[1]) >= 0.14
    )


def _validate_story_be_cta(edit_segments, counts, fps, *, linear=False) -> dict:
    """Validate short drama timing, with a wrong-choice arc only for interactive stories."""
    errors: list[str] = []
    warnings: list[str] = []
    total_sec = sum(counts) / fps

    offset_sec = 0.0
    choice_start = None
    choice_selected = None
    choice_read = None
    reading_since = None
    reading_text = None
    be_start = None
    cta_start = None
    be_stamps = 0
    be_segments = 0
    total_cuts = 0
    video_cuts = 0
    visual_cuts = 0
    fake_cuts = 0
    silent_seconds = 0.0
    static_image_cuts = 0
    max_static_image_seconds = 0.0
    multi_hook_segments = 0
    video_spans: dict[str, list[tuple[int, float, float, float]]] = {}

    for seg_idx, (seg, count) in enumerate(zip(edit_segments, counts)):
        seg_dur = count / fps
        stage = seg.get("stage")
        if stage in {"be", "be1", "be2"}:
            be_segments += 1
            if be_start is None:
                be_start = offset_sec

        seg_for_cuts = seg if "cuts" in seg else {**seg, "cuts": seg.get("shots") or []}
        seg_cuts = list(cut_frames(seg_for_cuts, count))
        has_spoken = bool(seg.get("audio") or str(seg.get("voice_text") or "").strip()) or any(
            str(cut.get("subtitle") or "").strip() and cut.get("caption") != "none"
            for cut, _, _ in seg_cuts
        )
        if not has_spoken:
            silent_seconds += seg_dur

        hooks_in_seg = {
            str(cut.get("context_hook") or "").strip()
            for cut, _, _ in seg_cuts
            if str(cut.get("context_hook") or "").strip()
        }
        if len(hooks_in_seg) >= 2:
            multi_hook_segments += 1
            warnings.append(
                f"第 {seg_idx + 1} 段（{offset_sec:.1f}–{offset_sec + seg_dur:.1f}s）在中途更换了顶部 context_hook，手机端眼球易上下跳；建议每段只留 1 条核心导读。"
            )

        seg_choice_sel_local = None
        seg_stamp_local = None
        prev_cut = None

        for cut, begin, end in seg_cuts:
            total_cuts += 1
            cut_dur = (end - begin) / fps
            if prev_cut is None:
                visual_cuts += 1
            elif _is_visual_cut(prev_cut, cut):
                visual_cuts += 1
            elif not _is_ui_state_change(prev_cut, cut):
                fake_cuts += 1
            if (prev_cut and _is_ui_state_change(prev_cut, cut)
                    and prev_cut.get("video") == cut.get("video") and prev_cut.get("image") == cut.get("image")
                    and cut.get("transition", "none") == "none"
                    and _cut_cam_pts(prev_cut)[1] != _cut_cam_pts(cut)[0]):
                warnings.append(f"第 {seg_idx + 1} 段 UI 切换时取景不连续，核对相邻 camera 的终点与起点。")
            prev_cut = cut

            if cut.get("video"):
                video_cuts += 1
                c_start = float(cut.get("start") or 0.0)
                c_end = c_start + cut_dur * float(cut.get("speed") or 1.0)
                p0, p1 = _cut_cam_pts(cut)
                video_spans.setdefault(str(cut["video"]), []).append(
                    (seg_idx, c_start, c_end, max(p0[2], p1[2]))
                )
            elif cut.get("image"):
                static_image_cuts += 1
                max_static_image_seconds = max(max_static_image_seconds, cut_dur)
                if cut_dur > 1.2:
                    errors.append(
                        f"全视频模式下静态图 {Path(str(cut['image'])).name} 停留 {cut_dur:.1f}s（上限 1.2s），"
                        "会出现明显 PPT 冻帧感；请改用动态视频片段或压到 ≤ 1.0s 并加明显推镜。"
                    )

            cut_t = offset_sec + begin / fps
            if cut.get("stamp"):
                be_stamps += 1
                if be_start is None:
                    be_start = cut_t
                if seg_stamp_local is None and begin > 0:
                    seg_stamp_local = begin / fps
            choice = cut.get("choice_overlay")
            if choice_selected is None:
                text = (choice.get("prompt"), choice.get("options")) if choice else None
                if text != reading_text:
                    reading_since = cut_t if choice else None
                    reading_text = text
            if choice:
                if choice_start is None:
                    choice_start = cut_t
                if choice.get("selected") is not None:
                    if choice_selected is None:
                        choice_selected = cut_t
                        choice_read = cut_t - reading_since if reading_since is not None else 0.0
                        if choice_read < 2.0:
                            warnings.append(f"选项阅读窗仅 {choice_read:.2f}s，选中前请按原速试读。")
                        elif choice_read > 3.0:
                            warnings.append(f"选项阅读窗 {choice_read:.2f}s 偏长，建议 2.0–2.8s。")
                    if seg_choice_sel_local is None:
                        seg_choice_sel_local = begin / fps
            if (cut.get("cta_card") or cut.get("rewrite_box")) and cta_start is None:
                cta_start = cut_t
            if cut_t < 3.0:
                head_cap = " ".join(
                    str(v or "") for v in (cut.get("headline"), cut.get("context_hook"),
                                            cut.get("subtitle"), seg.get("caption"))
                )
                if cut.get("rewrite_box") or cut.get("cta_card") or "if_line" in head_cap.lower():
                    errors.append("前 3 秒铁律违规：前 3 秒不得露出产品名/Logo/弹窗。")
            hl = cut.get("headline") or ""
            if "\n" not in hl and len(hl) > 16 and not hl.isascii():
                warnings.append(f"标题「{hl}」单行偏长（>16字），建议拆行控制在 14 字内。")

        if not has_spoken:
            if stage == "choice":
                if seg_dur > 3.8:
                    warnings.append(
                        f"抉择段（{offset_sec:.1f}–{offset_sec + seg_dur:.1f}s）无对白停留 {seg_dur:.1f}s（建议 3.0–3.8s）。"
                    )
                if seg_choice_sel_local is not None:
                    if seg_dur - seg_choice_sel_local > 1.2:
                        warnings.append(
                            f"选中选项后空等 {seg_dur - seg_choice_sel_local:.1f}s 偏长（建议 0.7–1.0s 直接切下一动作）。"
                        )
            elif stage in {"be", "be1", "be2"}:
                if seg_dur > 3.5 or (seg_stamp_local is not None and seg_stamp_local > 2.0):
                    warnings.append(
                        f"无台词坏结局段（{offset_sec:.1f}–{offset_sec + seg_dur:.1f}s）滞留 {seg_dur:.1f}s（建议 2.5–3.5s 且 1.8s 内砸章）。"
                    )
            elif stage == "cta" and seg_dur > 4.0:
                warnings.append(
                    f"无台词结尾引导段（{offset_sec:.1f}–{offset_sec + seg_dur:.1f}s）停留 {seg_dur:.1f}s 过长（建议 3.0–3.8s）。"
                )
        offset_sec += seg_dur

    duplicate_video_reuses = 0
    reused_names: list[str] = []
    for vid, spans in video_spans.items():
        found = False
        for i_a in range(len(spans)):
            seg_a, sa, ea, za = spans[i_a]
            for i_b in range(i_a + 1, len(spans)):
                seg_b, sb, eb, zb = spans[i_b]
                if seg_a == seg_b:
                    continue
                if sa < eb - 0.05 and sb < ea - 0.05 and max(za, zb) < 1.35:
                    duplicate_video_reuses += 1
                    found = True
        if found:
            reused_names.append(Path(vid).name)
    if duplicate_video_reuses > 0:
        warnings.append(
            f"检测到跨段重叠复用同素材（{', '.join(reused_names)}，共 {duplicate_video_reuses} 处）且未裁紧至 ≥1.35x 特写，易显单调。"
        )

    be_count = max(be_segments, be_stamps)
    video_ratio = round(video_cuts / total_cuts, 2) if total_cuts else 0.0
    avg_cut_seconds = round(total_sec / total_cuts, 2) if total_cuts else 0.0
    avg_visual_cut_seconds = round(total_sec / visual_cuts, 2) if visual_cuts else 0.0
    silent_ratio = round(silent_seconds / total_sec, 3) if total_sec > 0 else 0.0

    if total_sec > 75.0:
        errors.append(f"短剧时长超限：当前 {total_sec:.1f}s，上限 75s。")
    elif total_sec < 35.0 or total_sec > 65.0:
        warnings.append(f"短剧当前总时长 {total_sec:.1f}s；建议控制在 45–65s（紧凑版 35–45s）以兼顾完整故事与完播。")
    if total_sec >= 45.0 and avg_cut_seconds > 3.0:
        warnings.append(
            f"平均切镜间隔 {avg_cut_seconds:.2f}s（共 {total_cuts} 刀，> 3.0s），45 秒以上成片建议切密反应镜或道具镜以保持动感。"
        )
    if fake_cuts > 0:
        warnings.append(
            f"存在 {fake_cuts} 处伪切（同素材切点取景变化不足）。真实画面切镜 {visual_cuts} 刀（平均 {avg_visual_cut_seconds:.2f}s/刀）。"
        )
    if total_sec >= 30.0 and visual_cuts > 0 and avg_visual_cut_seconds > 3.0:
        warnings.append(
            f"真实画面切镜间隔偏慢（{avg_visual_cut_seconds:.2f}s/刀 > 3.0s，真实 {visual_cuts} 刀），请用独立反打或强景别变化替换伪切。"
        )
    if total_sec >= 20.0 and silent_ratio > 0.25:
        warnings.append(
            f"无对白静默占 {round(silent_ratio * 100)}%（{silent_seconds:.1f}s / {total_sec:.1f}s > 25%），手机端观感易显拖沓。"
        )

    if linear:
        if choice_start is not None or be_count:
            errors.append("story_cta 不插入互动选项或坏结局印章。")
    elif be_count < 1 or be_start is None:
        errors.append("story_be_cta 缺少坏结局段落（stage=be 或 cut.stamp）。")
    elif be_start < 18.0:
        warnings.append(f"坏结局开始于 {be_start:.1f}s（< 18s），建议前期先充分铺垫故事冲突再触发坏结局。")

    if not linear and choice_selected is None:
        errors.append("story_be_cta 缺少选中坏结局选项的画面。")
    elif not linear and be_start is not None and choice_selected >= be_start:
        errors.append(f"互动选错（{choice_selected:.1f}s）必须发生在坏结局（{be_start:.1f}s）之前。")

    if cta_start is None:
        errors.append("短剧缺少结尾引导卡（cta_card 或 rewrite_box）。")
    elif be_start is not None and cta_start <= be_start:
        errors.append(f"结尾平台弹窗（{cta_start:.1f}s）必须在坏结局（{be_start:.1f}s）之后弹出，避免提前切走故事。")

    if total_cuts and video_cuts < total_cuts:
        warnings.append(f"当前有 {total_cuts - video_cuts}/{total_cuts} 镜仍为静图；全视频模型模式建议全部镜采用动态视频片段。")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "total_seconds": round(total_sec, 2),
            "be_count": be_count,
            "choice_start_seconds": round(choice_start, 2) if choice_start is not None else None,
            "choice_selected_seconds": round(choice_selected, 2) if choice_selected is not None else None,
            "choice_read_seconds": round(choice_read, 2) if choice_read is not None else None,
            "be_start_seconds": round(be_start, 2) if be_start is not None else None,
            "cta_start_seconds": round(cta_start, 2) if cta_start is not None else None,
            "rewrite_start_seconds": round(cta_start, 2) if cta_start is not None else None,
            "video_cut_ratio": video_ratio,
            "total_cuts": total_cuts,
            "avg_cut_seconds": avg_cut_seconds,
            "visual_cuts": visual_cuts,
            "avg_visual_cut_seconds": avg_visual_cut_seconds,
            "fake_cuts": fake_cuts,
            "silent_seconds": round(silent_seconds, 2),
            "silent_ratio": silent_ratio,
            "static_image_cuts": static_image_cuts,
            "max_static_image_seconds": round(max_static_image_seconds, 2),
            "duplicate_video_reuses": duplicate_video_reuses,
            "multi_hook_segments": multi_hook_segments,
        },
    }


def validate_double_be_sop(edit_segments, counts, fps, *, sop_mode=None) -> dict:
    """Validate timing, 3s zero-logo hook, product reveal pacing, and SOP progression."""
    if sop_mode in {"story_be_cta", "story_cta"}:
        return _validate_story_be_cta(edit_segments, counts, fps, linear=sop_mode == "story_cta")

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
                if cut.get("rewrite_box") or cut.get("cta_card") or "if_line" in head_cap.lower():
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
validate_story_video_sop = validate_double_be_sop

