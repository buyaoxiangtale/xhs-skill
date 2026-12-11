# 画面提示词与分镜首尾帧

## 人物与参考图

每次生成都是一次独立请求。用原作姓名或跨镜一致的角色称呼，把角色和本镜可见的发型、衣着或配饰写在一起，再交代站位、视线、表情和动作。只写构图里看得见的特征。出镜的听者、背景人物和画外音的说话人分别核对；画外音的说话人留在画外时，只描述镜内人的反应。

有参考图时，在正文按实际输入编号说明每张图提供的内容。例如「图 1 提供 Evelyn 的长卷发和酒红礼服，图 2 提供 Nathan 的黑色短发和深色西装，图 3 提供餐桌与暖灯的位置」。手部特写则写「左边是 Evelyn 的酒红袖口和压住纸边的左手，右边是 Nathan 扣住文件夹的手和西装袖口。画框上沿截在两人手腕上方」。沿用首帧生成尾帧或视频时，用本次传入的首帧定位人物，重新说明谁保持姿势、谁改变了什么。重绘或重抽时保留这些人物信息。

## 先决定视频的输入

- **先过首帧。** 签字、取下戒指、推文件等精准手物交互，严格构图或双人站位，以及无对白或画外音镜头的首尾帧锁定，都要先验收一张明确的起手画面。通常用 `prompt_frame` 和 `refs` 出图。要沿用上一镜尾帧作为起点时，写 `last_frame_from` 并省略 `prompt_frame`。两者一起写时，上一镜尾帧参与生图，得到一张新的起始构图。
- **关键道具要可读。** 在 `prompt_frame` 与 `props` 写清观众要辨认的特征和状态。若某个名字、数字或界面状态承载剧情，预先合成实际需要读到的内容，按成片裁切验收。
- **按情绪的可见来源取景。** 小屏上需要读脸就用近景；转折由距离、群体行动或道具变化表现时，给这些信息留出画面。按[本镜意图](director-storyboarding.md#四按本镜意图写表演)决定角色是否流露或掩饰情绪。
- **适合秘塔多图直传。** 单人情绪反应、胸口以上能看清眼睛和嘴的口型镜，以及构图简单且无精准交互的镜头，可只写 `video_refs`。按需要选正脸、同场服装和空镜，另有关键构图参考时再加一张，通常总共 2–4 张。带 WAV 的口型镜会按参考重构画面，严格续接或锁终点的镜头用 `lip_sync: false`，原声在剪辑时加入。
- 以 9:16 成片裁切为准验收。眼睛、视线落点和手物交互放在画面中上部，底部 25% 与右侧 15% 留给字幕和平台控件。采用 2:3 或其他比例出图时，先用实际的 9:16 裁切验焦点和留白。

## 五类资产的写法

### 全身锚点 `ref_<name>_full.png`

按画风、年龄与体型、发型与五官、服装从衣领到鞋的材质和轮廓、正面站姿、平光和背景填写。

```text
[Character name], [visual style], [age and build, facial features, hairstyle and fixed accessories],
[full outfit silhouette, materials and shoes]. Front-facing neutral standing pose,
empty hands, full body visible from head to toe. Even studio lighting, plain
light-gray background, sharp throughout, no depth blur, no text.
```

### 正脸锚点 `ref_<name>_face.png`

只传全身锚点。用正面胸像确认五官比例、瞳色、耳饰和衣领，保留中性微表情与自然闭嘴。哭、怒和大笑放到各自的情节镜头。

```text
Head-and-shoulders portrait of [character name]. Use the full-body reference for
[recognizable facial features, hairstyle and collar]. Neutral expression, mouth closed.
Even soft light, plain light-gray background, no text.
```

### 场景空镜 `bg_<scene>.png`

给出时间、主光位置和方向、冷暖关系、机位与焦段、空间前中后层和固定陈设（**从左到右按空间顺序点名家具与窗门位置**，供正反打镜头锁定轴线）。有人与道具的后续镜头会沿用这些方向光与位置，避免人脸「贴纸平光」。同一机位衍生优先用 `edit` 微调，反打机位单独出空镜并列出从左到右的陈设。

```text
[Room and time of day], [camera height and lens framing].
[Foreground, middle ground, background and fixed furniture].
Cool moonlight from the left window, warm amber lamp on the right.
Empty room, no people, a clean dark lower third, no text.
```

### 分镜首帧 `prompt_frame`

按六段写同一张静止画面，依次明确参考职责、景别和留白、动作起手姿态、视线与微表情、道具静止位置、光影与无字。

```text
Image 1 defines Evelyn's long dark hair and burgundy dress. Image 2 defines the
dining room and table lamp. Evelyn sits on the left, facing right. Frame her
from the waist up at table height. Eyes and key action placed in the upper-middle
third; lower 25% and right 15% kept clean and uncluttered for subtitles and UI.
Evelyn holds a pen just above the paper. She looks down, mouth closed.
The page lies flat inside a cream folder, aligned with the table edge.
Keep the light direction, shadow and color temperature from the room reference.
No text, no watermark, no speech bubbles.
```

将示例中的参考称呼替换成对应接口的编号。「手握着笔悬停在纸上方」是定格，把「先签字再放下戒指」留给 `prompt_video`。编译会拦截 `and then`、`while speaking`、`继续说` 等明显的过程词，验图时还要核对姿态与留白。

### 分镜尾帧 `prompt_end_frame` / `end_frame`

用本镜已验收的起始图 `frame_XX.png` 做 `edit`，首图只承担同一机位、焦段、景别、构图、家具及光影的锚定。沿用上一镜尾帧直接开拍时，就用那张已验收的起始图。脸、发型、服装与背景保持一致，改动范围限于动作终点、手和道具的位置及表情。

```text
Keep the exact camera angle, lens framing, background furniture, lighting,
hair and outfit as [reference]. Only update the end-of-action state:
[character name, visible identifying detail, final hand and prop positions,
final expression if visible]. No camera shift, no new objects, no text.
```

`prompt_end_frame` 只填方括号里的终点描述，批跑会自动加上固定约束，用本镜首帧作为唯一参考生成 `frame_XX_end.png`。`end_frame` 用于填写已经完成同样验收的终点图路径。用 `run-jobs --shot V5 --through first-frame` 验起手图，再用 `--through end-frame` 出终点图并逐项对比。尾帧需要重抽时，用 `--through end-frame --overwrite` 复用现有首帧。两张图通过后运行不带 `--through` 的命令提交视频。

## 参考图编号

| 接口 | 称呼 | 顺序 |
| --- | --- | --- |
| ComfyUI `edit` | `<ref_image_0>` | 当前工作流接一张参考图 |
| OpenAI `edit` | `Image 1`、`Image 2` | `refs` 顺序或命令行 `--ref` 的传入顺序 |
| 秘塔 H3 `video` | `图片1`、`图片2` | 起始图、`video_refs` 各图、终点图，跳过省略的输入 |

首帧和 `video_refs` 同时存在时，`video_refs[0]` 是图片2。编译输出的 `media_jobs.json` 中，逐镜 `image_roles` 给出数字、实际上传角色和路径。编译检查越界图号，验收人仍需对比每张图的内容与提示词指派的职责。秘塔中文镜头配合道具的 `appearance_zh`，英文生图和 ComfyUI 英文视频使用 `appearance`。

## 秘塔 MiniMax-H3 原生方言与动作节奏

`scripts/metaso_h3.py` 会按镜头模式自动包装 H3 原生方言，并在末尾强制追加 `non_diegetic_music: N/A`（防止视频模型自配 BGM 与剪辑音轨打架）：

- **首帧 / 首尾帧静音模式（3 段式）**：`integrated_multimodal_description`、`overall_soundscape`、`non_diegetic_music: N/A`。
- **多图参考 / 音频对口型模式（6 段式）**：`subject_definitions`（把 `speaker` 绑定为 `<Subject 1>`，把 `silent_on_screen` 角色锁定为 `lips remain closed`）、`summary`、`retention_analysis`、`detailed_description`（口型镜自动注入 `<d>[Chinese] ...</d>`）、`overall_soundscape`、`non_diegetic_music: N/A`。

写单镜 `prompt_video` 时遵循三条动作铁律，彻底告别「静态呼吸 PPT」：

1. **显式三拍秒数预算（3-Beat Timing）**：把 3–5 秒镜头拆成「起手 → 触发/施力 → 落定」三段（如 `0-1.0s ...；1.0-2.4s ...；2.4-3.6s ...`），每拍只放一个清晰动作。
2. **四步接触因果（Contact Causality）**：凡涉及手与道具交互（签字、扣手机、推文件夹、递酒杯），必须写清 **靠近 → 触碰 → 施力 → 物体变化**，避免手悬空或物体瞬移。
3. **H3 情绪反应配方**：无台词或听者反应镜，按 **触发事件 → 1 个精准情绪词 → 2 处可见破绽（眼神、指节、肩颈、呼吸）→ 1.5s 落定** 来写，并在 `silent_on_screen` 填上不说话的出镜角色名，锁死 `lips remain closed`。
