# 短剧分镜与 post.json 配置

只读取本地 UTF-8 JSON 和本地素材，不下载文件、不访问账号、不执行发布。Python 3.10+，依赖 Pillow（支持 `Image.Resampling` 的版本）；启用 HTML/CSS 高质感渲染时使用本机 Playwright Chromium。

## 短剧首页与成片

用户只给剧本时，由助手按[首页与短剧](episode.md)写 `storyboard.json`。完整例子见[双人赛](../examples/storyboard.choice.example.json)。新短剧直接在分镜顶层填 `episode`，同目录运行编译与打包。旧分镜可继续单独编译。单纯图文、配套推荐片和通用素材包保持原有输入。

| 字段 | 用途 |
| --- | --- |
| `sop_mode` | 线性剧本填 `story_cta`，按 `hook → story → cta` 编排，完整演出行动、结果和反应。互动错选填 `story_be_cta`，在结果前展示和选中真实选项，损失之后再出引导卡。 |
| `episode.work_title`、`episode.title` | 作品名与本集发布标题分开写。标题点明这集的事件。小红书本地上限 20 字。 |
| `episode.cover` | 必填 `title`、`subtitle` 和 `shot`。主标题排一至两行，副标题一行。镜号指向抉择或揭底前的具体场面。默认从该镜采用段中点抽无字幕画面，`at` 可填 [0, 1) 内的时间比例，按分刀、入点和倍速换算。 |
| `episode.cover.path` | 可选，指定另备的无字底图，如 `assets/poster.png`。保留 `shot` 核对出处，去掉 `at`。使用分镜目录内的相对路径。竖版居中裁切到 1080×1920，另出居中 3:4 缩略图。 |
| `episode.setup`、`episode.stakes`、`episode.question` | 每项一段。依次写清关系与突发事件、目标与阻力、具体悬念。正文按原样分段，末行追加片尾按钮文案。 |
| `episode.platform`、`episode.account`、`episode.tags` | 选填。每包对应一个平台，默认 `xhs`，另可选 `douyin`、`bilibili`。账号可暂缺，话题名用字符串数组。精确数字的原文和出处按下文登记到分镜顶层 `number_notes`。 |
| 末镜的 `cta_card` | 最后一刀必须能看到卡片。有分刀时填在 `cuts` 最后一项，否则填在镜头上。写具体的 `title`、带 `if_line` 和动作的 `button`，可选 `brand`、`subtitle`、`prompt`。只承诺已核实的体验。 |

编译输出带本集文案和封面选时的 `video-edit.json`、纯文字 `blind_review_home.md` 和原有分镜材料。只改分镜源文件。打包时以 `storyboard.json` 的 `episode` 优先于旧 `post.json` 或 `pack.json`。编译稿不匹配需重新编译。封面镜头或底图就绪后，`promo_pack.py --workdir "作品目录" cover` 单独预览到 `out/home/`。素材齐全后用 `run` 执行 plan、video、copy 和完整 check。输出目录包含 `covers/cover_1.png`、`covers/home.jpg`、带图首页盲测稿、`video/promo.mp4`、分镜、文案和发布单。机检核对文件和版本，理解程度、片尾承诺和发布授权分别人工确认。

## 分镜表演与预演

全视频分镜使用独立的 `storyboard.json`。重新编译带对白 WAV 的分镜时，`video-edit.json` 的每段会得到相对于剪辑稿的 `audio` 路径、配音原文 `voice_text` 和实测镜长。`promo_pack.py check` 会比较同一段内各刀的字幕与 `voice_text`。旧剪辑稿可重新编译来补齐配音原文。`lip_sync: false` 表示画外音，画面可以按 `speed` 剪辑；`lip_sync: true` 的口型镜须保持原速。

`cast` 填角色 `id`、`gender` 和 `voice_id`，可选 `model`、`instruction`、`rate`。音色见 `references/qwen_tts_voices.json`，密钥保存在环境变量 `DASHSCOPE_API_KEY`。同一 `scene_block` 内保持服装一致，换装时按[故事 SOP](story-video-sop.md#二资产制作)交代时间过渡。

以下是 `shots[]` 的写法。旧稿可以省略新增字段。见[生成示例片段](../examples/storyboard.example.json)与[抉择示例片段](../examples/storyboard.choice.example.json)。示例用于演示字段，素材路径须替换为当前作品的本地文件。

| 字段 | 填法和作用 |
| --- | --- |
| `visible_subjects` | 新稿逐人填字符串数组，例如 `["林青，黄袖，左侧仅见右手"]`。只放跨本镜不变的身份、外观与裁切，不写图号、台词或固定表情。编译时放进所有实际填写的首帧、尾帧、视频正文。空数组明确无人，不能同时开口型或指定闭嘴角色。省略时保持原提示词。 |
| `visual_focus` | 按观众主要看什么写 `character`（表演）、`insert`（局部或道具）、`space`（空间关系）。与 `shot_size` 分开。旧稿只作粗略推测。 |
| `choice_setup` | 首次抉择镜填写。只描述选项刚出现时的可见状态，逐字进入第一轮盲测和抉择占位卡，发送前排除任何泄题。省略时不借用整镜 `on_screen`。 |
| `animatic_frame` | 可选的预演专用分镜图，相对于本工作目录的图片路径。只在缺少本镜视频和生成首帧时供 `animatic` 使用。不会加入生成任务或正式成片。 |
| `prompt_video` | 每镜填写可见动作。用 `{t0}` 到 `{t100}` 的整数百分比表示主素材已采用部分的相对时刻，自带秒数值，单位另写。编译前 `0–{t70}秒`，实配后若镜长 2 秒、整镜 1.25 倍速，编译为 `0–1.75秒`。多刀只累加该段内本镜主素材按倍速消耗的时长，不计其他反打素材。已写死的秒数不自动改，重编译后复核。 |

编译输出的 `direction_review.md` 供内部自审。连续 3 镜以上且合计至少 6 秒的局部、连续 4 镜顶部导读、选项未选中时长不足 2 秒、中文选项或引导卡正文超过每秒约 8 个字母或数字及汉字、可识别的动作时间段越过采用出点、H3 尾帧可能被剪掉时，会提醒复看。阈值用于粗筛，不代替按原速读屏和看实际表演。

`compile_storyboard.py` 普通编译还会返回 `ai_review` 路径和 `review_issues`。在输出目录的 `ai_review/<版本>/` 中，`opening.md` 只给前三秒线索，跨界镜头不推断动作完成时间。`story.md` 保留对白和正片画面，去掉判定徽标、印章与片尾推荐。`silent.md` 仅取正片镜号、时间与 `on_screen`，此字段请只写实际可见的动作。旧项目仍可直接编译。内审材料不进入发布文案。

按[创作自审](director-storyboarding.md#创作自审)由 AI 填写同目录 `review.json`，无需用户填表。每轮引用一个正片镜号和该镜逐字片段，分镜证据须出自 `on_screen`。写本轮回答、修改或保留理由、`评分` 数字和 `有阻断` 布尔值。普通编译保留已填记录，源分镜、编译剪辑或任务变化后另存新版。加 `--check-review` 只读核对当前版，缺项、证据不符、重复回答、低于 8 分或仍有阻断时返回 2。核对通过只表明记录符合要求。独立盲审、实际看片和用户授权需另行完成。

同素材只换 UI 时，镜头级 `camera` 会按 `cuts[].at` 划分为连续取景，显式指定的子镜取景、转场和换素材会另起一段。切点前后缩放差至少 0.28 或中心位移至少 0.14 才算取景跳切。旧稿若只靠下一刀从相同构图缓慢推近充当新镜头，请合并或真正换景。只换 UI 仍可正常分刀。

分镜可用 `camera` 预设 `static`、`punch_in`、`slow_push`、`slow_pull`、`impact_zoom` 或 `drift_right`，也可填起止两个取景点。`transition: "crossfade"` 在入镜时用上一刀的末帧叠化，保持总时长。倍速可填 1–1.5，剪辑按实际速度核对素材长度。

配置 `audio` 时，编译从 WAV 起点量到最后一个有效声音，加 0.15 秒气口及可选的 `hold_after`（0–1 秒）。镜长上限为 6 秒。无 WAV 时手填 `seconds`，范围 0.4–6 秒。`audio_lead_in` 可将原声或独立画外音提前到上一段（0–1.5 秒，须短于上一段和独立配音）。`audio_tail` 可将最后一刀原声延入下一段（0–1.5 秒）。正脸对口型的独立配音保持同步。

`effects[].event` 可写 `on_choice_select` 或 `on_stamp_enter` 来绑定音效。`music_drop` 可用同一事件、段内秒数或 `true`（段首），在对应时刻压低配乐 0.35 秒。

使用秘塔 H3 时，单镜 `video_refs` 是按顺序直传的相对图片路径数组。`refs` 供 `prompt_frame` 生图使用。编号按起始图、各张 `video_refs`、终点图排列，编译会写出 `image_roles` 并检查越界图号。中文视频提示词使用 `video_prefix_zh`。道具的 `appearance` 用于英文提示词，可另填 `appearance_zh` 给秘塔中文视频，缺少时继续沿用原道具描述。批跑只为口型镜上传 WAV，短于 2 秒时上传副本补到 2.1 秒。

`media_gen.py run-jobs --through review` 在任务目录下生成 `ai_review/video/index.html`，返回各镜的 `record`。按[视频输入复核](media-gen.md#视频输入复核)实际看图听音后写入。记录按送出的提示词、参数、图片顺序与文件内容、配音和分镜信息区分版本。秘塔用最终请求的图序与参数，ComfyUI 预览本地提示词和待上传素材，不连接远端工作流。注意核对音频用途，`edit_only` 表示仅在剪辑时加入。按原 WAV 每 20 毫秒估算有声区间。开口指令偏晚或收口偏早超过 0.15 秒、相邻对白 RMS 相差至少 6 dB、满量程采样、居中铺满预估裁损至少 5% 都提示复核。阈值不能代替试听、看图或判断人物表演。

秘塔剧情对白使用 `close`、`closeup` 或 `medium` 景别且能看见说话人的嘴时，镜头填 `lip_sync: true`。背影、遮挡等看不见嘴的画外音镜头可显式填 `mouth_visible: false`。多人同框时，`speaker` 指定说话人，`silent_on_screen` 填需要保持闭嘴的出镜角色名数组，例如 `["Vanessa"]`。

`end_frame` 填已有的相对图片路径，`prompt_end_frame` 填动作终点的文字描述，两者二选一。`prompt_end_frame` 需要 `prompt_frame` 或 `last_frame_from` 提供本镜起始图。视频批跑会基于首帧局部编辑生成尾帧。旧分镜的图片路径别名仍可读取，编辑旧分镜时可将路径迁到 `end_frame`。秘塔带音频的口型镜禁用 `last_frame_from` 和尾帧字段。见[分镜示例](../examples/storyboard.example.json)与[提示词及验收流程](prompt-craft.md)。

编译检查以下条件。表演和节奏按[导演分镜规范](director-storyboarding.md)复核。

- **对白与口型。** 普通对白超过 6.5 字/秒时报错。标点不计，连续英文字母或数字按长度的一半向上取整。口型镜长比「字数 ÷ 4.5 + 0.8 秒」多出 2.2 秒以上时报错。`choice`、`cta` 跳过对白语速检查。正脸口型最多 4 镜。全片达到 30 秒时，至少 2 镜，且有一镜在前 15 秒开始。`be`、`be1`、`be2` 有台词时须由具体角色说出。
- **切镜。** 相邻 `shot_size` 须不同。达到 6 镜时镜长不能全相同。连续 3 个普通段各超过 4 秒且各段只有一个真实画面时报错。同素材伪切、同段同素材换顶部导读、中间重叠复用同素材且未达到 1.35 倍裁切，均会被拦截。`story_be_cta` 静态图编译上限为 1.05 秒，剪辑检查上限为 1.2 秒。
- **无对白段。** 全片达到 25 秒时，无对白占比上限为 30%。无台词的 `choice` 和 `cta` 单段上限 4.2 秒，`be` 单段上限 3.8 秒。单段选项阅读上限 3.2 秒，选中后停留上限 2.2 秒，盖章前停留上限 2.2 秒。沿用前镜尾帧且没有新首帧进入无对白镜时，两镜合计上限 7.5 秒。

生成清单带上 `lip_sync` 与 `clip_audio`。默认 `clip_audio: false`，使用独立配音且提示词只写可见动作。打开原声后可在视频提示词中写台词。秘塔批量生成按 `lip_sync` 区分口型和画外音，独立配音的对白镜须已有 WAV。仅检查本地视频时可用 `promo_pack.py check --video-only`。

## 顶层字段

| 字段 | 用途 |
| --- | --- |
| `version` | 必填，固定 `1` |
| `work_title` | 必填，作品名。VN 场景默认绘入角标，可逐页关闭 |
| `renderer` | 可选，`pillow` / `html` / `auto`。指定 `theme`、`card`、`layout` 或 `context_hook` 时自动启用 `html`；旧配置默认 `pillow` |
| `theme` | 可选，审美主题 ID（`noir_cinema` / `warm_healing` / `editorial_magazine` / `ethereal_fantasy` / `cyber_pop`）或覆盖对象 |
| `sop_mode` | 可选。用 `"be_rewrite"`（兼容 `"double_be_rewrite"`）检查坏结局改写包。用 `"story_be_cta"` 时，从 [storyboard.json](#分镜表演与预演) 编译全视频剪辑稿 |
| `comment_seed` | 可选，冷启动置顶评论区话术，将一并输出至 `发布审核单.md` |
| `editorial_brief` | 作品介绍模式填工作目录中已写好的理解稿路径。纯素材整理兼容旧配置。 |
| `chapter_tag` | 可选，情景/章节说明；过宽时报错，不裁掉文字 |
| `font` | 可选，本地中文字体路径；省略时探测鸿蒙黑体、思源黑体/宋体、微软雅黑、Noto CJK 或苹方 |
| `output_dir` | 默认 `out`，每次生成新的 `pack-包编号` 子目录；同内容再次运行也保留独立目录 |
| `background` | 可选，scene 的默认背景；仅有 image 项时不读取它 |
| `portraits` | 角色名到透明 PNG 路径的对象，仅加载实际引用的角色 |
| `text_overflow` | `error`（默认）或 `paginate`；后者完整分页，每张最多三行 |
| `style` | 可选，覆盖下面的默认样式 |
| `post` | 必填，发布文案与目标平台 |
| `images` | 必填，非空有序数组；`card` / `scene` / `image` 可任意混排，按此顺序出图 |
| `number_notes` | 可选。为观众需要知道的精确数字登记原句、出处与保留理由，只进入审核材料 |

相对路径都相对于 `post.json` 所在目录。`--output DIR` 是唯一例外，它按命令行当前目录解析。不展开 shell 变量；Windows JSON 路径用 `/`，或把反斜杠写成 `\\`。未知配置字段会报错，避免拼错后悄悄用默认值。

## 作品介绍的逐镜数据

在 `images` 按最终顺序安排封面与内页。纯图文可以全部使用 `image` 并指定 `editorial_brief`，每页在 `source.locator` 填具体原文位置，`source.visual` 写实际画面和素材性质。只整理既定素材的旧配置仍可使用字符串出处。带声视频需要有 `scene` 承载介绍词。单独使用 promo-pack 的 images 命令也可渲染纯插画。首项为 `image` 时可作为视频封面，文字排版和选好的裁切一起带入。

在介绍稿模式下，`scene.source` 填写以下内容。

- `role` 为 `commentary`（介绍词）或 `quote`（角色原话）；原话需填写本镜 `speaker`。电话对端可在名牌加“· 电话”。
- `locator` 填具体的章、情景、段落或版本内可靠锚点；`visual` 写清本镜要看见的动作或反应。
- `audio` 可指向对应音频，填了就必须给 `voice_text`，与本镜 text 逐字相等。`voice_origin` 记录原作音轨、另行配读或介绍人录音。脚本检查记录，试听核对实际音频。
- `video_background` 可指定为竖版镜头重新构图的画面；未指定沿用本镜背景和立绘。`climax: true` 指向编辑选定的转折，`seconds` 可设无声镜头停留时长。正文、音频和素材路径均相对 post.json。单独静态插页只用于图文，要进视频则做成有明确介绍词的 scene。
- promo-pack 默认发现同一工作目录的介绍稿。若另设视频工作目录，在其中的 pack.json 填 `{"story_post":"../图文/post.json"}`。两种方式都回读同一份原稿。

## post

```json
{
  "platform": "xiaohongshu",
  "account": "用户实际选择的账号名",
  "title": "标题",
  "note_file": "note.txt",
  "tags": ["在平台确认过的话题"]
}
```

- `platform`：`xiaohongshu`（默认）或 `xiaoheihe`。
- `account`：可选，省略会在审核单提醒核对账号；不自动选择 `main`。
- `title`：非空单行字符串。小红书按 20 字符、小黑盒按 30 字符做本地检查，实际编辑器计数可能不同。
- `note` / `note_file`：必须且只能提供一个。`note` 为正文全文，`note_file` 为 UTF-8 文本文件；生成的包一律存入完整 `note`，不会依赖包外正文文件。小红书按 1000 字符做本地检查。
- `tags`：字符串数组，默认空。这里只校验类型，不声称已确认平台话题存在。
- 不含控制字符；正文允许 `\n` 换行。中文引号、书名号数量不配对会提示人工核对。小黑盒缺少末尾署名「图文由 if_line 制作」会提示，发布前必须补齐并重审。

## scene：背景 + 立绘 + 原台词

```json
{
  "kind": "scene",
  "background": "assets/room.png",
  "background_mode": "cover",
  "speaker": "小夏",
  "text": "从真实剧本逐字复制的台词。",
  "sprites": [
    {"name": "小夏", "x": 120, "y_offset": 0, "height": 1080}
  ],
  "source": {"scene_id": "实际情景ID", "paragraph_id": "实际段落ID"}
}
```

`background` 可省略以使用顶层默认值；每张都有专用背景时也不需要全局背景。`background_mode` 支持 `cover`（默认）、`blur`、`solid`。

`speaker` 默认“旁白”；旁白不绘制名牌，省略 `sprites` 就不挂立绘。有角色留场需求时显式填写。`sprites` 顺序就是前后叠放顺序。

`show_tag: false` 可在这一页隐藏整块作品与章节角标。后台情景或素材 ID 应保存在 source。实际绘出的角标和说话人也会进入文案预检。

每个 sprite 的 `name` 必须存在于顶层 `portraits`；`x` 是去透明留白并缩放后左边缘位置，省略即水平居中；`y_offset` 为贴底偏移，正值向下。`height` 默认取说话/非说话人的样式高度。`speaking` 可显式设置布尔值，否则由角色名是否等于 `speaker` 推断。

透明边缘不会因压暗而变得更不透明。人物突出、脸是否被裁、表情是否对应台词，仍需看图验收。

长对白用 `paginate` 时，同一 scene 会变成多张，人物与背景保持一致。manifest 每张记录 `page` / `pages`、本页 `text` 和完整 `source_text`；按顺序拼接本页 `text` 可恢复完整原句，包括原有换行。不会加省略号或改写台词。

在 HTML 审美模式下，`scene` 还支持：
- `layout`：`cinema_scene`（默认电影字幕 + 立绘底部羽化融合，去掉传统笨重方框）或 `classic_vn`（毛玻璃半透明 VN 对话框）。
- `context_hook`：画面顶部 10–18 字推荐人前情导读，帮助零背景路人秒懂上下文；自动计入 `printed_text` 预检。
- `kicker` / `theme` / `grain` / `grade` / `bg_blur`：单页微调主题、颗粒度、色调与背景虚化。

## card：杂志封面 / 人物档案 / 斜切分屏 / 剧照框 / 互动选项

```json
{
  "kind": "card",
  "layout": "choice_ending",
  "background": "assets/room.png",
  "kicker": "YOUR CHOICE",
  "prompt": "如果是你，你会怎么选？",
  "choices": ["假装不认识他，转身离开", "追出去把话说清楚"],
  "footer": "《作品名》 · 第一章",
  "art_text": "",
  "source": {"locator": "第一章末尾分支", "visual": "雨夜便利店门口抉择画面"}
}
```

支持的 `layout`（审美规范见 [aesthetic-craft.md](aesthetic-craft.md)）：
- `poster_cover`：P1 电影海报封面（禁止传统对话框）。支持 `title`、`subtitle`、`kicker`、`title_position`（`top`/`bottom`/`center`）、`centering`、`sprites`。
- `dossier_card`：P2 人物/世界观档案卡。支持 `title`（角色名）、`kicker`、`tags`（短标签数组）、`summary`（1–2 句介绍）、`sprites` 或 `path`。
- `split_dialogue`：斜切双人对手戏分屏。`panels` 为长度 2 的数组，每项含 `image`/`background`、`sprite`（可选角色名）、`centering`、`label`；底部可配 `speaker` + `text`，顶部可配 `context_hook`。
- `editorial_still`：质感剧照卡。`frame` 支持 `full`、`polaroid`、`letterbox`、`magazine_inset`；可配 `title`、`subtitle`、`context_hook`、`text`。
- `choice_ending`：P6 分支互动收尾。支持 `prompt`、`choices`（字符串或 `{"label","text"}` 数组）、`footer`、`kicker`。
- `bad_end`：坏结局盖章卡（用于 `double_be_rewrite` 模式）。必填 `stamp_title`；支持 `stamp_badge`（默认 `BAD END`）、`stamp_position`（`bottom` / `center` / `top_right`）、`rewind_label`（如 `不服，重来！`）、`selected_choice`、`context_hook`、`speaker`、`text`、`sprites`。
- `rewrite_demo`：`if_line` 实时改写演示卡。必填 `rewrite_prompt`；支持 `brand_label`（默认 `if_line · 实时改写`）、`status_label`（默认 `AI 实时改写中…`）、`teaser_note`、`context_hook`、`speaker`、`text`、`sprites`。

所有 `card` 项渲染出的文字都会自动写入 `printed_text` 进入文案与数字预检。

## image：散图或真实截图

```json
{
  "kind": "image",
  "path": "assets/character-card.png",
  "fit": "solid",
  "matte": "#f6f3ef",
  "source": "导出的原始角色卡"
}
```

| fit | 用途 |
| --- | --- |
| `blur`（默认） | 原图完整居中，模糊放大铺底；适合 CG / 原梗封面 |
| `solid` | 原图完整居中，同色补边；适合浅底立绘卡、透明立绘 |
| `cover` | 铺满并居中裁切；只在允许裁掉边缘时使用 |

`matte` 可指定颜色。未指定时，不透明图片用四角中位色补边；四角带透明的图片用浅色底。透明 PNG 先与底色正确合成，再导出 RGB，避免直接去 alpha 产生黑底。

`source` 在两种图片项中都支持字符串或 JSON 对象。记录真实来源，不放密码、token 或有凭据的 URL。脚本保留来源信息但不会替你验证业务归属或剧情真伪。

### 插画裁切与排字

一张原图可以铺满，也可以嵌在纸色留白中。以下是字段示意，文案与位置根据每张实际画面确定。

```json
{
  "kind": "image",
  "path": "assets/reading-room.png",
  "fit": "cover",
  "matte": "#f5e9d6",
  "art_box": [0, 300, 1080, 1330],
  "centering": [0.7, 0.5],
  "art_text": "",
  "lettering": [
    {"text": "明天就得交。", "xy": [72, 80], "size": 78, "color": "#233147"}
  ],
  "source": {"locator": "第一章，孩子向女仆求助", "visual": "原作书桌关键帧，孩子抬头等答复"}
}
```

- `art_box` 可省略，默认全幅。单位为 1080×1440 成图上的像素，边界依次为左、上、右、下。`matte` 为边缘底色。可选 `centering` 仅适用于 cover 裁切。横向从保留左侧到右侧、纵向从上到下，范围 0 到 1。
- `shade` 可取 `none`、`top`、`bottom`，在指定边渐暗。图上已有足够留白时可省略。文字最后绘制。
- `lettering` 可省略或为空。按次序绘制文字块。`xy` 为左上角，`size` 为字号。可指定 `font`、不透明 `color` 和 `leading`（相邻行顶端间距）。用换行控制断句，超出画布会报出该句。物理边界由脚本检查，实际遮挡要看成图。
- `art_text` 适用于 image 和 scene，只登记裁切后背景、截图、立绘等像素里原有的可辨文字。外部已经排好的 PNG 也在这里抄入最终上屏字。看过确实无字填 `""`。省略时可出校样，预检会指出尚未检查的页。脚本没有 OCR。`lettering`、VN 角标、名牌和对白自动进入预检。

### 为有叙事作用的数字保留证据

```json
{"number_notes": [
  {"phrase": "离推免线差 0.02 分", "source": "第一章开场，推免排名", "reason": "这点分差解释她为什么要争取交流学分"}
]}
```

填写观众实际读到的短语。裸数字无法整帖放行，相同数值出现在其他语境仍会被指出。原话或正式作品名可连同上下文登记。原文来源和理由供编辑复核，由编辑决定是否值得保留。预检保留文案原貌。无意产生的数字要改回素材或文案。

## style 默认值

```json
{
  "text_size": 38,
  "name_size": 40,
  "tag_size": 27,
  "speaker_height": 980,
  "other_height": 850,
  "dim_factor": 0.55,
  "box_color": "#0a0e18bc",
  "name_colors": {"小夏": "#7058a8e8"}
}
```

字体大小范围 16–72；人物高度 100–2880。`dim_factor` 是覆盖的黑度，`0.55` 表示亮度保留约 45%，alpha 不变。对话框会随正文大小调整高度；人物高度按去透明边后的实际内容计算，旧坐标可能需要重排。

## 交付与核验

每个新包包含：

- `images/01.png`…：按最终发布顺序编号，包括展开后的分页。
- `preview.jpg`：按从左到右、从上到下排列的 300×400 成图缩略图，顺序与清单一致。
- `post.json`：完整标题、正文、话题、平台及可选账号。
- `发布审核单.md`：顺序图片链接、预览、全文文案、待处理问题、保留的数字及各自出处和理由。
- `manifest.json`：来源、上屏文字、数字审查、文件顺序与 SHA-256。最后写入以标记完整包，状态为 `awaiting_user_review`。

`--verify PACKAGE_DIR` 检查文件缺失、变动、清单外文件及文案/图片清单一致性。它不证明内容质量、平台可见性或用户已批准；发布审批仍按 SKILL.md 执行。失败/中断且没有 manifest 的目录不能交付。修改产物时应改原始配置并重新生成，不手改审核包。

`--preflight PACKAGE_DIR` 同时完成文件核验与交接检查。退出码 0 / `ready_for_user_review` 表示可提交用户审定，1 / `needs_revision` 会列出待处理事项，2 表示配置或文件校验出错。未选账号也能正常生成本地预览。旧版包仍能 `--verify`，需要交接发布时从旧配置补全底图文字登记后重出。实际话题、平台状态和用户批准均须另外核对。

## 从旧脚本迁移

旧 `WORK_TITLE / CHAPTER_TAG / FONT / OUT_DIR` → `work_title / chapter_tag / font / output_dir`。
旧 `BG_PATH / SPRITES / NAME_COLORS` → `background / portraits / style.name_colors`。
旧 `SCENES` → `images` 中 `kind: "scene"` 的项；旧 `PAD_TO_34` → `kind: "image"` 的项，`fit: "blur"`。旧元组立绘改为具名字段。

不再使用 Python CONFIG 段或自填输出文件名；通过单个 `images` 数组确定混排顺序。命令需传 `--config`，不给配置会显示帮助并退出，不沿用示例作品。
