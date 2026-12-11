---
name: xhs-vn-post
description: 从视觉小说或 if_line 原作选戏，为小红书、小黑盒做图文轮播，或为抖音、B站、TikTok 等策划剧情短视频。适用于作品推荐、坏结局（BE）改写、全视频互动短片、分镜和角色配音。交付本地审核包，实际发布另须用户明确同意。
---

# 视觉小说图文与剧情短片

## 选择制作流程

| 任务 | 何时用 | 先读 | 核心脚本 |
| --- | --- | --- | --- |
| 作品推荐 | 从原作选戏做轮播，或配套做有声推荐 | [阅读与选戏](references/story-editing.md)。出图读[图文编排](references/carousel.md)和[视觉检查](references/aesthetic-craft.md)，剪片读[剪辑与表演](promo-pack/references/directing.md) | 图文用 `scripts/compose_screens.py`，视频用 `promo-pack/scripts/promo_pack.py` |
| `be_rewrite` | 用一至两个坏结局引出改写或好选项，做图文或短视频 | [坏结局改写 SOP](references/double-be-sop.md)，图文沿用视觉检查 | 按交付物使用上一行的图文或视频脚本 |
| `story_be_cta` | 完整演一段故事，在关键处选错进坏结局，片尾弹出 if_line 引导卡 | [全视频故事 SOP](references/story-video-sop.md) 和[导演分镜](references/director-storyboarding.md) | `scripts/compile_storyboard.py` 编译，用户审剧本后按 SOP 配音、预演、生成和剪辑 |
| 已选素材打包 | 图片、镜头或录音已选好，只需做封面、剪片、多平台文案或机检 | [promo-pack 素材包入口](promo-pack/SKILL.md) | `promo-pack/scripts/promo_pack.py` |

文档和脚本随本入口定位。下文及参考文档中的 `scripts/` 相对于所属技能目录。从业务仓库调用时，用技能脚本的绝对路径，或先解析作品路径再切换到技能目录。配置内的素材、字体及输出路径始终相对于配置文件。

## 接到作品后

做作品推荐时，按[原作阅读与选戏](references/story-editing.md)核对版本、路线和实际可读范围，在作品目录定稿《作品理解稿.md》。先用自己的话说出谁想做什么、为什么、做完后谁受了影响。一起做视频时，图文与 promo-pack 共用这份稿和原文出处。图文按翻页阅读来写，视频按观众实际听见的介绍词来剪。只整理用户选好的图片或对白时，可直接排版。

在 if_line 中先读目标仓库的 CLAUDE.md。使用已完成的原作素材、透明原立绘和可定位的对白。可读同一版本的导出、公开快照、当前项目情景或阅读器实机。章节脚本可从现有读取接口取，检查实际结构。标明实机、原作关键帧、排版合成、另绘宣发插画各自的出处。凭据留在本机配置。

用坏结局引观众去 if_line 重选时，找出原作中真正改变结果的选择。观众在选择前能看见风险，能理解角色为什么会选错，选择后能指出具体代价，并想回到那一刻试另一条路。先核对平台上这一步实际可选或可改写。选戏、盲测和成片均按[错选与代价](references/story-video-sop.md#错选与代价)验收。

## 写每条画面提示词时

从原作立绘或已确认的定妆中确定每个角色的名字、辨识特征和本场衣着。写定妆、换装、封面、图文补绘、分镜首帧、尾帧、视频及返工提示词时，把**本次画面里是谁、长什么样、在哪里、做什么**写进实际提交的正文。多人同框要分别写。传参考图时，按本次输入顺序点明哪张图提供谁的脸、服装或场景；纯文生图直接描述可见特征。

手部、背影也要点明属于谁、从哪侧入画、画框截在哪里。纯环境或纯道具镜写明「无人入画」。提交前单独读每条 Prompt，对照分镜确认能认出每个人和每个动作的主人。具体写法见[人物与参考图](references/prompt-craft.md#人物与参考图)。

角色、关系、道具和表演取自当前作品。定妆固定身份；每镜依据在场者所见、所求和转折写可见动作。手部特写写手的动作，空镜写环境变化。有明确剧情依据时才给该角色指定情绪或纠正容易演反的表情。示例里的演员、情境和措辞只演示写法。

## 图文选材与排版

按[图文编排](references/carousel.md)选封面、排页序，主题、卡片版式和手机缩略图检查见[视觉规范](references/aesthetic-craft.md)。前情用推荐人的话交代，角色直接引语逐字保留。末页的互动选项须能回溯到原作，缺少出处时用剧照收尾。

需要补绘时，先给后期排字留位。封面生成见[本机封面 API](references/cover-api.md)。使用已配置的私有媒体服务时，先用 `scripts/media_gen.py doctor` 检查环境，再按[媒体指南](references/media-gen.md)操作。

## 合成、双门禁自检与试看

无论图文还是全视频，都先冻结故事（盲测通过，并确认脚本），再花钱出图或生视频。

将 [post.json 示例](examples/post.example.json) 复制到作品目录，替换其中的示意素材和文案。顺序填写 `images`（支持 `card` / `scene` / `image` 任意混排）。在 `art_text` 逐张登记裁切后底图上原有的可辨文字；当面看过确实无字才填空字符串。字段、数字说明及视频衔接见[配置说明](references/config.md)。

使用 Python 3.10+、Pillow、Playwright Chromium 和中文字体。安装步骤见 [README](README.md)。下面的 PowerShell 示例从作品目录运行，将示意路径替换为实际路径。

```powershell
$skillRoot = "本技能根目录的绝对路径"
$compose = Join-Path $skillRoot "scripts/compose_screens.py"
python $compose --config (Resolve-Path "./post.json")
python $compose --verify "本次包目录"
python $compose --preflight "本次包目录"
```

**图文检查**按[双门禁规范](references/aesthetic-craft.md)执行。Gate 1 只用各页上屏文字盲测，通过后合成。Gate 2 逐页看预览和成图。

**全视频模式**按[全视频故事 SOP](references/story-video-sop.md)执行。时间轴盲测和用户审剧本通过后才可生成媒体。秘塔 H3 的首帧和多图输入见[媒体指南](references/media-gen.md#秘塔-minimax-h3-图片与配音参考)。

**交付前先自行看成品。** 每次生成图片或渲染 UI 后，按[视觉自审与返工](references/visual-review.md)查看实际输出。发现具体缺陷就自动修正对应素材或 UI，重新渲染并复看新版。每道视觉检查最多自动返工两轮，仍未通过时带当前最佳校样交用户裁定。

## 从审核到发布

1. 校样阶段允许账号待定。图文包准备交接时运行 `--preflight`，先处理它列出的待核数字、遗漏的底图文字、模板、账号或平台署名。脚本只核对登记的内容。实际画面美感、嵌字是否漏抄、话题是否存在及平台编辑器计数仍要检查。
2. 把**这一版的图片顺序或完整成片、封面、完整标题、正文、话题、平台和实际目标账号**给用户看。**只有用户明确同意这份完整包后才可发布。** 单纯说图好看、未回复、答复含糊或要求修改，都停在审稿。任何图片、成片、顺序、文案、平台或账号变动后重新出包并重审。
3. 得到同意后，图文对同一包再运行 `--preflight`。小红书交给 `xiaohongshu-upload`，核对实际账号，按 manifest 的 images 顺序取图片。上传命令执行即发布。小黑盒交给 `xiaoheihe-article-publish`，正文末尾须有「图文由 if_line 制作」。仅请求看样、改 skill 或做素材时，交付本地结果即完成。
4. 发布工具返回后，分别记录平台、账号、回执以及是否已确认可见。结果不确定时先查已有回执，不自动重发。平台限制无头访问时避免反复刷新。需要编辑、删除或重发时，按平台现有能力与用户指示处理。
