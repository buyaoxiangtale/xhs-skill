# promo-pack

多平台宣发「发布包」工厂：给它图片素材（可选配音），产出一套图文帖图片、一条竖版/横版短视频、四平台可直接粘贴的文案。**它不发布任何内容**——发布永远由你手动完成（小红书电脑创作者中心 / 手机 APP / 各平台网页）。

## 它能做什么

- `plan`：把你的素材整理成镜头清单（shots.json），Agent 或你自己可编辑
- `images`：把任意图片统一成平台画布（小红书 3:4 竖版 / 16:9 横版），带 VN 对话框排版、封面拼贴预览
- `video`：乙游质感竖版短视频（1080×1920）——光斑粒子、漏光转场、眼神特写、极慢推近、心跳脉冲、逐字柔光字幕、慢镜、柔焦落版；配音对齐、合成音效、自产配乐垫底（零版权，音量可调）；落版只显示品牌名不显示网址
- `copy`：生成小红书/小黑盒/抖音/B站四套文案（标题+正文+话题），纯文本可直接粘贴；无 API key 时降级为结构模板由你填
- `check`：分平台机检（字数/图片尺寸/视频规格/落款/标点配对），全绿才算交付

## 安装

把整个 `promo-pack/` 目录复制到你的 agent 技能目录：

- Claude Code / ZCode：`~/.agents/skills/` 或 `~/.claude/skills/`
- 也可以放任意位置直接命令行调用：`python scripts/promo_pack.py --help`

依赖：Python 3.10+，Pillow（必需）；ffmpeg（视频/音效需要，找不到时自动用 imageio-ffmpeg，再找不到给出安装指引）。

```
pip install -r requirements.txt
```

## 作品介绍

先按 [SKILL.md](SKILL.md) 阅读原作、写作品理解稿，并与 xhs-vn-post 共用 post.json。进入本目录运行 `python scripts/promo_pack.py --workdir 作品目录 run` 生成完整审核包。实际发布须另行取得用户对该版的明确同意。

## 通用素材包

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
python scripts/promo_pack.py --workdir 我的宣发 run --all
```

## 安全与边界（必读）

- 本工具**不含任何账号凭据**，也**不执行任何发布动作**
- 私有配置（服务器地址、密码、API key）放 `~/.promo-pack/private/` 或环境变量，绝不写进本目录
- `make_dist.py` 打包分发时会强制排除 private/、.env、cookie、日志
- ifline 适配器只通过 HTTP 接口访问（登录 → 列项目 → 下载素材），不直连数据库；直连数据库的兜底必须显式 `--allow-local-db` 且仅本机可用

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
examples/demo/                可直接试跑的示例
```

## License

MIT
