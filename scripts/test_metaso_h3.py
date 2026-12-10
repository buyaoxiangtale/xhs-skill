import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import metaso_h3 as mh
import media_gen as mg


class MetasoH3Tests(unittest.TestCase):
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
                "audio": audio.name, "dialogue": "再见。", "clip_audio": False,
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


if __name__ == "__main__":
    unittest.main()
