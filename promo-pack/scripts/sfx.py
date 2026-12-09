"""ffmpeg 定位 / 音效合成 / 音频拼接 / 视频编码 / 媒体探测。

不依赖 ffprobe（imageio-ffmpeg 只带 ffmpeg 不带 ffprobe），探测统一用
`ffmpeg -i` 解析 stderr。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

_FFMPEG: str | None = None


def find_ffmpeg() -> str:
    """PATH → imageio_ffmpeg → 报错并给安装指引。"""
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    exe = shutil.which("ffmpeg")
    if exe:
        _FFMPEG = exe
        return exe
    try:
        import imageio_ffmpeg
        _FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
        return _FFMPEG
    except Exception:  # noqa: BLE001
        raise RuntimeError(
            "找不到 ffmpeg：请安装后加入 PATH（winget install ffmpeg / "
            "brew install ffmpeg / apt install ffmpeg），"
            "或 pip install imageio-ffmpeg") from None


def run(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run([find_ffmpeg(), "-hide_banner", "-y", *args],
                          capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")


def run_checked(args: list[str], timeout: int = 300, what: str = "") -> subprocess.CompletedProcess:
    """关键步骤用：ffmpeg 失败立即抛错（带 stderr 尾巴），绝不静默吞掉。"""
    p = run(args, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg 失败（{what or 'unknown'}）rc={p.returncode}："
                           f"{(p.stderr or '')[-400:]}")
    return p


def audio_loudness(path: str | Path) -> tuple[bool, float]:
    """volumedetect 量平均响度。返回 (是否非静音, mean_volume dB)。"""
    p = run(["-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"mean_volume:\s*(-?\d+\.?\d*)\s*dB", p.stderr or "")
    if not m:
        return False, -120.0
    mean = float(m.group(1))
    return mean > -55.0, mean


# ---------------------------------------------------------------- 媒体探测

_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)")
_STREAM_RE = re.compile(r"Stream #\d+:\d+.*?: (Video|Audio): ([^,()]+)")


def probe(path: str) -> dict:
    """用 ffmpeg -i 解析时长/分辨率/编码/音轨。"""
    p = run(["-i", str(path)])
    info = {"duration": None, "video": None, "audio": None,
            "size": None, "raw_ok": p.returncode in (0, 1)}
    m = _DUR_RE.search(p.stderr)
    if m:
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    for vm in _STREAM_RE.finditer(p.stderr):
        kind, codec = vm.group(1), vm.group(2).strip()
        info["video" if kind == "Video" else "audio"] = codec
    vm = re.search(r"Stream #\d+:\d+.*?Video: .*?, (\d+x\d+)", p.stderr)
    if vm:
        info["size"] = vm.group(1)
    return info


def mix_under_voice(program: Path, music: Path, voices: list[str], dest: Path) -> float:
    """Keep even the quietest spoken cue intelligible against the music bed."""
    _, music_db = audio_loudness(music)
    levels = [audio_loudness(voice)[1] for voice in voices]
    gain = min(0.0, min(levels) - 16.0 - music_db) if levels else 0.0
    run_checked(["-i", str(program), "-i", str(music), "-filter_complex",
                 f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={gain:.2f}dB[b];"
                 "[0:a][b]amix=inputs=2:duration=first:normalize=0[a]",
                 "-map", "[a]", "-c:a", "pcm_s16le", str(dest)], what="人声与配乐混音")
    return gain


def audio_duration(path: str) -> float:
    return float(probe(path).get("duration") or 0.0)


# ---------------------------------------------------------------- 音效合成

def _sine(out: Path, freq: float, seconds: float, vol: float = 0.5,
          decay: bool = True) -> Path:
    filters = [f"volume={vol}"]
    if decay:
        filters.insert(0, f"afade=t=out:st=0:d={seconds}")
    args = ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
            "-af", ",".join(filters),
            "-ar", "48000", "-ac", "2", str(out)]
    run(args)
    return out


def sfx_heartbeat(out_dir: Path) -> Path:
    """心跳：两记低频脉冲（咚-咚）。"""
    out = out_dir / "sfx_heartbeat.wav"
    run(["-f", "lavfi", "-i", "sine=frequency=58:duration=0.22",
         "-f", "lavfi", "-i", "sine=frequency=52:duration=0.28",
         "-filter_complex",
         "[0:a]afade=t=out:st=0:d=0.22,volume=0.9[a0];"
         "[1:a]adelay=320|320,afade=t=out:st=0:d=0.28,volume=0.75[a1];"
         "[a0][a1]amix=inputs=2:duration=longest,apad=pad_dur=0.6[a]",
         "-map", "[a]", "-ar", "48000", "-ac", "2", str(out)])
    return out


def sfx_whoosh(out_dir: Path) -> Path:
    """轻 whoosh：白噪 + 高通 + 淡入淡出。"""
    out = out_dir / "sfx_whoosh.wav"
    run(["-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.7:amplitude=0.35",
         "-af", "highpass=f=900,afade=t=in:st=0:d=0.25,afade=t=out:st=0.35:d=0.35,"
                "volume=0.5",
         "-ar", "48000", "-ac", "2", str(out)])
    return out


def sfx_chime(out_dir: Path) -> Path:
    """风铃：三个高频正弦错落叠加。"""
    out = out_dir / "sfx_chime.wav"
    run(["-f", "lavfi", "-i", "sine=frequency=1568:duration=0.9",
         "-f", "lavfi", "-i", "sine=frequency=2093:duration=0.8",
         "-f", "lavfi", "-i", "sine=frequency=2637:duration=0.7",
         "-filter_complex",
         "[0:a]afade=t=out:st=0:d=0.9,volume=0.35[a0];"
         "[1:a]adelay=180|180,afade=t=out:st=0:d=0.8,volume=0.28[a1];"
         "[2:a]adelay=360|360,afade=t=out:st=0:d=0.7,volume=0.22[a2];"
         "[a0][a1][a2]amix=inputs=3:duration=longest,apad=pad_dur=0.8[a]",
         "-map", "[a]", "-ar", "48000", "-ac", "2", str(out)])
    return out


def sfx_drum(out_dir: Path) -> Path:
    """柔鼓收尾：低频快速衰减。"""
    return _sine(out_dir / "sfx_drum.wav", 72, 0.6, vol=0.55)


def sfx_rewind(out_dir: Path) -> Path:
    """磁带倒带音效：0.45s 频率上扫 + 轻噪点脉冲。"""
    out = out_dir / "sfx_rewind.wav"
    run_checked([
        "-f", "lavfi", "-i", "aevalsrc=0.32*sin(2*PI*(320+1800*t)*t)*exp(-3*t):s=48000:d=0.45",
        "-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.14:r=48000:d=0.45",
        "-filter_complex",
        "[1:a]bandpass=f=2400:w=1800,afade=t=in:st=0:d=0.05,afade=t=out:st=0.25:d=0.20[n];"
        "[0:a][n]amix=inputs=2:duration=shortest:normalize=0,afade=t=out:st=0.35:d=0.10[a]",
        "-map", "[a]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out),
    ], what="合成倒带音效")
    return out


def sfx_impact(out_dir: Path) -> Path:
    """坏结局盖章冲击音效：0.35s 重低音撞击 + 高频清脆点击。"""
    out = out_dir / "sfx_impact.wav"
    run_checked([
        "-f", "lavfi", "-i", "sine=frequency=54:duration=0.35",
        "-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.35:r=48000:d=0.08",
        "-filter_complex",
        "[0:a]volume=0.85,afade=t=out:st=0.04:d=0.31[b];"
        "[1:a]highpass=f=1200,afade=t=out:st=0.01:d=0.07[c];"
        "[b][c]amix=inputs=2:duration=longest:normalize=0[a]",
        "-map", "[a]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out),
    ], what="合成盖章冲击音效")
    return out


def sfx_typing(out_dir: Path, seconds: float = 1.4) -> Path:
    """实时改写键盘打字声：多段清脆机械按键节奏错落叠加。"""
    out = out_dir / "sfx_typing.wav"
    offsets_ms = [0, 110, 215, 340, 445, 560, 690, 795, 910, 1030, 1140, 1260]
    delays = [ms for ms in offsets_ms if ms / 1000.0 < seconds - 0.05] or [0]
    inputs: list[str] = []
    filters: list[str] = []
    labels: list[str] = []
    for i, ms in enumerate(delays):
        freq = 1950 + (i % 4) * 280
        inputs += ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration=0.045"]
        filters.append(f"[{i}:a]volume=0.42,afade=t=out:st=0.005:d=0.04,adelay={ms}|{ms}[k{i}]")
        labels.append(f"[k{i}]")
    fc = ";".join(filters) + ";" + "".join(labels) + f"amix=inputs={len(delays)}:duration=longest:normalize=0,apad=pad_dur=0.1[a]"
    run_checked([
        *inputs, "-filter_complex", fc, "-map", "[a]",
        "-t", f"{seconds:.2f}", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out),
    ], what="合成键盘打字音效")
    return out


def sfx_click(out_dir: Path) -> Path:
    """互动选项点击确认音效：0.18s 清脆高频微触 + 轻柔低频落地。"""
    out = out_dir / "sfx_click.wav"
    run_checked([
        "-f", "lavfi", "-i", "sine=frequency=1480:duration=0.055",
        "-f", "lavfi", "-i", "sine=frequency=210:duration=0.14",
        "-filter_complex",
        "[0:a]volume=0.58,afade=t=out:st=0.008:d=0.047[hi];"
        "[1:a]volume=0.38,adelay=16|16,afade=t=out:st=0.02:d=0.12[lo];"
        "[hi][lo]amix=inputs=2:duration=longest:normalize=0,apad=pad_dur=0.04[a]",
        "-map", "[a]", "-t", "0.18", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out),
    ], what="合成选项点击音效")
    return out


def silence(out: Path, seconds: float) -> Path:
    run(["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo",
         "-t", f"{seconds:.3f}", "-c:a", "pcm_s16le", str(out)])
    return out


def mix_concat(inputs: list[Path], out: Path, fades: bool = True) -> Path:
    """按顺序拼接音频段（统一 48k 立体声）。失败即抛。"""
    if not inputs:
        raise ValueError("mix_concat: 空列表")
    args: list[str] = []
    for p in inputs:
        args += ["-i", str(p)]
    n = len(inputs)
    fc = "".join(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}];"
                 for i in range(n))
    fc += "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]"
    run_checked([*args, "-filter_complex", fc, "-map", "[a]", "-c:a", "pcm_s16le",
                 str(out)], timeout=600, what="音轨拼接")
    return out


def make_bgm_loop(out_dir: Path, bar_seconds: float = 4.0) -> Path:
    """合成暖 pad 循环（16s = Am–F–C–G 四和弦）。

    纯正弦三层+低通+回声，自产音源零版权风险。音量很低，垫在配音下面。"""
    out = out_dir / "bgm_loop.wav"
    chords = [
        (220.00, 261.63, 329.63),   # Am
        (174.61, 220.00, 261.63),   # F
        (130.81, 164.81, 196.00),   # C（低八度）
        (196.00, 246.94, 293.66),   # G
    ]
    inputs: list[str] = []
    parts: list[str] = []
    labels: list[str] = []
    idx = 0
    # 注意：lavfi sine 默认振幅只有 1/8，音量系数要按这个校准（曾因系数太低整轨 -62dB 听不见）
    for ci, chord in enumerate(chords):
        delay = round(ci * bar_seconds * 1000)
        fade_out_st = bar_seconds - 0.7
        for freq in chord:
            # 基频 + 二次泛音（暖一点，不那么"电子琴"）
            for f, vol in ((freq, 0.55), (freq * 2, 0.16)):
                inputs += ["-f", "lavfi", "-i",
                           f"sine=frequency={f:.2f}:duration={bar_seconds:.3f}"]
                parts.append(
                    f"[{idx}:a]volume={vol},afade=t=in:st=0:d=0.7,"
                    f"afade=t=out:st={fade_out_st:.2f}:d=0.7,"
                    f"adelay={delay}|{delay}[n{idx}]")
                labels.append(f"[n{idx}]")
                idx += 1
    total = bar_seconds * len(chords)
    fc = (";".join(parts) + ";" + "".join(labels)
          + f"amix=inputs={idx}:duration=longest:normalize=0,"
            "lowpass=f=1500,volume=3.2,aecho=0.7:0.55:90:0.22,"
            f"afade=t=in:st=0:d=0.5,afade=t=out:st={total - 0.5:.2f}:d=0.5[a]")
    run_checked([*inputs, "-filter_complex", fc, "-map", "[a]",
                 "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out)],
                what="BGM 循环合成")
    return out


# ---------------------------------------------------------------- 视频编码

def encode_frames_pipe(frame_iter, w: int, h: int, fps: int, audio_path: Path,
                       out: Path, crf: int = 20, total_frames: int | None = None) -> Path:
    """把 RGB 帧迭代器通过管道喂给 ffmpeg 编码（免磁盘爆盘）。

    frame_iter: 产出 bytes（每帧 w*h*3 字节 RGB）或 PIL Image。
    """
    exe = find_ffmpeg()
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps), "-i", "pipe:0"]
    if audio_path and Path(audio_path).exists():
        cmd += ["-i", str(audio_path), "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if audio_path and Path(audio_path).exists():
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd += [str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    count = 0
    try:
        for fr in frame_iter:
            data = fr if isinstance(fr, (bytes, bytearray)) else fr.tobytes()
            proc.stdin.write(data)
            count += 1
            if total_frames and count % (fps * 5) == 0:
                print(f"    编码中 {count}/{total_frames} 帧", file=sys.stderr)
        proc.stdin.close()
        rc = proc.wait(timeout=180)
    except (BrokenPipeError, subprocess.TimeoutExpired):
        proc.kill()
        proc.wait()
        rc = 1
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    if rc != 0:
        err = (proc.stderr.read() or b"").decode("utf-8", "replace")[-1500:]
        raise RuntimeError(f"ffmpeg 编码失败（rc={rc}）：\n{err}")
    return out
