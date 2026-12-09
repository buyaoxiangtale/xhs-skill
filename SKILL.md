---
name: xhs-vn-post
description: 为视觉小说制作小红书、小黑盒图文推荐。从原作和路线选戏，用原作画面或宣发插画制作手机轮播，核对上屏文字与数字，交付有序图片、完整文案和发布审核包。可与 promo-pack 共用理解稿和视频介绍词。实际发布须经用户明确审核。
---

# 视觉小说图文推荐

**人话摘要**　先读到一场值得推荐的戏，再让一个没玩过的人看图也能懂。封面给人翻页的理由，内页把这件事演给他看，正文补上推荐人的判断。交付时让用户直接看到成图和完整待发文案。

## 接到作品后

做作品推荐时，按[原作阅读与选戏](references/story-editing.md)核对版本、路线和实际可读范围，在作品目录定稿《作品理解稿.md》。先用自己的话说出谁想做什么、为什么、做完后谁受了影响。一起做视频时，图文与 promo-pack 共用这份稿和原文出处。图文按翻页阅读来写，视频按观众实际听见的介绍词来剪。只整理用户选好的图片或对白时，可直接排版。

在 if_line 中先读目标仓库的 CLAUDE.md。使用已完成的原作素材、透明原立绘和可定位的对白。可读同一版本的导出、公开快照、当前项目情景或阅读器实机。章节脚本可从现有读取接口取，检查实际结构。标明实机、原作关键帧、排版合成、另绘宣发插画各自的出处。凭据留在本机配置。

## 选画面与写上屏字

制作推荐帖时必读[图文编排与数字取舍](references/carousel.md)与[电影感视觉编排、路人盲审与多模态自检规范](references/aesthetic-craft.md)；如要制作**「坏结局 → 引导去平台做更好选择/实时改写」**冷启动爆款图文/短视频（支持 1 个或 2 个坏结局），请按[坏结局改写 SOP](references/double-be-sop.md)执行（`sop_mode: "be_rewrite"`，兼容 `"double_be_rewrite"`，支持 `bad_end` 印章卡与 `rewrite_demo` 实时改写卡）；如要制作**全视频模型驱动（首帧锁脸 + H3 原生有声台词）的「完整故事 → 关键转折故意选错 → 坏结局 → 结尾弹窗引导 `if_line`」**跨题材通用短片，请按[全视频故事互动 SOP](references/story-video-sop.md)执行（`sop_mode: "story_be_cta"`）。把理解稿里的动作、信息差或表情落到具体画面。**默认以审美和路人 3 秒看懂为最高优先级，不计成本做到杂志/电影级成图**：

- **选定审美主题（`theme`）与视觉节奏**：在 `post.json` 指定 `theme`（`noir_cinema` / `warm_healing` / `editorial_magazine` / `ethereal_fantasy` / `cyber_pop`）启用 HTML/CSS + Playwright 高质感渲染引擎。整组图文按“P1 电影海报封面 → P2 杂志档案卡 → P3~P5 电影字幕风 / 斜切分屏 / 拍立得或宽银幕剧照 → P6 互动分支选项卡”安排视觉节奏，禁止连续 4 页以上同模板。
- **封面（`poster_cover`）**挑一个本期确实讲到的悬念或瞬间。**封面禁止放置传统游戏对话框**，用大字标题、10–18 字情绪副标题与冲击力特写抓住点击。先用手机缩略尺寸看焦点和完整标题。
- **内页（“上导读 + 下原话”）**在 `cinema_scene` / `split_dialogue` 上方用 `context_hook`（10–18 字推荐人口吻）交代前情钩子，下方保留逐字核对的真实剧本台词，或用 `editorial_still` 呈现无字反应、局部特写与拍立得/宽银幕对照。生成底图时给后期排字留位，要求清除无意出现的文字、伪字和数字。已有通用 OpenAI 生图服务见[本机封面 API](references/cover-api.md)；如本机配置了私有 ComfyUI 生图/改图/9:16 有声视频服务（外置 `~/.xhs-vn-post/media.local.json`，不入仓库），优先先跑 `python scripts/media_gen.py doctor` 再按[私有媒体生成指南](references/media-gen.md)执行 `t2i` / `edit` / `video`。
- **结尾互动（`choice_ending`）**如果原作存在真实分支抉择，末页将其做成毛玻璃互动选项卡片并配提问；无核实选项时使用 `editorial_still` 收尾。
- **文案**把解释性转场交给推荐人，把有性格的台词留给原角色。数字进标题、画面、正文或话题之前，问删去它会不会让人误解人物的选择。能用情境讲清的精确次数和钟点留在底稿。决定动机的分差、倒计时、作品正式名称和数字原话可按出处保留。选用直接引语时保全原句，改写只用于转述。
- **正文与话题**点明这是哪部作品、哪段体验，以及为什么值得亲自玩。正文可以补一个图里看不到的缘由。封面承诺要在内页兑现。核对作品名、角色名、分支、剧透和平台署名。

## 合成、双门禁自检与试看

将 [post.json 示例](examples/post.example.json) 复制到作品目录，替换其中的示意素材和文案。顺序填写 `images`（支持 `card` / `scene` / `image` 任意混排）。在 `art_text` 逐张登记裁切后底图上原有的可辨文字；当面看过确实无字才填空字符串。字段、数字说明及视频衔接见[配置说明](references/config.md)。

使用 Python 3.10+、Pillow、Playwright Chromium 和中文字体。在本技能目录执行。素材、字体、理解稿、正文及配置里的输出路径均相对于作品配置。

```powershell
python scripts/compose_screens.py --config "作品目录/post.json"
python scripts/compose_screens.py --verify "本次包目录"
python scripts/compose_screens.py --preflight "本次包目录"
```

**双门禁自检闭环（交付用户前必须完成）：**
1. **Gate 1 零背景路人盲测**：用 `invoke_subagent` 发起一次隔离盲测，**只给它看即将上屏的文字（不给原剧本和理解稿）**，让它复述故事、人物关系和卡壳点；若它读不懂或理解跑偏，立即回去重写 `context_hook` 或调整分镜直到通顺。
2. **Gate 2 多模态视觉自检**：每次导出后必须用 `read_file` 打开 `preview.jpg` 与关键成图（`images/01.png`…）逐张审看：检查文字是否遮挡眼睛/人脸、对比度是否清晰、立绘是否自然融入暗角、版式是否有呼吸感与节奏感、有无伪字。只要发现瑕疵，立即修改 `post.json` 构图/裁切/字号参数重导出并复看，直到视觉完美为止。

全视频故事模式（`sop_mode: "story_be_cta"`）在上面两道之外，下面三道也不能跳过。细则见[全视频故事互动 SOP](references/story-video-sop.md)。

1. **Gate A 资产冻结**：全片只锁一个 `style_id`。角色先出正面全身，再从这张派生正脸、三视图和换装，禁止图生图串联。重复场景先出无人空镜。这些参考图画风、线条和色域一致之后，才允许生成分镜首帧。
2. **Gate B 抽帧拦截**：8 段视频生成后、烧字幕之前，必须跑 `python scripts/media_gen.py audit-clips --dir assets --output clips_audit_sheet.jpg`，并看这张总览。画风漂移、换脸、僵硬口型、手或道具穿帮、脸掉进底部 22% 或右侧 15%，该镜重抽，不带崩坏片段进剪辑。
3. **Gate C 成片核对**：`promo_pack.py check` 按 `theme` 使用分档亮度，并核对 `assets/generation_ledger.jsonl` 里的 `dialogue_sha256` 与烧录字幕。台词改了却没重抽视频，机检必须红灯。台词、选项和 Prompt 只写在 `storyboard.json`，用 `python scripts/compile_storyboard.py --input storyboard.json` 生成剪辑稿和生视频清单。

## 从审核到发布

1. 校样阶段允许账号待定。准备交接时运行 `--preflight`，先处理它列出的待核数字、遗漏的底图文字、模板、账号或平台署名。脚本只核对登记的内容。实际画面美感、嵌字是否漏抄、话题是否存在及平台编辑器计数仍要检查。
2. 把**这一版的图片顺序、封面、完整标题、正文、话题、平台和实际目标账号**给用户看。**只有用户明确同意这份完整包后才可发布。** 单纯说图好看、未回复、答复含糊或要求修改，都停在审稿。任何图片、顺序、文案、平台或账号变动后重新出包并重审。
3. 得到同意后，再对同一包运行 `--preflight`。小红书交给 `xiaohongshu-upload`，核对实际账号，按 manifest 的 images 顺序取图片。上传命令执行即发布。小黑盒交给 `xiaoheihe-article-publish`，正文末尾须有「图文由 if_line 制作」。仅请求看样、改 skill 或做素材时，交付本地结果即完成。
4. 发布工具返回后，分别记录平台、账号、回执以及是否已确认可见。结果不确定时先查已有回执，不自动重发。平台限制无头访问时避免反复刷新。需要编辑、删除或重发时，按平台现有能力与用户指示处理。
