import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from promo_pack import plan_shots
from video_edit import camera_frame, cut_frames, read_edit, timing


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

