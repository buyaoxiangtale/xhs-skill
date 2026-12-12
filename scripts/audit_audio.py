#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate B audio check: long silence, hard-cut tails, and shots that should be silent."""
from __future__ import annotations

import argparse
import array
import math
import wave


def _windows(path: str):
    with wave.open(path, "rb") as handle:
        rate = handle.getframerate()
        width = handle.getsampwidth()
        channels = handle.getnchannels()
        frames = handle.getnframes()
        raw = handle.readframes(frames)
    if rate <= 0 or width != 2 or channels < 1:
        raise ValueError(f"只接受 16-bit wav：{path}")
    if len(raw) != frames * 2 * channels:
        raise ValueError("采样数据不完整")
    samples = array.array("h", raw)
    frame_count = len(samples) // channels
    window = max(1, rate // 50)
    peaks = []
    for start in range(0, frame_count, window):
        peak = 0
        for index in range(start, min(frame_count, start + window)):
            for channel in range(channels):
                peak = max(peak, abs(int(samples[index * channels + channel])))
        peaks.append(peak)
    return rate, window, peaks, samples, frames


def audit_wav(path: str, *, expect_silent: bool = False, expect_speech: bool = False) -> list[str]:
    """Return human-readable problems. An empty list means the wav passed."""
    rate, window, peaks, _, _ = _windows(path)
    return _warnings(rate, window, peaks, expect_silent, expect_speech)


def _warnings(rate, window, peaks, expect_silent, expect_speech):
    issues = []
    if expect_silent and any(peak >= 400 for peak in peaks):
        issues.append("静音镜仍有音轨能量")
    if not expect_silent:
        run = 0
        for peak in peaks:
            run = run + 1 if peak < 400 else 0
            if run * window / rate > 0.5:
                issues.append("超过 0.5 秒异常静音")
                break
    if expect_speech and peaks:
        tail = peaks[-4:]
        if min(tail) > 2000:
            issues.append("台词尾部能量未回落就碰到硬切")
    return issues


def voice_profile(path: str) -> dict:
    """Estimate the audible window of a dry WAV, not phonemes or perceived loudness."""
    rate, window, peaks, samples, frames = _windows(path)
    active = [i for i, peak in enumerate(peaks) if peak >= 400]
    if not active:
        raise ValueError("配音没有可辨认的有声区间")
    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    return {
        "seconds": round(frames / rate, 4),
        "start": round(active[0] * window / rate, 4),
        "end": round(min(frames, (active[-1] + 1) * window) / rate, 4),
        "rms_dbfs": round(20 * math.log10(rms / 32768), 2),
        "full_scale": sum(sample in (-32768, 32767) for sample in samples),
        "warnings": _warnings(rate, window, peaks, expect_silent=False, expect_speech=True),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查成片或台词 wav 的静音、截断和误带音轨")
    parser.add_argument("--wav", required=True)
    parser.add_argument("--expect", choices=("speech", "silent", "bed"), default="speech")
    args = parser.parse_args(argv)
    issues = audit_wav(
        args.wav,
        expect_silent=args.expect == "silent",
        expect_speech=args.expect == "speech",
    )
    if issues:
        print("\n".join(issues))
        return 1
    print("音频检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
