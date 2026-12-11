# 联网封面生成

从 UTF-8 提示词生成一张本地 PNG，供小红书或小黑盒图文封面使用。需要 Python、Pillow、curl，以及支持 OpenAI Images 协议的供应商。TokLens 的接口与模型参数见 [使用手册](https://toklens.ai/zh/manual)。

## 环境变量

| 变量 | 值 |
| --- | --- |
| `XHS_IMAGE_BASE_URL` | 供应商 API 根地址，通常以 `/v1` 结尾 |
| `XHS_IMAGE_MODEL` | 对应 Key 可用的生图模型 ID |
| `XHS_IMAGE_API_KEY` | 供应商的 Key |

Windows 可在「编辑账户的环境变量」中设为用户变量。脚本优先读取当前进程的变量，缺少时读取 Windows 用户环境变量；其他系统在调用脚本前加载环境变量。不要将 Key 放入作品配置、提示词或命令行参数。

## 检查与生成

在 skill 目录运行，下列相对路径可改为本机的实际路径。

```powershell
python scripts/generate_cover.py --check
python scripts/generate_cover.py --prompt-file "work/作品名/cover-prompt.txt" --output "work/作品名/assets/cover.png"
```

`--check` 只调用 `/models` 并查找配置的模型，不发起生图。`--prompt-file` 调用一次 `/images/generations`，供应商按实际生成计费。脚本支持 Base64 或 HTTPS 下载地址，不覆盖已有输出。默认用竖图尺寸，可按供应商支持范围传 `--size 宽x高`。当前入口支持文生图；涉及原立绘参考的任务可用另有参考图能力的生图工具，再把结果放入同样的出图流程。

封面文生图时，把原作中每位出镜人物的名字、可辨认的外形和本场衣着写入提示词，再写谁看向谁、动作停在哪一刻、标题占哪块留白。使用参考图编辑封面或内页时，按[人物与参考图](prompt-craft.md#人物与参考图)对应图号。要求画无字底图，避免生出日期、水印、钟面乱数和假对白。落图后检查脸、手、道具与缩略图构图。书名或剧情短信确实要看清时，用真实文字后排。

在 `post.json` 的 `images` 首项引用生成文件，`source` 记原作定位、宣发补绘及素材来源。可用 `lettering` 后排准确标题，`art_text` 登记底图残留的可辨文字；具体字段见[配置说明](config.md)。
