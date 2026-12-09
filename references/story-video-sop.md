# 全视频驱动「完整故事 → 选错进坏结局 → 结尾弹窗引导」通用 SOP（`story_be_cta`）

> **核心公式**：`前情铺垫与冲突爆发（全动态视频）` → `关键转折弹出 2–3 个选项，故意选错` → `演完选错代价与坏结局（BAD END）` → `结尾自然弹出 if_line 引导卡（可选配悬念尾镜）`。
> **核心理念**：观众先看进一个完整的故事并真正共情主角的付出与委屈，再在最关键的转折点亲眼看见“明明有好选项，为什么偏偏选了最憋屈的那一个”，最后在坏结局落槌的瞬间产生强烈的改写冲动，自然承接到 `if_line` 平台。

---

## 一、适用场景与节奏蓝图（推荐 35–55 秒，硬上限 60 秒）

适用于所有强戏剧冲突或抉择向题材：**豪门复仇 / 契约婚姻、悬疑推理、古风权谋、无限流生存、校园/职场逆袭、恋爱攻略**。

| 幕次 | `stage` | 时间占比 | 叙事任务 | 画面与声音要求 |
| --- | --- | --- | --- | --- |
| **第一幕：建人设与共情** | `story` | 20%–30% | 交代主角是谁、付出了什么、或手握什么隐藏底牌 | **前 3 秒零 Logo、零产品名、零弹窗**；全动态视频 + 原生对白/环境声 |
| **第二幕：冲突爆发** | `story` | 20%–25% | 对立面登场挑衅、背叛或危机压顶，把矛盾推到临界点 | 保持人物跨镜一致性；底部电影字幕，上部留白不压脸 |
| **第三幕：关键抉择（故意选错）** | `choice` | 10%–15% | 主角动摇瞬间，同一镜头切两态：`selected: null` 展示 2–3 个选项（2.5s）→ `selected: 0` + `sfx_click.wav` 故意高亮选错 | 选项 ≤ 14 字，一眼扫完；理想/反杀选项放在未选态留作遗憾钩子 |
| **第四幕：选错代价与坏结局** | `story` → `be` | 25%–30% | 演出选错后的惨痛后果、真相背刺，最后在绝境定格盖章 `BAD END` | `be` 段尽量不早于 18s 开始；配 `flash_white` + `sfx_impact.wav` 落印章 |
| **第五幕：尾声悬念 + `if_line` 弹窗** | `cta` | 12%–18% | 坏结局之后（可切 1 镜反转悬念角色/物件动态画面），底部安全区弹出毛玻璃 `cta_card` | **绝不演完好结局**；只提示「去 `if_line` 重选或写下你的剧情」 |

---

## 二、首帧锁脸 + 全视频驱动标准生产流水线（`100%` 动态视频）

为了避免纯文生视频跨镜头换脸、也彻底消除“静图 Ken Burns 放大像 PPT”的割裂感，统一采用以下四步流水线：

### Step 1：按题材定义视觉圣经与主角锚点（8188 `t2i`）
1. 在英文提示词开头先锁定**统一画风**（例如：`high-budget anime movie key visual, refined Korean manhwa luxury aesthetic, delicate luminous facial features, tasteful haute couture attire, dramatic film lighting`）与**全程禁字尾缀**（`no text, no letters, no numbers, no watermark, no speech bubbles`）。
2. 为每个核心角色生成 1 张正面/半身定妆锚点图（`assets/ref_<角色>.png`），落盘即用 `read_file` 做颜值与服化道验收；不满意立即加 `--seed <新整数> --overwrite` 重抽，**人物颜值与服装定型后再进分镜**。

### Step 2：逐镜生成锁脸首帧（8188 `edit`）
1. 以对应角色锚点图作为 `--ref`，在提示词用 `<ref_image_0>` 锁住长相、发型与服装，只描述这一镜的新机位、表情、动作和环境光影：
   ```powershell
   python scripts/media_gen.py edit `
     --ref "work/作品名/assets/ref_hero.png" `
     --prompt "In <ref_image_0>, place the same character in a rain-drenched financial street at midnight, holding a wet document folder, bowed head with tearful eyes. Keep her exact face, hairstyle and outfit. Full-bleed vertical 9:16, no black bars, no text." `
     --width 864 --height 1536 --seed 102 `
     --output "work/作品名/assets/frame_06.png"
   ```
2. 逐张用 `read_file` 验收首帧（检查无黑边、无多手指、无伪字、构图在 9:16 底部 22% 安全区上方留出脸部空间）。

### Step 3：逐镜生成 H3 原生有声动态视频（8189 `video`）
1. 把验收过的首帧喂给 `--first-frame`，用英文写清**镜头运动 + 动作幅度 + 角色原生中文台词 + 环境声效**：
   ```powershell
   python scripts/media_gen.py video `
     --first-frame "work/作品名/assets/frame_04.png" `
     --prompt "2D anime movie CG, vertical 9:16. Close-up of the dark-haired woman gripping a fountain pen with trembling fingers, signing the paper and placing her ring on the table. She looks up with restrained tears and says in Mandarin Chinese: 「好……这五年情分，今天两清。」 Ambient sound: crisp pen scratching paper and soft metallic ring clink." `
     --preset final --seed 204 `
     --output "work/作品名/assets/clip_04.mp4"
   ```
2. **重要操作规范（防 SSH 握手限流）**：
   - 批量生图/视频前，先用 `python scripts/media_gen.py sync-workflows` 单次拉取工作流到本地 `~/.xhs-vn-post/workflows/`；
   - 开启**唯一一条持久 SSH 隧道**（`ssh -N -L 8188:127.0.0.1:8188 -L 8189:127.0.0.1:8189 <host>`），在 `~/.xhs-vn-post/media.local.json` 中切换 `"transport": "http"` 顺序跑完所有镜头；全部完成后关闭隧道并恢复 `"transport": "ssh"`。
3. **落盘即检**：用 `sfx.probe()` 确认每段 `.mp4` 实测时长（通常 `5.1s` 左右），后续在 `video-edit.json` 中使用该视频的切点总时长务必 `<= 实测时长 - 0.3s`（若同一镜需要展示到结尾弹窗留白，可用前半段动态视频 + 末帧静帧或慢放/缩短）。抽中间帧用 `read_file` 核查人物口型与五官无崩坏。

### Step 4：用 `video-edit.json` 合成与原生混音
1. 顶层配置 `"sop_mode": "story_be_cta"`；
2. 每镜指定 `"video": "assets/clip_xx.mp4"`、`"clip_audio": true`（保留 H3 原生台词与环境声）、`"subtitle"` 与 `"speaker"`；
3. 关键转折段（`stage: "choice"`）在同一个视频镜头内按 `at: 0`（`selected: null`）和 `at: 0.55`（`selected: 0` + `sfx_click.wav`）切换状态，实现零剪辑跳帧的丝滑互动选错效果；
4. 运行 `promo_pack.py --workdir <目录> run` 自动完成混音、BGM 自动避让（ducking）、Playwright 高质感字幕/弹窗叠加与机检。

---

## 三、交付前双门禁检查清单

- [ ] **Gate 1 零背景路人盲测**：只把全部镜头的 `subtitle`、`choice_overlay`、`stamp` 和 `cta_card` 发给隔离盲测 subagent，确认陌生人能复述完整起承转合、明白为什么选错很憋屈，并有去 `if_line` 改写的冲动。
- [ ] **Gate 2 视觉与音轨检查**：
  - [ ] 使用 `read_file` 检查 `storyboard.jpg` 与 `review_sheet.jpg`：人物颜值统一、面部零遮挡、`choice_overlay` 与 `cta_card` 避开 9:16 底部 22% 与右侧 15% 平台 UI 遮挡区。
  - [ ] 实际试听 `promo.mp4`：H3 原生台词吐字清晰、音量均衡、BGM 不会压过人声、坏结局与点击音效踩点准确。
  - [ ] `promo_pack.py check` 全绿，且无任何未在 `number_notes` 登记的孤立数字。
