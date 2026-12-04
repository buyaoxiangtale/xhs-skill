#!/usr/bin/env python3
"""Generate one cover with an OpenAI-compatible Images API and save a local PNG."""

import argparse
import base64
import binascii
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image


class CoverError(ValueError):
    pass


def setting(name):
    value = os.environ.get(name)
    if value is None and sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                value, _ = winreg.QueryValueEx(env, name)
        except FileNotFoundError:
            pass
    if not isinstance(value, str) or not value.strip():
        raise CoverError(f"请设置环境变量 {name}")
    return value.strip()


def https_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise CoverError("生图请求与图片下载均需要 HTTPS 地址，地址中不要放凭据")
    return parsed


def request(url, *, key=None, payload=None):
    https_url(url)
    curl = shutil.which("curl.exe" if sys.platform == "win32" else "curl")
    if not curl:
        raise CoverError("找不到 curl；联网生图需要 curl")
    options = [f"url = {json.dumps(url, ensure_ascii=False)}"]
    if key is not None:
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in key):
            raise CoverError("XHS_IMAGE_API_KEY 含有空白或控制字符")
        options.append(f"header = {json.dumps('Authorization: Bearer ' + key)}")
    if payload is not None:
        options.append('header = "Content-Type: application/json"')
        body = json.dumps(payload, ensure_ascii=False)
        options.append(f"data-binary = {json.dumps(body, ensure_ascii=False)}")
    # Send headers via stdin rather than putting the key in the process command line.
    config = ("\n".join(options) + "\n").encode("utf-8")
    args = [curl, "--disable", "--silent", "--show-error", "--proto", "=https",
            "--connect-timeout", "15", "--max-time", "180" if payload else "30",
            "--max-filesize", "50000000", "--write-out", "\n%{http_code}", "--config", "-"]
    env = dict(os.environ)
    env.pop("XHS_IMAGE_API_KEY", None)
    result = subprocess.run(args, input=config, capture_output=True, env=env)
    if (sys.platform == "win32" and result.returncode == 35
            and b"CRYPT_E_REVOCATION_OFFLINE" in result.stderr):
        # This TLS handshake failed before sending HTTP. Keep hostname and chain validation.
        result = subprocess.run([*args, "--ssl-revoke-best-effort"], input=config,
                                capture_output=True, env=env)
    if result.returncode:
        raise CoverError(f"生图服务连接失败（curl {result.returncode}）；请先核对请求结果再决定是否重试")
    body, _, status = result.stdout.rpartition(b"\n")
    if status != b"200":
        code = status.decode("ascii") if status.isdigit() else "未知"
        hints = {"400": "请核对供应商支持的模型与尺寸", "401": "请核对 Key 或 API 地址",
                 "403": "请核对 Key 状态和生图权限", "429": "请核对余额、配额和频率限制"}
        hint = hints.get(code, "请核对供应商返回状态")
        raise CoverError(f"生图服务返回 HTTP {code}；{hint}")
    return body


def provider():
    url = setting("XHS_IMAGE_BASE_URL").rstrip("/")
    parsed = https_url(url)
    if parsed.query or parsed.fragment or parsed.path.endswith(("/images/generations", "/models")):
        raise CoverError("XHS_IMAGE_BASE_URL 请填 API 根地址，例如供应商的 /v1 地址")
    return url, setting("XHS_IMAGE_API_KEY"), setting("XHS_IMAGE_MODEL")


def check_model(url, key, model):
    data = json.loads(request(url + "/models", key=key))
    if not isinstance(data.get("data"), list):
        raise CoverError("模型查询返回了无法识别的响应")
    if not any(isinstance(item, dict) and item.get("id") == model for item in data["data"]):
        raise CoverError(f"模型列表中没有配置的模型 {model}")


def generate(url, key, model, prompt, size):
    payload = {"model": model, "prompt": prompt, "n": 1}
    if model.startswith("grok-imagine-image") and size is None:
        payload.update(aspect_ratio="3:4", resolution="1k")
    else:
        payload["size"] = size or "1024x1536"
    data = json.loads(request(url + "/images/generations", key=key, payload=payload))
    images = data.get("data")
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        raise CoverError("生图接口未返回图片")
    image = images[0]
    if image.get("b64_json"):
        raw = base64.b64decode(image["b64_json"], validate=True)
    elif isinstance(image.get("url"), str) and image["url"]:
        # Returned URLs may be on a CDN. Never forward the API credential there.
        raw = request(image["url"])
    else:
        raise CoverError("生图响应缺少 b64_json 和图片下载地址")
    with Image.open(io.BytesIO(raw)) as source:
        result = io.BytesIO()
        source.convert("RGB").save(result, format="PNG")
        return result.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="只查看 Key 可访问的模型列表")
    mode.add_argument("--prompt-file", type=Path, help="UTF-8 封面提示词文件，调用一次生图接口")
    parser.add_argument("--output", type=Path, help="封面 PNG 的保存路径")
    parser.add_argument("--size", help="覆盖模型默认尺寸，例如 1024x1536")
    args = parser.parse_args(argv)
    if args.check and (args.output or args.size):
        parser.error("--check 不与 --output / --size 同用")
    if not args.check and (not args.output or args.output.suffix.lower() != ".png"):
        parser.error("生图需要 --output 指定 .png 路径")
    if args.size and not re.fullmatch(r"[1-9][0-9]*x[1-9][0-9]*", args.size):
        parser.error("--size 格式为 宽x高，例如 1024x1536")
    try:
        url, key, model = provider()
        if args.check:
            check_model(url, key, model)
            print(f"模型列表鉴权通过：{model}")
            return 0
        prompt = args.prompt_file.read_text(encoding="utf-8-sig").strip()
        if not prompt:
            raise CoverError("封面提示词文件为空")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive create reserves the path before calling the paid endpoint.
        with args.output.open("xb") as output:
            try:
                output.write(generate(url, key, model, prompt, args.size))
            except BaseException:
                output.close()
                args.output.unlink(missing_ok=True)
                raise
        print(f"已保存封面：{args.output.resolve()}")
    except CoverError as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    except FileExistsError:
        print("错误：输出路径已存在，请使用新文件名", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, AttributeError, binascii.Error, Image.DecompressionBombError):
        print("错误：无法读取本地文件、解析服务响应或保存图片", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
