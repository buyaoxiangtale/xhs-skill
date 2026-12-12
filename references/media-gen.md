# 私有 ComfyUI 生图 / 改图 / 9:16 有声视频生成

当原作缺少封面、背景、角色差分表情或 9:16 动态开场 CG 时，Agent 可通过 `scripts/media_gen.py` 调用你本机配置好的私有 ComfyUI 服务（生图 `:8188`、视频 `:8189`），**所有服务器 IP、账号与远端路径均保存在仓库外置文件中，绝不进入 Git 开源仓库**。

## 秘塔 MiniMax-H3 图片与配音参考

在外置私有配置设置 `video.provider: "metaso"`，或在 `video` / `run-jobs` 上用 `--provider metaso`。将 `METASO_API_KEY` 放在本机环境变量或外置私有配置同级的 `.env`。默认 `480p`、`9:16`，默认开启 Context IR。清晰度可用 `--resolution 768P`、`--resolution 1080p` 或 `--resolution 2K` 切换。

```powershell
python scripts/media_gen.py --config "$env:USERPROFILE/.xhs-vn-post/media.metaso.json" video `
  --first-frame "作品目录/assets/frame_09.png" --audio "作品目录/assets/voice_v09.wav" `
  --prompt-file "作品目录/镜头提示词.txt" --duration 5 --resolution 480p `
  --output "作品目录/秘塔试片/V9_480p.mp4"
```

H3 可以直接用人物定妆、服装、空镜或道具参考生视频。重复传入 `--ref`，在提示词里用「图片1」「图片2」写清每张图的用途。下面让图片1管人物，图片2管场景，WAV 管对白。

```powershell
python scripts/media_gen.py --config "$env:USERPROFILE/.xhs-vn-post/media.metaso.json" video `
  --ref "作品目录/assets/ref_adrian_face.png" --ref "作品目录/assets/bg_penthouse_night.png" `
  --audio "作品目录/assets/voice_v09.wav" --prompt "图片1是 Adrian 的脸与发型，图片2是深夜顶层公寓。拍胸口以上近景，他看向手上的手机。" `
  --duration 4 --resolution 480p --output "作品目录/秘塔试片/V9_多参考.mp4"
```

- 普通参考图传作 `reference_image`。图片编号按 `--first-frame`、各 `--ref`、`--last-frame` 的顺序。三类图合计最多 9 张。只放当前镜头用得到的图，通常每项用途选一张清楚的参考。
- 带 WAV 时，用 `reference_audio`，音频须在 2–15 秒。若同时给了 `--first-frame`，该图以图片1作为构图参考，H3 会重新构图。`--last-frame` 适用于无音频参考的请求。需要明确控制一张起始或终点画面时，可以用首帧或尾帧搭配人物参考图，把配音留到剪辑。
- 批跑只为口型镜（`lip_sync: true`）上传配音。短于 2 秒的口型 WAV 在请求中垫尾到 2.1 秒。画外音镜照常把原 WAV 加进剪辑，秘塔默认只生成画面。生成素材按 `clip_seconds` 和上传音频的时长向上取整，至少 4 秒。
- 批量制作的直传图写到单镜 `video_refs`。可以同时使用 `prompt_frame`、生图 `refs` 和视频 `video_refs`，逐镜看 `media_jobs.json` 的 `image_roles`。需要强制续接或锁动作终点时，用画外音。`prompt_end_frame` 的工作方式和分步验收命令见[出图与首尾帧规范](prompt-craft.md)。

- `scripts/metaso_h3.py` 将分镜提示词包装为 H3 原生 3 段式（首帧/首尾帧静音）或 6 段式（多图参考/音频口型）方言。只有音频口型镜绑定 `speaker`（`<Subject 1>` + `<d>[Chinese] ...</d>`），画外音说话人不会自动入画。仅对明确填写的 `silent_on_screen` 角色追加 `lips remain closed`。使用 `non_diegetic_music: N/A` 避免与剪辑配乐冲突。
- 推荐 **先 480p 试跑 → 过 Gate B → 再 1080p 覆盖升级**：
  ```powershell
  python scripts/media_gen.py --config "$env:USERPROFILE/.xhs-vn-post/media.metaso.json" run-jobs --jobs "作品目录/media_jobs.json" --resolution 1080p --overwrite
  ```

输出旁的 `*.metaso.json` 记录异步任务 ID 和用量。因断线或轮询超时需要恢复时，用原命令、原素材和同一输出路径继续。测试新分辨率时用新的输出文件名。生成视频和提示词账本保存至本地。[秘塔 H3 API 文档](https://metaso.cn/minimax-h3/api-docs)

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

> 所有生成命令均支持可选 `--seed <非负整数>`、`--style-id`、`--shot-id` 和 `--dialogue`。`--style-id` 从 `config/visual_styles.json` 注入画风锁，并拒绝 Prompt 里的跨画风词。角色身份、可见特征和动作归属写进每次提交的 `--prompt` 或提示词文件，写法见[人物与参考图](prompt-craft.md#人物与参考图)。成功后在输出文件同一目录追加 `generation_ledger.jsonl`，可从 `prompt_sent` 核对实发正文。

把 `image.provider` 设为 `openai` 后，`t2i` / `edit` 走 `image.openai`（默认模型 `gpt-image-2.6-sunburst`，草稿模型 `gpt-image-2.6-flare`）。`api_key` 留在外置私有配置或 `${XHS_IMAGE_API_KEY}`，不要写入仓库。`edit` 的 `--ref` 可以重复，按顺序作为 `image[]` 上传。默认 `provider` 仍是 `comfyui`。

```powershell
python scripts/media_gen.py extract-frame --video assets/clip_04.mp4 --at tail --output assets/frame_04_tail.png
python scripts/media_gen.py video --first-frame assets/frame_05.png --last-frame assets/frame_05_end.png --audio assets/voice_v05.wav --prompt-file v5.txt --dialogue "好……这五年的情分，今天两清。" --output assets/clip_05.mp4
python scripts/media_gen.py audit-clips --dir assets --output clips_audit_sheet.jpg
python scripts/media_gen.py run-jobs --jobs "作品目录/media_jobs.json" --shot V5
```

`video.t2v.audio_upload_endpoint` 默认 `/upload/image`（表单字段 `image`，兼容 ComfyUI）。服务端要求独立音频上传时改成 `/upload/audio`（表单字段 `audio`）。`run-jobs` 会把清单里的 `style_id`、`dialogue`、`audio`（需在 `video.t2v` 配置 `audio_node`）原样传给每一镜，并按 `clip_seconds`（已含倍速与安全余量）和 `video.t2v.fps` / `frame_step` 自动换算生成帧数 `length`，避免超长台词截断或短镜浪费算力。输出文件已经存在时会跳过，加 `--overwrite` 才重抽。`XHS_IMAGE_BASE_URL` 可以以 `/v1` 结尾，生图地址不会再拼成 `/v1/v1`。响应里有 `b64_json` 就解码，只有 `url` 时再下载，下载地址不附带 API Key。`default_complexity` 留空时不把 `complexity` 放进请求；`t2i` 和 `edit` 都可以用 `--complexity` 覆盖。画风锁按词边界检查，`no 3d render` 这类否定句不会被当成跨画风词。

上传回执只能验证文件已进入 ComfyUI 输入目录。H3 的 `MiniMaxH3ImageToVideo`（FL2VA）接收首尾帧，音频参考使用另一套 Ref2VA 权重和 `MiniMaxH3ReferenceToVideo` 节点。原生 Ref2VA 需要配置 `audio_vae` 和 `ref_audios`，并在提示词中使用 `<Audio 1>`。通用 `audio_node` 只适用于输入字段与该配置相符的工作流。正式更换工作流前，先用一张参考图和一句台词验证实际产出，并在剪辑时保留已验收的原始 WAV。 [ComfyUI 原生工作流](https://docs.comfy.org/tutorials/video/minimax/minimax-h3-native)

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
  --prompt "Mina is the woman with a short black bob and a blue cardigan in <ref_image_0>. Keep Mina's face, clothing and framing. Her eyes widen and fill with tears as she looks to the left." `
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
  --prompt "2D anime visual-novel CG, 9:16. Match Mina's short black bob and blue cardigan to the first frame. She stands to the left of the emergency room window and turns sharply toward the ringing phone on the right. Rain falls outside. Ambient: distant thunder and clock ticking." `
  --preset final `
  --output "work/作品名/assets/01_hook.mp4"
```

---

## 三、提示词与审美规范

1. **提示词用详细的英文书写**（服务端提示词放大器已关闭，细节描述越具体成片越稳）。
2. **明确要求无字底图**：文生图/改图封面提示词末尾加上 `no text, no watermark, no speech bubbles, clean composition`，后期统一交给 `compose_screens.py` / `promo-pack` 的思源宋体/鸿蒙黑体排字。
3. **落盘即自审**。查看实际 PNG 或视频片段，核对脸、手、道具和伪字。按[视觉自审与返工](visual-review.md)修正失败素材，复看后再放进 `post.json` 或 `video-edit.json`。
4. **出处合规**：`post.json` 的 `source` 只写 `"宣发补绘（AI 生图）"` 或 `"AI 图生视频开场 CG"`，严禁把任何服务器 IP、用户名、远端路径或密钥写入作品包或 `manifest.json`。
