# xhs-vn-post

从视觉小说或 if_line 原作选戏，制作小红书、小黑盒图文轮播、坏结局改写短视频和全视频互动短片。按[制作入口的任务表](SKILL.md)选择流程。已有定稿素材可直接交给 [promo-pack](promo-pack/SKILL.md) 出封面、剪片和打包。配置字段见[配置说明](references/config.md)。素材交付到本地，发布前须由用户审核完整版本并明确同意。

## 本地开发

需要 Python 3.10+ 和中文字体。基础图文用 Pillow，主题、卡片和 HTML 版式还需要 Playwright 及其配套 Chromium。Windows 默认探测微软雅黑或黑体；Linux 可安装 Noto CJK；也可在作品配置的 `font` 字段指定字体路径。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r promo-pack/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p "test_*.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s promo-pack/scripts -p "test_*.py" -v
```

Linux/macOS 将解释器路径替换为 `.venv/bin/python`。Linux 首次安装浏览器可用 `python -m playwright install --with-deps chromium`（在虚拟环境中）。视频编码使用系统 FFmpeg 或 promo-pack 依赖中的 imageio-ffmpeg。

仅使用传统 scene/image 布局时可只装 Pillow。指定 HTML 或使用卡片布局时，缺 Chromium 会报错。`renderer: auto` 在缺少浏览器且无卡片时可回退到 Pillow；视频封面和字幕叠加也有 Pillow 回退，效果以实际成品为准。

## 生成素材

**从剧本做短剧**时，直接把原稿给 `xhs-vn-post`。助手按[短剧流程](references/episode.md)选戏和编写[带 episode 的分镜](examples/storyboard.choice.example.json)，默认做[剧本三读、分镜三看](references/director-storyboarding.md#创作自审)，再走独立盲测、用户审稿、配音、素材制作和剪辑。可单独要求 AI 审稿。脚本分步复现如下，示例需替换为当前作品的真实素材。

```powershell
python scripts/compile_storyboard.py --input "work/作品名/storyboard.json"
# AI 完成六轮自审后，核对返回的 ai_review 记录。编译器不调用模型或代填评分。
python scripts/compile_storyboard.py --input "work/作品名/storyboard.json" --check-review
# 已备好配音和实际输入图并重编译后，先本地逐镜核对，再按授权生成视频
python scripts/media_gen.py run-jobs --jobs "work/作品名/media_jobs.json" --through review
python scripts/media_gen.py run-jobs --jobs "work/作品名/media_jobs.json" --through check-review
# 指定底图或选定镜头已就绪，先看封面和首页
python promo-pack/scripts/promo_pack.py --workdir "work/作品名" cover
# 按全视频流程备齐配音、镜头并重编译后，本地合成与整包机检
python promo-pack/scripts/promo_pack.py --workdir "work/作品名" run
```

生成前按[视频输入复核](references/media-gen.md#视频输入复核)打开 `ai_review/video/index.html`，由 AI 核对本版图片、声音和送出提示词。正式制作通过 `run-jobs --require-input-review` 提交。交付时先看包内的 `blind_review_home.md`，再打开 `发布单.md` 查看成片、片尾推荐、完整文案和待审事项。线性剧本可保留原结局，互动剧本可接回原作的选择。

做内容介绍时，先按[阅读与选戏](references/story-editing.md)写《作品理解稿.md》，再按[图文编排](references/carousel.md)决定翻页、画幅与上屏字。整组使用插画也可附理解稿。只整理既定图片时，可省略 editorial_brief。底图文字、排版文字和数字出处汇入审核包。

复制 [examples/post.example.json](examples/post.example.json) 到 `work/作品名/post.json`，替换示例素材路径、真实台词、出处和文案。相对路径按配置所在目录解析。

```powershell
.\.venv\Scripts\python.exe scripts/compose_screens.py --config "work/作品名/post.json"
.\.venv\Scripts\python.exe scripts/compose_screens.py --config "work/作品名/post.json" --validate-only
.\.venv\Scripts\python.exe scripts/compose_screens.py --verify "work/作品名/out/pack-实际包编号"
.\.venv\Scripts\python.exe scripts/compose_screens.py --preflight "work/作品名/out/pack-实际包编号"
```

每次生成独立目录；`manifest.json` 为完整包标记。个人素材、文案、产物及账号凭据不应提交到仓库，`work/` 和 `out/` 已忽略。

## 作为 skill 安装

开发时将客户端的 skill 安装位置链接到本仓库根目录，安装名称保持 `xhs-vn-post`。这样修改本仓库即可直接更新安装入口，无需重新复制。

Windows 可使用目录联接（Junction），支持安装位置与开发目录位于不同盘符。在仓库根目录执行：

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\xhs-vn-post" -Target (Get-Location).Path
```

安装位置必须尚不存在；如果已有普通目录，先移到 `skills` 目录之外备份，再创建链接，避免备份被当成另一份 skill 加载。其他客户端按其实际 skills 目录选择安装位置；已有入口若链接到这个安装位置，可继续复用。

Antigravity 跨项目使用时，如果 `/skills` 没列出目录联接指向的技能，可在个人 `~/.gemini/config/skills.json` 的 `entries` 中把 `path` 直接指向技能的实体目录。也可登记普通父目录，用 `include_only` 限定子目录名。如果父目录本身就是技能（例如本仓库），请直接登记嵌套的 `promo-pack` 目录。新会话运行 `/skills` 检查。该文件保存在本机，格式见 [Antigravity 发现清单](https://antigravity.google/docs/customization-discovery/)。

`xiaohongshu-upload` 和 `xiaoheihe-article-publish` 为可选的实际发布能力，不是离线合成的运行依赖。
