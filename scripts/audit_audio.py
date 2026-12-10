#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate B audio check: long silence, hard-cut tails, and shots that should be silent."""
from __future__ import annotations

import argparse
import array
import wave


def _windows(path: str):
    with wave.open(path, "rb") as handle:
        rate = handle.getframerate()
        width = handle.getsampwidth()
        channels = handle.getnchannels()
        raw = handle.readframes(handle.getnframes())
    if rate <= 0 or width != 2 or channels < 1:
        raise ValueError(f"只接受 16-bit wav：{path}")
    usable = raw[: len(raw) - (len(raw) % (2 * channels))]
    samples = array.array("h")
    samples.frombytes(usable)
    frame_count = len(samples) // channels
    window = max(1, rate // 50)
    peaks = []
    for start in range(0, frame_count, window):
        peak = 0
        for index in range(start, min(frame_count, start + window)):
            for channel in range(channels):
                peak = max(peak, abs(int(samples[index * channels + channel])))
        peaks.append(peak)
    return rate, window, peaks


def audit_wav(path: str, *, expect_silent: bool = False, expect_speech: bool = False) -> list[str]:
    """Return human-readable problems. An empty list means the wav passed."""
    rate, window, peaks = _windows(path)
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
