---
name: xhs-vn-post
description: 给一份剧本、小说片段或 if_line 原作，制作易懂的封面、标题、简介、配音短剧和 if_line 片尾推荐。也可单独多轮审核剧本和分镜的易懂度与吸引力。支持线性故事、互动坏结局、作品推荐和图文轮播。交付本地审核包，实际发布另须用户明确同意。
---

# 视觉小说图文与剧情短片

## 选择制作流程

| 任务 | 何时用 | 先读 | 核心脚本 |
| --- | --- | --- | --- |
| 剧本到短剧宣传包（默认） | 用户给剧本、故事片段或分镜，要做短剧或完整推广 | [首页与短剧](references/episode.md)、[全视频流程](references/story-video-sop.md)、[导演分镜](references/director-storyboarding.md) | 主动写带 `episode` 的分镜，编译、出封面、制作影片，再用 `promo_pack.py run` 交付本地审核包 |
| 只审剧本或分镜 | 要求查哪里看不懂、哪里会划走、改稿或复审 | [AI 多轮自审](references/director-storyboarding.md#创作自审) | 对已有材料逐轮审，给出具体问题、修改和复看结果。只有剧本时用原句或段号定位，不虚构分镜或看片结论 |
| 作品推荐 | 从原作选戏做轮播，或配套做有声推荐 | [阅读与选戏](references/story-editing.md)。出图读[图文编排](references/carousel.md)和[视觉检查](references/aesthetic-craft.md)，剪片读[剪辑与表演](promo-pack/references/directing.md) | 图文用 `scripts/compose_screens.py`，视频用 `promo-pack/scripts/promo_pack.py` |
| `be_rewrite` | 用一至两个坏结局引出改写或好选项，做图文或短视频 | [坏结局改写 SOP](references/double-be-sop.md)，图文沿用视觉检查 | 按交付物使用上一行的图文或视频脚本 |
| `story_be_cta` | 明确要做互动错选，片尾引回同一决定 | [首页与短剧](references/episode.md)、[全视频故事 SOP](references/story-video-sop.md) 和[导演分镜](references/director-storyboarding.md) | 同上。仅要审剧本时交首页稿、抉择稿和时间轴 |
| 已选素材打包 | 图片、镜头或录音已选好，只需做封面、剪片、多平台文案或机检 | [promo-pack 素材包入口](promo-pack/SKILL.md) | `promo-pack/scripts/promo_pack.py` |

文档和脚本随本入口定位。下文及参考文档中的 `scripts/` 相对于所属技能目录。从业务仓库调用时，用技能脚本的绝对路径，或先解析作品路径再切换到技能目录。配置内的素材、字体及输出路径始终相对于配置文件。

## 接到作品后

给了剧本就从该版本开始。主动完成选戏、封面构图与排字、发布标题和简介、分镜、表演、声音、剪辑和片尾推荐。用户只需提供故事，不必另填配置或自备封面。没有互动分支时用 `story_cta` 演完本集，保留原结局。先以陌生人视角验首页，再独立验剧情。完整短剧走上表第一行，跳过下方图文配置步骤。

从原作开始时，按[阅读与选戏](references/story-editing.md)核对版本、路线和出处，在作品目录定稿《作品理解稿.md》。图文和视频共用理解稿与原文出处。只整理用户选好的图片或对白时，可直接排版。

在 if_line 中先读目标仓库的 CLAUDE.md。使用已完成的原作素材、透明原立绘和可定位的对白。可读同一版本的导出、公开快照、当前项目情景或阅读器实机。章节脚本可从现有读取接口取，检查实际结构。标明实机、原作关键帧、排版合成、另绘宣发插画各自的出处。凭据留在本机配置。

用坏结局引观众重选时，按[错选与代价](references/story-video-sop.md#错选与代价)核对原作与平台入口。

## 写每条画面提示词时

定妆、换装、封面、补绘、首尾帧、视频及返工提示词都要按[人物与参考图](references/prompt-craft.md#人物与参考图)写清**谁入画、什么造型、在哪儿、做什么**。手部和背影标明归属，纯环境或道具写「无人入画」。按实际输入顺序分配参考图。表演由当前人物和情境决定。

## 图文选材与排版

按[图文编排](references/carousel.md)选封面、排页序，主题、卡片版式和手机缩略图检查见[视觉规范](references/aesthetic-craft.md)。前情用推荐人的话交代，角色直接引语逐字保留。末页的互动选项须能回溯到原作，缺少出处时用剧照收尾。

需要补绘时，先给后期排字留位。封面生成见[本机封面 API](references/cover-api.md)。使用已配置的私有媒体服务时，先用 `scripts/media_gen.py doctor` 检查环境，再按[媒体指南](references/media-gen.md)操作。

## 合成、双门禁自检与试看

无论图文还是全视频，都先冻结故事（盲测通过，并确认脚本），再花钱出图或生视频。

图文和配套推荐片将 [post.json 示例](examples/post.example.json) 复制到作品目录，替换其中的示意素材和文案。顺序填写 `images`（支持 `card` / `scene` / `image` 任意混排）。在 `art_text` 逐张登记裁切后底图上原有的可辨文字；当面看过确实无字才填空字符串。字段、数字说明及视频衔接见[配置说明](references/config.md)。

使用 Python 3.10+、Pillow、Playwright Chromium 和中文字体。安装步骤见 [README](README.md)。下面的 PowerShell 示例从作品目录运行，将示意路径替换为实际路径。

```powershell
$skillRoot = "本技能根目录的绝对路径"
$compose = Join-Path $skillRoot "scripts/compose_screens.py"
python $compose --config (Resolve-Path "./post.json")
python $compose --verify "本次包目录"
python $compose --preflight "本次包目录"
```

**图文检查**按[双门禁规范](references/aesthetic-craft.md)执行。Gate 1 只用各页上屏文字盲测，通过后合成。Gate 2 逐页看预览和成图。

**全视频模式**默认由执行本技能的 AI 做[剧本三读、分镜三看](references/director-storyboarding.md#创作自审)。先查易懂度，再找吸引力最弱的一刻，修改后回看。逐轮填写编译返回的 `ai_review` 记录，运行 `--check-review` 核对当前版，再按[全视频故事 SOP](references/story-video-sop.md)做独立盲测、用户审剧本、配音和生成。编译、核对记录都不能代替 AI 实际审稿。

**生成视频前**按[视频输入复核](references/media-gen.md#视频输入复核)执行。拿到实际图片和配音后，先用 `run-jobs --through review` 做本地预览，由 AI 逐镜读最终提示词、看原图、听原声，再把三者对照。未解决的矛盾退回对应输入。用 `--through check-review` 核对本版，正式提交视频统一使用 `run-jobs --require-input-review`。单独要求检查素材时只做本地审核，保留原件。

**交付前先自行看成品。** 按[视觉自审与返工](references/visual-review.md)逐次检查实际图片、视频和 UI。

## 从审核到发布

1. 校样阶段允许账号待定。图文包准备交接时运行 `--preflight`，先处理它列出的待核数字、遗漏的底图文字、模板、账号或平台署名。脚本只核对登记的内容。实际画面美感、嵌字是否漏抄、话题是否存在及平台编辑器计数仍要检查。
2. 把**这一版的图片顺序或完整成片、封面、完整标题、正文、话题、平台和实际目标账号**给用户看。**只有用户明确同意这份完整包后才可发布。** 单纯说图好看、未回复、答复含糊或要求修改，都停在审稿。任何图片、成片、顺序、文案、平台或账号变动后重新出包并重审。
3. 得到同意后，图文对同一包再运行 `--preflight`。小红书交给 `xiaohongshu-upload`，核对实际账号，按 manifest 的 images 顺序取图片。上传命令执行即发布。小黑盒交给 `xiaoheihe-article-publish`，正文末尾须有「图文由 if_line 制作」。仅请求看样、改 skill 或做素材时，交付本地结果即完成。
4. 发布工具返回后，分别记录平台、账号、回执以及是否已确认可见。结果不确定时先查已有回执，不自动重发。平台限制无头访问时避免反复刷新。需要编辑、删除或重发时，按平台现有能力与用户指示处理。
