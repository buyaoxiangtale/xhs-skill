import io
import json
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import promo_pack as pp
from video_edit import validate_double_be_sop


class EditorialRenderRegression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = Namespace(workdir=str(self.root), llm=False, profiles=["xhs_34"])
        self.pack = {"project": "电话", "platforms": ["xhs"], "images": [
            {"bg": "room", "sprites": [{"name": "徒弟", "path": "student.png"}],
             "speaker": "师父", "caption": "夜里别突然热心。"},
            {"bg": "room", "sprites": [{"name": "徒弟", "path": "student.png"}],
             "speaker": "徒弟", "caption": "我按规程走。", "climax": True}]}
        self.save()

    def save(self):
        (self.root / "pack.json").write_text(json.dumps(self.pack), "utf8")

    def test_dialogue_visible_and_card_belongs_to_speaker(self):
        with patch.object(pp, "compose_screen", return_value=Mock()) as render, \
                patch.object(pp, "make_card", return_value=Mock()) as card, \
                patch.object(pp, "make_preview"), patch.object(pp, "font_path", return_value="font"), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(pp.cmd_images(self.args), 0)
        self.assertEqual(render.call_args_list[0].args[1]["text"], "夜里别突然热心。")
        self.assertEqual(card.call_args.args[2:4], ("徒弟", "我按规程走。"))

    def test_cli_reads_relative_art_from_pack_directory(self):
        from PIL import Image

        project = self.root / "作品"
        project.mkdir()
        Image.new("RGB", (64, 64), "green").save(project / "art.png")
        (project / "pack.json").write_text(json.dumps({
            "project": "试排", "images": [{"path": "art.png"}]
        }), encoding="utf8")
        subprocess.run([sys.executable, "-X", "utf8", pp.__file__, "--workdir", project.name,
                        "images", "--profiles", "xhs_34"], cwd=self.root, check=True,
                       capture_output=True)
        manifest = next(project.glob("*/images_manifest.json"))
        rendered = json.loads(manifest.read_text("utf8"))["xhs_34"][0]
        with Image.open(rendered) as picture:
            self.assertEqual(picture.getpixel((540, 720)), (0, 128, 0))

    def test_template_stays_in_work_area_then_final_copy_delivers(self):
        with redirect_stdout(io.StringIO()):
            self.assertNotEqual(pp.cmd_copy(self.args), 0)
            target = pp.workdir_out(self.root, self.pack)
            self.assertFalse((target / "copy/xhs.md").exists())
            self.assertTrue((self.root / "文案草稿/xhs.md").is_file())
            self.pack["final_copy"] = {"xhs": {"title": "师父的电话", "body": "徒弟听到叮嘱，翻开排班表。"}}
            self.save()
            self.assertEqual(pp.cmd_copy(self.args), 0)
            self.assertIn("徒弟听到叮嘱", (target / "copy/xhs.md").read_text("utf8"))

    def test_editorial_climax_is_selected_and_plan_has_single_source(self):
        self.pack["story_digest"] = "version"
        shots = pp.plan_shots(self.pack)
        self.assertEqual([s["kind"] for s in shots], ["line", "climax", "outro"])
        shots[0]["speaker"] = "徒弟"
        self.assertNotEqual(shots, pp.plan_shots(self.pack))

    def test_video_copy_includes_late_headlines_but_keeps_edit_numbers_private(self):
        shots = [{"seconds": 1.47, "purpose": "工程编号 2365", "caption": "她等着电话。",
                  "cuts": [{"at": .25, "image": "2365.png", "headline": "凌晨 03:17"}]}]
        words = [text for _, text in pp.video_public_text(shots)]
        self.assertEqual(words, ["她等着电话。", "凌晨 03:17"])

    def test_episode_cover_before_video_uses_board_not_previous_post(self):
        from PIL import Image

        root = Path(pp.__file__).resolve().parents[2]
        source = (root / "examples/storyboard.choice.example.json").read_text("utf-8")
        board = json.loads(source)
        cover = board["episode"]["cover"]
        cover.pop("at")
        cover["path"] = "画面/赛道.png"
        art = self.root / cover["path"]
        art.parent.mkdir()
        Image.new("RGB", (120, 240), "green").save(art)
        (self.root / "post.json").write_text('{"editorial_brief":"old.md"}', "utf8")
        path = self.root / "storyboard.json"
        path.write_text(json.dumps(board), "utf8")
        subprocess.run([sys.executable, "-X", "utf8", root / "scripts/compile_storyboard.py",
                        "--input", path], check=True, capture_output=True)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(pp.cmd_cover(self.args), 0)
        home = self.root / "out/home"
        with Image.open(home / "covers/cover_1.png") as poster:
            self.assertEqual(poster.size, (1080, 1920))
            self.assertEqual(poster.getpixel((540, 420)), (0, 128, 0))
            self.assertGreater(poster.crop((50, 1100, 1000, 1500)).getextrema()[0][1], 230)
        with Image.open(home / "covers/home.jpg") as thumb:
            self.assertEqual(thumb.size, (300, 400))
        self.assertIn(board["episode"]["stakes"], (home / "blind_review_home.md").read_text("utf8"))
        # The final cut must have dialogue audio, even though the standalone poster needs none.
        for shot in board["shots"]:
            video = self.root / shot["video"]
            video.parent.mkdir(exist_ok=True)
            video.write_bytes(b"clip")
        with patch("sfx.probe", return_value={"video": "h264", "duration": 10}):
            with self.assertRaisesRegex(ValueError, "V1 缺少对白音轨"):
                pp.read_pack(self.root)
        board["episode"]["title"] = "这次能拿到冠军吗？"
        path.write_text(json.dumps(board), "utf8")
        with self.assertRaisesRegex(ValueError, "重新运行"):
            pp.cmd_cover(self.args)

    def test_linear_story_has_no_fake_choice_but_still_needs_a_late_invitation(self):
        segments = [{"stage": stage, "cuts": [{"at": 0, "video": stage + ".mp4"}]}
                    for stage in ("hook", "story", "cta")]

        def errors():
            return validate_double_be_sop(segments, [60, 90, 90], 30, sop_mode="story_cta")["errors"]

        self.assertTrue(errors())
        segments[-1]["cuts"][0]["cta_card"] = {"title": "还记得他吗？", "button": "去 if_line 看互动故事"}
        self.assertEqual(errors(), [])
        segments[0]["cuts"][0]["context_hook"] = "来 if_line"
        self.assertTrue(errors())

