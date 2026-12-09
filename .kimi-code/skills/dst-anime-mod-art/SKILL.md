---
name: dst-anime-mod-art
description: 为《饥荒联机版》生成二次元同人角色整图母版、离线拆分原生可动画部件和带专属边框的 bigportrait。Use when 用户要求饥荒 Mod 画风、细长四肢、握拳手、整图拆件、控制部件比例、补充角色 Mod 参考库或迭代生图参数/提示词/参考图。
---

# DST 二次元 Mod 整图、部件与立绘

使用 `style/dst_anime_parts_v1.json`，并遵守 `dst-character-art` 的装配和动画验收。先读根目录 `AGENTS.md` 与 `style/dst_mod_reference_v1.json`。正式策略是 `whole_master_split`：每个朝向只生成一张完整母版，全部部件从该图离线拆分，不再逐部件 AI 重画。

## 图片生命周期硬约束

- 同一角色的 AI 图不得作为该角色参考图反复修改、纠比例、补部位或局部重绘。重试必须使用新输出文件和原始资料，不引用失败图。
- 验收失败立即在 `style/art_lifecycle.json` 永久标记 `deprecated`，不可撤销，不得改名、裁切、拼板或转格式后继续使用。
- AI 图默认 `pending_review`；只有登记为 `accepted` 且哈希一致的图片才能作为其他角色的生成参考。未登记 AI 图也不能作为参考。
- 不覆盖已有 AI 图及其元数据。失败证据保留，但不得作为风格锚点、拼接输入或验收正例。
- 所有混元生图必须经过 `dst_workflow/artguard.py`；不得绕过检查。`dst_anime_mod_v2` 及其弃用锚点不可再用于生产。
- 侧面和背面母版同样从原始身份资料、原生同朝向骨架和未弃用 Mod 合成帧独立生成，不引用正面 AI 母版。整图完成后只做离线切分，不进入同角色 AI 参考链。

## 整图比例与可拆分姿势

- 模型 `hy-image-v3.5-preview`；母版 `1024x1536`；bigportrait `1024x1024`；背景移除阈值 `32`。
- 七个参考 Mod 的正面实测头高中位数为 62.8%，主要组为 58%–64%；目标设为 60%–65%、中心 63%，不机械照搬 Wilson 的 73%。躯干与下摆约 20%–26%，肩到拳底约 28%–32%，腿脚整体约 16%–21%。
- 单侧上臂可见高度约 12%–15%，小臂约 9%–11%，握拳手约 6%–8%，腿约 11%–14%，脚约 4%–6%。上臂允许圆润泡泡袖，小臂和腿必须细长，手脚窄小。
- 手臂自然下垂并略离躯干，双腿平行、脚间留缝；肩、肘、腕、髋、踝和鞋口有清晰分界，尽量避免部件互相遮挡。
- 两只手必须与原生帧同方向握拳，手指收拢；五指张开、缺手、额外肢体、长腿或正常人体比例都直接判废。
- 提示词数值只是生成约束，不等于验收。拆件后仍按原生关节枢轴、世界坐标尺度和动画矩阵检查，允许自定义 alpha、轮廓、画布和 BILD 顶点。

## 参考库

参考库包含 Wilson 原生部件和 Lake、Pinkwitch、Meruru、烁玛、雪村理子、远野汉娜、里恩七个 Mod。补充 Mod 直接从本机 Steam 创意工坊目录只读分析，不修改原目录。

```bash
python .kimi-code/skills/dst-anime-mod-art/scripts/prepare_references.py
```

整图母版使用 profile 的 `master_view_references`：每个朝向依次读取原生同朝向合成图、对应朝向 Mod 合成帧、原始身份资料。Mod 图只提供线条、平涂材质和小尺寸可读性，原生合成图提供关节和四肢尺度，身份资料只提供角色设计。

## 项目配置与生产

```json
{
  "style_profile": "dst_anime_parts_v1",
  "master_part_mask": "seeded",
  "master_head_crop_ratio": 0.63,
  "master_visual_approved": false
}
```

`master_head_crop_ratio` 是母版可见总高顶部到颈线的比例，必须按实际母版调整，不能机械沿用默认值。`master_body_seeds` 可给 `seeded` 分割提供人工种子；缺省时从原生对应区域自动选点，仍需检查分割报告。

先逐向生成并目视检查完整母版：

```bash
python -m dst_workflow generate-masters <角色名>
python -m dst_workflow generate-masters <角色名> --view front --force
```

母版不合格时立即永久弃用，并从原始资料新生成；不要用旧母版继续改。三个朝向的轮廓、比例、握拳、服装和边界都通过后，将 `master_visual_approved` 改为 `true`，再运行：

```bash
python -m dst_workflow produce-character <角色名>
```

整图策略的完整入口只执行 `map-master → derive-layers → map-master → 离线头像 → audit-master → audit-geometry → render-review`。`generate-layers` 和 `generate-parts` 会被策略防呆拒绝，不得绕过。

也可分步执行：

```bash
python -m dst_workflow map-master <角色名>
python -m dst_workflow derive-layers <角色名>
python -m dst_workflow map-master <角色名>
python -m dst_workflow audit-master <角色名>
python -m dst_workflow audit-geometry <角色名>
python -m dst_workflow render-review <角色名>
python -m dst_workflow generate-portrait <角色名>
```

## 验收

- 先检查母版，再检查 `review/master-comparison.png`；同方向所有部件必须共用一个「母版像素 → 世界单位」缩放系数，不允许逐件独立拉伸。
- `review/master-mapping.json` 记录共享缩放、部件来源和种子；身体与头部任务标记 `geometry_mode=shared_master_scale` 与 `per_part_rescale=false`，离线头像标记 `master_head_uniform`。`seeded` 拆分若产生未共享的空可见部件，会在写贴图前直接报错，必须调整种子或弃用母版。
- `audit-geometry` 按 profile 的 `geometry_review` 检查各肢段相对原生的世界尺寸比例、面积、枢轴连接、缺帧和动作包络。`pass` 表示无硬错误和待复核项；尺寸超范围或疑似跳变返回 `review`，必须看图复核；缺帧、非预期隐形或真实脱节返回 `fail`。
- 再检查真实 `idle_down`、`idle_facing5`、`idle_up`、跑步和攻击，不能只看 AI 原图或静态部件。
- 手必须是原生方向握拳；部件不能混入脸、相邻肢体、文字或水印。画布或 alpha 与原生不同不是失败，比例失调、穿插和连接漂移才是问题。
- bigportrait 必须有完整专属盾形/徽章框、顶部尖冠或菱形、底部卷饰和灰黑内部纹理；无角色名或 UI。
- `analyze-mod` 自动导出 `portrait-full.png`、XML 实际显示区 `portrait.png` 和 `portrait.json`。KTEX 已上下翻转，XML 裁切使用 `y = 1 - v`。
- `export-mod` 优先使用项目 `portrait.png` 作为 bigportrait；UI 压缩 KTEX 必须回读检查红蓝通道。

技术检查通过不等于 `accepted`。视觉与技术验收后才继续游戏内检查；失败结果立即永久弃用，不进入二次修改。
