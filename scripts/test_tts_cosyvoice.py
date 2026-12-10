#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import tempfile
import unittest
import wave
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import tts_cosyvoice as tts


def _wav_bytes() -> bytes:
    import array
    samples = array.array("h", [1200, -1200] * 400)
    buffer = BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(samples.tobytes())
    return buffer.getvalue()


class _Response:
    def __init__(self, payload: bytes):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TtsCosyVoiceTests(unittest.TestCase):
    def test_writes_wav_and_skips_silent_shots_without_leaking_the_key(self):
        wav = _wav_bytes()
        seen = []

        def opener(request, timeout=0):
            seen.append(request)
            if request.get_header("Authorization"):
                return _Response(json.dumps({"output": {"audio": {"url": "https://audio.example/line.wav"}}}).encode())
            return _Response(wav)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "storyboard.json"
            source.write_text(json.dumps({
                "cast": [
                    {"id": "Evelyn", "voice_id": "longxiaoxia_v2"},
                    {"id": "旁白", "voice_id": "<占位>"},
                ],
                "shots": [
                    {"id": "V1", "speaker": "Evelyn", "subtitle": "好。"},
                    {"id": "V5", "speaker": "", "subtitle": ""},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            data = json.loads(source.read_text(encoding="utf-8"))
            written = tts.assign_lines(
                data, root, key="secret-key", rate=1.12, sample_rate=24000,
                model="cosyvoice-v2", overwrite=True, opener=opener,
            )
            self.assertEqual(written, ["assets/voice_v01.wav"])
            self.assertEqual(data["shots"][0]["audio"], "assets/voice_v01.wav")
            self.assertNotIn("audio", data["shots"][1])
            with wave.open(str(root / "assets" / "voice_v01.wav"), "rb") as handle:
                self.assertEqual(handle.getsampwidth(), 2)
            self.assertEqual(seen[0].get_header("Authorization"), "Bearer secret-key")
            self.assertNotIn("language_hints", seen[0].data.decode("utf-8"))
            self.assertNotIn("secret-key", seen[1].full_url)
            self.assertIn("dashscope.aliyuncs.com", tts.endpoint({}))
            self.assertIn("workspace.cn-beijing", tts.endpoint({"DASHSCOPE_WORKSPACE_ID": "workspace"}))

            data["shots"][0]["speaker"] = "旁白"
            data["shots"][0]["subtitle"] = "旁白。"
            with self.assertRaisesRegex(tts.TtsError, "占位符"):
                tts.assign_lines(
                    data, root, key="secret-key", rate=1.12, sample_rate=24000,
                    model="cosyvoice-v2", overwrite=True, opener=opener,
                )

    def test_http_error_prints_service_message_without_the_key(self):
        def opener(request, timeout=0):
            body = json.dumps({
                "code": "InvalidParameter",
                "message": "voice rejected secret-key",
            }).encode("utf-8")
            raise HTTPError(request.full_url, 400, "Bad Request", Message(), BytesIO(body))

        with self.assertRaises(tts.TtsError) as caught:
            tts.synthesize("好。", "longxiaoxia_v2", key="secret-key", opener=opener)
        text = str(caught.exception)
        self.assertIn("InvalidParameter", text)
        self.assertIn("voice rejected", text)
        self.assertNotIn("secret-key", text)


if __name__ == "__main__":
    unittest.main()
