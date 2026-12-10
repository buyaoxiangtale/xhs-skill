#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline unit tests for private-config ComfyUI media_gen.py."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import media_gen as mg  # noqa: E402


class _FakeTransport:
    def __init__(self, workflows: dict[str, dict], outputs: dict[str, bytes]) -> None:
        self.workflows = workflows
        self.outputs = outputs
        self.uploaded: list[tuple[str, str]] = []
        self.submitted: list[tuple[str, dict]] = []

    def health(self, service: str) -> dict:
        return {"ok": True, "comfyui_version": "0.3.99"}

    def load_workflow(self, rel_path: str) -> dict:
        return self.workflows[rel_path]

    def upload_image(self, service: str, local_path: Path) -> str:
        name = f"uploaded_{local_path.name}"
        self.uploaded.append((service, name))
        return name

    def submit_prompt(self, service: str, payload: dict) -> str:
        pid = f"pid_{service}_{len(self.submitted) + 1}"
        self.submitted.append((service, payload))
        return pid

    def get_history(self, service: str, prompt_id: str) -> dict:
        if service == "image":
            return {
                prompt_id: {
                    "status": {"completed": True, "status_str": "success"},
                    "outputs": {"9": {"images": [{"filename": "out.png", "subfolder": "bg", "type": "output"}]}},
                }
            }
        return {
            prompt_id: {
                "status": {"completed": True, "status_str": "success"},
                "outputs": {"14": {"videos": [{"filename": "clip.mp4", "subfolder": "cg", "type": "output"}]}},
            }
        }

    def download_output(self, service: str, filename: str, subfolder: str, file_type: str, dest: Path) -> None:
        mg._atomic_write_bytes(dest, self.outputs[service])


class MediaGenTests(unittest.TestCase):
    def setUp(self):
        self.example = json.loads(mg.EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        self.t2i_wf = {
            "prompt": {
                "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "old"}},
                "6": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512}},
                "7": {"class_type": "KSampler", "inputs": {"seed": 1}},
                "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "old"}},
            }
        }
        self.edit_wf = {
            "prompt": {
                "49": {"class_type": "EditPrompt", "inputs": {"prompt": "old"}},
                "54": {"class_type": "LoadImage", "inputs": {"image": "old.png"}},
                "55": {"class_type": "Resize", "inputs": {"width": 512, "height": 512}},
                "7": {"class_type": "KSampler", "inputs": {"seed": 1}},
                "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "old"}},
            }
        }
        self.video_wf = {
            "prompt": {
                "5": {"class_type": "H3Video", "inputs": {"prompt": "old", "width": 480, "height": 864, "length": 56}},
                "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}},
                "14": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "old"}},
            }
        }

    def test_private_config_dotenv_expansion_and_secret_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            priv_dir = root / "private"
            priv_dir.mkdir()
            (priv_dir / ".env").write_text('SECRET_SSH_HOST="secretuser@203.0.113.42"\n', encoding="utf-8")
            cfg_file = priv_dir / "media.local.json"
            cfg = json.loads(json.dumps(self.example))
            cfg["ssh"]["target"] = "${SECRET_SSH_HOST}"
            cfg["ssh"]["remote_app_dir"] = "/srv/private_apps/vn_app"
            cfg["ssh"]["identity_file"] = "/home/secretuser/.ssh/id_ed25519"
            cfg_file.write_text(json.dumps(cfg), encoding="utf-8")

            with mock.patch.dict(os.environ, {"XHS_MEDIA_CONFIG": str(cfg_file)}):
                loaded_path, loaded_cfg, secrets = mg.load_private_config()
                self.assertEqual(loaded_path, cfg_file.resolve())
                self.assertEqual(loaded_cfg["ssh"]["target"], "secretuser@203.0.113.42")

                fake = _FakeTransport({}, {})
                doc = mg.run_doctor(loaded_cfg, loaded_path, secrets, transport=fake)
                dumped = json.dumps(doc, ensure_ascii=False)
                for secret in ("203.0.113.42", "secretuser", "/srv/private_apps/vn_app", "id_ed25519"):
                    self.assertNotIn(secret, dumped)

                redacted = mg.redact_text("connect secretuser@203.0.113.42 failed at /srv/private_apps/vn_app", secrets)
                self.assertNotIn("203.0.113.42", redacted)
                self.assertNotIn("secretuser", redacted)
                self.assertNotIn("/srv/private_apps/vn_app", redacted)

    def test_workflow_patchers_and_multiple_of_32_enforcement(self):
        with self.assertRaises(mg.MediaGenError):
            mg.patch_t2i_workflow(self.t2i_wf, prompt="hi", width=850, height=1536, prefix="bg/a",
                                  spec=self.example["image"]["t2i"])
        patched_t2i = mg.patch_t2i_workflow(
            self.t2i_wf, prompt="rainy night", width=864, height=1536, prefix="bg/rain",
            spec=self.example["image"]["t2i"],
        )["prompt"]
        self.assertEqual(patched_t2i["4"]["inputs"]["text"], "rainy night")
        self.assertEqual(patched_t2i["6"]["inputs"]["width"], 864)
        self.assertEqual(patched_t2i["9"]["inputs"]["filename_prefix"], "bg/rain")

        patched_edit = mg.patch_edit_workflow(
            self.edit_wf, prompt="In <ref_image_0>, angry.", ref_name="hero.png",
            width=1024, height=1024, prefix="diff/angry", spec=self.example["image"]["edit"],
        )["prompt"]
        self.assertEqual(patched_edit["49"]["inputs"]["prompt"], "In <ref_image_0>, angry.")
        self.assertEqual(patched_edit["54"]["inputs"]["image"], "hero.png")

        pure_t2v = mg.patch_video_workflow(
            self.video_wf, prompt="rooftop", width=480, height=864, length=56,
            prefix="cg/test", spec=self.example["video"]["t2v"],
        )["prompt"]
        self.assertNotIn("15", pure_t2v)
        self.assertNotIn("first_frame", pure_t2v["5"]["inputs"])

        i2v = mg.patch_video_workflow(
            self.video_wf, prompt="rooftop", width=768, height=1344, length=124,
            prefix="cg/i2v", spec=self.example["video"]["t2v"], first_frame_name="frame.png",
        )["prompt"]
        self.assertEqual(i2v["15"], {"class_type": "LoadImage", "inputs": {"image": "frame.png"}})
        self.assertEqual(i2v["5"]["inputs"]["first_frame"], ["15", 0])
        self.assertEqual(i2v["5"]["inputs"]["length"], 124)

    def test_extract_output_file_across_history_formats(self):
        self.assertIsNone(mg.extract_output_file({}, "abc"))
        with self.assertRaises(mg.MediaGenError):
            mg.extract_output_file({"abc": {"status": {"status_str": "error"}}}, "abc")
        img_hist = {"abc": {"status": {"completed": True}, "outputs": {
            "9": {"images": [{"filename": "a.png", "subfolder": "bg", "type": "output"}]}
        }}}
        self.assertEqual(mg.extract_output_file(img_hist, "abc", media_kind="image"), ("a.png", "bg", "output"))
        vid_hist = {"abc": {"status": {"completed": True}, "outputs": {
            "14": {"gifs": [{"filename": "c.mp4", "subfolder": "cg", "type": "output"}]}
        }}}
        self.assertEqual(mg.extract_output_file(vid_hist, "abc", media_kind="video"), ("c.mp4", "cg", "output"))

    def test_end_to_end_mocked_t2i_edit_video_and_overwrite_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ref = root / "ref.png"
            ref.write_bytes(b"PNG_REF")
            fake = _FakeTransport(
                workflows={
                    "workflows/flux3_klein_t2i.json": self.t2i_wf,
                    "workflows/flux3_klein_edit_expression.json": self.edit_wf,
                    "workflows/h3_t2v.json": self.video_wf,
                },
                outputs={"image": b"PNG_OUT", "video": b"MP4_OUT"},
            )
            out_img = root / "out.png"
            r1 = mg.run_t2i(self.example, root / "m.json", [], prompt="night", output=out_img, transport=fake)
            self.assertEqual(r1["size"], [864, 1536])
            self.assertEqual(out_img.read_bytes(), b"PNG_OUT")
            with self.assertRaises(mg.MediaGenError):
                mg.run_t2i(self.example, root / "m.json", [], prompt="night", output=out_img, transport=fake)

            out_edit = root / "edit.png"
            r2 = mg.run_edit(self.example, root / "m.json", [], ref_image=ref, prompt="In <ref_image_0>, smile", output=out_edit, transport=fake)
            self.assertEqual(r2["kind"], "edit")
            self.assertEqual(out_edit.read_bytes(), b"PNG_OUT")

            out_vid = root / "cg.mp4"
            r3 = mg.run_video(
                self.example, root / "m.json", [], prompt="anime rain", output=out_vid,
                first_frame=ref, preset="final", seed=777, transport=fake,
            )
            self.assertEqual(r3["kind"], "i2v")
            self.assertEqual(r3["size"], [768, 1344])
            self.assertEqual(r3["length"], 124)
            self.assertEqual(r3["seed"], 777)
            self.assertEqual(out_vid.read_bytes(), b"MP4_OUT")
            self.assertEqual(fake.submitted[-1][1]["prompt"]["9"]["inputs"]["noise_seed"], 777)

    def test_seed_injection_validation_and_sync_workflows(self):
        with self.assertRaises(mg.MediaGenError):
            mg.patch_t2i_workflow(
                self.t2i_wf, prompt="hi", width=864, height=1536, prefix="bg/a",
                spec=self.example["image"]["t2i"], seed=-1,
            )
        p_t2i = mg.patch_t2i_workflow(
            self.t2i_wf, prompt="hi", width=864, height=1536, prefix="bg/a",
            spec=self.example["image"]["t2i"], seed=42,
        )["prompt"]
        self.assertEqual(p_t2i["7"]["inputs"]["seed"], 42)

        p_edit = mg.patch_edit_workflow(
            self.edit_wf, prompt="In <ref_image_0>, smile", ref_name="r.png",
            width=1024, height=1024, prefix="diff/a",
            spec=self.example["image"]["edit"], seed=99,
        )["prompt"]
        self.assertEqual(p_edit["7"]["inputs"]["seed"], 99)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = _FakeTransport(
                workflows={
                    "workflows/flux3_klein_t2i.json": self.t2i_wf,
                    "workflows/flux3_klein_edit_expression.json": self.edit_wf,
                    "workflows/h3_t2v.json": self.video_wf,
                },
                outputs={},
            )
            res = mg.run_sync_workflows(self.example, root / "media.local.json", [], dest_dir=root, transport=fake)
            self.assertEqual(res["status"], "ok")
            self.assertEqual(len(res["synced"]), 3)
            self.assertTrue((root / "workflows" / "h3_t2v.json").is_file())
            self.assertTrue((root / "workflows" / "flux3_klein_t2i.json").is_file())

    def test_style_lock_ledger_and_openai_refs(self):
        with self.assertRaises(mg.MediaGenError):
            mg.apply_style_lock("a photorealistic glass office", "kr_manhwa_luxury", kind="image")
        locked = mg.apply_style_lock("she looks toward the door", "kr_manhwa_luxury", kind="video")
        self.assertIn("Korean manhwa", locked)
        self.assertIn("Avoid:", locked)
        self.assertEqual(mg.apply_style_lock("keep my words", "custom", kind="image"), "keep my words")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ref_a = root / "face.png"
            ref_b = root / "room.png"
            ref_a.write_bytes(b"A")
            ref_b.write_bytes(b"B")
            body, _ = mg.build_openai_multipart(
                [("model", "gpt-image-2.6-sunburst"), ("prompt", "two people")],
                [("image[]", ref_a), ("image[]", ref_b)],
            )
            self.assertEqual(body.count(b'name="image[]"'), 2)
            self.assertLess(body.find(b"face.png"), body.find(b"room.png"))

            fake = _FakeTransport(
                workflows={"workflows/flux3_klein_t2i.json": self.t2i_wf},
                outputs={"image": b"PNG_OUT"},
            )
            spoken = "好……这五年的情分，今天两清。"
            out = root / "clip.png"
            res = mg.run_t2i(
                self.example, root / "m.json", [], prompt="candle light", output=out,
                transport=fake, style_id="kr_manhwa_luxury", shot_id="V5", dialogue=spoken, seed=7,
            )
            self.assertEqual(res["dialogue_sha256"], mg.dialogue_sha256(spoken))
            ledger = (root / "generation_ledger.jsonl").read_text(encoding="utf-8")
            self.assertIn("kr_manhwa_luxury", ledger)
            self.assertIn(spoken, ledger)
            sent = fake.submitted[-1][1]["prompt"]["4"]["inputs"]["text"]
            self.assertIn("Korean manhwa", sent)

            with self.assertRaises(mg.MediaGenError):
                mg.run_edit(
                    self.example, root / "m.json", [], refs=[ref_a, ref_b],
                    prompt="two people", output=root / "edit.png", transport=fake,
                )

    def test_extract_frame_and_audit_sheet(self):
        ffmpeg = __import__("shutil").which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg missing")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip = root / "clip_01.mp4"
            made = __import__("subprocess").run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.6",
                 "-pix_fmt", "yuv420p", str(clip)],
                capture_output=True, timeout=30,
            )
            if made.returncode != 0:
                self.skipTest("ffmpeg lavfi unavailable")
            frame = root / "tail.png"
            extracted = mg.extract_frame(clip, "tail", frame)
            self.assertTrue(frame.is_file())
            self.assertGreater(extracted["at"], 0)
            sheet = mg.audit_clips(root, root / "clips_audit_sheet.jpg")
            self.assertEqual(sheet["clips"], ["clip_01.mp4"])
            self.assertTrue((root / "clips_audit_sheet.jpg").is_file())
            from PIL import Image
            with Image.open(root / "clips_audit_sheet.jpg") as im:
                self.assertGreaterEqual(im.size[0], 360 * 3)

    def test_openai_gateway_url_and_negated_style_words(self):
        self.assertEqual(
            mg.openai_image_endpoint("https://gw.example/v1", "edits"),
            "https://gw.example/v1/images/edits",
        )
        self.assertEqual(
            mg.openai_image_endpoint("https://api.openai.com", "generations"),
            "https://api.openai.com/v1/images/generations",
        )
        self.assertEqual(mg._forbidden_style_hits("no 3d render, clean ink", ["3d render"]), [])
        self.assertEqual(mg._forbidden_style_hits("a 3d render office", ["3d render"]), ["3d render"])
        self.assertEqual(mg._optional_complexity(None, ""), "")
        self.assertEqual(mg._optional_complexity("", "medium"), "")
        self.assertEqual(mg._optional_complexity(None, "medium"), "medium")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.png"
            raw = json.dumps({"data": [{"url": "https://cdn.example/a.png"}]}).encode()
            with mock.patch.object(mg, "_fetch_bytes", return_value=b"PNG") as fetch:
                mg._write_openai_image(raw, dest, ["secret-key"])
            self.assertEqual(fetch.call_args.args[0], "https://cdn.example/a.png")
            self.assertFalse(fetch.call_args.kwargs)
            self.assertEqual(dest.read_bytes(), b"PNG")

    def test_run_jobs_forwards_style_and_dialogue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ref = root / "assets" / "ref.png"
            ref.parent.mkdir()
            ref.write_bytes(b"png")
            spoken = "好……这五年的情分，今天两清。"
            payload = {"jobs": [{
                "shot_id": "V5",
                "style_id": "kr_manhwa_luxury",
                "dialogue": spoken,
                "video": "assets/clip_05.mp4",
                "refs": ["assets/ref.png"],
                "frame_prompt": "hand above the paper",
                "video_prompt": "she signs and says the line",
            }]}
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps(payload), encoding="utf-8")
            seen = {}

            def fake_edit(cfg, cfg_path, secrets, **kwargs):
                kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
                kwargs["output"].write_bytes(b"frame")
                seen["edit"] = kwargs
                return {}

            def fake_video(cfg, cfg_path, secrets, **kwargs):
                kwargs["output"].write_bytes(b"video")
                seen["video"] = kwargs
                return {}

            with mock.patch.object(mg, "run_edit", side_effect=fake_edit), \
                    mock.patch.object(mg, "run_video", side_effect=fake_video):
                mg.run_jobs(self.example, root / "m.json", [], jobs_path=jobs, shot_id="V5")
            self.assertEqual(seen["edit"]["style_id"], "kr_manhwa_luxury")
            self.assertEqual(seen["edit"]["dialogue"], spoken)
            self.assertEqual(seen["video"]["dialogue"], spoken)
            self.assertEqual(seen["video"]["first_frame"].name, "frame_05.png")

    def test_run_jobs_extracts_tail_before_edit_and_passes_seeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            (assets / "ref.png").write_bytes(b"png")
            (assets / "frame_05_end.png").write_bytes(b"end")
            payload = {"jobs": [
                {
                    "shot_id": "V4",
                    "style_id": "kr_manhwa_luxury",
                    "dialogue": "",
                    "video": "assets/clip_04.mp4",
                    "video_prompt": "she waits",
                },
                {
                    "shot_id": "V5",
                    "style_id": "kr_manhwa_luxury",
                    "dialogue": "好……这五年的情分，今天两清。",
                    "video": "assets/clip_05.mp4",
                    "refs": ["assets/ref.png"],
                    "frame_prompt": "hand above the paper",
                    "video_prompt": "she signs and says the line",
                    "last_frame_from": "V4",
                    "complexity": "high",
                    "frame_seed": 11,
                    "video_seed": 22,
                    "end_frame": "assets/frame_05_end.png",
                },
            ]}
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps(payload), encoding="utf-8")
            order = []

            def fake_extract(video, at, output, overwrite=False):
                order.append("extract")
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"tail")
                return {"output": str(output)}

            def fake_edit(cfg, cfg_path, secrets, **kwargs):
                order.append("edit")
                self.assertEqual([path.name for path in kwargs["refs"]], ["ref.png", "clip_04_tail.png"])
                self.assertTrue(kwargs["refs"][1].is_file())
                self.assertEqual(kwargs["complexity"], "high")
                self.assertEqual(kwargs["seed"], 11)
                kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
                kwargs["output"].write_bytes(b"frame")
                return {}

            def fake_video(cfg, cfg_path, secrets, **kwargs):
                order.append("video")
                self.assertEqual(kwargs["seed"], 22)
                self.assertEqual(kwargs["first_frame"].name, "frame_05.png")
                self.assertEqual(kwargs["last_frame"].name, "frame_05_end.png")
                kwargs["output"].write_bytes(b"video")
                return {}

            with mock.patch.object(mg, "extract_frame", side_effect=fake_extract), \
                    mock.patch.object(mg, "run_edit", side_effect=fake_edit), \
                    mock.patch.object(mg, "run_video", side_effect=fake_video):
                mg.run_jobs(self.example, root / "m.json", [], jobs_path=jobs, shot_id="V5")
            self.assertEqual(order, ["extract", "edit", "video"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            (assets / "ref.png").write_bytes(b"png")
            payload = {"jobs": [{
                "shot_id": "V5",
                "style_id": "kr_manhwa_luxury",
                "dialogue": "",
                "video": "assets/clip_05.mp4",
                "refs": ["assets/ref.png"],
                "frame_prompt": "hand above the paper",
                "video_prompt": "she signs",
                "end_frame": "assets/frame_05_end.png",
                "video_seed": 7,
            }]}
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps(payload), encoding="utf-8")
            cfg = json.loads(json.dumps(self.example))
            cfg["video"]["t2v"].pop("last_frame_node")
            seen = {}

            def fake_edit(cfg, cfg_path, secrets, **kwargs):
                kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
                kwargs["output"].write_bytes(b"frame")
                return {}

            def fake_video(cfg, cfg_path, secrets, **kwargs):
                seen["last_frame"] = kwargs["last_frame"]
                seen["seed"] = kwargs["seed"]
                kwargs["output"].write_bytes(b"video")
                return {}

            with mock.patch.object(mg, "run_edit", side_effect=fake_edit), \
                    mock.patch.object(mg, "run_video", side_effect=fake_video):
                result = mg.run_jobs(cfg, root / "m.json", [], jobs_path=jobs, shot_id="V5")
            self.assertIsNone(seen["last_frame"])
            self.assertEqual(seen["seed"], 7)
            self.assertIn("未配置 last_frame_node", str(result))



    def test_patch_video_workflow_audio_node(self):
        raw_wf = {
            "5": {"class_type": "VideoNode", "inputs": {"prompt": ""}},
            "14": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "old"}},
        }
        with self.assertRaisesRegex(mg.MediaGenError, "audio_node"):
            mg.patch_video_workflow(
                raw_wf, prompt="test", width=768, height=1344, length=124,
                prefix="cg/gen", spec={}, audio_name="voice_v01.wav",
            )
        patched = mg.patch_video_workflow(
            raw_wf, prompt="test", width=768, height=1344, length=124,
            prefix="cg/gen", spec={"audio_node": "18", "audio_field": "audio"},
            audio_name="voice_v01.wav",
        )["prompt"]
        self.assertEqual(patched["18"], {"class_type": "LoadAudio", "inputs": {"audio": "voice_v01.wav"}})
        self.assertEqual(patched["5"]["inputs"]["audio"], ["18", 0])



    def test_seconds_to_frames_and_run_jobs_passes_length(self):
        self.assertEqual(mg.seconds_to_frames(5.5, {"fps": 24, "frame_step": 4}), 140)
        self.assertEqual(mg.seconds_to_frames(1.2, {"fps": 24, "frame_step": 4}), 36)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = root / "media_jobs.json"
            jobs.write_text(json.dumps({"jobs": [{
                "shot_id": "V1",
                "style_id": "kr_manhwa_luxury",
                "dialogue": "",
                "video": "assets/clip_01.mp4",
                "refs": [],
                "frame_prompt": "",
                "video_prompt": "she looks up",
                "seconds": 4.0,
                "clip_seconds": 5.2,
            }]}), encoding="utf-8")
            seen = {}
            def fake_video(cfg, cfg_path, secrets, **kwargs):
                kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
                kwargs["output"].write_bytes(b"video")
                seen.update(kwargs)
                return {}
            with mock.patch.object(mg, "run_video", side_effect=fake_video):
                mg.run_jobs(self.example, root / "m.json", [], jobs_path=jobs)
            self.assertEqual(seen["length"], 132)

    def test_http_upload_audio_picks_form_field_from_endpoint(self):
        cfg = json.loads(json.dumps(self.example))
        cfg["transport"] = "http"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "voice_v01.wav"
            wav.write_bytes(b"RIFF")
            tr = mg.HttpComfyTransport(cfg, root / "media.local.json", [])
            captured = {}

            def fake_req(service, path, *, data=None, headers=None, timeout=30):
                captured["service"] = service
                captured["path"] = path
                captured["data"] = data
                return b'{"name":"voice_v01.wav"}'

            tr._req = fake_req
            self.assertEqual(tr.upload_audio("video", wav, endpoint="/upload/audio"), "voice_v01.wav")
            self.assertEqual(captured["path"], "/upload/audio")
            self.assertIn(b'name="audio"', captured["data"])

            tr.upload_audio("video", wav, endpoint="/upload/image")
            self.assertEqual(captured["path"], "/upload/image")
            self.assertIn(b'name="image"', captured["data"])
            self.assertNotIn(b'name="audio"', captured["data"])

    def test_ssh_upload_audio_keeps_wav_suffix(self):
        cfg = json.loads(json.dumps(self.example))
        cfg["ssh"]["target"] = "user@example"
        cfg["ssh"]["remote_app_dir"] = "/app"
        tr = mg.SshComfyTransport(cfg, [])
        seen = {}

        def fake_run(remote_cmd, *, stdin_bytes=None, timeout=60):
            seen["cmd"] = remote_cmd
            return b'{"name":"voice_v01.wav"}'

        tr._run_ssh = fake_run
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "voice_v01.wav"
            wav.write_bytes(b"RIFF")
            self.assertEqual(tr.upload_audio("video", wav, endpoint="/upload/audio"), "voice_v01.wav")
        self.assertIn(".wav", seen["cmd"])
        self.assertIn('audio=@$tmp', seen["cmd"])
        self.assertIn("/upload/audio", seen["cmd"])

    def test_run_video_uploads_audio_through_configured_endpoint(self):
        class _AudioTransport(_FakeTransport):
            def upload_audio(self, service, local_path, *, endpoint="/upload/image"):
                self.audio_call = (service, endpoint, local_path.name)
                return "uploaded_voice.wav"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "voice_v01.wav"
            wav.write_bytes(b"RIFF")
            cfg = json.loads(json.dumps(self.example))
            cfg["video"]["t2v"]["audio_node"] = "18"
            cfg["video"]["t2v"]["audio_upload_endpoint"] = "/upload/audio"
            fake = _AudioTransport(
                workflows={"workflows/h3_t2v.json": self.video_wf},
                outputs={"video": b"MP4_OUT"},
            )
            out = root / "cg.mp4"
            mg.run_video(
                cfg, root / "m.json", [], prompt="she speaks", output=out,
                audio=wav, preset="draft", transport=fake,
            )
            self.assertEqual(fake.audio_call, ("video", "/upload/audio", "voice_v01.wav"))
            self.assertEqual(fake.submitted[-1][1]["prompt"]["18"]["inputs"]["audio"], "uploaded_voice.wav")

    def test_doctor_warns_when_configured_video_nodes_are_missing(self):
        cfg = json.loads(json.dumps(self.example))
        cfg["video"]["t2v"]["audio_node"] = "18"
        cfg["video"]["t2v"]["last_frame_node"] = "16"
        missing = _FakeTransport(workflows={"workflows/h3_t2v.json": self.video_wf}, outputs={})
        doc = mg.run_doctor(cfg, Path("media.local.json"), [], transport=missing)
        warnings = doc["services"]["video"]["warnings"]
        self.assertTrue(any("last_frame_node=16" in item for item in warnings))
        self.assertTrue(any("audio_node=18" in item for item in warnings))
        self.assertEqual(doc["status"], "ok")
        self.assertTrue(doc["services"]["image"]["ok"])
        self.assertNotIn("warnings", doc["services"]["image"])

        present = json.loads(json.dumps(self.video_wf))
        present["prompt"]["16"] = {"class_type": "LoadImage", "inputs": {"image": "end.png"}}
        present["prompt"]["5"]["inputs"]["audio"] = ["18", 0]
        found = _FakeTransport(workflows={"workflows/h3_t2v.json": present}, outputs={})
        quiet = mg.run_doctor(cfg, Path("media.local.json"), [], transport=found)
        self.assertNotIn("warnings", quiet["services"]["video"])


if __name__ == "__main__":
    unittest.main()
