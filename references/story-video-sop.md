# 全视频故事 SOP（`story_cta` / `story_be_cta`）

先读[首页与短剧](episode.md)。两种模式都拍到行动的结果和人物的反应，再推荐 if_line。推荐 45–65 秒，紧凑版 35–45 秒，上限 75 秒。前 3 秒不出现 Logo 和产品名。

**线性剧本用 `story_cta`。** 下面涉及错选、印章、重选和选项预演的要求只用于互动版。线性版从理解稿提炼变故、动机、行动和结果。只做首页和独立时间轴两种盲测，不能靠简介或片尾补完故事。在 Gate C 遮住引导卡，检查观众能否说出主角做了什么、谁受到了怎样的影响。结尾回扣一个具体动作，再介绍 if_line 可体验的互动故事。

## 错选与代价

- **选戏。** 从同一版本原作找到抉择节点、坏线后果、另一选项能改变的第一步，在理解稿记下出处。区分原有困境与错选带来的损失。试着拿掉这个选择，检查后果是否真的会改变。
- **选前给观众劝阻的理由。** 拍清风险和可行的另一条路，让观众知道主角有机会停下。让角色因诱惑、压力或执念亲手放弃退路。选项写明实际行动。若观众都认为当时只能这么选，换到更早的节点。
- **拍出错选的后果。** 交代原本想保住什么。拍清它怎样因这次选择失去，主角怎样补救，以及哪里已经晚了。若伤及同伴，用对方的行动表现关系变化。把损失和反应演出来再盖章。
- **把重选交给观众。** 引导卡回到刚才还能改变结果的那一步。固定分支对应真实选项，自由改写给出从该处可尝试的动作，只揭开好路线的起势。需要另编后果才能成立时，标为宣发改写供审稿；平台路线尚未核实，只写已知的入口和可执行动作。

## 制作流程

1. **理解稿与首页。** 核实本集范围和人物动机，内部稿不给盲审读者看。先选封面情境、写本集标题和三段简介，确定片尾能兑现的动作。把它们填进[短剧配置](config.md#短剧首页与成片)和最后一刀的 `cta_card`，在同一版分镜中演出首页承诺的事。
2. **剧本。** 台词、选项、印章、引导卡只写进 `storyboard.json`。下笔前先读[导演分镜规范](director-storyboarding.md)，按下文写稿要求和[编译规则](config.md#分镜表演与预演)检查节奏。每镜写 `on_screen`，只描述观众看见的人及动作，例如「短发男生摔倒，绸带突然绷直」。用 `visible_subjects` 记录真正出镜的主体和外观，用 `visual_focus` 标注视觉重心。跑 `compile_storyboard.py`，编译通过后再往下。
   **执行[剧本三读、分镜三看](director-storyboarding.md#创作自审)。** 起草前先审原稿。编译后由 AI 逐轮打开对应材料、填写当前版 `ai_review` 记录。先解决剧本动机、吸引力和结局，再逐镜检查动作、节奏和衔接。检查连续局部、顶部导读、实际读选项的时间、动作出点和尾帧。运行下方 `--check-review`，有漏审或返工项先解决再进入第 3 步。自动提示只定位风险。
   **改稿范围。** 第 2–3 步直到用户确认，创作内容只改 `storyboard.json` 并重编译。保留原作定位和对白全文。每次改稿要用新版材料复审，记录单独保存。盲测打回时，在原返工次数内复核修订稿。
3. **两组独立盲测。** 按[首页盲测](episode.md#先写观众会看到的首页)用 `blind_review_home.md` 检查首页。剧情读者不看首页或理解稿。互动版先收 `blind_review_choice.md`，答完再收 `blind_review_timeline.md`。线性版直接核对完整时间轴。记录原答和剩余争议。
   **三问因果自测。** 分两次给同一位读者看。第一轮只给首次抉择之前的画面和对白、当时未选中的选项原文及经核对的 `choice_setup`。该字段只写按钮刚出现时已可见的状态，不许写指向哪一项、判断、后果或作者解释。发送前检查有无泄题。扣下整镜 `on_screen`、选中标记、后文和摘要，记下原答再给完整时间轴。① 此刻想劝主角怎么做？哪一幕已经暴露风险，主角为什么仍可能选另一项？② 这个选择怎样改变了主角最在意的事，哪两幕能证实具体代价？③ 遮住印章和引导卡，你最想改哪一步，想挽回什么？分别注明镜号，把观众的推测与已上屏的事实分开。编辑另据原作核对平台能否承接这个动作。
   **阻断级（必须打回重改）：**
   1. 陌生人无法理解主线冲突或结局。
   2. 结尾人物彻底没有前文铺垫。只出现在选项按钮里不算铺垫。
   3. 明显的 AI 说明书腔，例如「他的××叫某某」。
   4. `compile_storyboard.py` 语速或规则校验报错。
   5. 只有看过结局才知道选项危险，或者按当时上屏的信息，所选行动是唯一能达成目标的办法。回到原作找观众有理由劝阻主角的那个节点。
   6. 选后最在意的利害悬空，只凭反派宣判或印章才能说出损失，或片尾引导换了一个与刚才代价无关的问题。退回后果戏或引导卡。读者个人偏爱某条路线本身不构成阻断。
   **提醒级。** 局部措辞、观众能脑补的轻微跳跃、纯文字未表现出的画面细节，记下来随稿交付。阻断问题最多自动返工两轮，每轮改源分镜、重编译并重测。仍有分歧时，随完整时间轴交用户裁定。
4. **用户审剧本。** 同时提供本集首页文案、封面构图、完整时间轴、六轮自审摘要和剩余争议。标明独立盲测情况。沿用已给出的定稿授权。未经确认的剧本不调用 `media_gen.py` 生成定妆、首帧或视频。微调只改 `storyboard.json` 再编译复审。
5. **配音、重编译，再过门禁生成。** 用户点头后分两段做。估算秒数不能拿去生视频。
   **5a（配音与重编译）。** 先跑 `tts_cosyvoice.py`，生成并试听验收所有对白 WAV。某一镜不满意时，用 `--shot V5` 只重配这一镜。全部通过后重新编译，把 `audio`、实测 `seconds` 与 `clip_seconds` 刷进 `media_jobs.json` 和 `video-edit.json`。参考素材已齐时，可同时加 `--check-refs`。
   **5a.5（Animatic 节奏预演，零视频额度损耗）。** 配音重编译后，先复核新版动作秒数，再跑 `promo_pack.py --workdir "作品目录" animatic`。用已有片段、本镜首帧或专用分镜图，配合真实 WAV、字幕和选项卡预演。缺图会显示占位，标记待验镜号。以原速在按钮选中前做一次选择，再看损失和反应能否在盖章前读完。占位只验时长，实际底图和片段到位后重看。按[剪点复核](../promo-pack/references/directing.md#剪点复核)检查。时间轴变化时，在新版逐轮确认原判断，重点复看前三秒、最弱剪点与结尾，重新核对自审记录。
   **5b（Gate A → 媒体生成）。** 按[出图与首尾帧规范](prompt-craft.md)准备人物和场景参考，素材齐备后用 `--check-refs` 编译。先验起止帧或直传参考，再做[视频输入复核](media-gen.md#视频输入复核)。先解决画面起点、动作指令和配音之间的矛盾，最后提交视频。秘塔试跑用外置秘塔配置和 `--resolution 480p`。随后过 Gate B、Gate C。
6. **用户审完整包。** 交付前完成[视觉自审与返工](visual-review.md)和[首页复核](episode.md#制作与交付)。用户须明确同意这一版完整素材、平台和实际账号才可发布。

## 一、单一数据源

台词、选项、印章、引导卡、镜长和 Prompt 只写在工作目录的 `storyboard.json`。顶层只有一个 `style_id`。起草时分别在 `prompt_frame`、`prompt_end_frame` 和 `prompt_video` 写清本镜人物及其动作，按各自收到的参考图编号。审稿用的 `on_screen` 仍只写观众能看见的线索。见[人物与参考图](prompt-craft.md#人物与参考图)。

口型镜取能看清眼睛和嘴的胸上正脸或 3/4 近景，多图直传时把取景写进提示词。手物特写可用画外音。中文对白起稿按 3.5–4.5 字/秒加 0.8–1.2 秒停顿，保留原作台词并试听中英混读。实配后按 WAV 重新编译。具体限制见[配置说明](config.md#分镜表演与预演)。

```powershell
python scripts/compile_storyboard.py --input "作品目录/storyboard.json"
# AI 逐轮审稿并写完本版记录后，只读核对。使用 --outdir 时，两次指定相同目录。
python scripts/compile_storyboard.py --input "作品目录/storyboard.json" --check-review
python scripts/compile_storyboard.py --input "作品目录/storyboard.json" --check-refs
```

普通编译写出同目录的 `video-edit.json`、`media_jobs.json`、`direction_review.md`、[分版自审材料](config.md#分镜表演与预演)、`blind_review_choice.md` 和 `blind_review_timeline.md`。有 `episode` 时另出 `blind_review_home.md`。抉择稿截至首次抉择，线性版跳过。`--check-review` 不生成文件、不调用模型，也不授予发布许可。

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

人物构图和动作按[导演分镜规范](director-storyboarding.md)编写。口型、静默角色及声画字段见[配置说明](config.md#分镜表演与预演)。对白与配音指令写入各自的字段。

要沿用上一个素材片段的结尾时，可以抽尾帧：

```powershell
python scripts/media_gen.py extract-frame --video assets/clip_04.mp4 --at tail --output assets/frame_04_tail.png
```

`run-jobs` 遇到 `last_frame_from` 时会抽取上一镜原始素材的尾帧 `clip_xx_tail.png`。省略 `prompt_frame` 时，它直接作为下一镜起始图。有 `prompt_frame` 时，它参与 edit 参考，`refs` 已有时自动去重。前镜有裁短、多刀、变速或构图裁切时，另核对成片实际切出画面能否接上。秘塔口型镜即使使用单独生成的首帧，上传的角色也是构图参考。需要严格续接或锁动作终点时，用 `lip_sync: false` 并在剪辑贴独立配音。ComfyUI 的尾帧输入需要配置 `last_frame_node`。`complexity` 和 `frame_seed` 用在分镜图上，`video_seed` 用于支持该参数的视频工作流。

切换时间和地点时，用可辨的场景变化交代。需要补充时间信息时，可加一行导读。

## 四、镜长和声画衔接

默认用独立配音，静音镜省略 `audio`。配音后重编译再用批量任务生成。剪辑入点按采用时长和倍速接续。音效可绑定到选中或盖章，写法见[配置说明](config.md#分镜表演与预演)。

配音用阿里云 Qwen-Audio 3.1。可选音色在 `references/qwen_tts_voices.json`，`cast` 里的每个角色必须声明 `gender`（`female` / `male`）并匹配 `voice_id` 对应音色的性别，编译与合成都会硬拦截性别错配。声音设计音色走 `qwen-audio-3.1-tts-plus`，系统精品音色走 `qwen-audio-3.1-tts-flash`，四个旗舰音色默认走 plus，也可以改成 flash。合成只传正向表演指令（支持 `cast.instruction` 与单镜 `shot.instruction` 逐句覆盖）。省略 `--rate` 时用语速表里的 speed。先生成并试听验收所有对白 WAV，再编译 `storyboard.json` 把 `audio` 与实测时长透传进 `media_jobs.json`。密钥从环境变量 `DASHSCOPE_API_KEY` 读取。工作区接口再加 `DASHSCOPE_WORKSPACE_ID`。

秘塔 H3 批跑只给 `lip_sync: true` 的口型镜发送 WAV。`lip_sync: false` 的画外音保留在剪辑稿中，默认生成静音画面。秘塔参考 WAV 须为 2–15 秒。短于 2 秒的口型 WAV 只在请求中垫尾到 2.1 秒，剪辑继续使用原 WAV 及实测镜长。秘塔生成素材按请求需求向上取整，至少 4 秒。需要终点明确上屏时，Gate B 同时观看原素材和剪辑出点，核对动作在保留的片段内完成。使用私有 ComfyUI 时，音频驱动须由其工作流提供 `audio_node`。[秘塔与 ComfyUI 接入](media-gen.md)

未在配音后重跑 `compile_storyboard.py`，禁止执行 `media_gen.py run-jobs`。估算秒数不能代替实测对白。

```powershell
python scripts/tts_cosyvoice.py --input "作品目录/storyboard.json"
python scripts/tts_cosyvoice.py --input "作品目录/storyboard.json" --shot V5
python scripts/compile_storyboard.py --input "作品目录/storyboard.json"
python scripts/audit_audio.py --wav "作品目录/assets/voice_v01.wav" --expect speech
# 在首尾帧或直传图片准备好后进行本地复核。
$config = "$env:USERPROFILE/.xhs-vn-post/media.metaso.json"
$jobs = "作品目录/media_jobs.json"
python scripts/media_gen.py --config $config run-jobs --jobs $jobs --resolution 480p --through review
# AI 逐镜完成 Gate A 的图片、配音与提示词记录，再核对当前版本。
python scripts/media_gen.py --config $config run-jobs --jobs $jobs --resolution 480p --through check-review
# 下面一步实际提交视频，只用于已经确认的制作任务。
python scripts/media_gen.py --config $config run-jobs --jobs $jobs --resolution 480p --require-input-review
```

选适合当前人物的音色并填写表演指令。检查生成报告和实听结果。需要升级试片画质时，按[媒体指南](media-gen.md#秘塔-minimax-h3-图片与配音参考)操作。

## 五、三道门禁

用户确认剧本之后启动 Gate A、B、C。

**Gate A。** 生图前读本镜 `frame_prompt` 和 `prompt_end_frame`，对照参考图核对谁入画、谁操作道具。按[出图与首尾帧规范](prompt-craft.md)分步验收。提交视频前按[视频输入复核](media-gen.md#视频输入复核)逐镜查看加入画风和口型约束后的最终提示词、实际图片及 WAV，检查开口收口、动作起点、裁切和音量。先修正问题输入，再用同版素材复核。交稿附上被打回的镜号、理由、修改与复验结果。

**Gate B。** 片段都落盘、还没烧字幕时：

```powershell
python scripts/media_gen.py audit-clips --dir "作品目录/assets" --output "作品目录/clips_audit_sheet.jpg"
```

逐镜看画风、同一角色的脸、逐字口型、手指和道具、底部 25% 和右侧 15% 留白。对锁尾帧与续接镜头，同时看编辑出点的动作状态与下一镜入点。以下五项出现阻断问题时，按[视觉自审与返工](visual-review.md)补拍或重生成失败镜头，再复看：

1. **0–3 秒冲突与表情**：第一眼能看清触发事件。逐个对照出镜角色此刻知道什么、想做什么；把本应有意的喜悦、挑衅或伪装演成另一个意思时，返工对应镜头；
2. **道具信息与交互**：从实际素材看得出核心道具或环境初始是什么状态，以及角色的行动如何改变它；
3. **对手戏构图**：有对手戏时，观众能认出谁在行动、谁在反应，必要动作在成片裁切后仍然可见；
4. **BE 与远景畸变**：选能看清后果的景别，检查人物、空间与道具是否穿帮，失真的镜头按实际缺陷重剪或补拍；
5. **零冻帧与尾段拉动**：`story_be_cta` 禁用 `> 1.0s` 静态 PNG 反打（用动态短镜替换），CTA 尾段应切到新动作或亮屏特写而非同一侧脸定格挂卡。

需要重抽秘塔镜头时，修改该镜生成提示词，重编译后用 `--shot` 加 `--overwrite`，也可以指定新输出路径以创建新任务。抽帧之外再查音轨：

```powershell
python scripts/audit_audio.py --wav "作品目录/对白或成片音轨.wav" --expect speech
python scripts/audit_audio.py --wav "作品目录/静音镜.wav" --expect silent
```

有台词的音轨不能出现超过 0.5 秒的异常静音，句尾能量还没落下去就不能硬切。标成静音的镜头不能再带人声。

**Gate C。** 在实际成片里从选中一直看到印章前。遮住结局字样，指出第一次能看懂具体代价的画面，并看清角色的反应；恢复声音与 UI，检查印章或片尾新人物有没有抢在后果之前。若剧本写了而成片没演出，调整剪点或返工对应镜头。若剧本本身没交代后果，退回审剧本。片尾按钮应接回原作可达的同一抉择或改写入口。

## 六、从封面到整包

首次有指定底图或封面镜头时先跑 `cover`。其余素材齐备后跑 `run`。新短剧直接用带 `episode` 的分镜和编译稿，无需维护图文稿。每次改稿后重编译，修改素材或文案后重新出包复核。

```powershell
python promo-pack/scripts/promo_pack.py --workdir "作品目录" cover
python promo-pack/scripts/promo_pack.py --workdir "作品目录" run
```

`run` 包含完整 `check`。`check --video-only` 仅供内部审片，不能用作短剧整包验收。旧的图文配套剪辑可沿用带 `editorial_brief` 和场景页的 `post.json`。机检核对首页、文案、视频指标、独立配音原文和字幕，原声镜头核对 `dialogue_sha256`。实际播放复核听感、口型、选项和引导卡；返工后重新出包。
