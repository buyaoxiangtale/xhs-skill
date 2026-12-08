import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from promo_pack import plan_shots
import sfx
from video_edit import camera_frame, cut_frames, read_edit, timing, validate_double_be_sop


class VideoEditTests(unittest.TestCase):
    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.dir = Path(project.name)
        self.image = self.dir / "clue.png"
        Image.new("RGB", (40, 80), "blue").save(self.image)
        self.edit = self.dir / "video-edit.json"
        self.data = {"segments": [
            {"purpose": "先看证物", "seconds": 1, "shots": [{"image": "clue.png"}]},
            {"purpose": "话音持续，镜头转向证物", "scene": 1, "seconds": 3,
             "shots": [{}, {"at": .6, "image": "clue.png"}]},
        ]}
        self.pack = {"story_digest": "from post", "images": [
            {"bg": "witness.png", "caption": "我见过这封信。", "speaker": "角色"}], "audio": []}

    def prepare(self):
        self.edit.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
        return {**self.pack, **read_edit(self.edit, self.pack)}

    def test_subtitle_crosses_cuts_without_forced_outro(self):
        plan = plan_shots(self.prepare())
        self.assertEqual([s["scene"] for s in plan], [None, 1])
        self.assertEqual(plan[1]["caption"], "我见过这封信。")
        self.assertEqual(timing(plan, 30, 60), [30, 90])
        self.assertEqual([(a,b) for _,a,b in cut_frames(plan[1], 90)], [(0,54),(54,90)])

    def test_revision_hash_tracks_replacement_art(self):
        before = self.prepare()["story_digest"]
        Image.new("RGB", (40,80), "red").save(self.image)
        self.assertNotEqual(before, self.prepare()["story_digest"])

    def test_dialogue_cannot_hide_subtitle_or_duplicate_cut(self):
        self.data["segments"][1]["shots"][1]["caption"] = "none"
        with self.assertRaisesRegex(ValueError, "完整显示字幕"):
            self.prepare()
        self.data["segments"][1]["shots"][1] = {"at": 0, "image": "clue.png"}
        with self.assertRaisesRegex(ValueError, "严格递增"):
            self.prepare()

    def test_camera_can_follow_action_or_stay_on_clue(self):
        photo = Image.new("RGB", (40, 80), "#ee0022")
        photo.paste("#0033ff", (20, 0, 40, 80))
        self.assertEqual(camera_frame(photo, [.5,.5,1], [.5,.5,1], .5).tobytes(), photo.tobytes())
        near = camera_frame(photo, [.1,.5,2], [.9,.5,2], 1)
        self.assertEqual(near.size, photo.size)
        self.assertEqual(near.getpixel((20,40)), (0,51,255))

    def test_double_be_sop_validation_and_sfx(self):
        sop_data = {
            "sop_mode": "double_be_rewrite",
            "lang": "zh",
            "comment_seed": "如果是你，你会怎么写结局？",
            "segments": [
                {"stage": "hook", "purpose": "开场危机", "seconds": 8.0,
                 "shots": [{"at": 0, "image": "clue.png", "headline": "POV：凌晨急诊室死局", "caption": "none"}]},
                {"stage": "be1", "purpose": "BE1憋屈", "seconds": 8.0,
                 "shots": [{"at": 0, "image": "clue.png", "transition": "flash_white",
                            "stamp": {"badge": "BAD END 01", "title": "结局一：草率顶罪"}, "caption": "none"}]},
                {"stage": "be2", "purpose": "BE2意难平", "seconds": 10.0,
                 "shots": [{"at": 0, "image": "clue.png", "transition": "rewind", "rewind_label": "不服，重来！",
                            "stamp": {"badge": "BAD END 02", "title": "结局二：挚友替罪"}, "caption": "none"}]},
                {"stage": "rewrite", "purpose": "26s后实时改写", "seconds": 10.0,
                 "shots": [{"at": 0, "image": "clue.png", "transition": "flash_white",
                            "rewrite_box": {"brand": "if_line · 实时改写", "prompt": "直接按响院长室免提！"}, "caption": "none"}]},
                {"stage": "cta", "purpose": "留白导流", "seconds": 6.0,
                 "shots": [{"at": 0, "image": "clue.png", "headline": "来写你的结局", "caption": "none"}]},
            ],
        }
        self.edit.write_text(json.dumps(sop_data, ensure_ascii=False), "utf-8")
        parsed = read_edit(self.edit, self.pack)
        self.assertEqual(parsed["sop_mode"], "double_be_rewrite")
        counts = timing(parsed["edit_segments"], 30, 60)
        report = validate_double_be_sop(parsed["edit_segments"], counts, 30)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["metrics"]["total_seconds"], 42.0)
        self.assertEqual(report["metrics"]["rewrite_start_seconds"], 26.0)
        self.assertEqual(report["metrics"]["be_count"], 2)

        # Single-BE (be_rewrite) fast 30s flow: 1 BE + rewrite at 17s should pass with zero warnings.
        single_be = {
            "sop_mode": "be_rewrite",
            "lang": "zh",
            "segments": [
                {"stage": "hook", "purpose": "开场危机", "seconds": 8.0,
                 "shots": [{"at": 0, "image": "clue.png", "headline": "凌晨死局", "caption": "none"}]},
                {"stage": "be", "purpose": "单坏结局翻车", "seconds": 9.0,
                 "shots": [{"at": 0, "image": "clue.png", "transition": "flash_white",
                            "stamp": {"badge": "BAD END", "title": "结局：草率灭口"}, "caption": "none"}]},
                {"stage": "rewrite", "purpose": "去平台写好结局", "seconds": 8.0,
                 "shots": [{"at": 0, "image": "clue.png", "rewrite_box": {"prompt": "来写你的好结局！"}, "caption": "none"}]},
                {"stage": "cta", "purpose": "留白导流", "seconds": 5.0,
                 "shots": [{"at": 0, "image": "clue.png", "headline": "你会怎么选", "caption": "none"}]},
            ],
        }
        self.edit.write_text(json.dumps(single_be, ensure_ascii=False), "utf-8")
        s_parsed = read_edit(self.edit, self.pack)
        s_counts = timing(s_parsed["edit_segments"], 30, 60)
        s_report = validate_double_be_sop(s_parsed["edit_segments"], s_counts, 30)
        self.assertTrue(s_report["ok"], s_report["errors"])
        self.assertEqual(s_report["warnings"], [])
        self.assertEqual(s_report["metrics"]["be_count"], 1)

        # Violation: product reveal too early (<20s) + brand in first 3s
        bad = json.loads(json.dumps(sop_data))
        bad["segments"][0]["shots"][0]["headline"] = "if_line 功能介绍"
        bad["segments"][3]["seconds"] = 4.0
        bad["segments"][1]["seconds"] = 4.0
        bad["segments"][2]["seconds"] = 4.0
        self.edit.write_text(json.dumps(bad, ensure_ascii=False), "utf-8")
        bad_parsed = read_edit(self.edit, self.pack)
        bad_counts = timing(bad_parsed["edit_segments"], 30, 60)
        bad_report = validate_double_be_sop(bad_parsed["edit_segments"], bad_counts, 30)
        self.assertFalse(bad_report["ok"])
        self.assertGreaterEqual(len(bad_report["errors"]), 2)

        try:
            sfx.find_ffmpeg()
        except RuntimeError:
            return
        for fn in (sfx.sfx_rewind, sfx.sfx_impact, sfx.sfx_typing):
            wav = fn(self.dir)
            self.assertTrue(wav.is_file())
            self.assertGreater(sfx.audio_duration(str(wav)), 0.2)

