import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from PIL import Image

import metaso_h3 as mh
import media_gen as mg


class MetasoH3Tests(unittest.TestCase):
    def test_short_lip_sync_wav_is_padded_only_in_the_request(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            face = root / "face.png"
            face.write_bytes(b"face")
            audio = root / "short.wav"
            original_pcm = b"\x11\x22" * 8000
            with wave.open(str(audio), "wb") as target:
                target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                target.writeframes(original_pcm)
            original_wav = audio.read_bytes()
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps({"jobs": [{
                "shot_id": "V1", "style_id": "kr_manhwa_luxury", "video": "clip_01.mp4",
                "video_prompt": "图片1是人物，她抬眼。", "video_refs": [face.name],
                "audio": audio.name, "dialogue": "好。", "clip_audio": False,
                "lip_sync": True, "clip_seconds": 1.15,
            }]}), encoding="utf-8")
            cfg = {"video": {"provider": "metaso"}}
            with patch.object(mg, "_metaso_client") as client, patch.object(mg, "_record_generation"):
                mg.run_jobs(cfg, root / "private.json", [], jobs_path=jobs)
                request = client.return_value.generate.call_args.args[0]
            self.assertEqual(request["duration"], 4)
            self.assertIn("韩漫二维", request["content"][0]["text"])
            self.assertIn("『好。』", request["content"][0]["text"])
            self.assertNotIn("manhwa", request["content"][0]["text"])
            url = request["content"][-1]["audio_url"]["url"]
            with wave.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])), "rb") as uploaded:
                self.assertEqual(uploaded.getnframes() / uploaded.getframerate(), 2.1)
                self.assertEqual(uploaded.readframes(8000), original_pcm)
                self.assertEqual(uploaded.readframes(8800), b"\0\0" * 8800)
            self.assertEqual(audio.read_bytes(), original_wav)

    def test_voiceover_keeps_first_and_last_frames_with_review_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / "short.wav"
            with wave.open(str(audio), "wb") as target:
                target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                target.writeframes(b"\1\1" * 8000)
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps({"jobs": [{
                "shot_id": "V1", "style_id": "kr_manhwa_luxury", "video": "clip_01.mp4",
                "frame_prompt": "A pen hovers above the page.",
                "prompt_end_frame": "The pen rests to the right of the page.",
                "video_prompt": "笔尖划过纸面。", "dialogue": "签字。", "audio": audio.name,
                "lip_sync": False, "clip_audio": False,
            }]}), encoding="utf-8")
            cfg = {"video": {"provider": "metaso"}, "image": {"provider": "openai"}}
            private = root / "private.json"
            first, end = root / "frame_01.png", root / "frame_01_end.png"

            def save_image(*args, output, **kwargs):
                Image.new("RGB", (1024, 1536)).save(output)

            with patch.object(mg, "run_t2i", side_effect=save_image) as image, \
                 patch.object(mg, "run_edit", side_effect=save_image) as edit, \
                 patch.object(mg, "_metaso_client") as client, patch.object(mg, "_record_generation"):
                mg.run_jobs(cfg, private, [], jobs_path=jobs, through="first-frame")
                self.assertTrue(first.is_file())
                self.assertFalse(end.exists())
                edit.assert_not_called()
                mg.run_jobs(cfg, private, [], jobs_path=jobs, through="end-frame")
                self.assertTrue(end.is_file())
                self.assertEqual(edit.call_args.kwargs["refs"], [first])
                self.assertIn("from Image 1", edit.call_args.kwargs["prompt"])
                self.assertEqual(edit.call_args.kwargs["height"], 1536)
                client.assert_not_called()
                mg.run_jobs(cfg, private, [], jobs_path=jobs)
                image.assert_called_once()
                edit.assert_called_once()
                request = client.return_value.generate.call_args.args[0]
                self.assertEqual([item["role"] for item in request["content"][1:]], ["first_frame", "last_frame"])
                self.assertFalse(request["generate_audio"])
                self.assertNotIn("签字。", request["content"][0]["text"])
                mg.run_jobs(cfg, private, [], jobs_path=jobs, through="end-frame", overwrite=True)
                image.assert_called_once()
                self.assertEqual(edit.call_count, 2)

    def test_batch_requires_compiled_audio_before_creating_any_missing_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps({"jobs": [{
                "shot_id": "V1", "video": "clip_01.mp4", "dialogue": "签字。", "clip_audio": False,
            }]}), encoding="utf-8")
            with patch.object(mg, "run_t2i") as image, patch.object(mg, "run_video") as video:
                with self.assertRaisesRegex(mg.MediaGenError, "V1 缺少独立配音"):
                    mg.run_jobs({"video": {"provider": "metaso"}}, root / "private.json", [], jobs_path=jobs)
                image.assert_not_called()
                video.assert_not_called()

    def test_image_and_wav_use_reference_roles_and_preserve_seconds(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "frame.png"
            image.write_bytes(b"image input")
            audio = Path(folder) / "line.wav"
            with wave.open(str(audio), "wb") as source:
                source.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                source.writeframes(b"\0\0" * 34400)
            body, prompt = mh.build_request("桌旁近景。", image, audio, None,
                                            resolution="480p", seconds=4, ratio="9:16")
            self.assertEqual(body["duration"], 5)
            self.assertEqual(body["resolution"], "480p")
            self.assertTrue(body["context_ir_enabled"])
            self.assertIn("<Audio 1>", prompt)
            self.assertEqual([row["role"] for row in body["content"][1:]],
                             ["reference_image", "reference_audio"])
            self.assertTrue(body["content"][2]["audio_url"]["url"].startswith("data:audio/wav;base64,"))
            voiceover, direction = mh.build_request("只拍手和戒指。", image, audio, None,
                                                   resolution="480p", seconds=4, ratio="9:16", lip_sync=False)
            self.assertIn("音频1是画外音", direction)
            self.assertNotIn("口型逐字跟随", direction)
            self.assertEqual(voiceover["content"][2]["role"], "reference_audio")
            with self.assertRaisesRegex(mh.MetasoError, "首尾帧"):
                mh.build_request("桌旁近景。", image, audio, image, resolution="480p", seconds=4, ratio="9:16")

    def test_rerunning_a_saved_request_resumes_the_same_job(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "new_subfolder" / "result.mp4"
            body, _ = mh.build_request("雨夜。", None, None, None, resolution="480p", seconds=4, ratio="9:16")
            client = mh.MetasoH3("test-key")
            finished = {"task": {"status": "succeeded", "content": {"url": "https://cdn.example.test/video.mp4"}}}
            with patch.object(client, "request", side_effect=[{"task_id": "42"}, finished, finished]) as request:
                with patch.object(client, "_download") as download:
                    self.assertEqual(client.generate(body, output, timeout=0)["task_id"], "42")
                    self.assertEqual(client.generate(body, output, timeout=0)["task_id"], "42")
                    self.assertEqual(download.call_count, 2)
                self.assertEqual([call.args[0] for call in request.call_args_list], [
                    mh.GENERATE, f"{mh.QUERY}/42?return_result_prompt=true", f"{mh.QUERY}/42?return_result_prompt=true",
                ])

    def test_direct_video_references_and_audio_reach_the_metaso_request_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            face, scene = root / "face.png", root / "scene.jpg"
            face.write_bytes(b"face")
            scene.write_bytes(b"scene")
            audio = root / "line.wav"
            with wave.open(str(audio), "wb") as source:
                source.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                source.writeframes(b"\0\0" * 24000)
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps({"jobs": [{
                "shot_id": "V9", "style_id": "kr_manhwa_luxury", "video": "result.mp4",
                "video_prompt": "图片1是人物。图片2是场景。", "video_refs": [face.name, scene.name],
                "audio": audio.name, "dialogue": "再见。", "clip_audio": False, "lip_sync": True,
            }]}), encoding="utf-8")
            cfg = {"video": {"provider": "metaso"}}
            with patch.object(mg, "_metaso_client") as client, patch.object(mg, "run_edit") as edit, \
                 patch.object(mg, "run_t2i") as image, patch.object(mg, "_record_generation") as record:
                mg.run_jobs(cfg, root / "private.json", [], jobs_path=jobs)
                request = client.return_value.generate.call_args.args[0]
                content = request["content"]
                self.assertEqual([row["role"] for row in content[1:]],
                                 ["reference_image", "reference_image", "reference_audio"])
                self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;"))
                self.assertTrue(content[2]["image_url"]["url"].startswith("data:image/jpeg;"))
                self.assertIn("图片2是场景。", content[0]["text"])
                self.assertEqual(record.call_args.kwargs["refs"], [face, scene, audio])
                edit.assert_not_called()
                image.assert_not_called()

    def test_frames_and_visual_references_can_mix_up_to_nine_images(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "image.webp"
            image.write_bytes(b"image")
            args = {"resolution": "480p", "seconds": 4, "ratio": "9:16"}
            body, _ = mh.build_request("镜头。", image, None, image, reference_images=[image] * 7, **args)
            self.assertEqual([row["role"] for row in body["content"][1:]],
                             ["first_frame", *(["reference_image"] * 7), "last_frame"])
            with self.assertRaisesRegex(mh.MetasoError, "最多 9 张"):
                mh.build_request("镜头。", image, None, image, reference_images=[image] * 8, **args)



    def test_voice_over_is_not_cast_as_the_person_in_the_first_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            ref = Path(folder) / "runner.png"
            ref.write_bytes(b"ref")
            for body in ("图片1里的短跑选手仰头大笑。", "The runner throws her head back and laughs."):
                _, prompt = mh.build_request(
                    body, None, None, None, reference_images=[ref], resolution="480p",
                    seconds=2.5, ratio="9:16", lip_sync=False, speaker="Coach", dialogue="Go!",
                )
                self.assertIn(body, prompt)
                self.assertNotIn("Coach", prompt)
                self.assertNotIn("lips remain closed", prompt)
                self.assertNotIn("Go!", prompt)

    def test_h3_native_three_part_and_six_part_dialect_with_speaker_and_silent_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "first.png"
            last = root / "last.png"
            first.write_bytes(b"first")
            last.write_bytes(b"last")
            audio = root / "line.wav"
            with wave.open(str(audio), "wb") as source:
                source.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                source.writeframes(b"\0\0" * 24000)

            # 3-part dialect for first+last frame silent mode
            _b3, p3 = mh.build_request(
                "0-1.5s 笔尖触纸，1.5-3.0s 划完收笔。", first, None, last,
                resolution="480p", seconds=4, ratio="9:16", lip_sync=False,
                silent_on_screen=["Evelyn"],
            )
            self.assertIn("integrated_multimodal_description:", p3)
            self.assertIn("overall_soundscape:", p3)
            self.assertIn("non_diegetic_music: N/A", p3)
            self.assertIn("lips remain closed", p3)
            self.assertNotIn("subject_definitions:", p3)

            # 6-part dialect for full-reference audio lip-sync mode
            _b6, p6 = mh.build_request(
                "图片1参考男人，胸口以上近景。", first, audio, None,
                resolution="480p", seconds=4, ratio="9:16", lip_sync=True,
                dialogue="签字。", speaker="Adrian", silent_on_screen=["Evelyn"],
            )
            for section in (
                "subject_definitions:", "summary:", "retention_analysis:",
                "detailed_description:", "overall_soundscape:", "non_diegetic_music: N/A",
            ):
                self.assertIn(section, p6)
            self.assertIn("<Subject 1>（Adrian，S1）", p6)
            self.assertIn("<d>[Chinese] 签字。</d>", p6)
            self.assertIn("Evelyn", p6)
            self.assertIn("lips remain closed", p6)
            for direction in ("队友转身奔向球门。", "The teammate turns and sprints for the goal."):
                _, prompt = mh.build_request(
                    direction, first, audio, None, resolution="480p", seconds=4, ratio="9:16",
                    lip_sync=True, dialogue="Go!", speaker="Coach", silent_on_screen=["Runner"],
                )
                self.assertIn(direction, prompt)
                self.assertIn("Runner", prompt)
                self.assertIn("lips remain closed", prompt)
                self.assertNotIn("仅做眼神与微表情", prompt)
                self.assertNotIn("react only with eyes", prompt)


if __name__ == "__main__":
    unittest.main()
