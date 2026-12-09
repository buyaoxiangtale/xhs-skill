---
name: promo-pack
description: 为视觉小说制作小红书图文和竖版推荐视频，与 xhs-vn-post 共用原作理解稿、介绍词和配音记录。也支持已选定的插画或游戏素材制作多平台宣传包、封面、文案和机检，仅交付本地文件。
---

# 作品介绍与多平台宣发

**作品介绍默认从阅读开始。** 使用 xhs-vn-post 的“作品阅读与编辑”流程先弄清主角、行动原因、局面变化与玩家体验。在工作目录完成《作品理解稿.md》和 `post.json`，再排图剪片。用户只要整理给定图片或把已选定镜头做成片时，可用下文的通用入口。

只要图文时可直接运行 images，全部是带出处的插画也能生成。共享稿模式的 check 按审核包的实际页序核验，并将视频字幕、镜内后加的题字对照同一份 number_notes 检查。嵌在实机或插画像素里的字须打开成片核对。最终交给用户的图文包按 xhs-vn-post 的 --preflight 交接。

## 从原作读到镜头

1. 用同一发布版本或当前创作稿取材。公开作品按 release ID 取全部路线与各章冻结图；制作中作品按项目取故事圣经、全部路线的情景正文、大纲和选项。离线可以读取已有作品导出，写明范围和缺失段落。取材命令只输出内部阅读材料。
2. 按路线读原文，比较候选高光与前因。选好具体情景后再取该场的媒体。旧项目 `fetch-ifline --project ID --path-id PATH --chapter 0 --start INDEX --count N` 可按指定路线取剧本配音；多路线须指定路线。自动评分只辅助查找。冻结发布版的镜头和声音应从该版自己的素材绑定取，避免混入当前创作稿。
3. 介绍词在 `post.json` 的 scene.text。角色有可核实的原作音轨时，绑定对应的短句。需要合成旁白或角色配读时，使用用户指定的配音 API，按[配音准备](references/directing.md#配音准备)试配。Windows 系统音色不作为备用。可在 source.video_background 单独为竖屏构图。需要把静帧变成 9:16 动态开场 CG 或补绘表情差分时，可调用根目录 `scripts/media_gen.py`（见 `../references/media-gen.md`）生成本地 PNG/MP4 再放入 `video-edit.json`。
4. **按作品导演剪辑。** 新做推荐视频时，根据 [剪辑与表演](references/directing.md) 在工作目录编写 `video-edit.json`。让开头、发展和收尾各有戏剧任务。决定何时留出停顿、何时给动作或反应、何时拿掉声音，再选对应的画面和剪法。视频可在同一段旁白里换多个景别、切实机片段或加无对白画面，图文继续用自己的页序。
5. 使用以下命令生成预览。配套 skill 可在常用 skills 目录自动发现，独立安装可设置 `XHS_VN_SKILL_DIR` 为 xhs-vn-post 根目录。

```powershell
python scripts/promo_pack.py --workdir "作品目录" read-ifline --release RELEASE_ID --base http://127.0.0.1:56666
# 制作中的项目改用 read-ifline --project PROJECT_ID。已有原文可跳过联网读取。
python scripts/promo_pack.py --workdir "作品目录" run
```

`run` 执行 plan → images → video → copy → check。介绍模式回读原稿，交付图文审核包、1080×1920 成片、完整静态封面、从实际视频逐镜截取的分镜表及所选平台文案。使用剪辑稿时，同时交付精确到各次切画面的时间表。修改理解稿、逐镜文本、配音或剪辑稿后重新 run。素材记录与字幕均须核对实际声音。刻意静默的镜头按剧情和字幕阅读速度定时。60 秒内容纳不下，返回编辑台缩短介绍词或换完整短句。

## 通用素材包

`doctor` 检查字体、Pillow 与 ffmpeg。`init` 生成 pack.json，填写项目名、完整素材路径、品牌、目标平台、风格、文案等。plan 后可手调镜头，在要强调的素材上填 `climax: true`。有单独录音的镜头必须记录它对应的原文。只有原文有真实选择时才填 choice。选项、解说与品牌落版要适合本作品。

可分步运行 images、video、copy、review、check。无模型配置时 copy 的结构模板仅供编辑，模板保存到工作目录的“文案草稿”。把成稿写进 pack.json 的 `final_copy`，例如 `{"xhs":{"title":"实际标题","body":"完整正文","tags":[]}}`，再跑 copy、check。使用 `copy --llm` 前先确认配额。风格可用 `styles search 粒子` 或 `styles show B2`（若装有 code-animation-prompts）；不强制乙游风格。BGM、字体候选和平台画布分别见 config/default.json、config/profiles.json 与 config/platforms/。

## 成品验收与交付

- **电影感叠加与主题一致性**：`video-edit.json` 支持顶层 `theme`（`noir_cinema` / `warm_healing` / `editorial_magazine` / `ethereal_fantasy` / `cyber_pop`）与单镜 `context_hook`（上导读），优先调用 Playwright HTML/CSS 透明叠加层渲染无硬框电影字幕、宋体宽字距标题与羽化立绘。
- **坏结局 + 平台改写冷启动模式（`sop_mode: "be_rewrite"`，兼容 `"double_be_rewrite"`）**：支持 **1 个高冲击坏结局（25–38s）** 或 **2 个递进坏结局（35–45s）**，最终引导观众去 `if_line` 做出好选择/写出好结局。`video-edit.json` 支持段级 `stage`（`hook`/`be`/`be1`/`be2`/`rewrite`/`cta`）、镜头级 `stamp` 印章、`rewind_label` 倒带标识、`rewrite_box` 输入框与 `transition`（`flash_white`/`rewind`），内置 `sfx.py` 音效与安全区（底 22%/右 15%）及节奏自动校验（详见 `../references/double-be-sop.md`）。
- **全视频互动故事模式（`sop_mode: "story_be_cta"`）**：适用于跨题材全视频驱动宣发短片（推荐 35–55s，上限 60s），采用「首帧锁脸 + H3 原生台词混音（`clip_audio: true`）」演透完整 5 幕故事：前情冲突（`stage: "story"`）→ 关键转折弹出 2–4 个选项故意选错（`stage: "choice"`，`choice_overlay` + `sfx_click.wav`）→ 演完代价与坏结局（`stage: "be"`，`stamp`）→ 结尾自然弹出 `if_line` 毛玻璃引导卡（`stage: "cta"`，`cta_card`），详见 `../references/story-video-sop.md` 与 `examples/story-be-cta-video-edit.example.json`。
- 单篇图文统一 3:4，缩到手机宽度检查人物、动作和文字。竖屏底部与右侧给平台控件留空间。先处理画面运镜，字幕和名牌最后绘制；选封面用完整静帧。
- 原句、声音、出场人、路线逐镜核对。完整观看有声版和静音版，**必须用 `read_file` 打开 `storyboard.jpg` 与 `covers/cover_1.png` 检查文字是否遮挡人脸、对比度与氛围质感**，再让没读过原作的盲测 Agent 只看成片文字复述动机、变化和结果。记录答错的页或时间，修完再看。review 的亮度与动态指标只能辅助判断。
- 交付实际使用的封面、图序或视频、标题、正文、话题、目标账号及审核单。账号待定时标记待核对。**发布前须用户看过完整版本并明确同意，任何修改后重新审核。此 skill 只生成本地文件。**
- 话题池仍须在平台确认。视频落版保留作品名与品牌，链接按平台约定放正文。凭据来自环境变量或私有配置，不写入发布包。
