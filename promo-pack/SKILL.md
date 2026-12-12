---
name: promo-pack
description: 将短剧分镜和素材制作成含封面、标题、简介、成片及 if_line 引导的本地审核包。也支持插画、游戏截图、镜头或录音的多平台打包、剪辑和机检。
---

# 已选素材的制作与打包

已有素材清单或 `pack.json` 时直接走下方「通用素材包」。从原作开始的任务先读 `xhs-vn-post` 的根入口，由它确定模式和原作出处，然后在这里制作。图文与视频联做时共用《作品理解稿.md》和 `post.json`。

本页的 `scripts/` 和 `references/` 相对于本技能目录。需读取共享 SOP 时，先定位 `xhs-vn-post` 的实际根目录（完整仓库内为 `promo-pack` 实体目录的父目录，分开安装时可用 `XHS_VN_SKILL_DIR` 指定），再打开其 `references/` 下的文件。

## 短剧包

如果用户给剧本或要改戏，按主技能 `references/episode.md` 选戏、编写带 `episode` 的分镜，由 AI 按 `references/director-storyboarding.md` 做剧本三读和分镜三看，核对本版记录后走盲测、用户审稿和媒体制作。仅打包已选素材时直接读取分镜和同目录同版 `video-edit.json`，不声称已完成未做的审稿。沿用同一份编译稿做标题、简介、封面和 if_line 引导。无需为视频另写图文稿或运行 init。

1. 首个封面镜头或专用底图可用时跑 `python scripts/promo_pack.py --workdir "作品目录" cover`，看 `out/home/blind_review_home.md` 与实际手机缩略图。确认封面加标题讲清这集发生的事，简介补足动机与代价。
2. 素材齐全后跑 `python scripts/promo_pack.py --workdir "作品目录" run`，依次完成 plan、video、copy、check。每次更新剧本或文案都回到分镜源文件，重编译再出包。按主技能的 `references/story-video-sop.md` 复核片尾和完整包。只用 `check --video-only` 的结果仅供内部审片。

## 通用素材包

在作品目录运行，将脚本路径替换为本技能的实际位置。

```powershell
$promo = "本技能根目录的绝对路径/scripts/promo_pack.py"
python $promo doctor
python $promo --workdir . init
```

`doctor` 检查字体、Pillow 与 ffmpeg。`init` 生成 pack.json，填写项目名、素材路径（相对 `pack.json` 或绝对路径）、品牌、目标平台、风格、文案等。要强调某张素材时在 `pack.json` 对应项填 `climax: true`。通用包由 `plan` 生成 `shots.json`，手调后用 `video` 出片；再次 `plan` 或 `run` 会重新生成镜头清单。有单独录音的镜头必须记录它对应的原文。只有原文有真实选择时才填 choice。选项、解说与品牌落版要适合本作品。

可分步运行 `images`、`video`、`copy`、`review`、`check`。无模型配置时，`copy` 将模板保存到「文案草稿」。把成稿写进 `pack.json` 的 `final_copy`，例如 `{"xhs":{"title":"实际标题","body":"完整正文","tags":[]}}`，再跑 `copy` 和 `check`。使用 `copy --llm` 前先确认配额。通用视频的 `style` 见 `config/styles/`，字体与画布见 `config/default.json` 和 `config/profiles.json`。

## 承接作品推荐的剪辑稿

`video-edit.json` 通过带 `editorial_brief` 的 `post.json` 或 `pack.json` 的 `story_post` 接入。拿到原稿后，以 `scene.text` 和来源定位核对实际音轨。需要竖屏构图时可设 `source.video_background`，需要新增声音时按[配音准备](references/directing.md#配音准备)用指定的服务试配。补取旧项目素材时可用 `fetch-ifline --project ID --path-id PATH --chapter 0 --start INDEX --count N`，冻结发布版只取同版素材。

按[剪辑与表演](references/directing.md)在作品目录写 `video-edit.json`，一句旁白可跨多个景别。按动作和原声决定停顿与切点。普通推荐片若超出时长，缩短推荐人的介绍词或另选完整原句。

用 `python $promo --workdir . run` 依次执行 plan、images、video、copy、check。完整包包含图文审核包、竖屏成片、静态封面、从成片截取的分镜表和所选平台文案。只做图文可用 `images`。

## 成品验收与交付

- 打开实际图片和成片，在手机尺寸检查主体、字幕、控件遮挡和选项状态。修正问题后重新导出并复看，每道视觉检查最多自动返工两轮。详见主技能的 `references/visual-review.md`。
- `be_rewrite` 和 `story_be_cta` 分别按主技能的 `references/double-be-sop.md` 和 `references/story-video-sop.md` 验收。按[剪点复核](references/directing.md#剪点复核)检查采用段、选项阅读时间、音效和运镜。
- 单篇图文统一 3:4，缩到手机宽度检查人物、动作和文字。竖屏底部与右侧给平台控件留空间。先处理画面运镜，字幕和名牌最后绘制；选封面用完整静帧。
- 图文推荐执行主技能 `references/aesthetic-craft.md` 的双门禁。剪片后看有声版与静音版，打开 `storyboard.jpg` 和 `covers/cover_1.png` 核对人脸、字幕、听感及节奏。普通剧情推荐片可再请陌生观众复述动机、变化和结果；全视频的时间轴盲测在生图前完成。
- 作品推荐的图文包按主技能的 `--preflight` 交接，字幕和镜内题字与同稿的 `number_notes` 对照。
- 交付实际使用的封面、图序或视频、标题、正文、话题、目标账号及审核单。账号待定时标记待核对。**发布前须用户看过完整版本并明确同意，任何修改后重新审核。此 skill 只生成本地文件。**
- 话题池仍须在平台确认。短剧片尾回扣人物行动，说明在 if_line 能做什么；普通推荐片落版保留作品名与品牌。链接按平台约定放正文。凭据来自环境变量或私有配置，不写入发布包。
