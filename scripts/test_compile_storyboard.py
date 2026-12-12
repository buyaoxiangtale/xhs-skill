#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import array
import contextlib
import io
import json
import sys
import tempfile
import unittest
import wave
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
        "prompt_video": "she waits",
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
        self.assertNotIn(line, jobs["jobs"][2]["video_prompt"])
        self.assertFalse(edit["segments"][0]["shots"][0]["clip_audio"])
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
            _shot(i, size, 3.4 + (i % 2) * 0.2, "就这一句台词。", lip=True)
            for i, size in enumerate(("medium", "close", "ots", "medium", "close"), 1)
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
            self.assertIn("只看画面", (root / "direction_review.md").read_text(encoding="utf-8"))

    def test_video_refs_survive_compilation_without_triggering_a_frame_edit(self):
        shot = _shot(1, "medium", 4.0)
        shot.pop("prompt_frame")
        shot.pop("refs")
        shot["video_refs"] = ["assets/ref_face.png", "assets/bg.webp"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "storyboard.json"
            with self.assertRaisesRegex(cs.StoryboardError, "参考图不存在"):
                cs.compile_storyboard(self.story([shot]), source=source, check_refs=True)
            (root / "assets").mkdir()
            for rel in shot["video_refs"]:
                (root / rel).touch()
            _, jobs = cs.compile_storyboard(self.story([shot]), source=source, check_refs=True)
            job = jobs["jobs"][0]
            self.assertEqual(job["video_refs"], shot["video_refs"])
            self.assertEqual(job["frame_prompt"], "")
            self.assertIn("cream acquisition folder", job["video_prompt"])

    def test_metaso_checks_image_numbers_and_localizes_prop_lock(self):
        shot = _shot(1, "detail", 2.5)
        shot.update(
            video_refs=["assets/ref_face.png"],
            prompt_end_frame="The pen tip rests at the end of the signature.",
            prompt_video="图片1锁定起手构图，图片2参考人物，图片3锁定签完的位置。",
        )
        story = self.story([shot])
        story["provider"] = "metaso"
        story["props"][0]["appearance_zh"] = "米白色文件夹，封面无可读文字"
        _, jobs = cs.compile_storyboard(story, source=Path("storyboard.json"))
        job = jobs["jobs"][0]
        self.assertEqual(job["image_roles"], [
            {"number": 1, "role": "first_frame", "path": "assets/frame_01.png"},
            {"number": 2, "role": "reference_image", "path": "assets/ref_face.png"},
            {"number": 3, "role": "last_frame", "path": "assets/frame_01_end.png"},
        ])
        self.assertIn("保持道具一致：米白色", job["video_prompt"])
        self.assertNotIn("Keep these props", job["video_prompt"])
        self.assertEqual(job["prompt_end_frame"], shot["prompt_end_frame"])
        self.assertIn("cream acquisition folder", job["frame_prompt"])
        shot["prompt_video"] = "抬起她的手。图片4用来参考。"
        with self.assertRaisesRegex(cs.StoryboardError, "不存在的 图片4.*图片2=assets/ref_face.png"):
            cs.compile_storyboard(story, source=Path("storyboard.json"))

    def test_static_prompt_and_metaso_continuity_conflicts_fail_early(self):
        shots = [_shot(1, "medium", 2.5), _shot(2, "close", 2.5, "答应我。", lip=True)]
        story = self.story(shots)
        story["provider"] = "metaso"
        shots[0]["prompt_frame"] = "She grips a pen and then signs."
        with self.assertRaisesRegex(cs.StoryboardError, "prompt_frame.*and then"):
            cs.compile_storyboard(story, source=Path("storyboard.json"))
        shots[0]["prompt_frame"] = "Her pen hovers above the paper, mouth closed."
        shots[1]["last_frame_from"] = "V1"
        with self.assertRaisesRegex(cs.StoryboardError, "口型参考.*last_frame_from"):
            cs.compile_storyboard(story, source=Path("storyboard.json"))
        shots[1].pop("last_frame_from")
        shots[1].pop("prompt_frame")
        shots[1]["video_refs"] = ["assets/ref_face.png"]
        shots[1]["prompt_end_frame"] = "She looks down at the paper."
        with self.assertRaisesRegex(cs.StoryboardError, "prompt_end_frame 需要"):
            cs.compile_storyboard(story, source=Path("storyboard.json"))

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

    def test_first_blind_packet_stops_before_the_choice_is_revealed(self):
        story = self.story([_shot(1, "medium", 2.0), _shot(2, "close", 3.0), _shot(3, "detail", 1.8)])
        setup, decision, ending = story["shots"]
        setup["on_screen"] = "纸上有一处未签名。"
        decision["on_screen"] = "她选中第一项，按下了手印。"
        ending["on_screen"] = "交易已生效。"
        options = {"prompt": "怎么做？", "options": ["签约", "带走原件"]}
        segments = [
            {"seconds": 2.0, "shots": [{}]},
            {"seconds": 3.0, "shots": [
                {"at": 0, "subtitle": "再看一眼。"},
                {"at": 0.2, "choice_overlay": options},
                {"at": 0.8, "choice_overlay": {**options, "selected": 0, "badge": "误选"}},
            ]},
            {"seconds": 1.8, "shots": [{}]},
        ]
        preview = cs.render_blind_choice(story, segments)
        for visible in ("未签名", "再看一眼", "2.6s", "签约", "带走原件"):
            self.assertIn(visible, preview)
        for spoiler in ("按下了手印", "误选", "交易已生效"):
            self.assertNotIn(spoiler, preview)
        segments[1]["shots"] = [{}]
        self.assertNotIn("交易已生效", cs.render_blind_choice(story, segments))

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
            _shot(2, "detail", 5.9, "签字。"),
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

        cta = _shot(1, "medium", 5.9, "好。", lip=True)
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

    def test_audio_time_scene_lock_and_edit_events(self):
        with self.assertRaisesRegex(cs.StoryboardError, "0.4"):
            cs.compile_storyboard(self.story([_shot(1, "medium", 0.3)]), source=Path("storyboard.json"))
        cs.compile_storyboard(self.story([_shot(1, "medium", 0.4)]), source=Path("storyboard.json"))
        with self.assertRaisesRegex(cs.StoryboardError, "6"):
            cs.compile_storyboard(self.story([_shot(1, "medium", 6.1)]), source=Path("storyboard.json"))

        spoken = _shot(1, "medium", 3.0, "签字。")
        spoken["prompt_video"] = "She does not speak."
        with self.assertRaisesRegex(cs.StoryboardError, "prompt_video"):
            cs.compile_storyboard(self.story([spoken]), source=Path("storyboard.json"))
        spoken["clip_audio"] = True
        spoken["prompt_video"] = "She says the line: 签字。"
        cs.compile_storyboard(self.story([spoken]), source=Path("storyboard.json"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "assets"
            folder.mkdir()
            rate = 8000
            tone = array.array("h", [8000 if index % 8 < 4 else -8000 for index in range(int(rate * 0.8))])
            silence = array.array("h", [0] * int(rate * 0.3))
            with wave.open(str(folder / "line.wav"), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(rate)
                handle.writeframes((silence + tone + silence).tobytes())
            voiced = _shot(1, "medium", 5.0, "签字。")
            voiced["audio"] = "assets/line.wav"
            edit, _jobs = cs.compile_storyboard(self.story([voiced]), source=root / "storyboard.json")
            self.assertEqual(edit["segments"][0]["seconds"], 1.25)
            self.assertEqual(edit["segments"][0]["audio"], "assets/line.wav")
            self.assertEqual(edit["segments"][0]["voice_text"], voiced["subtitle"])
            voiced["lip_sync"] = False
            voiced["speed"] = 1.25
            vo_edit, _jobs = cs.compile_storyboard(self.story([voiced]), source=root / "storyboard.json")
            self.assertEqual(vo_edit["segments"][0]["shots"][0]["speed"], 1.25)

            lead = array.array("h", [0] * int(rate * 0.25))
            with wave.open(str(folder / "lead.wav"), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(rate)
                handle.writeframes((lead + tone + silence).tobytes())
            led = _shot(1, "medium", 5.0, "签字。")
            led["audio"] = "assets/lead.wav"
            edit, _jobs = cs.compile_storyboard(self.story([led]), source=root / "storyboard.json")
            self.assertGreaterEqual(edit["segments"][0]["seconds"], 0.25 + 0.8 + 0.15)

        gown = _shot(1, "medium", 2.0)
        gown["scene_block"] = "night"
        gown["refs"] = ["assets/ref_evelyn_outfit_gown.png"]
        coat = _shot(2, "detail", 2.0)
        coat["scene_block"] = "night"
        coat["refs"] = ["assets/ref_evelyn_outfit_coat.png"]
        with self.assertRaisesRegex(cs.StoryboardError, "只能有一套服装"):
            cs.compile_storyboard(self.story([gown, coat]), source=Path("storyboard.json"))
        coat["scene_block"] = "later"
        with self.assertRaisesRegex(cs.StoryboardError, "时间过渡"):
            cs.compile_storyboard(self.story([gown, coat]), source=Path("storyboard.json"))
        coat["context_hook"] = "同一夜，楼外"
        with self.assertRaisesRegex(cs.StoryboardError, "时间过渡"):
            cs.compile_storyboard(self.story([gown, coat]), source=Path("storyboard.json"))
        coat["context_hook"] = "次日，楼外"
        cs.compile_storyboard(self.story([gown, coat]), source=Path("storyboard.json"))

        choice = _shot(1, "medium", 4.0)
        choice["stage"] = "choice"
        choice["camera"] = "punch_in"
        choice["speed"] = 1.3
        choice["music_drop"] = "on_choice_select"
        choice["cuts"] = [
            {
                "at": 0.0, "video": "assets/clip_01.mp4", "start": 0.0, "caption": "none",
                "choice_overlay": {"prompt": "怎么选？", "options": ["签字", "掀桌"], "selected": None},
            },
            {
                "at": 0.5, "video": "assets/clip_01.mp4", "start": 9.9, "caption": "none",
                "choice_overlay": {"prompt": "怎么选？", "options": ["签字", "掀桌"], "selected": 0},
            },
        ]
        choice["effects"] = [{"path": "assets/sfx_click.wav", "event": "on_choice_select", "gain": 0.9}]
        edit, _jobs = cs.compile_storyboard(self.story([choice]), source=Path("storyboard.json"))
        cuts = edit["segments"][0]["shots"]
        self.assertEqual(cuts[0]["start"], 0.0)
        self.assertEqual(cuts[1]["start"], 2.6)
        self.assertEqual(edit["segments"][0]["effects"][0]["at"], 2.0)
        self.assertFalse(cuts[0]["clip_audio"])
        self.assertEqual(cuts[0]["speed"], 1.3)
        self.assertEqual(cuts[0]["camera"][1], [0.5, 0.44, 1.11])
        self.assertEqual(cuts[0]["camera"][1], cuts[1]["camera"][0])
        self.assertEqual(cuts[1]["camera"][1][2], 1.22)
        self.assertEqual(edit["segments"][0]["music_drop"], 2.0)

        ending = _shot(1, "wide", 4.0, "出局。")
        ending["stage"] = "be"
        ending["stamp"] = {"badge": "BAD END", "title": "满盘皆输", "tone": "crimson"}
        ending["effects"] = [{"path": "assets/sfx_impact.wav", "event": "on_stamp_enter"}]
        ending["music_drop"] = True
        edit, _jobs = cs.compile_storyboard(self.story([ending]), source=Path("storyboard.json"))
        self.assertEqual(edit["segments"][0]["effects"][0]["at"], 0.0)
        self.assertEqual(edit["segments"][0]["music_drop"], 0.0)

        payload = self.story([_shot(1, "medium", 3.2, "签字。")])
        payload["cast"] = [{"id": "Nathan", "voice_id": "zh_male_sharp"}]
        with self.assertRaisesRegex(cs.StoryboardError, "cast"):
            cs.compile_storyboard(payload, source=Path("storyboard.json"))



    def test_compile_rejects_cast_gender_mismatch_and_computes_clip_seconds(self):
        payload = self.story([
            {**_shot(1, "medium", 4.0, "签字。"), "speed": 1.3},
            _shot(2, "close", 2.0, "好。"),
        ])
        payload["cast"] = [{"id": "Evelyn", "gender": "female", "voice_id": "aliyun_vd_male_young_cold_low"}]
        with self.assertRaisesRegex(cs.StoryboardError, "禁止跨性别错配"):
            cs.compile_storyboard(payload, source=Path("storyboard.json"))

        payload["cast"] = [{"id": "Evelyn", "gender": "female", "voice_id": "longanlingxin_v3.1"}]
        _edit, jobs = cs.compile_storyboard(payload, source=Path("storyboard.json"))
        self.assertAlmostEqual(jobs["jobs"][0]["clip_seconds"], 5.2, places=2)

    def test_lip_sync_rejects_speed_above_realtime(self):
        synced = _shot(1, "medium", 3.0, "签字。", lip=True)
        synced["speed"] = 1.25
        with self.assertRaisesRegex(cs.StoryboardError, "lip_sync"):
            cs.compile_storyboard(self.story([synced]), source=Path("storyboard.json"))

        synced.pop("speed")
        synced["cuts"] = [{"at": 0, "video": synced["video"], "speed": 1.25, "subtitle": "签字。"}]
        with self.assertRaisesRegex(cs.StoryboardError, "lip_sync"):
            cs.compile_storyboard(self.story([synced]), source=Path("storyboard.json"))

        plain = _shot(1, "medium", 3.0, "签字。", lip=False)
        plain["speed"] = 1.25
        edit, _jobs = cs.compile_storyboard(self.story([plain]), source=Path("storyboard.json"))
        self.assertEqual(edit["segments"][0]["shots"][0]["speed"], 1.25)
        self.assertEqual(edit["segments"][0]["music"], 0)



    def test_metaso_front_facing_lip_sync_guardrail_and_golden_example(self):
        # 4 lip_sync shots should now be allowed
        four_faces = [
            _shot(i, size, 3.4 + (i % 2) * 0.2, "就这一句台词。", lip=True)
            for i, size in enumerate(("medium", "close", "medium", "close"), 1)
        ]
        story = self.story(four_faces)
        story["provider"] = "metaso"
        story["shots"][0]["silent_on_screen"] = ["Adrian"]
        _edit, jobs = cs.compile_storyboard(story, source=Path("storyboard.json"))
        self.assertEqual(jobs["jobs"][0]["speaker"], "Evelyn")
        self.assertEqual(jobs["jobs"][0]["silent_on_screen"], ["Adrian"])

        # Front-facing close/medium with dialogue + lip_sync=False must fail on metaso unless mouth_visible=False
        bad = self.story([_shot(1, "close", 3.0, "签字。", lip=False)])
        bad["provider"] = "metaso"
        with self.assertRaisesRegex(cs.StoryboardError, "lip_sync: true"):
            cs.compile_storyboard(bad, source=Path("storyboard.json"))

        bad["shots"][0]["mouth_visible"] = False
        cs.compile_storyboard(bad, source=Path("storyboard.json"))

        # Golden example must compile cleanly
        example_path = Path(__file__).resolve().parent.parent / "examples" / "storyboard.example.json"
        example_data = json.loads(example_path.read_text(encoding="utf-8"))
        ex_edit, ex_jobs = cs.compile_storyboard(example_data, source=example_path)
        self.assertEqual(len(ex_edit["segments"]), 4)
        self.assertEqual(ex_jobs["jobs"][1]["speaker"], "Adrian")
        self.assertEqual(ex_jobs["jobs"][1]["silent_on_screen"], ["Evelyn"])
        timeline = cs.render_blind_timeline(example_data, ex_edit["segments"])
        self.assertIn("三问因果自测", timeline)



    def test_director_guardrails_block_announcer_be_static_run_and_hidden_faces(self):
        # 1) BE forbids announcer / empty speaker when spoken
        be_announcer = _shot(1, "wide", 3.5, "一味退让只会出局。")
        be_announcer["stage"] = "be"
        be_announcer["speaker"] = "旁白"
        with self.assertRaisesRegex(cs.StoryboardError, "禁止使用旁白"):
            cs.compile_storyboard(self.story([be_announcer]), source=Path("storyboard.json"))

        be_empty = _shot(1, "wide", 3.5, "一味退让只会出局。")
        be_empty["stage"] = "be"
        be_empty["speaker"] = ""
        with self.assertRaisesRegex(cs.StoryboardError, "禁止使用旁白"):
            cs.compile_storyboard(self.story([be_empty]), source=Path("storyboard.json"))

        # 2) 3 consecutive >4s single-cut shots must fail anti-static guardrail
        static_three = [
            _shot(1, "medium", 4.5),
            _shot(2, "detail", 4.6),
            _shot(3, "wide", 4.8),
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "连续 3 镜以上单镜超过 4 秒"):
            cs.compile_storyboard(self.story(static_three), source=Path("storyboard.json"))

        # Splitting the middle shot with a fake cut on the same clip must fail,
        # while cutting to an independent video asset resolves the static run.
        static_three[1]["cuts"] = [
            {"at": 0.0, "video": "assets/clip_02.mp4", "caption": "none"},
            {"at": 0.5, "video": "assets/clip_02.mp4", "caption": "none"},
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "伪切"):
            cs.compile_storyboard(self.story(static_three), source=Path("storyboard.json"))

        static_three[1]["cuts"] = [
            {"at": 0.0, "video": "assets/clip_02.mp4", "caption": "none"},
            {"at": 0.5, "video": "assets/clip_02_b.mp4", "caption": "none"},
        ]
        cs.compile_storyboard(self.story(static_three), source=Path("storyboard.json"))

        # 3) >=30s story without lip_sync in first 15s fails; adding early + late lip_sync passes
        sizes = ("medium", "detail", "wide", "ots", "medium", "detail", "wide", "ots", "medium", "close")
        long_hidden = [_shot(i, sizes[i - 1], 3.0 + (i % 3) * 0.3, "这五年的情分今天两清。", lip=False) for i in range(1, 11)]
        with self.assertRaisesRegex(cs.StoryboardError, "前 15 秒内至少"):
            cs.compile_storyboard(self.story(long_hidden), source=Path("storyboard.json"))

        long_hidden[1]["lip_sync"] = True
        with self.assertRaisesRegex(cs.StoryboardError, "全片正脸开口镜至少 2 个"):
            cs.compile_storyboard(self.story(long_hidden), source=Path("storyboard.json"))

        long_hidden[9]["lip_sync"] = True
        edit, _jobs = cs.compile_storyboard(self.story(long_hidden), source=Path("storyboard.json"))
        timeline = cs.render_blind_timeline(self.story(long_hidden), edit["segments"])
        self.assertIn("视觉节奏摘要：", timeline)
        self.assertIn("前 15s：1 镜", timeline)

    def test_shot_performance_survives_compilation_without_emotion_boilerplate(self):
        cases = [
            ("hook", "detail", "撕开封条触发警报", "双手向两侧扯开封条，红灯亮起。"),
            ("hook", "medium", "面对威胁故意大笑", "队长仰头大笑，转身领队冲进雨中。"),
            ("story", "close", "以冷笑表达讽刺", "侦探歪头冷笑，用指尖敲了敲那张地图。"),
            ("story", "wide", "队员压抑着担心", "守门员神情克制，后退一步，示意队友上前。"),
        ]
        for stage, size, purpose, prompt in cases:
            with self.subTest(purpose=purpose):
                shot = _shot(1, size, 2.8)
                shot.update(stage=stage, purpose=purpose, prompt_video=prompt, prop_ids=[])
                buf = io.StringIO()
                with contextlib.redirect_stderr(buf):
                    _, jobs = cs.compile_storyboard(self.story([shot]), source=Path("storyboard.json"), hint_prompts=True)
                self.assertEqual(jobs["jobs"][0]["video_prompt"], prompt)
                self.assertNotIn("负面表情禁令", buf.getvalue())

    def test_expressiveness_guardrails_block_fake_cuts_dead_air_static_png_and_reuse(self):
        # 1) Fake cut (<1.28x micro zoom on same clip) and mid-segment context_hook switch
        fake = _shot(1, "medium", 4.0, "五周年快乐。")
        fake["cuts"] = [
            {
                "at": 0.0, "video": "assets/clip_01.mp4", "subtitle": "五周年快乐。",
                "context_hook": "五周年他送来离婚协议",
            },
            {
                "at": 0.5, "video": "assets/clip_01.mp4", "subtitle": "五周年快乐。",
                "camera": [[0.5, 0.5, 1.15], [0.5, 0.5, 1.15]],
                "context_hook": "五周年他送来离婚协议",
            },
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "伪切"):
            cs.compile_storyboard(self.story([fake]), source=Path("storyboard.json"))

        # >= 1.28x strong reframe passes, unless context_hook changes mid-segment on same video
        fake["cuts"][1]["camera"] = [[0.5, 0.45, 1.32], [0.5, 0.45, 1.32]]
        cs.compile_storyboard(self.story([fake]), source=Path("storyboard.json"))
        fake["cuts"][1]["context_hook"] = "换了一句顶部小字"
        with self.assertRaisesRegex(cs.StoryboardError, "context_hook"):
            cs.compile_storyboard(self.story([fake]), source=Path("storyboard.json"))

        # 2) Silent stage budgets: choice / silent be / silent cta / >30% silent ratio
        over_choice = _shot(1, "medium", 5.2)
        over_choice["stage"] = "choice"
        over_choice["cuts"] = [
            {
                "at": 0.0, "video": "assets/clip_01.mp4", "caption": "none",
                "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": None},
            },
            {
                "at": 0.75, "video": "assets/clip_01.mp4", "caption": "none",
                "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": 0},
            },
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "choice"):
            cs.compile_storyboard(self.story([over_choice]), source=Path("storyboard.json"))

        slow_read_choice = _shot(1, "medium", 4.1)
        slow_read_choice["stage"] = "choice"
        slow_read_choice["cuts"] = [
            {
                "at": 0.0, "video": "assets/clip_01.mp4", "caption": "none",
                "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": None},
            },
            {
                "at": 0.85, "video": "assets/clip_01.mp4", "caption": "none",
                "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": 0},
            },
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "选项阅读窗"):
            cs.compile_storyboard(self.story([slow_read_choice]), source=Path("storyboard.json"))

        slow_be = _shot(1, "wide", 4.5)
        slow_be["stage"] = "be"
        with self.assertRaisesRegex(cs.StoryboardError, "坏结局段"):
            cs.compile_storyboard(self.story([slow_be]), source=Path("storyboard.json"))

        slow_cta = _shot(1, "close", 4.8)
        slow_cta["stage"] = "cta"
        with self.assertRaisesRegex(cs.StoryboardError, "结尾引导段"):
            cs.compile_storyboard(self.story([slow_cta]), source=Path("storyboard.json"))

        # Full story >30% silent dead air fails
        sizes = ("medium", "detail", "wide", "ots", "medium", "detail", "wide", "ots")
        too_silent = [
            _shot(1, sizes[0], 3.4, "五年的情分，今天两清。", lip=True),
            _shot(2, sizes[1], 3.6),
            _shot(3, sizes[2], 3.3),
            _shot(4, sizes[3], 3.5, "你走吧，别再来找我。"),
            _shot(5, sizes[4], 3.2),
            _shot(6, sizes[5], 3.5, "好，我们两清。"),
            _shot(7, sizes[6], 3.7),
            _shot(8, sizes[7], 3.4, "再见，祝你一切顺利。", lip=True),
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "静默占比过高"):
            cs.compile_storyboard(self.story(too_silent), source=Path("storyboard.json"))

        # 3) Static PNG reaction cut >1.05s fails in story_be_cta, <=1.0s passes
        static_png_shot = _shot(1, "ots", 4.0, "腾出位置，公司都是我的了。")
        static_png_shot["cuts"] = [
            {"at": 0.0, "video": "assets/clip_01.mp4", "subtitle": "腾出位置，公司都是我的了。"},
            {"at": 0.6, "image": "assets/reaction_01.png", "subtitle": "腾出位置，公司都是我的了。"},
        ]
        with self.assertRaisesRegex(cs.StoryboardError, "PPT 冻帧"):
            cs.compile_storyboard(self.story([static_png_shot]), source=Path("storyboard.json"))

        static_png_shot["cuts"][1]["at"] = 0.78  # 0.88s <= 1.05s
        cs.compile_storyboard(self.story([static_png_shot]), source=Path("storyboard.json"))

        # 4) Cross-segment overlapping video reuse without >=1.35x tight crop fails
        reuse_a = _shot(1, "medium", 3.0, "第一句。")
        reuse_a["video"] = "assets/clip_shared.mp4"
        reuse_b = _shot(2, "close", 3.0, "第二句。")
        reuse_b["video"] = "assets/clip_shared.mp4"
        with self.assertRaisesRegex(cs.StoryboardError, "跨段重叠复用"):
            cs.compile_storyboard(self.story([reuse_a, reuse_b]), source=Path("storyboard.json"))

        reuse_b["camera"] = [[0.5, 0.4, 1.4], [0.5, 0.4, 1.4]]
        cs.compile_storyboard(self.story([reuse_a, reuse_b]), source=Path("storyboard.json"))

        # 5) Consecutive last_frame_from locked camera into silent tail >7.5s fails
        drag_a = _shot(1, "close", 4.2, "我等了一晚，你还是没打过来。")
        drag_b = _shot(2, "medium", 3.6)
        drag_b.pop("prompt_frame")
        drag_b["stage"] = "cta"
        drag_b["last_frame_from"] = "V1"
        with self.assertRaisesRegex(cs.StoryboardError, "last_frame_from"):
            cs.compile_storyboard(self.story([drag_a, drag_b]), source=Path("storyboard.json"))

        # Blind timeline surfaces real cuts and silent ratio
        ok_a = _shot(1, "close", 3.2, "五周年快乐。")
        ok_b = _shot(2, "detail", 2.4)
        ok_edit, _ = cs.compile_storyboard(self.story([ok_a, ok_b]), source=Path("storyboard.json"))
        tl = cs.render_blind_timeline(self.story([ok_a, ok_b]), ok_edit["segments"])
        self.assertIn("真实切镜 2 刀", tl)
        self.assertIn("无对白静默 2.4s", tl)


    def test_explicit_subjects_follow_all_prompts_without_inventing_people_or_jobs(self):
        shot = _shot(1, "insert", 2)
        shot.update(visible_subjects=["林青，仅左侧黄袖右手", "队长，右侧蓝手套"],
                    visual_focus="insert", prompt_frame="手指悬在红绸上方。",
                    prompt_video="手指张开，红绸滑落。", prompt_end_frame="红绸贴地。")
        story = self.story([shot])
        _, jobs = cs.compile_storyboard(story, source=Path("storyboard.json"))
        for key in ("frame_prompt", "prompt_end_frame", "video_prompt"):
            for subject in shot["visible_subjects"]:
                self.assertIn(subject, jobs["jobs"][0][key])
        shot.pop("prompt_end_frame")
        shot.pop("prompt_frame")
        shot.update(visible_subjects=[], prompt_video="终点线上的小旗被吹倒。", visual_focus="space")
        _, jobs = cs.compile_storyboard(story, source=Path("storyboard.json"))
        self.assertEqual(jobs["jobs"][0]["frame_prompt"], "")
        self.assertIn("无人入画", jobs["jobs"][0]["video_prompt"])
        shot["lip_sync"] = True
        with self.assertRaisesRegex(cs.StoryboardError, "无人入画"):
            cs.compile_storyboard(story, source=Path("storyboard.json"))

    def test_motion_beats_use_actual_source_duration_after_voice_speed_and_cutaway(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with wave.open(str(root / "line.wav"), "wb") as f:
                f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                f.writeframes(b"\x00\x10" * 12000)
            shot = _shot(1, "detail", 5, "来得及！")
            shot.update(audio="line.wav", hold_after=.35, speed=1.25,
                        prompt_video="0–{t50}秒，红绸绷紧。{t50}–{t100}秒，红绸松开。",
                        cuts=[{"at": 0, "video": shot["video"]}, {"at": .8, "video": "reaction.mp4"}])
            data = self.story([shot])
            edit, jobs = cs.compile_storyboard(data, source=root / "storyboard.json")
            self.assertEqual(edit["segments"][0]["seconds"], 2.0)
            self.assertIn("0–1秒，红绸绷紧。1–2秒", jobs["jobs"][0]["video_prompt"])
            self.assertEqual(jobs["jobs"][0]["dialogue"], "来得及！")
            self.assertIn("{t100}", shot["prompt_video"])
            shot["prompt_video"] = "0–{t101}秒，红绸飞起。"
            with self.assertRaisesRegex(cs.StoryboardError, "t101"):
                cs.compile_storyboard(data, source=root / "storyboard.json")

    def test_choice_setup_is_safe_and_ui_does_not_restart_or_inflate_camera_moves(self):
        shot = _shot(1, "wide", 4)
        options = {"options": ["放手抢先", {"label": "B", "text": "拉同伴起来"}]}
        shot.update(stage="choice", on_screen="红绸落地，她独自撞线。", choice_setup="两人之间的红绸绷紧。",
                    camera=[[.4, .4, 1], [.6, .5, 1.6]],
                    cuts=[{"at": 0, "video": shot["video"]},
                          {"at": .25, "video": shot["video"], "choice_overlay": options},
                          {"at": .85, "video": shot["video"], "choice_overlay": {**options, "selected": 0}}])
        data = self.story([shot])
        edit, jobs = cs.compile_storyboard(data, source=Path("storyboard.json"))
        cuts = edit["segments"][0]["shots"]
        self.assertEqual(cuts[0]["camera"][1], [.45, .425, 1.15])
        self.assertEqual(cuts[1]["camera"][1], cuts[2]["camera"][0])
        preview = cs.render_blind_choice(data, edit["segments"])
        self.assertIn("红绸绷紧", preview)
        self.assertNotIn("独自撞线", preview)
        self.assertIn("真实切镜 1 刀", cs.render_blind_timeline(data, edit["segments"]))
        review = cs.direction.render_review([shot], edit["segments"], jobs["jobs"], jobs["provider"])
        self.assertIn("选项可读 2.40s", review)
        self.assertNotIn("choice_setup", review)
        self.assertNotIn("camera", shot["cuts"][0])
        custom = [[.5, .4, 1.7], [.5, .5, 1.7]]
        shot["cuts"][2]["camera"] = custom
        edit, _ = cs.compile_storyboard(data, source=Path("storyboard.json"))
        self.assertEqual(edit["segments"][0]["shots"][2]["camera"], custom)
        shot["cuts"][1]["at"] = 0
        with self.assertRaisesRegex(cs.StoryboardError, "严格递增"):
            cs.compile_storyboard(data, source=Path("storyboard.json"))

    def test_direction_notes_flag_actual_content_legacy_timing_and_read_load(self):
        shots = [_shot(i, size, 2.1) for i, size in enumerate(("wide", "insert", "ots", "detail"), 1)]
        for shot in shots:
            shot.update(context_hook="赛点", prompt_video="只见手腕。0–3.5秒，手指张开。")
        shots[0]["prompt_end_frame"] = "红绸滑落。"
        shots[-1].update(stage="cta", cta_card={"title": "回到红绸即将落地的那一刻", "prompt": "能和同伴一起拿金牌吗"})
        story = self.story(shots)
        story["provider"] = "metaso"
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            cs.compile_storyboard(story, source=Path("storyboard.json"), hint_prompts=True)
        for text in ("V1–V4（8.4s）连续局部", "连续顶部导读", "引导卡可读", "阅读偏紧",
                     "动作写到 3.5s", "H3 尾帧在 4s"):
            self.assertIn(text, buf.getvalue())

    def test_choice_example_compiles_to_a_continuous_move_with_no_spoilers(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "storyboard.choice.example.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        edit, media = cs.compile_storyboard(data, source=path)
        preview = cs.render_blind_choice(data, edit["segments"])
        self.assertIn("另一队的影子", preview)
        self.assertNotIn("小指松了", preview)
        self.assertNotIn("一个人的终点", preview)
        self.assertNotIn("boards/reach.png", json.dumps([edit, media]))
        self.assertNotIn("{t", json.dumps(media))
        report = cs.direction.render_review(data["shots"], edit["segments"], media["jobs"], media["provider"])
        self.assertIn("选项可读 2.55s", report)
        self.assertIn("引导卡可读 2.58s", report)
        self.assertIn("图片1=assets/frame_04.png", report)
        self.assertIn("入画主体：林青", report)

    def test_episode_home_does_not_expose_notes_or_bad_ending(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "storyboard.choice.example.json"
        data = json.loads(path.read_text("utf-8"))
        data["episode"]["account"] = "内部账号名"
        edit, _ = cs.compile_storyboard(data, source=path)
        home = cs.home_review(edit["episode"])
        for text in ("终点前，队友摔了", "规则写得很清楚", "if_line"):
            self.assertIn(text, home)
        for private in ("内部账号名", "clip_01", "小指松了", "一个人的终点", "她亲手丢掉资格"):
            self.assertNotIn(private, home)
        self.assertNotIn("双人赛最后一步", cs.render_blind_choice(data, edit["segments"]))
        self.assertEqual(edit["segments"][1]["shots"][0]["subtitle"], data["shots"][1]["subtitle"])

    def test_episode_rejects_stale_promises_and_premature_cta(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "storyboard.choice.example.json"
        for field, value, error in [
            ("title", "《红绸》", "作品名"), ("stakes", "", "stakes"),
            ("shot", "V7", "揭底"), ("shot", "V42", "镜号"), ("at", 1, "cover.at"),
            ("button", "点击重试", "if_line"), ("early", True, "引导卡"),
        ]:
            with self.subTest(field=field):
                data = json.loads(path.read_text("utf-8"))
                ep = data["episode"]
                if field == "early":
                    data["shots"][1]["cta_card"] = data["shots"][-1]["cuts"][-1]["cta_card"]
                elif field == "button":
                    data["shots"][-1]["cuts"][-1]["cta_card"][field] = value
                elif field in {"shot", "at"}:
                    ep["cover"][field] = value
                else:
                    ep[field] = value
                with self.assertRaisesRegex(cs.StoryboardError, error):
                    cs.compile_storyboard(data, source=path)

    def test_linear_episode_uses_actual_cut_for_cover_and_keeps_the_ending(self):
        shots = [_shot(1, "wide", 2), _shot(2, "medium", 3), _shot(3, "close", 3)]
        shots[0].update(stage="hook", cuts=[
            {"at": 0, "video": "a.mp4"}, {"at": .25, "video": "b.mp4"},
            {"at": .5, "video": "a.mp4", "speed": 1.5}])
        shots[1]["on_screen"] = "她递还失物，老人接过旧照片。"
        shots[-1].update(stage="cta", cta_card={"title": "你还留着谁的照片？", "button": "去 if_line 看互动故事"})
        data = dict(self.story(shots), sop_mode="story_cta", episode={
            "work_title": "归途", "title": "末班车上谁丢了照片？",
            "cover": {"title": "他落下了照片", "subtitle": "末班车马上要开了", "shot": "V1", "at": .75},
            "setup": "老人下车后，座位上有张旧照片。", "stakes": "司机已经准备关门。",
            "question": "她能追上他吗？"})
        edit, _ = cs.compile_storyboard(data, source=Path("storyboard.json"))
        self.assertEqual(edit["episode"]["cover"]["source"], "a.mp4")
        self.assertAlmostEqual(edit["episode"]["cover"]["time"], 1.25)
        review = cs.render_blind_timeline(data, edit["segments"])
        self.assertIn("老人接过旧照片", review)
        self.assertNotIn("选错", review)
        self.assertNotIn("blind_review_choice", review)

    def test_cinema_presets_crossfade_and_hold_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "assets"
            folder.mkdir()
            rate = 8000
            tone = array.array("h", [8000 if index % 8 < 4 else -8000 for index in range(int(rate * 0.8))])
            silence = array.array("h", [0] * int(rate * 0.1))
            with wave.open(str(folder / "beat.wav"), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(rate)
                handle.writeframes((silence + tone + silence).tobytes())

            s1 = _shot(1, "medium", 3.0, "签字。")
            s1["audio"] = "assets/beat.wav"
            s1["hold_after"] = 0.5
            s1["camera"] = "slow_push"
            s1["transition"] = "crossfade"

            s2 = _shot(2, "close", 2.5, "好。")
            s2["camera"] = "impact_zoom"

            edit, _jobs = cs.compile_storyboard(self.story([s1, s2]), source=root / "storyboard.json")
            seg1, seg2 = edit["segments"][0], edit["segments"][1]
            # 0.1s lead + 0.8s tone + 0.15s tail = 1.05s, plus 0.5s hold_after = 1.55s
            self.assertAlmostEqual(seg1["seconds"], 1.55, places=2)
            self.assertEqual(seg1["shots"][0]["transition"], "crossfade")
            self.assertEqual(seg1["shots"][0]["camera"], [[0.5, 0.48, 1.0], [0.5, 0.46, 1.08]])
            self.assertEqual(seg2["shots"][0]["camera"], [[0.5, 0.46, 1.0], [0.5, 0.43, 1.28]])

            bad_hold = _shot(1, "medium", 3.0, "签字。")
            bad_hold["hold_after"] = 1.5
            with self.assertRaisesRegex(cs.StoryboardError, "hold_after"):
                cs.compile_storyboard(self.story([bad_hold]), source=root / "storyboard.json")


if __name__ == "__main__":
    unittest.main()
