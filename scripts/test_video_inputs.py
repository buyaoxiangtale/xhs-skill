"""Use real local media and mocked submission. No review may generate a frame or video."""
import contextlib
import html
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from PIL import Image

import media_gen as mg


class VideoInputsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {"video": {"provider": "metaso", "metaso": {"api_key": "must-never-appear"}}}
        self.path = self.root / "media_jobs.json"
        self.rows = [
            dict(shot_id="V1", style_id="jp_anime_cel", speaker="小青", dialogue="还差一步！",
                 video="clip_01.mp4", frame_prompt="她看向右边。", video_refs=["客人 甲.png"],
                 video_prompt="图片1是她，图片2只管服装。0–0.8s 闭嘴，0.8–1s 开口。<no-script>",
                 lip_sync=True, audio="a.wav", clip_audio=False, seconds=2.1, clip_seconds=2.1),
            dict(shot_id="V2", style_id="jp_anime_cel", speaker="小青", dialogue="看我的。",
                 video="clip_02.mp4", frame_prompt="手边放着电话。", end_frame="end.png",
                 video_prompt="手停在手机旁。", lip_sync=False, audio="b.wav", clip_audio=False, seconds=2.6),
        ]
        for file in ("frame_01.png", "frame_02.png", "end.png", "客人 甲.png"):
            Image.new("RGB", (200, 280), "red").save(self.root / file)
        self.wav("a.wav", 1100)
        self.wav("b.wav", 15000)
        self.save()

    def wav(self, name, level):
        with wave.open(str(self.root / name), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(b"\0\0" * 320 + level.to_bytes(2, "little") * 10240 + b"\0\0" * 800)

    def save(self):
        self.path.write_text(json.dumps({"jobs": self.rows}), encoding="utf-8")

    def run_jobs(self, through="review", **kwargs):
        return mg.run_jobs(self.cfg, self.root / "unread.json", [], jobs_path=self.path, through=through, **kwargs)

    def fill(self):
        result = self.run_jobs()
        for job in result["jobs"]:
            path = Path(job["record"])
            record = json.loads(path.read_text("utf-8"))
            record.update(提示词核对="复核动作", 图片核对="复核首帧", 声音核对="核对语气与时长", 结论="通过")
            path.write_text(json.dumps(record), encoding="utf-8")
        return result

    def test_offline_preview_matches_submitted_request_and_reuses_reviewed_images(self):
        (self.root / "clip_01.mp4").write_bytes(b"old")
        with patch.object(mg, "_metaso_client") as client, patch.object(mg, "run_edit") as edit, \
                patch.object(mg, "run_t2i") as draw, patch.object(mg, "_record_generation"):
            result = self.fill()
            self.assertEqual(len(result["issues"]), 2)
            report = Path(result["input_review"]).read_text("utf-8")
            first = result["jobs"][0]
            self.assertIn("0.80s 开口", str(first["warnings"]))
            self.assertIn("0.04s 起声", report)
            self.assertIn("2.1s", report)
            self.assertIn("字幕、标题或水印", report)
            self.assertNotIn("画面无字", report)
            self.assertIn("仅用于剪辑", report)
            self.assertIn("电平相差", report)
            self.assertIn("约裁掉", report)
            self.assertIn("&lt;no-script&gt;", report)
            self.assertNotIn("must-never-appear", report)
            self.assertNotIn("base64", report)
            self.assertNotIn(str(self.root), report)
            self.assertFalse(self.run_jobs("check-review")["issues"])
            client.assert_not_called()
            self.run_jobs("video", overwrite=True, require_input_review=True)
            requests = [call.args[0] for call in client.return_value.generate.call_args_list]
            self.assertEqual(len(requests), 2)
            for request in requests:
                self.assertIn(html.escape(request["content"][0]["text"]), report)
            self.assertEqual([v["role"] for v in requests[0]["content"][1:]],
                             ["reference_image", "reference_image", "reference_audio"])
            self.assertEqual([v["role"] for v in requests[1]["content"][1:]], ["first_frame", "last_frame"])
            draw.assert_not_called()
            edit.assert_not_called()

    def test_changed_last_shot_blocks_whole_batch_before_first_submission(self):
        original = self.fill()
        old = Path(original["jobs"][1]["record"])
        old_data = old.read_bytes()
        with patch.object(mg, "_metaso_client") as client:
            self.rows[-1]["video_prompt"] += "她松开手。"
            self.save()
            with self.assertRaisesRegex(ValueError, "V2"):
                self.run_jobs("video")
            self.rows[-1]["video_prompt"] = "手停在手机旁。"
            self.save()
            self.wav("b.wav", 11000)
            with self.assertRaisesRegex(ValueError, "V2"):
                self.run_jobs("video")
            self.wav("b.wav", 15000)
            Image.new("RGB", (200, 280), "blue").save(self.root / "end.png")
            with self.assertRaisesRegex(ValueError, "V2"):
                self.run_jobs("video")
            self.assertTrue(self.run_jobs("review")["issues"])
            self.assertEqual(old.read_bytes(), old_data)
            client.assert_not_called()

    def test_missing_inputs_cannot_trigger_generation_or_network(self):
        with patch.object(mg, "run_t2i") as draw, patch.object(mg, "_metaso_client") as client:
            with self.assertRaisesRegex(ValueError, "未审"):
                self.run_jobs("video", require_input_review=True)
            self.assertFalse((self.root / "ai_review").exists())
            (self.root / "frame_01.png").unlink()
            with self.assertRaisesRegex(ValueError, "缺少首帧"):
                self.run_jobs(overwrite=True)
            draw.assert_not_called()
            client.assert_not_called()

    def test_rejects_incomplete_rejected_and_stale_records(self):
        path = Path(self.fill()["jobs"][0]["record"])
        record = json.loads(path.read_text("utf-8"))
        for field, value, expected in [
            ("声音核对", "", "分别写明"), ("结论", "返工", "需返工"), ("版本", "other", "不符"),
        ]:
            with self.subTest(field=field):
                path.write_text(json.dumps({**record, field: value}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, expected):
                    self.run_jobs("check-review", shot_id="V1")
        with self.assertRaisesRegex(ValueError, "未审"):
            self.run_jobs("check-review", shot_id="V1", resolution="1080p")

    def test_native_audio_cannot_be_both_speaking_and_silent(self):
        self.rows[0]["silent_on_screen"] = ["小青"]
        self.save()
        self.fill()
        with self.assertRaisesRegex(ValueError, "开口和闭嘴"):
            self.run_jobs("check-review")

    def test_uncompiled_prompt_and_changed_acting_direction_cannot_use_old_review(self):
        import compile_storyboard as cs

        source = self.root / "storyboard.json"
        shot = dict(id="V1", video="clip_01.mp4", shot_size="close", stage="story", purpose="让他停下",
                    subtitle="等我。", speaker="林青", lip_sync=True, audio="a.wav", instruction="轻声叫他。",
                    on_screen="她抬头。", prompt_frame="眼睛清楚。", prompt_video="图片1是林青。她抬头。")
        board = dict(style_id="jp_anime_cel", provider="metaso", shots=[shot])
        source.write_text(json.dumps(board), encoding="utf-8")
        _, jobs = cs.compile_storyboard(board, source=source)
        self.path.write_text(json.dumps(jobs), encoding="utf-8")
        self.fill()
        self.run_jobs("check-review")
        shot["instruction"] = "忍着哭腔。"
        source.write_text(json.dumps(board), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "未审"):
            self.run_jobs("check-review")
        shot["prompt_video"] += "她转身。"
        source.write_text(json.dumps(board), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重新编译"):
            self.run_jobs()

    def test_missing_generated_end_frame_or_previous_tail_cannot_start_paid_work(self):
        self.rows[1].pop("end_frame")
        self.rows[1]["prompt_end_frame"] = "笔落在纸上。"
        self.save()
        with patch.object(mg, "_edit_end_frame") as edit, patch.object(mg, "extract_frame") as extract:
            with self.assertRaisesRegex(ValueError, "尾帧缺失"):
                self.run_jobs(shot_id="V2", overwrite=True)
            self.rows[1]["last_frame_from"] = "V1"
            self.save()
            with self.assertRaisesRegex(ValueError, "前镜尾帧"):
                self.run_jobs(shot_id="V2")
            edit.assert_not_called()
            extract.assert_not_called()

    def test_review_validates_local_paths_and_actual_wav(self):
        for field, value in (("audio", "../secret.wav"), ("frame", "../face.png")):
            self.rows[0][field] = value
            self.save()
            with self.assertRaisesRegex(ValueError, "作品目录"):
                self.run_jobs()
            self.rows[0].pop(field)
            self.rows[0]["audio"] = "a.wav"
        self.save()
        self.wav("a.wav", 0)
        with self.assertRaisesRegex(ValueError, "有声区间"):
            self.run_jobs()

    def test_comfyui_dry_run_without_transport(self):
        self.cfg = {"video": {"provider": "comfyui", "t2v": {"audio_node": "42", "last_frame_node": "3"}}}
        self.rows[0].pop("video_refs")
        self.save()
        with patch.object(mg, "build_transport") as transport:
            report = Path(self.run_jobs()["input_review"]).read_text("utf-8")
            self.assertIn("模型驱动音频", report)
            self.assertIn("comfyui", report)
            transport.assert_not_called()

    def test_cli_does_not_require_keys_and_check_only_never_creates_files(self):
        args = ["run-jobs", "--provider", "metaso", "--jobs", str(self.path), "--through"]
        with patch.object(mg, "default_private_config_path", return_value=self.root / "absent"), \
                patch.object(mg, "REPO_ROOT", self.root), patch.dict("os.environ", {"XHS_MEDIA_CONFIG": ""}), \
                patch.object(mg, "load_private_config", side_effect=AssertionError("read config")), \
                contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mg.main([*args, "check-review"]), 2)
            self.assertFalse((self.root / "ai_review").exists())
            self.assertEqual(mg.main([*args, "review"]), 0)
