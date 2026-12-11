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

import audit_audio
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

    def test_plus_and_flash_follow_the_voice(self):
        wav = _wav_bytes()
        seen = []

        def opener(request, timeout=0):
            seen.append(request)
            if request.get_header("Authorization"):
                return _Response(json.dumps({"output": {"audio": {"url": "https://audio.example/line.wav"}}}).encode())
            return _Response(wav)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {
                "cast": [
                    {"id": "Evelyn", "voice_id": "longanfengyue_v3.1", "model": tts.PLUS_MODEL},
                    {"id": "Adrian", "voice_id": "longcheng_v3.1", "model": tts.FLASH_MODEL},
                    {"id": "Nathan", "voice_id": "xunanchuan_v3.1"},
                ],
                "shots": [
                    {"id": "V1", "speaker": "Evelyn", "subtitle": "好。"},
                    {"id": "V2", "speaker": "Adrian", "subtitle": "没来。"},
                    {"id": "V3", "speaker": "Nathan", "subtitle": "签字。"},
                ],
            }
            written = tts.assign_lines(
                data, root, key="secret-key", rate=1.12, sample_rate=24000,
                model="", overwrite=True, opener=opener,
            )
            self.assertEqual(written, ["assets/voice_v01.wav", "assets/voice_v02.wav", "assets/voice_v03.wav"])
            models = [json.loads(request.data.decode("utf-8"))["model"] for request in seen[0::2]]
            self.assertEqual(models, [tts.PLUS_MODEL, tts.FLASH_MODEL, tts.PLUS_MODEL])
            self.assertEqual(len({row["voice_id"] for row in tts.voice_catalog().values()}), 85)
            voice_id, model, _row = tts.resolve_voice("aliyun_vd_female_mature_gentle")
            self.assertEqual(model, tts.PLUS_MODEL)
            self.assertIn("vd-ifline", voice_id)
            with self.assertRaisesRegex(tts.TtsError, "不能改用"):
                tts.resolve_voice("aliyun_vd_female_mature_gentle", tts.FLASH_MODEL)
            with self.assertRaisesRegex(tts.TtsError, "不在千问音色表"):
                tts.resolve_voice("longxiaoxia_v2", "")

            data = {
                "cast": [{"id": "Evelyn", "voice_id": "aliyun_vd_female_mature_gentle",
                          "instruction": "压着委屈说，不要播音腔。"}],
                "shots": [{"id": "V1", "speaker": "Evelyn", "subtitle": "好。"}],
            }
            seen.clear()
            tts.assign_lines(
                data, root, key="secret-key", rate=None, sample_rate=24000,
                model="", overwrite=True, opener=opener,
            )
            sent = json.loads(seen[0].data.decode("utf-8"))
            self.assertEqual(sent["model"], tts.PLUS_MODEL)
            self.assertEqual(sent["input"]["voice"], voice_id)
            self.assertEqual(sent["input"]["instruction"], "压着委屈说，不要播音腔。")
            self.assertEqual(sent["input"]["rate"], 1.0)

    def test_tighten_wav_removes_dead_air(self):
        import array
        rate = 8000
        silence = array.array("h", [0] * rate)
        tone = array.array("h", [1200, -1200] * (rate // 2))
        source = silence + tone + silence + tone + (array.array("h", [0] * rate))
        buffer = BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(source.tobytes())
        tightened = tts.tighten_wav(buffer.getvalue())
        with wave.open(BytesIO(tightened), "rb") as handle:
            self.assertLess(handle.getnframes() / handle.getframerate(), 2.6)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "line.wav"
            path.write_bytes(tightened)
            self.assertEqual(audit_audio.audit_wav(str(path), expect_speech=True), [])



    def test_unspecified_emotion_leaves_the_performance_open(self):
        self.assertEqual(tts.performance({"description": "清亮的嗓音"}), "清亮的嗓音。用中文自然口语表达。")
        self.assertEqual(tts.performance({}, "强忍着笑念完。"), "强忍着笑念完。")

    def test_gender_lock_per_shot_instruction_and_no_pitch(self):
        wav = _wav_bytes()
        seen = []

        def opener(request, timeout=0):
            seen.append(request)
            if request.full_url.endswith("/audio.wav"):
                return _Response(wav)
            return _Response(json.dumps({"output": {"audio": {"url": "https://cdn.example/audio.wav"}}}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Gender mismatch must fail fast
            bad = {
                "cast": [{"id": "Evelyn", "gender": "female", "voice_id": "aliyun_vd_male_young_cold_low"}],
                "shots": [{"id": "V1", "speaker": "Evelyn", "subtitle": "好。"}],
            }
            with self.assertRaisesRegex(tts.TtsError, "禁止跨性别错配"):
                tts.assign_lines(bad, root, key="secret-key", rate=None, sample_rate=24000, model="", overwrite=True, opener=opener)

            # 2) Per-shot instruction overrides cast instruction, no pitch sent, no model prefix leaked
            good = {
                "cast": [{"id": "Evelyn", "gender": "female", "voice_id": "aliyun_vd_female_mature_gentle", "instruction": "默认冷静。"}],
                "shots": [
                    {"id": "V1", "speaker": "Evelyn", "subtitle": "好。", "instruction": "压低声音，像在耳边悄悄说。"},
                    {"id": "V2", "speaker": "Evelyn", "subtitle": "行。"},
                ],
            }
            tts.assign_lines(good, root, key="secret-key", rate=None, sample_rate=24000, model="", overwrite=True, opener=opener)
            req1 = json.loads(seen[0].data.decode("utf-8"))["input"]
            req2 = json.loads(seen[2].data.decode("utf-8"))["input"]
            self.assertEqual(req1["instruction"], "压低声音，像在耳边悄悄说。")
            self.assertEqual(req2["instruction"], "默认冷静。")
            self.assertNotIn("pitch", req1)
            self.assertNotIn("Qwen-Audio", tts.performance(tts.voice_catalog()["aliyun_vd_female_mature_gentle"]))



    def test_shot_filter_and_inspect_report(self):
        wav = _wav_bytes()
        calls = []
        def opener(request, timeout=0):
            calls.append(request.full_url)
            if request.full_url.endswith("/audio.wav"):
                return _Response(wav)
            return _Response(json.dumps({"output": {"audio": {"url": "https://cdn.example/audio.wav"}}}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {
                "lang": "zh",
                "cast": [{"id": "Evelyn", "gender": "female", "voice_id": "aliyun_vd_female_mature_gentle"}],
                "shots": [
                    {"id": "V1", "speaker": "Evelyn", "subtitle": "Adrian 没来。"},
                    {"id": "V2", "speaker": "Evelyn", "subtitle": "好。"},
                ],
            }
            written = tts.assign_lines(
                data, root, key="secret-key", rate=None, sample_rate=24000,
                model="", overwrite=True, shot_ids={"V1"}, opener=opener,
            )
            self.assertEqual(written, ["assets/voice_v01.wav"])
            self.assertEqual(len(calls), 2)
            report = tts.inspect_lines(data, root, shot_ids={"V1"})
            self.assertEqual(len(report), 1)
            self.assertTrue(any("中英混读" in w for w in report[0]["warnings"]))



    def test_inspect_lines_warns_on_announcer_voice_and_missing_instruction(self):
        wav = _wav_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            (root / "assets" / "voice_v01.wav").write_bytes(wav)
            data = {
                "lang": "zh",
                "cast": [{"id": "Host", "gender": "female", "voice_id": "longanfengyue_v3.1"}],
                "shots": [{"id": "V1", "speaker": "Host", "subtitle": "签字。", "audio": "assets/voice_v01.wav"}],
            }
            report = tts.inspect_lines(data, root)
            self.assertEqual(len(report), 1)
            warnings = report[0]["warnings"]
            self.assertTrue(any("播报" in w for w in warnings), warnings)
            self.assertTrue(any("instruction" in w for w in warnings), warnings)


if __name__ == "__main__":
    unittest.main()
