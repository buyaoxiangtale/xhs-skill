import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from PIL import Image

import generate_cover as cover


class GenerateCoverTests(unittest.TestCase):
    def setUp(self):
        self.base = "https://api.example.test/v1"
        buffer = io.BytesIO()
        Image.new("RGB", (12, 20), (30, 90, 120)).save(buffer, format="PNG")
        self.png = buffer.getvalue()

    def test_prompt_produces_local_image_usable_by_the_composer(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "prompt.txt").write_text("夜晚窗边的角色", encoding="utf-8")
            output = folder / "assets" / "cover.png"
            response = {"data": [{"b64_json": base64.b64encode(self.png).decode()}]}
            with patch.dict(os.environ, {"XHS_IMAGE_BASE_URL": self.base, "XHS_IMAGE_MODEL": "gpt-image-2",
                                         "XHS_IMAGE_API_KEY": "test-key"}), patch.object(
                cover, "request", return_value=json.dumps(response).encode()
            ) as request:
                self.assertEqual(cover.main(["--prompt-file", str(folder / "prompt.txt"), "--output", str(output)]), 0)
            request.assert_called_once_with(self.base + "/images/generations", key="test-key", payload={
                "model": "gpt-image-2", "prompt": "夜晚窗边的角色", "n": 1, "size": "1024x1536",
            })
            with Image.open(output) as image:
                self.assertEqual(image.getpixel((0, 0)), (30, 90, 120))

    def test_signed_image_download_never_receives_the_api_credential(self):
        download = "https://cdn.example.test/cover.png?signature=example"
        response = json.dumps({"data": [{"url": download}]}).encode()
        with patch.object(cover, "request", side_effect=[response, self.png]) as request:
            cover.generate(self.base, "test-key", "gpt-image-2", "Night at a window", None)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args, (download,))
        self.assertEqual(request.call_args.kwargs, {})

    def test_connection_check_only_requests_models(self):
        response = json.dumps({"data": [{"id": "gpt-image-2"}]}).encode()
        with patch.object(cover, "request", return_value=response) as request:
            cover.check_model(self.base, "test-key", "gpt-image-2")
            request.assert_called_once_with(self.base + "/models", key="test-key")
            with self.assertRaisesRegex(cover.CoverError, "模型列表中没有"):
                cover.check_model(self.base, "test-key", "unknown")

    def test_curl_receives_credential_through_stdin(self):
        with patch.object(cover.shutil, "which", return_value="curl"), patch.dict(
            os.environ, {"XHS_IMAGE_API_KEY": "test-key"}
        ), patch.object(cover.subprocess, "run", return_value=CompletedProcess([], 0, b"{}\n200", b"")) as run:
            self.assertEqual(cover.request(self.base + "/models", key="test-key"), b"{}")
        args, kwargs = run.call_args
        self.assertNotIn("test-key", " ".join(args[0]))
        self.assertNotIn("XHS_IMAGE_API_KEY", kwargs["env"])
        self.assertIn(b"Authorization: Bearer test-key", kwargs["input"])

    def test_failed_generation_removes_incomplete_output(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            prompt = folder / "prompt.txt"
            prompt.write_text("夜晚窗边的角色", encoding="utf-8")
            output = folder / "cover.png"
            with patch.object(cover, "provider", return_value=(self.base, "test-key", "gpt-image-2")), patch.object(
                cover, "generate", side_effect=cover.CoverError("test failure")
            ):
                self.assertEqual(cover.main(["--prompt-file", str(prompt), "--output", str(output)]), 2)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
