import tempfile
import unittest
from pathlib import Path

from vn_editorial import read_editorial


class EditorialContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "作品理解稿.md").write_text("第一章电话；后文只有大纲。", "utf-8")
        self.scene = {"kind": "scene", "speaker": "师父 · 电话", "text": "规程是规程。",
                      "source": {"role": "quote", "locator": "L58", "visual": "听者沈青禾"}}
        self.config = {"editorial_brief": "作品理解稿.md", "images": [self.scene]}

    def test_offscreen_voice_and_archived_excerpt(self):
        brief, scenes = read_editorial(self.config, self.root)
        self.assertTrue(brief.is_file())
        self.assertEqual(scenes, [self.scene])

    def test_audio_needs_verbatim_transcript(self):
        (self.root / "line.wav").touch()
        self.scene["source"].update(audio="line.wav", voice_text="别热心。")
        with self.assertRaisesRegex(ValueError, "不一致"):
            read_editorial(self.config, self.root)

    def test_missing_brief_or_pure_images(self):
        self.config["images"] = [{"kind": "image"}]
        with self.assertRaisesRegex(ValueError, "叙事镜头"):
            read_editorial(self.config, self.root)
        (self.root / "作品理解稿.md").unlink()
        with self.assertRaisesRegex(ValueError, "不存在"):
            read_editorial(self.config, self.root)

    def test_illustrated_story_can_be_read_without_a_video_cue(self):
        self.config["images"] = [{"kind": "image", "source": {"locator": "第一章扔书", "visual": "书飞出窗"}}]
        brief, cues = read_editorial(self.config, self.root)
        self.assertTrue(brief.is_file())
        self.assertEqual(cues, [])
        with self.assertRaisesRegex(ValueError, "制作视频"):
            read_editorial(self.config, self.root, require_scenes=True)
