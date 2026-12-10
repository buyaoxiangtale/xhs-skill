#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import array
import tempfile
import unittest
import wave
from pathlib import Path

import audit_audio


def _wav(path: Path, chunks: list[tuple[float, int]], rate: int = 8000) -> None:
    samples = array.array("h")
    for seconds, level in chunks:
        samples.extend([level] * int(rate * seconds))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())


class AuditAudioTests(unittest.TestCase):
    def test_silence_hard_cut_and_silent_shot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gap = root / "gap.wav"
            _wav(gap, [(0.2, 8000), (0.7, 0), (0.2, 8000)])
            self.assertIn("异常静音", " ".join(audit_audio.audit_wav(str(gap), expect_speech=True)))

            clipped = root / "clipped.wav"
            _wav(clipped, [(0.4, 8000)])
            self.assertIn("硬切", " ".join(audit_audio.audit_wav(str(clipped), expect_speech=True)))

            spoken = root / "spoken.wav"
            _wav(spoken, [(0.35, 8000), (0.2, 0)])
            self.assertEqual(audit_audio.audit_wav(str(spoken), expect_speech=True), [])

            quiet = root / "quiet.wav"
            _wav(quiet, [(0.4, 0)])
            self.assertEqual(audit_audio.audit_wav(str(quiet), expect_silent=True), [])
            self.assertIn("音轨", " ".join(audit_audio.audit_wav(str(spoken), expect_silent=True)))
            self.assertEqual(audit_audio.main(["--wav", str(quiet), "--expect", "silent"]), 0)
            self.assertEqual(audit_audio.main(["--wav", str(gap), "--expect", "speech"]), 1)


if __name__ == "__main__":
    unittest.main()
