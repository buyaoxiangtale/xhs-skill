import hashlib
import json
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from PIL import Image

from promo_pack import ledger_dialogue_issues, plan_shots, video_public_text
import sfx
from video_edit import camera_frame, clip_audio_placements, compose_audio, cut_frames, read_edit, timing, validate_double_be_sop, _shifted_crop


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

    def test_animatic_uses_still_before_validating_missing_video_in_post_project(self):
        from types import SimpleNamespace
        from promo_pack import cmd_animatic
        from story_input import read_pack

        post = {
            "version": 1, "work_title": "预演", "editorial_brief": "brief.md",
            "post": {"platform": "xiaohongshu", "title": "预演", "note": "台词预演", "tags": []},
            "images": [
                {"kind": "image", "path": "clue.png", "art_text": ""},
                {"kind": "scene", "speaker": "角色", "text": "等等。", "background": "clue.png",
                 "source": {"role": "quote", "locator": "V1", "visual": "角色回头"}},
            ],
        }
        (self.dir / "post.json").write_text(json.dumps(post), "utf-8")
        (self.dir / "brief.md").write_text("角色在门口等人。", "utf-8")
        self.data["segments"][0]["shots"] = [{"video": "clip_01.mp4"}]
        self.edit.write_text(json.dumps(self.data), "utf-8")
        Image.new("RGB", (40, 80), "green").save(self.dir / "frame_01.png")
        root = str(Path(__file__).resolve().parents[2])

        def write_preview(stream, w, h, fps, track, staged, **kwargs):
            staged.write_bytes(b"preview")

        with mock.patch.dict("os.environ", XHS_VN_SKILL_DIR=root):
            with self.assertRaisesRegex(ValueError, "clip_01.mp4"):
                read_pack(self.dir)
            with mock.patch("video_edit.compose_audio"), mock.patch.object(sfx, "encode_frames_pipe", write_preview):
                self.assertEqual(cmd_animatic(SimpleNamespace(workdir=self.dir)), 0)
        self.assertTrue((self.dir / "out" / "video" / "animatic.mp4").is_file())

    def test_animatic_avoids_raw_references_and_spoilers(self):
        from promo_pack import build_animatic_edit
        board = {"video": "dash.mp4", "refs": ["clue.png"], "video_refs": ["clue.png"],
                 "choice_setup": "红绸绷紧", "on_screen": "松手抢先，失去资格"}
        edit = {"segments": [{"stage": "choice", "purpose": "揭晓后果",
                              "shots": [{"video": "dash.mp4", "clip_gain": .8}]}]}
        with mock.patch("promo_pack._animatic_placeholder", return_value="placeholder.png") as card:
            anim = build_animatic_edit(self.dir, edit, {"shots": [board]}, self.dir)
        cut = anim["segments"][0]["shots"][0]
        self.assertEqual(cut["image"], "placeholder.png")
        self.assertNotIn("clip_gain", cut)
        self.assertEqual(card.call_args.args[4], "红绸绷紧")
        self.assertNotIn("失去资格", str(card.call_args))
        board["animatic_frame"] = "clue.png"
        anim = build_animatic_edit(self.dir, edit, {"shots": [board]}, self.dir)
        self.assertEqual(Path(anim["segments"][0]["shots"][0]["image"]), self.image)
        board["prompt_frame"] = "起手构图"
        frame = self.dir / "dash_frame.png"
        Image.new("RGB", (40, 80), "red").save(frame)
        anim = build_animatic_edit(self.dir, edit, {"shots": [board]}, self.dir)
        self.assertEqual(Path(anim["segments"][0]["shots"][0]["image"]), frame)

    def test_choice_camera_eases_once_and_reading_clock_starts_at_appearance(self):
        from video_edit import _camera_runs
        options = {"options": ["松开", "拉住"]}
        a, b, c, d = [.5, .5, 1], [.5, .5, 1.1], [.5, .5, 1.4], [.5, .5, 1.5]
        shot = {"stage": "choice", "cuts": [
            {"at": 0, "video": "a.mp4", "camera": [a, b]},
            {"at": .2, "video": "a.mp4", "camera": [b, c], "choice_overlay": options},
            {"at": .8, "video": "a.mp4", "camera": [c, d], "choice_overlay": {**options, "selected": 0}},
        ]}
        moves = list(_camera_runs(shot, 120))
        self.assertEqual([m[3:] for m in moves], [((a, d), 0, 120)] * 3)
        report = validate_double_be_sop([shot], [120], 30, sop_mode="story_be_cta")
        self.assertEqual(report["metrics"]["choice_read_seconds"], 2.4)
        self.assertEqual(report["metrics"]["visual_cuts"], 1)
        shot["cuts"][2]["camera"] = [b, a]
        self.assertEqual(list(_camera_runs(shot, 120))[-1][3:], ((b, a), 96, 120))
        report = validate_double_be_sop([shot], [120], 30, sop_mode="story_be_cta")
        self.assertTrue(any("取景不连续" in w for w in report["warnings"]))

    def test_dialogue_cannot_hide_subtitle_or_duplicate_cut(self):
        self.data["segments"][1]["shots"][1]["caption"] = "none"
        with self.assertRaisesRegex(ValueError, "完整显示字幕"):
            self.prepare()
        self.data["segments"][1]["shots"][1] = {"at": 0, "image": "clue.png"}
        with self.assertRaisesRegex(ValueError, "严格递增"):
            self.prepare()

    def test_motion_transitions_and_music_drop_are_accepted(self):
        self.data["segments"][0]["music_drop"] = True
        self.data["segments"][0]["shots"][0]["transition"] = "whip_pan"
        self.data["segments"][0]["shots"][0]["motion"] = "shake"
        self.data["segments"][0]["shots"][0]["speed"] = 1.25
        plan = self.prepare()
        cut = plan["edit_segments"][0]["cuts"][0]
        self.assertEqual(cut["transition"], "whip_pan")
        self.assertEqual(cut["motion"], "shake")
        self.assertEqual(cut["speed"], 1.25)
        self.assertEqual(plan["edit_segments"][0]["music_drop"], 0.0)

    def test_shake_crop_stays_inside_the_frame(self):
        photo = Image.new("RGB", (40, 80), "#ee0022")
        photo.paste("#0033ff", (20, 0, 40, 80))
        shifted = _shifted_crop(photo, 1.06, 8, 0)
        self.assertEqual(shifted.size, photo.size)
        self.assertGreater(shifted.getpixel((0, 40))[0], shifted.getpixel((0, 40))[2])

    def test_storyboard_audio_keeps_compiled_seconds(self):
        import array
        import wave
        wav = self.dir / "voice.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(array.array("h", [800] * 8000).tobytes())
        self.data = {"segments": [{
            "purpose": "独立配音",
            "seconds": 1.2,
            "audio": "voice.wav",
            "voice_text": "好。",
            "shots": [{"image": "clue.png", "subtitle": "好。", "speaker": "她"}],
        }]}
        plan = self.prepare()
        segment = plan["edit_segments"][0]
        self.assertEqual(segment["seconds"], 1.2)
        self.assertTrue(segment["audio"].endswith("voice.wav"))
        self.assertEqual(segment["voice_text"], "好。")
        self.assertFalse(segment["voice_sets_duration"])
        self.assertEqual(timing(plan["edit_segments"], 30, 60), [36])

        self.pack["audio"] = [{"for_index": 0, "path": str(wav), "text": "好。"}]
        self.data = {"segments": [{
            "scene": 1, "purpose": "旧介绍稿配音", "seconds": 2,
            "shots": [{"image": "clue.png"}],
        }]}
        with self.assertRaisesRegex(ValueError, "有配音"):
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
        for fn in (sfx.sfx_rewind, sfx.sfx_impact, sfx.sfx_typing, sfx.sfx_click):
            wav = fn(self.dir)
            self.assertTrue(wav.is_file())
            self.assertGreater(sfx.audio_duration(str(wav)), 0.1)

    def test_story_be_cta_sop_choice_overlay_and_clip_audio(self):
        try:
            sfx.find_ffmpeg()
        except RuntimeError:
            self.skipTest("ffmpeg unavailable")

        clip_with_audio = self.dir / "clip_audio.mp4"
        sfx.run_checked([
            "-f", "lavfi", "-i", "color=c=0x162030:s=128x192:r=30:d=10.5",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=10.5:sample_rate=48000",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(clip_with_audio),
        ], what="合成测试有声视频")

        clip_silent = self.dir / "clip_silent.mp4"
        sfx.run_checked([
            "-f", "lavfi", "-i", "color=c=0x162030:s=128x192:r=30:d=10.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(clip_silent),
        ], what="合成测试静音视频")

        bgm = sfx.make_bgm_loop(self.dir, bar_seconds=1.5)
        story_data = {
            "sop_mode": "story_be_cta",
            "lang": "zh",
            "music": bgm.name,
            "segments": [
                {"stage": "story", "purpose": "开场铺垫", "seconds": 10.0, "music": 0.9,
                 "shots": [{"at": 0, "video": clip_with_audio.name, "clip_audio": True,
                            "speaker": "主角", "subtitle": "这些年我都忍下来了。", "caption": "subtitle"}]},
                {"stage": "choice", "purpose": "关键抉择故意选错", "seconds": 6.0, "music": 0.9,
                 "shots": [
                     {"at": 0, "video": clip_with_audio.name, "clip_audio": True, "caption": "none",
                      "choice_overlay": {"prompt": "怎么选？", "options": ["忍让签字", "当场反杀"], "selected": None}},
                     {"at": 0.5, "video": clip_with_audio.name, "clip_audio": True, "caption": "none",
                      "choice_overlay": {"prompt": "怎么选？", "options": ["忍让签字", "当场反杀"], "selected": 0, "badge": "误选"}},
                 ]},
                {"stage": "story", "purpose": "选错代价", "seconds": 6.0, "music": 0.95,
                 "shots": [{"at": 0, "video": clip_with_audio.name, "clip_audio": True,
                            "speaker": "主角", "subtitle": "好，今天两清。", "caption": "subtitle"}]},
                {"stage": "be", "purpose": "坏结局爆发", "seconds": 8.0, "music": 1.0,
                 "shots": [{"at": 0, "video": clip_with_audio.name, "clip_audio": True,
                            "stamp": {"badge": "BAD END", "title": "坏结局：满盘皆输"}, "caption": "none"}]},
                {"stage": "cta", "purpose": "结尾弹窗引导", "seconds": 6.0, "music": 0.95,
                 "shots": [{"at": 0, "video": clip_with_audio.name, "clip_audio": True, "caption": "none",
                            "context_hook": "如果刚才选了另一条路？"},
                           {"at": 0.25, "video": clip_with_audio.name, "clip_audio": True, "caption": "none",
                            "cta_card": {"brand": "if_line", "title": "不服这个结局？", "button": "来写你的剧情"}}]},
            ],
        }
        self.edit.write_text(json.dumps(story_data, ensure_ascii=False), "utf-8")
        parsed = read_edit(self.edit, self.pack)
        counts = timing(parsed["edit_segments"], 30, 60)
        report = validate_double_be_sop(parsed["edit_segments"], counts, 30, sop_mode="story_be_cta")
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["metrics"]["video_cut_ratio"], 1.0)
        self.assertEqual(parsed["edit_segments"][1]["cuts"][1]["start"], 3.0)
        self.assertEqual(report["metrics"]["choice_start_seconds"], 10.0)
        self.assertEqual(report["metrics"]["choice_selected_seconds"], 13.0)
        self.assertEqual(report["metrics"]["be_start_seconds"], 22.0)
        self.assertEqual(report["metrics"]["cta_start_seconds"], 31.5)

        track = compose_audio(parsed["edit_segments"], counts, 30, parsed["edit_music"], self.dir)
        loud_ok, _ = sfx.audio_loudness(track)
        self.assertTrue(loud_ok)

        # Public text extraction covers subtitle, choice_overlay, and cta_card.
        plan = plan_shots({**self.pack, **parsed})
        public_texts = "\n".join(txt for _, txt in video_public_text(plan))
        for expected in ("这些年我都忍下来了。", "忍让签字", "误选", "不服这个结局？", "来写你的剧情"):
            self.assertIn(expected, public_texts)

        # Silent clip rejects clip_audio=True.
        bad_audio = json.loads(json.dumps(story_data))
        bad_audio["segments"][0]["shots"][0]["video"] = clip_silent.name
        self.edit.write_text(json.dumps(bad_audio, ensure_ascii=False), "utf-8")
        with self.assertRaisesRegex(ValueError, "缺少原生音轨"):
            read_edit(self.edit, self.pack)

        # Violation: CTA before BE and brand in first 3s.
        bad_order = json.loads(json.dumps(story_data))
        bad_order["segments"][0]["shots"][0]["cta_card"] = {"title": "if_line 抢跑弹窗"}
        bad_order["segments"][4]["stage"] = "story"
        bad_order["segments"][4]["shots"][1].pop("cta_card")
        self.edit.write_text(json.dumps(bad_order, ensure_ascii=False), "utf-8")
        bad_parsed = read_edit(self.edit, self.pack)
        bad_counts = timing(bad_parsed["edit_segments"], 30, 60)
        bad_report = validate_double_be_sop(bad_parsed["edit_segments"], bad_counts, 30, sop_mode="story_be_cta")
        self.assertFalse(bad_report["ok"])
        self.assertGreaterEqual(len(bad_report["errors"]), 2)

    def test_j_cut_places_incoming_audio_before_the_picture(self):
        shots = [
            {"audio_lead_in": 0, "audio_tail": 0, "cuts": [
                {"at": 0, "video": "a.mp4", "clip_audio": True, "start": 0, "clip_gain": 1}]},
            {"audio_lead_in": 0.4, "audio_tail": 0, "cuts": [
                {"at": 0, "video": "b.mp4", "clip_audio": True, "start": 1, "clip_gain": 1}]},
        ]
        placed = clip_audio_placements(shots, [120, 120], 30)
        self.assertEqual(placed[0][1]["video"], "b.mp4")
        self.assertAlmostEqual(placed[0][1]["ss"], 1.0)
        self.assertAlmostEqual(placed[0][1]["dur"], 0.4)
        self.assertAlmostEqual(placed[0][1]["delay"], 3.6)
        self.assertAlmostEqual(placed[1][0]["ss"], 1.4)
        self.assertAlmostEqual(placed[1][0]["delay"], 0)

    def test_j_cut_uses_only_the_first_audible_cut(self):
        shots = [
            {"audio_lead_in": 0, "audio_tail": 0, "cuts": [
                {"at": 0, "video": "a.mp4", "clip_audio": True, "start": 0, "clip_gain": 1}]},
            {"audio_lead_in": 0.4, "audio_tail": 0, "cuts": [
                {"at": 0, "video": "b.mp4", "clip_audio": True, "start": 0, "clip_gain": 1},
                {"at": 0.5, "video": "b.mp4", "clip_audio": True, "start": 2.5, "clip_gain": 1},
            ]},
        ]
        placed = clip_audio_placements(shots, [120, 120], 30)
        incoming = [item for item in placed[0] if item["video"] == "b.mp4"]
        self.assertEqual(len(incoming), 1)
        self.assertAlmostEqual(placed[1][0]["ss"], 0.4)
        self.assertAlmostEqual(placed[1][1]["ss"], 2.5)

    def test_speed_cannot_read_past_the_source(self):
        try:
            sfx.find_ffmpeg()
        except RuntimeError:
            self.skipTest("ffmpeg unavailable")
        clip = self.dir / "short_speed.mp4"
        sfx.run_checked([
            "-f", "lavfi", "-i", "color=c=0x162030:s=64x64:r=30:d=1.2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(clip),
        ], what="合成短视频")
        self.data = {"segments": [{
            "purpose": "提速会读出素材",
            "seconds": 2.0,
            "shots": [{"video": clip.name, "speed": 1.5, "caption": "none"}],
        }]}
        with self.assertRaisesRegex(ValueError, "超出"):
            self.prepare()

    def test_audio_cut_cannot_run_past_the_clip(self):
        clip = self.dir / "short.mp4"
        clip.write_bytes(b"not a real movie")
        shots = [
            {"audio_lead_in": 0, "audio_tail": 0, "cuts": [
                {"at": 0, "video": "a.mp4", "clip_audio": True, "start": 0, "clip_gain": 1}]},
            {"audio_lead_in": 0.4, "audio_tail": 0, "cuts": [
                {"at": 0, "video": str(clip), "clip_audio": True, "start": 0, "clip_gain": 1}]},
        ]
        with mock.patch.object(sfx, "probe", return_value={"duration": 4.0}):
            with self.assertRaisesRegex(ValueError, "超出片段"):
                clip_audio_placements(shots, [120, 120], 30)

    def test_ledger_rejects_a_subtitle_that_was_not_regenerated(self):
        assets = self.dir / "assets"
        assets.mkdir()
        spoken = "好……这五年的情分，今天两清。"
        (assets / "generation_ledger.jsonl").write_text(json.dumps({
            "output": str(assets / "clip_05.mp4"),
            "dialogue_sha256": hashlib.sha256(spoken.encode("utf-8")).hexdigest(),
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        shots = [{"cuts": [{
            "video": str(assets / "clip_05.mp4"),
            "clip_audio": True,
            "subtitle": "好……这五年的勤奋，今天两清。",
        }]}]
        issues = ledger_dialogue_issues(self.dir, shots)
        self.assertTrue(any("不一致" in item for item in issues))

    def test_global_bgm_sidechain_crosses_into_a_silent_shot(self):
        try:
            sfx.find_ffmpeg()
        except RuntimeError:
            self.skipTest("ffmpeg unavailable")
        voice = self.dir / "voice.wav"
        sfx.run_checked([
            "-f", "lavfi", "-i", "sine=frequency=220:duration=1:sample_rate=48000",
            "-c:a", "pcm_s16le", str(voice),
        ], what="合成测试对白")
        bgm = sfx.make_bgm_loop(self.dir, bar_seconds=1.0)
        shots = [
            {
                "purpose": "有声",
                "audio": str(voice),
                "music_level": 0.35,
                "music_drop": False,
                "effects": [],
                "cuts": [{"at": 0.0}],
            },
            {
                "purpose": "空镜",
                "music_level": 0.35,
                "music_drop": False,
                "effects": [],
                "cuts": [{"at": 0.0}],
            },
        ]
        counts = [30, 30]
        track = compose_audio(shots, counts, 30, str(bgm), self.dir)
        promo = self.dir / "promo.mp4"
        sfx.run_checked([
            "-f", "lavfi", "-i", "color=c=black:s=64x64:r=30:d=2",
            "-i", str(track),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(promo),
        ], what="封装测试成片")
        extracted = self.dir / "promo_audio.wav"
        sfx.run_checked(["-i", str(promo), "-vn", "-c:a", "pcm_s16le", str(extracted)], what="抽出成片音轨")
        self.assertAlmostEqual(sfx.audio_duration(str(track)), 2.0, delta=0.08)
        self.assertAlmostEqual(sfx.audio_duration(str(extracted)), sfx.audio_duration(str(track)), delta=0.08)
        self.assertTrue(sfx.audio_loudness(str(track))[0])

    def test_voice_gain_music_drop_ramp_75s_cap_and_animatic_fallback(self):
        from promo_pack import build_animatic_edit
        from video_edit import _music_gain_expr, _voice_gain

        # Voice gain clamps to +/-8 dB around -16 dB
        self.assertAlmostEqual(_voice_gain(-16.0), 1.0, places=3)
        self.assertGreater(_voice_gain(-24.0), 2.4)
        self.assertAlmostEqual(_voice_gain(-40.0), _voice_gain(-24.0), places=3)
        self.assertLess(_voice_gain(-8.0), 0.45)

        # Music drop expression includes 20ms linear ramp around 0.35s drop
        expr = _music_gain_expr([{"start": 0.0, "duration": 5.0, "gain": 0.5, "drop": 2.0}])
        self.assertIn("between(t,1.980,2.000)", expr)
        self.assertIn("between(t,2.000,2.350),0", expr)
        self.assertIn("between(t,2.350,2.370)", expr)
        drops = [{"start": 2.0 * i, "duration": 2.0, "gain": 0.5, "drop": 1.0} for i in range(6)]
        self.assertLess(len(_music_gain_expr(drops)), 6 * 512)

        # 64s story_be_cta passes under 75s cap and flags slow cut density (>3.2s/cut)
        long_segs = [
            {"stage": "story", "cuts": [{"at": 0.0, "video": "a.mp4"}]},
            {"stage": "choice", "cuts": [
                {"at": 0.0, "video": "a.mp4", "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": None}},
                {"at": 0.5, "video": "a.mp4", "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": 0}},
            ]},
            {"stage": "be", "cuts": [{"at": 0.0, "video": "a.mp4", "stamp": {"badge": "BAD END", "title": "输了"}}]},
            {"stage": "cta", "cuts": [{"at": 0.0, "video": "a.mp4", "cta_card": {"title": "改写"}}]},
        ]
        # 24 + 12 + 16 + 12 = 64s across 5 cuts => 12.8s/cut (>3.2s warning, still ok under 75s)
        rep = validate_double_be_sop(long_segs, [720, 360, 480, 360], 30, sop_mode="story_be_cta")
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(rep["metrics"]["total_cuts"], 5)
        self.assertGreater(rep["metrics"]["avg_cut_seconds"], 3.2)
        self.assertTrue(any("平均切镜间隔" in w for w in rep["warnings"]), rep["warnings"])

        # 76s exceeds hard cap
        rep_over = validate_double_be_sop(long_segs, [900, 480, 540, 360], 30, sop_mode="story_be_cta")
        self.assertFalse(rep_over["ok"])
        self.assertTrue(any("上限 75s" in e for e in rep_over["errors"]), rep_over["errors"])

        # Animatic fallback replaces missing clip_01.mp4 with frame_01.png and missing clip_02.mp4 with placeholder
        assets = self.dir / "assets"
        assets.mkdir(exist_ok=True)
        frame1 = assets / "frame_01.png"
        Image.new("RGB", (40, 80), "green").save(frame1)
        edit_raw = {
            "segments": [
                {"purpose": "有首帧", "seconds": 2.0, "shots": [{"at": 0, "video": "assets/clip_01.mp4", "clip_audio": True}]},
                {"purpose": "无首帧", "seconds": 2.0, "shots": [{"at": 0, "video": "assets/clip_02.mp4"}]},
            ]
        }
        anim = build_animatic_edit(self.dir, edit_raw, None, self.dir, w=120, h=200, fp="")
        c1 = anim["segments"][0]["shots"][0]
        c2 = anim["segments"][1]["shots"][0]
        self.assertNotIn("video", c1)
        self.assertFalse(c1["clip_audio"])
        self.assertEqual(Path(c1["image"]).resolve(), frame1.resolve())
        self.assertTrue(Path(c2["image"]).is_file())

    def test_story_be_cta_expressiveness_metrics_and_static_png_error(self):
        # 1) Static PNG cut > 1.2s triggers hard error, plus fake cut / dead air / multi-hook / reuse warnings
        segs = [
            {
                "stage": "hook",
                "audio": "v1.wav",
                "shots": [
                    {"at": 0.0, "video": "clip_01.mp4", "start": 0.0, "subtitle": "五周年快乐。", "context_hook": "协议"},
                    {
                        "at": 0.5, "video": "clip_01.mp4", "start": 2.0, "subtitle": "五周年快乐。",
                        "camera": [[0.5, 0.5, 1.15], [0.5, 0.5, 1.15]], "context_hook": "换字",
                    },
                ],
            },
            {
                "stage": "story",
                "audio": "v2.wav",
                "shots": [
                    {"at": 0.0, "video": "clip_02.mp4", "start": 0.0, "subtitle": "腾出位置。"},
                    {"at": 0.625, "image": "reaction_03.png", "subtitle": "腾出位置。"},
                ],
            },
            {
                "stage": "choice",
                "shots": [
                    {
                        "at": 0.0, "video": "clip_05.mp4", "start": 0.0,
                        "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": None},
                    },
                    {
                        "at": 0.72, "video": "clip_05.mp4", "start": 4.2,
                        "choice_overlay": {"prompt": "选", "options": ["A", "B"], "selected": 0},
                    },
                ],
            },
            {
                "stage": "be",
                "shots": [
                    {"at": 0.0, "video": "clip_05.mp4", "start": 0.0},
                    {"at": 0.6, "video": "clip_05.mp4", "start": 3.0, "stamp": {"badge": "BAD END", "title": "输了"}},
                ],
            },
            {
                "stage": "cta",
                "shots": [{"at": 0.0, "video": "clip_09.mp4", "start": 0.0, "cta_card": {"title": "改写"}}],
            },
        ]
        # Durations: 4.0s (120), 4.0s (120 -> png 1.5s), 5.8s (174), 5.0s (150), 5.0s (150) => total 23.8s
        rep = validate_double_be_sop(segs, [120, 120, 174, 150, 150], 30, sop_mode="story_be_cta")
        self.assertFalse(rep["ok"])
        self.assertTrue(any("PPT 冻帧" in e for e in rep["errors"]), rep["errors"])
        self.assertEqual(rep["metrics"]["fake_cuts"], 1)
        self.assertEqual(rep["metrics"]["multi_hook_segments"], 1)
        self.assertGreater(rep["metrics"]["duplicate_video_reuses"], 0)
        self.assertGreater(rep["metrics"]["silent_ratio"], 0.25)
        self.assertTrue(any("伪切" in w for w in rep["warnings"]), rep["warnings"])
        self.assertTrue(any("context_hook" in w for w in rep["warnings"]), rep["warnings"])
        self.assertTrue(any("跨段重叠复用" in w for w in rep["warnings"]), rep["warnings"])
        self.assertTrue(any("无对白静默" in w for w in rep["warnings"]), rep["warnings"])

        # Shortening the PNG cut to 0.9s (at=0.775 -> 0.225 * 4.0s) removes the hard error
        segs[1]["shots"][1]["at"] = 0.775
        rep2 = validate_double_be_sop(segs, [120, 120, 174, 150, 150], 30, sop_mode="story_be_cta")
        self.assertTrue(rep2["ok"], rep2["errors"])
        self.assertLessEqual(rep2["metrics"]["max_static_image_seconds"], 1.0)

    def test_cinema_ui_motion_crossfade_and_wav_j_cut(self):
        from video_edit import _overlay_motion_params

        # 1) Stamp slam-bounce starts oversized (>1.2x), overshoots (<1.0x), and settles to 1.0x
        stamp_cut = {"stamp": {"badge": "BAD END", "title": "满盘皆输"}}
        a0, s0, y0 = _overlay_motion_params(stamp_cut, 0, 30)
        self.assertGreater(s0, 1.25)
        self.assertEqual(y0, 0)
        self.assertLess(a0, 0.5)
        _am, sm, _ym = _overlay_motion_params(stamp_cut, 5, 30)
        self.assertLess(sm, 1.0)
        a_end, s_end, y_end = _overlay_motion_params(stamp_cut, 20, 30)
        self.assertEqual((a_end, s_end, y_end), (1.0, 1.0, 0))

        # 2) Selected choice tap-pulse starts slightly compressed and settles to 1.0x
        choice_sel = {"choice_overlay": {"prompt": "怎么选？", "options": ["A", "B"], "selected": 0}}
        a_sel, s_sel, _ = _overlay_motion_params(choice_sel, 0, 30)
        self.assertEqual(a_sel, 1.0)
        self.assertLess(s_sel, 1.0)
        self.assertEqual(_overlay_motion_params(choice_sel, 15, 30), (1.0, 1.0, 0))

        # 3) Card float-in starts offset downward with alpha 0 and eases into place
        cta_cut = {"cta_card": {"brand": "if_line", "title": "改写结局"}}
        a_c0, s_c0, y_c0 = _overlay_motion_params(cta_cut, 0, 30)
        self.assertEqual(a_c0, 0.0)
        self.assertEqual(s_c0, 1.0)
        self.assertGreater(y_c0, 15)
        self.assertEqual(_overlay_motion_params(cta_cut, 20, 30), (1.0, 1.0, 0))

        # 4) Subtitle subtle float-in
        sub_cut = {"subtitle": "今天两清。"}
        a_sub, _, y_sub = _overlay_motion_params(sub_cut, 0, 30)
        self.assertEqual(a_sub, 0.0)
        self.assertGreater(y_sub, 0)
        self.assertEqual(_overlay_motion_params(sub_cut, 10, 30), (1.0, 1.0, 0))

        # 5) read_edit accepts crossfade transition
        self.data["segments"][1]["shots"][0]["transition"] = "crossfade"
        parsed = self.prepare()
        self.assertEqual(parsed["edit_segments"][1]["cuts"][0]["transition"], "crossfade")

        # 6) Independent WAV J-cut passes clip_audio_placements and composes cleanly
        try:
            sfx.find_ffmpeg()
        except RuntimeError:
            return
        voice1 = self.dir / "v1.wav"
        voice2 = self.dir / "v2.wav"
        sfx.run_checked([
            "-f", "lavfi", "-i", "sine=frequency=220:duration=0.45:sample_rate=48000",
            "-c:a", "pcm_s16le", str(voice1),
        ], what="合成测试对白1")
        sfx.run_checked([
            "-f", "lavfi", "-i", "sine=frequency=330:duration=0.55:sample_rate=48000",
            "-c:a", "pcm_s16le", str(voice2),
        ], what="合成测试对白2")
        j_shots = [
            {"purpose": "前镜", "audio": str(voice1), "audio_lead_in": 0.0, "audio_tail": 0.0,
             "music_level": 0.0, "music_drop": False, "effects": [], "cuts": [{"at": 0.0}]},
            {"purpose": "J-cut入镜", "audio": str(voice2), "audio_lead_in": 0.3, "audio_tail": 0.0,
             "music_level": 0.0, "music_drop": False, "effects": [], "cuts": [{"at": 0.0}]},
        ]
        placed = clip_audio_placements(j_shots, [30, 36], 30)
        self.assertEqual(placed, [[], []])
        track = compose_audio(j_shots, [30, 36], 30, None, self.dir)
        self.assertAlmostEqual(sfx.audio_duration(str(track)), 2.2, delta=0.08)
        self.assertTrue(sfx.audio_loudness(str(track))[0])
        with wave.open(str(track), "rb") as audio:
            def peak(start, stop):
                rate = audio.getframerate()
                audio.setpos(round(start * rate))
                return max(abs(value) for value in memoryview(
                    audio.readframes(round((stop - start) * rate))
                ).cast("h"))

            self.assertLess(peak(.50, .65), 20)
            self.assertGreater(peak(.74, .88), 500)
            self.assertGreater(peak(1.05, 1.20), 500)
            self.assertLess(peak(1.32, 1.49), 20)
