# 私有 ComfyUI 生图 / 改图 / 9:16 有声视频生成

当原作缺少封面、背景、角色差分表情或 9:16 动态开场 CG 时，Agent 可通过 `scripts/media_gen.py` 调用你本机配置好的私有 ComfyUI 服务（生图 `:8188`、视频 `:8189`），**所有服务器 IP、账号与远端路径均保存在仓库外置文件中，绝不进入 Git 开源仓库**。

---

## 一、外置私有配置（零泄露隔离）

1. 生成外置私有配置（默认保存在 `~/.xhs-vn-post/media.local.json`，物理脱离仓库）：

```powershell
python scripts/media_gen.py init-private
```

2. 按你的服务器填入 `~/.xhs-vn-post/media.local.json`（参考脱敏模板 [config/media.example.json](../config/media.example.json)）：
   - **`transport: "ssh"`**（推荐，免手动开隧道）：填 `ssh.target`（或写 `"${IFLINE_GPU_SSH}"` 放在系统环境变量 / `.env` 中）、`ssh.remote_app_dir`。
   - **`transport: "http"`**（若你已本机开 `ssh -L 8188:127.0.0.1:8188 -L 8189:127.0.0.1:8189` 隧道或跑在同机）：填 `http.image_base_url`、`http.video_base_url` 与工作流目录 `http.local_workflows_dir`。

3. **先跑健康检查（输出已严格脱敏，不泄露地址与账号）**：

```powershell
python scripts/media_gen.py doctor
```

4. **批量生成推荐防限流走法（Windows / VPN 环境）**：
   - 先用单次 SSH 批量拉取工作流 JSON 到 `~/.xhs-vn-post/workflows/`：
     ```powershell
     python scripts/media_gen.py sync-workflows
     ```
   - 再开唯一一条持久 SSH 隧道（`ssh -N -o ExitOnForwardFailure=yes -L 8188:127.0.0.1:8188 -L 8189:127.0.0.1:8189 <host>`），在 `~/.xhs-vn-post/media.local.json` 将 `transport` 切为 `"http"` 并设 `"http.local_workflows_dir"` 为本地外置目录路径；全部生成完毕后关闭隧道并恢复 `"transport": "ssh"`。

---

## 二、常用命令（`t2i` / `edit` / `video`）

> 所有生成命令均支持可选 `--seed <非负整数>`、`--style-id`、`--shot-id` 和 `--dialogue`。`--style-id` 从 `config/visual_styles.json` 注入画风锁，并拒绝 Prompt 里的跨画风词。成功后在输出文件同一目录追加 `generation_ledger.jsonl`。

把 `image.provider` 设为 `openai` 后，`t2i` / `edit` 走 `image.openai`（默认模型 `gpt-image-2.6-sunburst`，草稿模型 `gpt-image-2.6-flare`）。`api_key` 留在外置私有配置或 `${XHS_IMAGE_API_KEY}`，不要写入仓库。`edit` 的 `--ref` 可以重复，按顺序作为 `image[]` 上传。默认 `provider` 仍是 `comfyui`。

```powershell
python scripts/media_gen.py extract-frame --video assets/clip_04.mp4 --at tail --output assets/frame_04_tail.png
python scripts/media_gen.py video --first-frame assets/frame_05.png --last-frame assets/frame_05_end.png --audio assets/voice_v05.wav --prompt-file v5.txt --dialogue "好……这五年的情分，今天两清。" --output assets/clip_05.mp4
python scripts/media_gen.py audit-clips --dir assets --output clips_audit_sheet.jpg
python scripts/media_gen.py run-jobs --jobs "作品目录/media_jobs.json" --shot V5
```

`run-jobs` 会把清单里的 `style_id`、`dialogue`、`audio`（需在 `video.t2v` 配置 `audio_node`）原样传给每一镜，并按 `clip_seconds`（已含倍速与安全余量）和 `video.t2v.fps` / `frame_step` 自动换算生成帧数 `length`，避免超长台词截断或短镜浪费算力。输出文件已经存在时会跳过，加 `--overwrite` 才重抽。`XHS_IMAGE_BASE_URL` 可以以 `/v1` 结尾，生图地址不会再拼成 `/v1/v1`。响应里有 `b64_json` 就解码，只有 `url` 时再下载，下载地址不附带 API Key。`default_complexity` 留空时不把 `complexity` 放进请求；`t2i` 和 `edit` 都可以用 `--complexity` 覆盖。画风锁按词边界检查，`no 3d render` 这类否定句不会被当成跨画风词。

### 1. 文生图（`t2i`，`:8188`）
宽高须为 **32 的倍数**（默认 `864×1536` 适合竖版底图，也可指定 `960×1280` 严格 3:4）：

```powershell
python scripts/media_gen.py t2i `
  --prompt "2D anime visual-novel background, rainy convenience store at midnight, neon reflections on wet pavement, clean framing for typography, no text, no people" `
  --width 864 --height 1536 `
  --output "work/作品名/assets/bg_rain.png"
```

### 2. 参考图差分 / 换装（`edit`，`:8188`）
用 `<ref_image_0>` 指代传入的参考立绘，保持同一人设、服装与构图只改表情/动作：

```powershell
python scripts/media_gen.py edit `
  --ref "work/作品名/assets/hero.png" `
  --prompt "In <ref_image_0>, change her expression to shocked and panicked, slight tearful eyes. Keep the same character, hair, clothing and framing." `
  --width 1024 --height 1024 `
  --output "work/作品名/assets/hero_shocked.png"
```

### 3. 9:16 有声视频（`video`，`:8189`）
支持**纯文生视频**与 **`--first-frame` 首帧图生视频**（把 FLUX 出的关键帧直接动起来），内置两档预设：
- `--preset draft`：`480×864`，56 帧（约 2 秒快速试看）
- `--preset final`：`768×1344`，124 帧（正式 5 秒高画质成片，默认）

```powershell
# 首帧图生视频（非常适合双坏结局 SOP 第 0-8 秒高颜值动态钩子）
python scripts/media_gen.py video `
  --first-frame "work/作品名/assets/01_hook.png" `
  --prompt "2D anime visual-novel CG, 9:16. Rain falls outside the emergency room window while the girl turns sharply toward the ringing phone. Ambient: distant thunder and clock ticking." `
  --preset final `
  --output "work/作品名/assets/01_hook.mp4"
```

---

## 三、提示词与审美规范

1. **提示词用详细的英文书写**（服务端提示词放大器已关闭，细节描述越具体成片越稳）。
2. **明确要求无字底图**：文生图/改图封面提示词末尾加上 `no text, no watermark, no speech bubbles, clean composition`，后期统一交给 `compose_screens.py` / `promo-pack` 的思源宋体/鸿蒙黑体排字。
3. **落盘即做 Gate 2 视觉验收**：生成 PNG/MP4 后，用 `read_file` 看图检查脸、手、道具和伪字；发现瑕疵改英文提示词重新生成，再放进 `post.json` 或 `video-edit.json`。
4. **出处合规**：`post.json` 的 `source` 只写 `"宣发补绘（AI 生图）"` 或 `"AI 图生视频开场 CG"`，严禁把任何服务器 IP、用户名、远端路径或密钥写入作品包或 `manifest.json`。
