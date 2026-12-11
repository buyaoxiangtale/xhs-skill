# promo-pack

多平台宣发「发布包」工厂：给它图片素材（可选配音），产出一套图文帖图片、一条竖版/横版短视频、四平台可直接粘贴的文案。**它不发布任何内容**——发布永远由你手动完成（小红书电脑创作者中心 / 手机 APP / 各平台网页）。

## 它能做什么

- `plan`：把你的素材整理成镜头清单（shots.json），Agent 或你自己可编辑
- `images`：把任意图片统一成平台画布（小红书 3:4 竖版 / 16:9 横版），带 VN 对话框排版、封面拼贴预览
- `video`：乙游质感竖版短视频（1080×1920）——光斑粒子、漏光转场、眼神特写、极慢推近、心跳脉冲、逐字柔光字幕、慢镜、柔焦落版；配音对齐、合成音效、自产配乐垫底（零版权，音量可调）；落版只显示品牌名不显示网址
- `copy`：生成小红书/小黑盒/抖音/B站四套文案（标题+正文+话题），纯文本可直接粘贴；无 API key 时降级为结构模板由你填
- `check`：分平台机检（字数/图片尺寸/视频规格/落款/标点配对），全绿才算交付

## 安装

配合视觉小说原作推荐时，保留完整仓库，客户端的 `promo-pack` 入口可链接到其中的 `promo-pack/`。脚本从实际源码位置寻找共享模块。在其他目录单独复制安装时，通用 `pack.json` 素材包可独立使用。要读取作品理解稿或共享 SOP，需另装 `xhs-vn-post`，可设置 `XHS_VN_SKILL_DIR` 为其绝对路径。

Python 3.10+，需要中文字体。安装本目录的依赖和浏览器：

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Playwright Chromium 用于 HTML 封面和视频叠字，启动失败时这两项回退到 Pillow。视频编码使用系统 FFmpeg 或 imageio-ffmpeg。下文命令从本技能目录执行；从作品目录执行时请把脚本换成其绝对路径，`--workdir` 指向作品目录。

## 作品介绍

从原作选戏、写推荐或设计剧情短片时，先读 `xhs-vn-post` 的入口。已有共用的 `post.json` 和作品理解稿后，按[剪辑和打包流程](SKILL.md)生成本地审核包。

## 通用素材包

试跑仓库示例时，从本技能目录依次执行 `python scripts/promo_pack.py --workdir examples/demo plan` 和 `python scripts/promo_pack.py --workdir examples/demo images`。使用 `make-dist` 的 ZIP 时，先执行 `python examples/demo/make_demo_images.py` 重建示例素材。

```
# 1. 体检：环境缺什么一目了然
python scripts/promo_pack.py doctor

# 2. 初始化一个发布包目录（生成 pack.json 模板）
python scripts/promo_pack.py --workdir 我的宣发 init

# 3. 填好 pack.json 里的素材路径和简介后：
python scripts/promo_pack.py --workdir 我的宣发 plan        # 出镜头清单
python scripts/promo_pack.py --workdir 我的宣发 images     # 出图
python scripts/promo_pack.py --workdir 我的宣发 video      # 出片
python scripts/promo_pack.py --workdir 我的宣发 copy       # 出文案
python scripts/promo_pack.py --workdir 我的宣发 check      # 机检

# 或一条龙：
python scripts/promo_pack.py --workdir 我的宣发 run
```

## 安全与边界（必读）

- 本工具**不含任何账号凭据**，也**不执行任何发布动作**
- 私有配置（服务器地址、密码、API key）放 `~/.promo-pack/private/` 或环境变量，绝不写进本目录
- 分享素材包前核对交付清单，私有配置、凭据和日志留在本机
- if_line 适配器通过 HTTP 接口读取项目和素材。

## 目录结构

```
config/default.json           全局默认（风格/平台/字体探测/LLM）
config/profiles.json          三套画布（3:4、9:16、16:9）
config/platforms/*.json       四平台规格（字数等，标"建议值"可改）
config/styles/*.json          otome/meme/clean 三种视觉风格
config/brands/example.json    落款模板示例
scripts/promo_pack.py         CLI 主入口
scripts/render.py             排版引擎
scripts/motion.py             视频效果器（逐帧）
scripts/sfx.py                合成音效
scripts/copywriter.py         文案生成
scripts/adapters/folder.py    通用图片目录适配器
scripts/adapters/ifline.py    if_line 后端适配器（可选）
examples/demo/                示例配置与素材，用 plan 重建镜头清单，用 images 生成图文
```

## License

MIT
