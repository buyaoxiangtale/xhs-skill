#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compile_storyboard as cs  # noqa: E402
import media_gen as mg  # noqa: E402


def _shot(index, size, seconds, subtitle="", lip=False):
    return {
        "id": f"V{index}",
        "stage": "story",
        "purpose": f"镜头{index}",
        "shot_size": size,
        "seconds": seconds,
        "video": f"assets/clip_{index:02d}.mp4",
        "speaker": "Evelyn" if subtitle else "",
        "subtitle": subtitle,
        "lip_sync": lip,
        "prompt_frame": "she waits",
        "prompt_video": "she speaks: {dialogue}" if subtitle else "she waits",
        "refs": ["assets/ref_face.png"],
        "prop_ids": ["folder"] if index == 1 else [],
    }


class CompileStoryboardTests(unittest.TestCase):
    def story(self, shots):
        return {
            "style_id": "kr_manhwa_luxury",
            "theme": "noir_cinema",
            "props": [{"id": "folder", "appearance": "cream acquisition folder"}],
            "shots": shots,
        }

    def test_compiles_one_subtitle_and_rejects_drift_rules(self):
        line = "好……这五年的情分，今天两清。"
        shots = [
            _shot(1, "medium", 4.0),
            _shot(2, "detail", 3.6),
            _shot(3, "three_quarter", 5.2, line, lip=True),
        ]
        edit, jobs = cs.compile_storyboard(self.story(shots), source=Path("storyboard.json"))
        self.assertEqual(edit["segments"][2]["shots"][0]["subtitle"], line)
        self.assertEqual(jobs["jobs"][2]["dialogue_sha256"], mg.dialogue_sha256(line))
        self.assertIn(line, jobs["jobs"][2]["video_prompt"])
        self.assertIn("cream acquisition folder", jobs["jobs"][0]["frame_prompt"])
        self.assertNotIn("folder", jobs["jobs"][1]["frame_prompt"])

        drifted = self.story(shots)
        drifted["shots"][2]["dialogue"] = "好……这五年的勤奋，今天两清。"
        with self.assertRaises(cs.StoryboardError):
            cs.compile_storyboard(drifted, source=Path("storyboard.json"))

        wrong_prompt = self.story([_shot(1, "medium", 4.0), _shot(2, "detail", 4.4, line)])
        wrong_prompt["shots"][1]["prompt_video"] = "she says 好……这五年的勤奋，今天两清。"
        with self.assertRaisesRegex(cs.StoryboardError, "prompt_video"):
            cs.compile_storyboard(wrong_prompt, source=Path("storyboard.json"))

        same_size = self.story([_shot(1, "medium", 4.0), _shot(2, "medium", 4.2)])
        with self.assertRaisesRegex(cs.StoryboardError, "景别"):
            cs.compile_storyboard(same_size, source=Path("storyboard.json"))

        too_many_faces = [
            _shot(i, size, 3.4 + i * 0.2, "就这一句台词。", lip=True)
            for i, size in enumerate(("medium", "detail", "ots"), 1)
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "正脸开口"):
            cs.compile_storyboard(self.story(too_many_faces), source=Path("storyboard.json"))

        flat = [_shot(i, size, 5.0) for i, size in enumerate(
            ("medium", "ots", "detail", "three_quarter", "wide", "close"), 1)]
        with self.assertRaisesRegex(cs.StoryboardError, "机械均分"):
            cs.compile_storyboard(self.story(flat), source=Path("storyboard.json"))

    def test_cli_writes_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = self.story([_shot(1, "medium", 4.0), _shot(2, "detail", 3.8)])
            source = root / "storyboard.json"
            source.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(cs.main(["--input", str(source)]), 0)
            self.assertTrue((root / "video-edit.json").is_file())
            saved = json.loads((root / "media_jobs.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["style_id"], "kr_manhwa_luxury")
            self.assertTrue((root / "blind_review_timeline.md").is_file())

    def test_blind_timeline_shows_only_what_the_viewer_reads(self):
        line = "好……这五年的情分，今天两清。"
        payload = self.story([
            _shot(1, "medium", 4.0),
            _shot(2, "detail", 5.2, line, lip=True),
        ])
        payload["shots"][0]["on_screen"] = "一位深色长发女人坐在桌边"
        payload["shots"][0]["purpose"] = "SECRET_PURPOSE_MARK"
        payload["shots"][0]["prompt_video"] = "SECRET_PROMPT_MARK she waits"
        payload["shots"][1]["cuts"] = [{
            "at": 0.0,
            "video": "assets/clip_02.mp4",
            "subtitle": line,
            "speaker": "Evelyn",
            "caption": "subtitle",
            "choice_overlay": {
                "prompt": "你要怎么做？",
                "options": ["签字", "打给 Adrian"],
                "selected": None,
            },
        }]
        text = cs.render_blind_timeline(payload)
        self.assertIn("一位深色长发女人坐在桌边", text)
        self.assertIn("打给 Adrian", text)
        self.assertIn(line, text)
        self.assertIn("本镜未写 on_screen", text)
        self.assertIn("突发设定拦截", text)
        self.assertIn("去说明书腔", text)
        self.assertNotIn("SECRET_PURPOSE_MARK", text)
        self.assertNotIn("SECRET_PROMPT_MARK", text)

    def test_speech_pace_rejects_dense_lines_and_lip_sync_dead_air(self):
        self.assertEqual(cs._spoken_char_count("好……这五年的情分，今天两清。"), 11)
        self.assertEqual(cs._spoken_char_count("他的商业死对头叫 Adrian。"), 11)

        dense = "这五年的情分今天终于两清了吧"
        self.assertEqual(cs._spoken_char_count(dense), 14)
        with self.assertRaisesRegex(cs.StoryboardError, "台词过密"):
            cs.compile_storyboard(self.story([_shot(1, "medium", 2.0, dense)]), source=Path("storyboard.json"))

        boundary = "这五年的情分今天终于两清了"
        self.assertEqual(cs._spoken_char_count(boundary), 13)
        cs.compile_storyboard(self.story([_shot(1, "medium", 2.0, boundary)]), source=Path("storyboard.json"))

        with self.assertRaisesRegex(cs.StoryboardError, "留白过长"):
            cs.compile_storyboard(
                self.story([
                    _shot(1, "medium", 4.0),
                    _shot(2, "close", 6.0, "签字。", lip=True),
                ]),
                source=Path("storyboard.json"),
            )

        voiced = self.story([
            _shot(1, "medium", 4.0),
            _shot(2, "detail", 7.5, "签字。"),
        ])
        cs.compile_storyboard(voiced, source=Path("storyboard.json"))

        paced = "好……这五年的情分，今天两清。"
        cs.compile_storyboard(
            self.story([
                _shot(1, "medium", 4.0),
                _shot(2, "close", 4.2, paced, lip=True),
            ]),
            source=Path("storyboard.json"),
        )

        choice = _shot(1, "medium", 2.0, dense)
        choice["stage"] = "choice"
        cs.compile_storyboard(self.story([choice]), source=Path("storyboard.json"))

        cta = _shot(1, "medium", 7.0, "好。", lip=True)
        cta["stage"] = "cta"
        cs.compile_storyboard(self.story([cta]), source=Path("storyboard.json"))

    def test_optional_fields_and_ref_checks(self):
        line = "好……这五年的情分，今天两清。"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            face = root / "assets" / "ref_face.png"
            face.parent.mkdir()
            face.write_bytes(b"png")
            (root / "assets" / "frame_05_end.png").write_bytes(b"end")
            first = _shot(1, "medium", 4.0)
            second = _shot(2, "detail", 5.2, line)
            second.update({
                "last_frame_from": "V1",
                "refs": ["assets/ref_face.png", "assets/clip_01_tail.png"],
                "complexity": "high",
                "frame_seed": 11,
                "video_seed": 22,
                "prompt_end_frame": "assets/frame_05_end.png",
            })
            _, jobs = cs.compile_storyboard(
                self.story([first, second]), source=root / "storyboard.json", check_refs=True,
            )
            job = jobs["jobs"][1]
            self.assertEqual(job["complexity"], "high")
            self.assertEqual(job["frame_seed"], 11)
            self.assertEqual(job["video_seed"], 22)
            self.assertEqual(job["end_frame"], "assets/frame_05_end.png")
            self.assertEqual(job["last_frame_from"], "V1")
            self.assertIn("assets/clip_01_tail.png", job["refs"])

            escaped = self.story([_shot(1, "medium", 4.0)])
            escaped["shots"][0]["refs"] = ["../secret.png"]
            with self.assertRaisesRegex(cs.StoryboardError, "相对路径"):
                cs.compile_storyboard(escaped, source=root / "storyboard.json")

            early = self.story([_shot(1, "medium", 4.0)])
            early["shots"][0]["last_frame_from"] = "V2"
            with self.assertRaisesRegex(cs.StoryboardError, "last_frame_from"):
                cs.compile_storyboard(early, source=root / "storyboard.json")

            missing = self.story([_shot(1, "medium", 4.0), _shot(2, "detail", 4.4)])
            missing["shots"][1]["refs"] = ["assets/missing.png"]
            with self.assertRaisesRegex(cs.StoryboardError, "参考图不存在"):
                cs.compile_storyboard(missing, source=root / "storyboard.json", check_refs=True)
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                cs.compile_storyboard(missing, source=root / "storyboard.json", hint_missing_refs=True)
            self.assertIn("assets/missing.png", buf.getvalue())
            self.assertNotIn("clip_01_tail", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
