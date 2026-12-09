# 全视频故事 SOP（`story_be_cta`）

目标只有五个：画风不飘、人脸不换、动作不诡异、前后镜接得上、台词和字幕是同一句。

结构仍是：完整故事 → 关键处故意选错 → 演完坏结局 → 结尾弹出 `if_line` 引导卡。推荐 35–55 秒，上限 60 秒。前 3 秒不出现 Logo 和产品名。

## 一、单一数据源

台词、选项、印章、引导卡、镜长和 Prompt 只写在工作目录的 `storyboard.json`。顶层只有一个 `style_id`。

```powershell
python scripts/compile_storyboard.py --input "作品目录/storyboard.json"
python scripts/compile_storyboard.py --input "作品目录/storyboard.json" --check-refs
```

它写出同目录的 `video-edit.json` 和 `media_jobs.json`。不要手改剪辑稿里的字幕去迁就另一份 Prompt。

每个镜头的 `refs` 必须是工作目录里的相对图片路径，不能写绝对路径，也不能用 `..` 跳出目录。默认只提示还不存在的参考图。加上 `--check-refs` 时，缺图会让编译失败。上一镜的尾帧 `clip_xx_tail.png` 可以先写进 `refs`，编译时不要求这张图已经落盘。

单镜还可以写可选字段，编译后原样进入 `media_jobs.json`：`complexity`、`frame_seed`、`video_seed`，以及动作终点图 `end_frame`（也可以写成 `prompt_end_frame`）。同场景续接时写 `last_frame_from`，填上一镜的 id。

画风预设在 `config/visual_styles.json`。`media_gen.py` 会在请求前拼上该画风的正向锁和排除词。分镜 Prompt 里禁止再写另一套画风的词。例如锁了 `kr_manhwa_luxury` 时，不能写 `photorealistic`、`DSLR`、`bokeh`、`porcelain skin`。

## 二、五步资产流水线

1. **定妆全身** `ref_<name>_full.png`：浅灰纯色背景、正面平光、自然站立、不拿道具。用 `t2i`。Gate A 确认这张脸可以继续用，再往下做。
2. **正脸** `ref_<name>_face.png`：只参考全身锚点，锁五官、瞳色、发型和固定配饰。
3. **三视图** `ref_<name>_turnaround.png`：只参考全身锚点。正面、90° 侧面、背面等高并排。Prompt 写明 `no labels, no arrows, no annotations, plain solid background`。
4. **换装** `ref_<name>_outfit_<tag>.png`：同时参考全身和正脸。湿风衣、办公室西装这类换装必须先单独出图。禁止在同一张复杂场景里又换装又换景。
5. **空镜和道具**：每个会重复出现的场景先出无人空镜 `bg_<scene>.png`。同一场的镜头都把这张空镜放进 `--ref`。跨镜道具写在 `storyboard.json` 的 `props` 里，编译时会附进该镜的生成清单。

派生图只参考最初的正面全身，禁止用上一张派生图再去生下一张，以免一张张漂走。

生图可以用 ComfyUI，也可以把 `image.provider` 设为 `openai`，用 `gpt-image-2.6-sunburst`（定稿 `quality=high`）或 `gpt-image-2.6-flare`（草稿）。`--ref` 可以重复。单人镜头传正脸、服装和空镜；双人镜头再加第二张脸，并把 `--complexity` 设为 `high`。Prompt 按顺序写清每张图的职责：`Image 1 is Character A... Image 2 is Character B... Image 3 defines the room.`

每次 `t2i` / `edit` / `video` 成功后，都在输出目录追加 `generation_ledger.jsonl`，记下实际发出的 Prompt、参考图哈希、`--dialogue` 和种子。

## 三、景别、口型和动作

40 秒、8 镜里，正脸或近景开口最多 2 镜，只留给最重的两句。其余镜头用这些景别：

- 3/4 侧脸中景
- 过肩镜头：说话人的背或侧影，加上听的人的反应
- 手、笔、戒指、文件夹、酒杯的局部，台词用画外音

禁止连续两镜用同一个 `shot_size`。编译脚本会拒绝。

首帧只画动作开始前的那一瞬间。不要在首帧里写“正在签字”“刚把戒指放下”“正在甩协议”。

一个镜头只做一个单向动作，按「起点 → 这一下动作 → 终点」写。发型、耳环、衣领、光影是不变量。眼神、抬头、轻推文件才是变量。不要在 5 秒里塞两套复杂的手部动作。

同场景的下一镜，用上一镜尾帧续上：

```powershell
python scripts/media_gen.py extract-frame --video assets/clip_04.mp4 --at tail --output assets/frame_04_tail.png
```

把这张图作为下一镜的 `--ref` 或 `--first-frame`。工作流配了 `last_frame_node` 时，还可以给 `video` 加 `--last-frame`，锁住动作终点。

`run-jobs` 遇到 `last_frame_from` 时，会先抽出上一镜尾帧 `clip_xx_tail.png`，再跑这一镜的 `frame_prompt`。尾帧会补进这次 edit 的参考图；`refs` 里已经有它就不重复。生成出来的首帧仍是视频的第一帧。`frame_seed` 传给首帧，`video_seed` 传给视频，`complexity` 传给 edit。工作流里有 `last_frame_node` 时，`end_frame` 会作为 `run_video(..., last_frame=...)`。没有这个节点时，终点图不会送进视频请求。

换了时间和地点时，要么改成同一晚、同一色温的空间，要么在切过来之前加不超过一行的时间标，并给 0.3 秒叠黑。

## 四、镜长和声画衔接

不要把全片切成 8 段一模一样的 5 秒。挑衅和反转用 3.2–4.2 秒，抉择、酝酿和结尾悬念用 4.8–5.8 秒。6 镜以上如果镜长全相同，编译直接报错。

`video-edit.json` 的段上可以写：

- `audio_lead_in`：本段原声提前进入上一段结尾（J-cut），例如暴雨声提前 0.4 秒
- `audio_tail`：本段原声在下一段画面开头再留一点（L-cut）

第一段不能 lead-in，最后一段不能 tail。一段里有多个 `cuts` 时，lead-in 只提前第一条原声，tail 只延长最后一条原声。切入点加上提前量和延长量不能超过该片段的实测时长。

## 五、三道门禁

**Gate A。** 全身、正脸、三视图、换装和空镜齐了，并且看起来是同一套线、同一套颜色之后，才生成分镜首帧。

**Gate B。** 片段都落盘、还没烧字幕时：

```powershell
python scripts/media_gen.py audit-clips --dir "作品目录/assets" --output "作品目录/clips_audit_sheet.jpg"
```

逐镜看画风、是不是同一张脸、口型是否发僵、手指和道具有没有长错、脸和关键动作有没有掉进底部 22% 或右侧 15%。有一镜不合格就重抽这一镜。

**Gate C。** `promo_pack.py review` 按 `theme` 定亮度线：`noir_cinema` 38、`cyber_pop` 42、`ethereal_fantasy` 46、`editorial_magazine` 48、`warm_healing` 55。主体中部区域用同一条线。`check` 用账本里的 `dialogue_sha256` 对烧录字幕。对不上就红灯，先改 `storyboard.json` 再重抽该镜，然后重新编译。
