---
name: promo-pack
description: 将已选定的插画、游戏截图、镜头或录音整理为本地多平台宣传包。用于素材已定后的封面排版、按剪辑稿出片、平台文案和成品机检。
---

# 已选素材的制作与打包

已有素材清单或 `pack.json` 时直接走下方「通用素材包」。从原作开始的任务先读 `xhs-vn-post` 的根入口，由它确定模式和原作出处，然后在这里制作。图文与视频联做时共用《作品理解稿.md》和 `post.json`。

本页的 `scripts/` 和 `references/` 相对于本技能目录。需读取共享 SOP 时，先定位 `xhs-vn-post` 的实际根目录（完整仓库内为 `promo-pack` 实体目录的父目录，分开安装时可用 `XHS_VN_SKILL_DIR` 指定），再打开其 `references/` 下的文件。

## 通用素材包

在作品目录运行，将脚本路径替换为本技能的实际位置。

```powershell
$promo = "本技能根目录的绝对路径/scripts/promo_pack.py"
python $promo doctor
python $promo --workdir . init
```

`doctor` 检查字体、Pillow 与 ffmpeg。`init` 生成 pack.json，填写项目名、素材路径（相对 `pack.json` 或绝对路径）、品牌、目标平台、风格、文案等。要强调某张素材时在 `pack.json` 对应项填 `climax: true`。通用包由 `plan` 生成 `shots.json`，手调后用 `video` 出片；再次 `plan` 或 `run` 会重新生成镜头清单。有单独录音的镜头必须记录它对应的原文。只有原文有真实选择时才填 choice。选项、解说与品牌落版要适合本作品。

可分步运行 images、video、copy、review、check。无模型配置时 copy 的结构模板仅供编辑，模板保存到工作目录的“文案草稿”。把成稿写进 pack.json 的 `final_copy`，例如 `{"xhs":{"title":"实际标题","body":"完整正文","tags":[]}}`，再跑 copy、check。使用 `copy --llm` 前先确认配额。风格可用 `styles search 粒子` 或 `styles show B2`（若装有 code-animation-prompts）；不强制乙游风格。BGM、字体候选和平台画布分别见 config/default.json、config/profiles.json 与 config/platforms/。

## 承接作品推荐的剪辑稿

`video-edit.json` 通过带 `editorial_brief` 的 `post.json` 或 `pack.json` 的 `story_post` 接入。拿到原稿后，以 `scene.text` 和来源定位核对实际音轨。需要竖屏构图时可设 `source.video_background`，需要新增声音时按[配音准备](references/directing.md#配音准备)用指定的服务试配。补取旧项目素材时可用 `fetch-ifline --project ID --path-id PATH --chapter 0 --start INDEX --count N`，冻结发布版只取同版素材。

按[剪辑与表演](references/directing.md)在作品目录写 `video-edit.json`，一句旁白可跨多个景别。按动作和原声决定停顿与切点。普通推荐片若超出时长，缩短推荐人的介绍词或另选完整原句。

用 `python $promo --workdir . run` 依次执行 plan、images、video、copy、check。完整包包含图文审核包、竖屏成片、静态封面、从成片截取的分镜表和所选平台文案。只做图文可用 `images`。只做全视频用 `plan`、`video`、`check --video-only`。

## 成品验收与交付

- 每次生成后自己打开实际图片、成片或 UI 预览。手机尺寸检查构图、文字层级、对比度、遮挡和选中等关键状态。发现底图缺陷就替换或重绘失败素材，排版或动效问题就改对应配置或样式、重新导出。逐轮看新版与相关页面或前后镜，每道视觉检查最多两轮自动返工。仍未通过则提供当前最佳校样和具体问题。如装有主技能，详见其 `references/visual-review.md`。
- **电影感叠加与主题一致性**：`video-edit.json` 支持顶层 `theme`（`noir_cinema` / `warm_healing` / `editorial_magazine` / `ethereal_fantasy` / `cyber_pop`）与单镜 `context_hook`（上导读），优先调用 Playwright HTML/CSS 透明叠加层渲染无硬框电影字幕、宋体宽字距标题与羽化立绘。
- `be_rewrite` 的阶段、印章、倒带和改写输入框按主技能的 `references/double-be-sop.md` 验收。`story_be_cta` 按 `references/story-video-sop.md` 的顺序先过时间轴盲测、用户审剧本，再配音、预演和生成媒体。
- 单篇图文统一 3:4，缩到手机宽度检查人物、动作和文字。竖屏底部与右侧给平台控件留空间。先处理画面运镜，字幕和名牌最后绘制；选封面用完整静帧。
- 图文推荐执行主技能 `references/aesthetic-craft.md` 的双门禁。剪片后看有声版与静音版，打开 `storyboard.jpg` 和 `covers/cover_1.png` 核对人脸、字幕、听感及节奏。普通剧情推荐片可再请陌生观众复述动机、变化和结果；全视频的时间轴盲测在生图前完成。
- 作品推荐的图文包按主技能的 `--preflight` 交接，字幕和镜内题字与同稿的 `number_notes` 对照。
- 交付实际使用的封面、图序或视频、标题、正文、话题、目标账号及审核单。账号待定时标记待核对。**发布前须用户看过完整版本并明确同意，任何修改后重新审核。此 skill 只生成本地文件。**
- 话题池仍须在平台确认。视频落版保留作品名与品牌，链接按平台约定放正文。凭据来自环境变量或私有配置，不写入发布包。
