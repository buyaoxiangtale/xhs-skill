# 全视频故事 SOP（`story_be_cta`）

目标只有五个：画风不飘、人脸不换、动作不诡异、前后镜接得上、台词和字幕是同一句。

结构仍是：完整故事 → 关键处故意选错 → 演完坏结局 → 结尾弹出 `if_line` 引导卡。推荐 45–65 秒（紧凑版 35–45 秒），上限 75 秒。前 3 秒不出现 Logo 和产品名。

这份文档是全视频模式唯一的顺序总纲。其他入口只指向这里，不再另写一套流程。

## 零、6 步主流程（不可跳过）

1. **理解稿。** 作者讲清谁想做什么。定稿后封存，不再拿它帮自己核对剧本。
2. **剧本。** 台词、选项、印章、引导卡只写进 `storyboard.json`。下笔前先读[AI 导演分镜编写规范](director-storyboarding.md)并过写稿红线与节奏红线（编译会硬拦截：总时长 ≥ 30s 前 15 秒无正脸口型、连续 3 镜 > 4s 无真实 `cuts` 站桩、`be` 段旁白说教、同素材 `< 1.28x` 伪切、同段中途换 `context_hook`、`> 1.05s` 静态图冻帧、无对白静默占比 `> 30%` 或功能段超时、跨段原地复用同素材、`hook` 危机开场缺负面表情禁令，以及 `last_frame_from` 同机位连拖进静音尾段）。每镜写 `on_screen`，只描述观众看见的人，例如「一位未报姓名的黑发西装男」。跑 `compile_storyboard.py`，编译通过后再往下。
   **改稿范围（盲测收敛护栏，第 2–3 步直到第 4 步用户明确点头）。** 每次迭代只允许修改 `storyboard.json`，然后重新运行 `compile_storyboard.py`。编译会自动更新同目录的 `video-edit.json`、`media_jobs.json`、`blind_review_timeline.md`。剧本未定稿前，严禁顺手修改 `post.json`、`作品理解稿.md` 或其他无关文件。
3. **时间轴盲测。** 不看理解稿。只把编译出的 `blind_review_timeline.md` 交给隔离盲测。这份稿按时间列出每镜画面里是谁、字幕、选项、印章和引导卡，不含提示词和隐藏人设。盲测可以挑刺，但必须先分成阻断级和提醒级，再决定打不打回。
   **三问因果自测（盲测必答，任一答不上来直接判定阻断）：** ① 谁想要什么、眼前卡在什么死局？② 选错后哪个具体道具/动作引发翻车？③ 坏结局停住时为什么憋屈、换另一条路能怎么翻盘？
   **阻断级（必须打回重改）：**
   1. 陌生人无法理解主线冲突或结局。
   2. 结尾人物彻底没有前文铺垫。只出现在选项按钮里不算铺垫。
   3. 明显的 AI 说明书腔，例如「他的××叫某某」。
   4. `compile_storyboard.py` 语速或规则校验报错。
   **提醒级（不打回，记录留给用户裁定）：** 局部措辞能否更顺口；40 秒短片中观众可自然脑补的轻微跳跃；画面细节在纯文字时间轴中不够具象；以及其他微瑕。
   **自动返工硬上限：最多 2 轮。** 只有阻断级才返工。每一轮只改 `storyboard.json` 并重新编译，然后重测。提醒级不触发返工：当前没有阻断级时，立刻停止自动修改，带着这些记录进入第 4 步。出现阻断级时，最多自动返工并重测 2 轮。第 2 轮盲测后若仍有未解决的分歧或提醒级意见，同样立刻停止自动修改，进入第 4 步。把当前 `blind_review_timeline.md` 连同盲测剩下的争议点一并交由用户拍板，由用户决定直接通过，或按指定意见微调。
4. **用户审剧本。** 把当前 `blind_review_timeline.md` 给用户看；若还留着争议点或提醒级意见，一并列出。用户未明确点头前，禁止调用 `media_gen.py` 出任何定妆、首帧或视频。点头前的微调仍只改 `storyboard.json` 再编译。
5. **配音、重编译，再过门禁生成。** 用户点头后分两段做。估算秒数不能拿去生视频。
   **5a（配音与重编译）。** 先跑 `tts_cosyvoice.py`，生成并试听验收所有对白 WAV。某一镜不满意时，用 `--shot V5` 只重配这一镜。全部通过后重新编译，把 `audio`、实测 `seconds` 与 `clip_seconds` 刷进 `media_jobs.json` 和 `video-edit.json`。参考素材已齐时，可同时加 `--check-refs`。
   **5a.5（Animatic 节奏预演，零视频额度损耗）。** 配音重编译后，立刻跑 `promo_pack.py --workdir "作品目录" animatic`，用静图/定妆图 + 真实 WAV + 字幕 + 选项卡合成 `out/video/animatic.mp4`。先听全片节奏、停顿、切镜密度和因果是否顺畅，确认无硬伤再花额度跑 H3 视频。
   **5b（Gate A → 媒体生成）。** 按[出图与首尾帧规范](prompt-craft.md)准备人物和场景参考，素材齐备后用 `--check-refs` 编译。对照本镜实际素材过 Gate A，按镜头类型验收起始图、终点图或多图职责，再跑视频。秘塔分镜试跑用外置秘塔配置和 `--resolution 480p`。随后过 Gate B、Gate C。
6. **用户审成片。** 用户看过完整成片并明确同意后，才进入发布。

## 一、单一数据源

台词、选项、印章、引导卡、镜长和 Prompt 只写在工作目录的 `storyboard.json`。顶层只有一个 `style_id`。

### 写 storyboard.json：写稿 5 条红线（附正反例）

写台词和镜长时先过这五条。第 3 步只把主流程里的阻断级打回重改；措辞顺口、观众能脑补的轻微跳跃、纯文字时间轴不够具象，记成提醒级，不在盲测里无限改。第 5 条的过密和口型留白，编译会直接报错，报错即阻断。

1. **禁止突然蹦出前面没铺垫的身份、继承权或旧仇。** 观众上一秒还不知道的设定，不能在这句里当既成事实甩出来。前面没铺过，这句自己就要把因果关系说完。
   - 反例：前面只演了签字和抢婚礼，下一句突然是「她家族内鬼早就把继承权转空了」。
   - 正例：「她名下那份继承，上个月就被家里的人转空了。她签完，什么也带不走。」
2. **禁止说明书式台词。** 不要用「他的××叫某某」给观众上课。写成这个人此刻压着情绪会说出口的那句。
   - 反例：「他的商业死对头叫 Adrian。这通电话，我到现在没打出去。」
   - 正例：「Adrian 的号码我存了五年。再打出去，Nathan 今晚就输。」
3. **结尾反转或悬念之前，必须先埋下因果和动机。** 后面出现的人，要答得上「为什么是他、他能改变刚才那个选择的什么」。只报一个名字不算埋上。
   - 反例：选项里写了 Adrian，结尾他拿着电话出现，前面没有任何一句说明这通电话能翻盘。
   - 正例：抉择前她已经说清，这通电话打给会让 Nathan 丢掉这单的人；结尾他接起来，接的就是这句。
4. **`lip_sync: true` 的镜头必须看清脸和嘴。** 用胸口以上或 3/4 近景，让眼睛和嘴都在画面里。多图直传时把这个景别写进 `prompt_video`。手部、桌面、戒指、文件夹特写用画外音。
   - 反例：笔尖停在纸上的桌面特写，同时 `lip_sync: true`。
   - 正例：胸口以上的 3/4 近景，嘴还没张开，这一镜再设 `lip_sync: true`。
5. **按中文语速定镜长。** 大约 3.5–4.5 字/秒，再加 0.8–1.2 秒停顿。字少不要把镜头拉空，字多不要塞进念不完的秒数。标点不算字。连续的英文或数字按字母数的一半向上取整，至少算 1 个字，所以 Adrian 大约算 3 个字。镜长允许 0.4–6.0 秒。镜头写了 `audio` WAV 时，编译从音频起点量到最后一个有效声音，再加 0.15 秒气口。面向中文平台时，台词里的人名尽量用中文；保留英文名就要先用 `cast` 里的音色听过中英混读。
   - 反例：11 个字的口型句给 5.8 秒，说完还对着镜头发呆；20 个字塞进 2.5 秒，后半句念不完。
   - 正例：11 个字大约落在 3.2–4.4 秒。先按字数定秒，再在这个范围内选情绪，不要为了「酝酿」把短句硬拉长。
   - 编译只检查 `choice`、`cta` 以外的有台词镜头：超过 6.5 字/秒报错。`lip_sync: true` 时，镜长比「字数 ÷ 4.5 + 0.8 秒」还长出 2.2 秒以上，也报错。选项和引导卡不是连续念白，不套这条。

```powershell
python scripts/compile_storyboard.py --input "作品目录/storyboard.json"
python scripts/compile_storyboard.py --input "作品目录/storyboard.json" --check-refs
```

它写出同目录的 `video-edit.json`、`media_jobs.json` 和 `blind_review_timeline.md`。盲测和第 4 步审剧本只用最后这一份。不要手改剪辑稿里的字幕去迁就另一份 Prompt。

每个镜头的 `refs` 必须是工作目录里的相对图片路径，不能写绝对路径，也不能用 `..` 跳出目录。默认只提示还不存在的参考图。加上 `--check-refs` 时，缺图会让编译失败。上一镜的尾帧 `clip_xx_tail.png` 可以先写进 `refs`，编译时不要求这张图已经落盘。

秘塔 H3 的单镜 `video_refs` 按顺序传给视频模型，使用同样的相对路径规则。写了 `video_refs` 的镜头可省略 `prompt_frame`，直接让 H3 按人物定妆图、服装或空镜生成。提示词写明图号和用途。需要延续特定构图、手部位置或道具状态时可保留 `prompt_frame`，用 `refs` 合成分镜图，再按需加 `video_refs` 补身份细节。[素材编号与首尾帧限制](media-gen.md#秘塔-minimax-h3-图片与配音参考)

单镜可选 `complexity`、`frame_seed`、`video_seed` 与 `last_frame_from`。动作终点用已有的 `end_frame` 图片路径，或用 `prompt_end_frame` 描述要生成的静止状态。编译后的 `image_roles` 可以核对秘塔实际图号。

画风预设在 `config/visual_styles.json`。`media_gen.py` 会在请求前拼上该画风的正向锁和排除词。分镜 Prompt 里禁止再写另一套画风的词。例如锁了 `kr_manhwa_luxury` 时，不能写 `photorealistic`、`DSLR`、`bokeh`、`porcelain skin`。

## 二、资产制作

全身、正脸、空镜、首帧和尾帧使用[五类提示词模板](prompt-craft.md)。首帧验收按成片 9:16 检查眼睛和关键动作，生成底图时，底部 25% 与右侧 15% 保持简洁，给后期排字留空间。叠字后另查成片，核心文字避开底部 22% 与右侧 15% 的平台控件区。

1. **定妆全身** `ref_<name>_full.png`：浅灰纯色背景、正面平光、自然站立、不拿道具。用 `t2i`。Gate A 确认这张脸可以继续用，再往下做。
2. **正脸** `ref_<name>_face.png`：只参考全身锚点，锁五官、瞳色、发型和固定配饰。
3. **三视图** `ref_<name>_turnaround.png`：只参考全身锚点。正面、90° 侧面、背面等高并排。Prompt 写明 `no labels, no arrows, no annotations, plain solid background`。
4. **换装** `ref_<name>_outfit_<tag>.png`：不是每条片子的必做步。只有跨到另一个时间才出新服装，并且同时参考全身和正脸。同一 `scene_block` 里，同一角色只能引用同一张服装图。换装必须换新的 `scene_block`，并写「次日」「第二天」「翌日」「几天后」「天亮」或「次晨」。同一夜、当晚、片刻后不能当作换装理由。编译对不上就直接报错。禁止在同一张复杂场景里又换装又换景。
5. **空镜和道具**：每个会重复出现的场景先出无人空镜 `bg_<scene>.png`。同一场的镜头都把这张空镜放进 `--ref`。跨镜道具写在 `storyboard.json` 的 `props` 里，编译时会附进该镜的生成清单。

正脸和三视图从最初的正面全身派生，换装同时对照全身与正脸。本镜尾帧从已验收的本镜首帧局部修改，保持同一机位、景别、陈设和光影。

生图可以用 ComfyUI，也可以把 `image.provider` 设为 `openai`，用 `gpt-image-2.6-sunburst`（定稿 `quality=high`）或 `gpt-image-2.6-flare`（草稿）。`--ref` 可以重复。单人镜头传正脸、服装和空镜；双人镜头再加第二张脸，并把 `--complexity` 设为 `high`。Prompt 按顺序写清每张图的职责：`Image 1 is Character A... Image 2 is Character B... Image 3 defines the room.`

每次 `t2i` / `edit` / `video` 成功后，都在输出目录追加 `generation_ledger.jsonl`，记下实际发出的 Prompt、参考图哈希、`--dialogue` 和种子。

## 三、景别、口型和动作

45–65 秒成片里，正脸或近景开口最多 **4 镜**（编译上限 4 镜），优先给到冲突转折与情绪爆点句。`lip_sync: true` 的构图见第一节红线第 4 条；**秘塔模式下，`close`/`closeup`/`medium` 带对白镜头必须设 `lip_sync: true`，除非是背影/侧影并显式标注 `mouth_visible: false`**，防止正脸露嘴却不张嘴的穿帮。双人同框时，把不说话的出镜角色写进 `silent_on_screen`，锁死 `lips remain closed`。

其余画外音或反应镜头可以用以下景别（45 秒以上全片建议切镜密度 **≤ 3.0 秒/刀**，核心道具如手机亮屏、协议、戒指必须在画面中清晰可见；坏结局段优先用角色第一人称失落收尾，严禁播音员式旁白念稿）：

- 3/4 侧脸中景
- 过肩镜头：说话人的背或侧影，加上听的人的反应
- 手、笔、戒指、文件夹、酒杯的局部，台词只烧字幕，视频本身不带人声

禁止连续两镜用同一个 `shot_size`。编译脚本会拒绝。

首帧只画动作开始前的那一瞬间。不要在首帧里写“正在签字”“刚把戒指放下”“正在甩协议”。

前 3 秒直接抛冲突动作。单镜大约 1.2–2.5 秒，一句台词可以切 2–3 个景别不同的子镜头。发型、耳环、衣领、光影是不变量。眼神、抬头、轻推文件才是变量。视频提示词只写看得见的动作和表情，不写台词，也不写“不要说话”或配音说明。

要沿用上一个素材片段的结尾时，可以抽尾帧：

```powershell
python scripts/media_gen.py extract-frame --video assets/clip_04.mp4 --at tail --output assets/frame_04_tail.png
```

`run-jobs` 遇到 `last_frame_from` 时会抽取上一镜原始素材的尾帧 `clip_xx_tail.png`。省略 `prompt_frame` 时，它直接作为下一镜起始图。有 `prompt_frame` 时，它参与 edit 参考，`refs` 已有时自动去重。前镜有裁短、多刀、变速或构图裁切时，另核对成片实际切出画面能否接上。秘塔口型镜即使使用单独生成的首帧，上传的角色也是构图参考。需要严格续接或锁动作终点时，用 `lip_sync: false` 并在剪辑贴独立配音。ComfyUI 的尾帧输入需要配置 `last_frame_node`。`complexity` 和 `frame_seed` 用在分镜图上，`video_seed` 用于支持该参数的视频工作流。

换了时间和地点时，要么改成同一晚、同一色温的空间，要么在切过来之前加不超过一行的时间标，并给 0.3 秒叠黑。

## 四、镜长和声画衔接

不要把全片切成一模一样的 5 秒。编译接受 0.4–6.0 秒，常用节奏是 1.2–2.5 秒。6 镜以上如果镜长全相同，编译直接报错。对白镜还要先落进第一节红线第 5 条。短句不要为了酝酿硬拉长。

剪辑默认 `clip_audio: false`，使用独立配音。台词先按 `cast` 里的固定 `voice_id` 生成 16-bit WAV。镜头填写 `audio` 后，编译会写进剪辑稿，并按实测时长加 0.15 秒气口回填 `seconds`。无对白的镜头省略 `audio`。同一段视频上的后一刀按倍速承接上一刀用掉的素材，不要手写 `start`。倍速后的入点加本刀时长如果超出原素材，剪辑直接报错，避免尾部冻帧。音效绑 `on_choice_select` 或 `on_stamp_enter`，不要手算秒数。配乐是全片一条连续 BGM，人声用侧链压低。`music_drop` 可以写 `true`（段首骤停）、一个秒数，或 `on_choice_select` / `on_stamp_enter`，音乐在那个时刻停 0.35 秒。`camera` 可以写 `punch_in`，`speed` 可以写 1.25–1.35，转场可以写 `flash_black` 或 `whip_pan`。

配音用阿里云 Qwen-Audio 3.1。可选音色在 `references/qwen_tts_voices.json`，`cast` 里的每个角色必须声明 `gender`（`female` / `male`）并匹配 `voice_id` 对应音色的性别，编译与合成都会硬拦截性别错配。声音设计音色走 `qwen-audio-3.1-tts-plus`，系统精品音色走 `qwen-audio-3.1-tts-flash`，四个旗舰音色默认走 plus，也可以改成 flash。合成只传正向表演指令（支持 `cast.instruction` 与单镜 `shot.instruction` 逐句覆盖）。省略 `--rate` 时用语速表里的 speed。先生成并试听验收所有对白 WAV，再编译 `storyboard.json` 把 `audio` 与实测时长透传进 `media_jobs.json`。密钥从环境变量 `DASHSCOPE_API_KEY` 读取。工作区接口再加 `DASHSCOPE_WORKSPACE_ID`。

秘塔 H3 批跑只给 `lip_sync: true` 的口型镜发送 WAV。`lip_sync: false` 的画外音保留在剪辑稿中，默认生成静音画面。秘塔参考 WAV 须为 2–15 秒。短于 2 秒的口型 WAV 只在请求中垫尾到 2.1 秒，剪辑继续使用原 WAV 及实测镜长。秘塔生成素材按请求需求向上取整，至少 4 秒。需要终点明确上屏时，Gate B 同时观看原素材和剪辑出点，核对动作在保留的片段内完成。使用私有 ComfyUI 时，音频驱动须由其工作流提供 `audio_node`。[秘塔与 ComfyUI 接入](media-gen.md)

未在配音后重跑 `compile_storyboard.py`，禁止执行 `media_gen.py run-jobs`。估算秒数不能代替实测对白。

```powershell
python scripts/tts_cosyvoice.py --input "作品目录/storyboard.json"
python scripts/tts_cosyvoice.py --input "作品目录/storyboard.json" --shot V5
python scripts/compile_storyboard.py --input "作品目录/storyboard.json"
python scripts/audit_audio.py --wav "作品目录/assets/voice_v01.wav" --expect speech
python scripts/media_gen.py --config "$env:USERPROFILE/.xhs-vn-post/media.metaso.json" run-jobs --jobs "作品目录/media_jobs.json" --resolution 480p
```

对白里的英文名要先听一遍；中英混读发硬时，改成中文名或减少停顿标点。生成结果是 24000Hz、16-bit wav。

- **音色白名单 / 黑名单**：角色剧情戏优先选表演型音色（如 `longanlingxin_v3.1`、`aliyun_vd_female_mature_gentle`、`aliyun_vd_male_young_cold_low` 等）并填写 `instruction`；禁用播报/新闻/客服/主持类音色（如 `longanfengyue_v3.1`），`tts_cosyvoice.py` 检视报告会自动标黄提醒。
- **480p 试跑 → 1080p 成片升级**：先用 `--resolution 480p` 跑完全部镜头并过 Gate B；确认表演和口型全部通过后，再按需升级关键镜头或全片至 1080p：
  ```powershell
  python scripts/media_gen.py --config "$env:USERPROFILE/.xhs-vn-post/media.metaso.json" run-jobs --jobs "作品目录/media_jobs.json" --resolution 1080p --overwrite
  ```

仍需要原声衔接时，`video-edit.json` 的段上可以写：

- `audio_lead_in`：本段原声提前进入上一段结尾（J-cut），例如暴雨声提前 0.4 秒
- `audio_tail`：本段原声在下一段画面开头再留一点（L-cut）

第一段不能 lead-in，最后一段不能 tail。一段里有多个 `cuts` 时，lead-in 只提前第一条原声，tail 只延长最后一条原声。切入点加上提前量和延长量不能超过该片段的实测时长。没有 `clip_audio: true` 时不要写这两项。

## 五、三道门禁

Gate A、B、C 只在第 4 步用户明确点头剧本之后启动。点头可以是没有阻断级之后的直接通过，也可以是打满 2 轮后用户对剩余争议的裁定。

**Gate A。** 核对定妆、服装和场景参考的五官、服饰及画风。先验收严格构图镜头的起始图，再据此出终点图。提交视频前按实际成片裁切检查起止帧，核对多图直传的编号与职责。需要分段执行时，见[出图与首尾帧规范](prompt-craft.md)。

**Gate B。** 片段都落盘、还没烧字幕时：

```powershell
python scripts/media_gen.py audit-clips --dir "作品目录/assets" --output "作品目录/clips_audit_sheet.jpg"
```

逐镜看画风、同一角色的脸、逐字口型、手指和道具、底部 25% 和右侧 15% 留白。对锁尾帧与续接镜头，同时看编辑出点的动作状态与下一镜入点。**额外执行「戏剧冲突与表演兑现 5 项否决清单」（任一不通过必须立即重抽或补镜，绝不靠剪辑微放大或顶部换字硬圆）：**

1. **0–3 秒冲突与表情**：第一眼必须看见分镜要求的核心冲突实体与压迫/对抗动作，悲愤/冷笑/决裂开场若演成露齿微笑直接否决；
2. **道具信息与交互**：协议/合同不能是纯白空白纸；底牌手机屏需看见明确状态与“悬停 → 撤手/熄屏”因果，不能只剩悬停泛光空图标；
3. **对手戏构图**：反派或挑衅方必须给到清晰的正面/侧近景压迫，不能只留背影挡半屏或出现扭曲挽袖/怪手；
4. **BE 与远景畸变**：雨夜/坏结局优先中近景看清神态，若出现莫名摊手、地面白水纹等 AI 穿帮，剪掉或重抽中近景；
5. **零冻帧与尾段拉动**：`story_be_cta` 禁用 `> 1.0s` 静态 PNG 反打（用动态短镜替换），CTA 尾段应切到新动作或亮屏特写而非同一侧脸定格挂卡。

需要重抽秘塔镜头时，修改该镜生成提示词，重编译后用 `--shot` 加 `--overwrite`，也可以指定新输出路径以创建新任务。抽帧之外再查音轨：

```powershell
python scripts/audit_audio.py --wav "作品目录/对白或成片音轨.wav" --expect speech
python scripts/audit_audio.py --wav "作品目录/静音镜.wav" --expect silent
```

有台词的音轨不能出现超过 0.5 秒的异常静音，句尾能量还没落下去就不能硬切。标成静音的镜头不能再带人声。

**Gate C。** 若使用图文稿衔接剪辑，确认同目录的 `post.json` 有 `editorial_brief` 和可用的场景页，`promo-pack` 才会载入 `video-edit.json`。每次重编译或替换片段后重新生成剪辑计划、导出并验收。

```powershell
python promo-pack/scripts/promo_pack.py --workdir "作品目录" plan
python promo-pack/scripts/promo_pack.py --workdir "作品目录" video
python promo-pack/scripts/promo_pack.py --workdir "作品目录" check --video-only
```

`review` 按 `theme` 定亮度线，主体中部区域用同一条线。机检核对独立配音的原文与各刀字幕，并用 `dialogue_sha256` 核对采用模型原声的镜头。实际听感、逐字口型和牌面可读性仍要人工复看。视频与图文发布包各按各自交付范围验收。
