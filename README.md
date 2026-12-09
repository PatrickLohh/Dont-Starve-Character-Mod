# DST 新角色资产与 AI 生产工作流

这个仓库提供三类前置能力：

1. 从本机《饥荒联机版》解包角色图集、独立部件精灵图和原生动画。
2. 在浏览器中按原始矩阵、层级和帧率播放完整角色动画。
3. 用腾讯混元 Hy-Image-3.5 Preview 生成角色设定与部件，按原始内容框、尺寸和锚点回填，再进行动画验收。

原生格式是 Klei `KTEX / BILD / ANIM`，不是 Spine。预览器不经过 Spriter，因此保留动画仿射矩阵和图集三角形裁剪。

## 安装

需要 Python 3.12+。依赖见 `requirements.txt`：

```bash
python -m pip install -r requirements.txt
```

## 小白引导 Demo

启动安全模板角色工坊：

```bash
python -m dst_workflow demo
```

默认打开 `http://127.0.0.1:8780`，包含只读验收示例和独立新项目两条路径。流程为：角色设想 → 安全方案 → 三向完整母版 → 可拖动拆件关键点 → 原生动作审计与预览 → 导出 Mod。示例不会被修改；新项目写入 `work/characters/<角色名>`，上传临时文件写入 `work/demo/`。

Demo 不依赖本地 AI 模型。云端生图复用现有混元配置，只有明确点击并确认费用后才会调用；也可以上传自己的三向母版。未配置视觉服务时使用模板关键点，不会伪装成云端分析成功。当前 Demo 用于验证引导流程，不保证任意 AI 母版一次拆件成功；几何审计为 `fail` 时会阻止导出。

新建 Demo 项目默认使用“视觉关键点 → `seeded` 完整分割 → 原生相对动作 + TPS 差分 → 自动关节补桥”。`work/characters/rei_native_custom/` 曾用该路线实现静态错误、缺帧、非预期隐形和关节间隙均为 0，并完成 162 帧导出回读；但用户视觉复核发现源母版四肢过粗、右腿拆分及手/脚职责不合格，因此已撤销验收并退出生产参考链，仅保留工程证据。后续按 `plans/2026-12-09-new-character-production.md` 从新角色和合格人台开始，不把技术指标写成美术通过。

可选的云端视觉定位使用 OpenAI 兼容 `/chat/completions` 接口。将被 Git 忽略的配置写入 `secrets/vision.local.json`：

```json
{
  "api_key": "你的密钥",
  "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
  "model": "qwen-vl-plus",
  "timeout_seconds": 120
}
```

视觉服务只返回归一化关键点和颈线比例，不生成或修改图片；精确裁切、统一等比映射、动画和导出仍由本地确定性代码完成。Demo 导出的名称、简介、台词和三维属性读取 `project.json` 的 `display_name`、`mod_description`、`character_title`、`character_description`、`character_quote`、`stats` 等字段，旧项目未配置这些字段时保持原有默认输出。

所有资产、参考图副本、AI 结果和检查产物都写入被 Git 忽略的 `work/`。游戏目录只读，不会被修改。

## 1. 解包并查看角色

默认读取本机游戏目录，解包 Wilson 和四个通用动画包（含 `player_attacks`）：

```bash
python -m dst_workflow extract --character wilson
```

主要结果：

- `work/characters/wilson/sprite-gallery.png`：部件总览。
- `work/characters/wilson/sprites/`：每个符号帧的独立透明 PNG。
- `work/characters/wilson/atlases/`：可视化图集。
- `work/characters/wilson/build.json`：符号、顶点、UV 和锚点数据。
- `work/characters/wilson/animations/`：原生动画 JSON。
- `work/characters/wilson/stategraphs/wilson.json`：`SGwilson` 状态、动画调用、事件和转移。
- `work/characters/wilson/raw/`：原始二进制文件与状态机源码副本。

部件 PNG 按 BILD 顶点 XY 在原始 `bbox` 画布内逐三角形重建，保留透明留白、内部偏移和 UV 布局；不能将 UV 内容裁出后拉伸到整个画布。修复前创建的角色项目仍保留旧 `base_sprites` 与 `content_box`，需要从修复后的原生角色重新 `init-character`，不能只刷新预览。

游戏不在默认目录时，追加 `--game-dir "实际游戏目录"`。可用 `--animations player_basic player_actions player_idles player_attacks` 调整动画包。默认额外解包 `swap_spear` 用于持械预览，可通过 `--equipment` 调整。

## 2. 播放原生动画

```bash
python -m dst_workflow view --character wilson
```

默认地址为 `http://127.0.0.1:8765`。支持动画包切换、搜索、播放暂停、逐帧、速度、循环、缩放、拖动、部件检查、单部件隔离和当前帧导出。

左侧按“动作族 + 朝向”收纳准备、主段、循环、收势和收尾动画。点击动作组中的“按完整动作播放”，或勾选“完整动作”，可将它们合成到一条时间轴。“循环帧数”控制中间循环段的总帧数，例如奔跑准备 4 帧、循环段 16 帧、收尾 8 帧时，设置 32 帧循环后总长度为 `4 + 32×16 + 8 = 524` 帧。

完整动作优先使用 `SGwilson` 的真实状态路径，例如 `run_start → run → run_stop`，右侧面板显示当前状态和可转移事件。状态机导入包括状态内事件与全局事件（如 `locomote`）。找不到完整状态路径时明确标记“文件阶段回退”。

这是**静态状态图导入与播放路径推导**，不是 Lua 虚拟机：不会计算装备条件、组件数据或随机分支，也不会执行时间线副作用。因此它用于确认动画衔接，不替代游戏内 StateGraph 行为测试。

装备可选择“空手”或“长矛”。选择 `atk`、`spearjab`、`toolpunch` 动作时会自动切到长矛：显示 `ARM_carry`、隐藏 `ARM_normal`，并把 `swap_spear` 映射到 `swap_object`。勾选“全部备用层”可绕过默认层过滤。可选或外部覆盖符号未载入时只显示中性提示，不视为角色核心部件缺失。

## 3. 配置混元密钥

真实密钥位于：

```text
secrets/hunyuan.local.json
```

该文件已被 `.gitignore` 排除，不要将其加入 Git。可公开的配置模板见 `config.example.json`。也可以通过 `--secret` 指定另一个本地密钥文件。

默认模型与接口：

- 模型：`hy-image-v3.5-preview`
- 接口：`https://tokenhub.tencentmaas.com/v1/wand/hunyuan-image/v35-generation`
- 官方文档：<https://cloud.tencent.com/document/product/1823/135745>

接口同步返回最终图片 URL，工具会立即下载为 PNG，避免临时 URL 过期。调用前需要在 TokenHub 开通模型后付费；生成会产生费用。

## 4. 原生比例参考

先生成多名原生角色的三方向合成参考板和实测比例。这里的比例来自游戏部件经动画矩阵变换后的边界，不是概念立绘：

```bash
python -m dst_workflow extract --character wendy --animations player_idles
python -m dst_workflow extract --character willow --animations player_idles
python -m dst_workflow extract --character wathgrithr --animations player_idles
python -m dst_workflow extract --character wx78 --animations player_idles
python -m dst_workflow reference-cast
```

输出为 `work/references/dst-native-cast.png` 和同名 JSON。默认比较 Wilson、Wendy、Willow、Wigfrid（文件名 `wathgrithr`）与 WX-78。可用 `--characters` 和 `--output` 修改。机器可读的生产约束位于 `style/dst_proportions_v1.json`。

## 5. 参考 Mod 分析（生产规范的依据）

成功的创意工坊角色 Mod 不是逐件独立缩放拼出来的，而是沿用原生符号与动画体系。用 `analyze-mod` 可以把一个 Mod 的实际资产结构解析出来，作为母版驱动流程的依据：

```bash
python -m dst_workflow analyze-mod lake \
  --mod-dir work/references/character-mods/workshop-3337737173 \
  --build anim/lake.zip
```

输出到 `work/mod-analysis/<角色名>/`：解包后的部件与图集、`mod-analysis.json` 结构报告，以及 `review/` 下的待机、跑步、拳击与长矛攻击验收帧。

报告包含每个符号的帧数、画布尺寸、实际内容框，与原生同名符号的对应关系，以及动画来源（`native` 表示复用原生动画包，`mod` 表示使用 Mod 自带动画库）。`--animation-source` 可强制指定 `auto`、`native` 或 `mod`。

`--runtime`（默认 `auto`）还原 Mod 的默认运行时外观：Meruru 的长发叠加层与朝向换件，以及缇比隐藏原生肢体、改画 `pw_appearance_*` 并套用默认色调。同一动画名在多个 bank 中重复时，按动画的 `root`（即 bank 名）选取默认 bank，避免误用骑乘等变体。报告里的 `empty_symbols` 列出 build 内没有顶点的空符号，引擎同样不画。

三个参考 Mod 的实测结论已固化在 `style/dst_mod_reference_v1.json`：

- 核心部件沿用原生符号名，符号哈希与原生一致，因此原生 `player_idles` 等动画包可以直接驱动 Mod 的 build。缺失的 `BEARD`、`SWAP_*` 等可选层会被自动跳过，不算部件缺失。
- 每张部件图的像素画布尺寸等于该帧 `bbox` 的宽高，像素与世界单位 1:1。同一符号的所有帧共用同一画布尺寸。
- 头部组（hair/headbase/face）共享同一正方画布，躯干组（torso/torso_pelvis）共享同一画布，四肢各有固定画布规格。
- 所有部件先在同一个世界单位比例下绘制，再按 1:1 贴回各自画布；连接点与层级由原生动画矩阵提供。逐件独立 X/Y 非等比缩放会直接造成身体变形，这是此前生产失败的根因。

## 6. 整图母版驱动完整生产（推荐）

创建独立项目。参考图只定义角色身份；完整母版必须直接呈现游戏内比例，而不是动漫人体比例的概念立绘：

```bash
python -m dst_workflow init-character my_character \
  --reference "D:/references/front.png" \
  --concept "原创角色，灰蓝短发，旧银灰短甲，单肩披风；巨大头部、短躯干、细短四肢"
```

当前 `dst_anime_parts_v1` 使用 `whole_master_split`：先生成完整角色，再从同一张图离线拆出所有部件，不再让 AI 逐件重画。这样可以保持线宽、配色、服装结构和关节连接一致。

```bash
python -m dst_workflow generate-masters my_character
python -m dst_workflow generate-masters my_character --view front --force  # 从原始资料重新生成正面
```

`master_identity_references` 可单独覆盖母版的身份图列表，设为 `[]` 时只使用文字身份设定，不影响 bigportrait 的 `references`。已弃用母版不会被断点续跑跳过；重新生成会分配新文件名，`--force` 也会同步更新对应的离线头部裁切，不继续引用旧头部。

1. 每个朝向分别使用「原生同朝向合成图 → 同朝向成功 Mod 合成帧 → 原始身份资料」。侧面和背面不引用正面 AI 母版，避免同角色反复参考修改。原生 `idle_facing5` 对应右侧。
2. 母版提示词按可见总高约束头、躯干和各肢段：七个参考 Mod 的正面头高中位数为 62.8%，目标设为 60%–65%（中心 63%）；上臂 12%–15%，小臂 9%–11%，握拳手 6%–8%，腿 11%–14%，脚 4%–6%。手臂略离躯干、双腿平行、关节分界清晰，双手保持原生方向握拳。
3. 比例不对、手部张开或边界不清的母版立即永久弃用，并从原始资料新生成；不用 `normalize-masters` 事后压缩身体，也不用旧母版继续局部修改。
4. 三向母版目视通过后，在 `project.json` 设置 `master_visual_approved: true`。按实际颈线调整 `master_head_crop_ratio`，必要时用 `master_body_seeds` 标定部件种子。
5. 再执行完整离线生产：

```bash
python -m dst_workflow produce-character my_character
```

整图策略只执行 `map-master → derive-layers → map-master → 离线头像 → audit-master → audit-geometry → render-review`。`generate-layers` 和 `generate-parts` 在该策略下会被防呆拒绝；首轮表情复用对应朝向的中性头，不用同角色 AI 图反复改表情。`--dry-run` 可查看母版请求和后续计划，不调用生图 API。

### Qwen-Image 3.0 Pro 描改入口

`qwen-edit` 使用 OpenAI 兼容的 `/images/generations` 接口，把原生结构图和角色身份资料分别发送给 Qwen，执行保持比例、关节和握拳的 AI 描改。项目 `qwen_structure_references` 指定三向结构图，`qwen_identity_references` 指定原始身份图；本地凭据只从 Git 忽略的 `secrets/qwen.local.json` 读取。

```bash
python -m dst_workflow qwen-edit rei_ayanami_sailor --view front --dry-run
python -m dst_workflow qwen-edit rei_ayanami_sailor --view front
python -m dst_workflow qwen-edit rei_ayanami_sailor --view side --view back
```

结果写入 `qwen_raw/`，默认 `pending_review`，不直接覆盖 `master_views`。全部参考和输出仍经过 `artguard`，失败图永久弃用，不拿输出继续修改同角色。`master_source=qwen` 时，`produce-character` 不再调用混元母版生成，只在母版已验收后执行离线生产。当前生产计划见 `work/characters/rei_ayanami_sailor/AI_REDRAW_PLAN.md`。

旧 `generate-layers`、`generate-expressions`、`refit-layers` 和逐件 `free-canvas` 仅保留给历史项目或人工局部实验，不是当前完整角色的推荐路径。

## 7. 统一坐标映射装配

母版驱动的关键在于装配阶段：所有部件必须按**同一个比例**从母版裁切并放回各自画布，而不是逐件独立拉伸。`map-master` 用一个共享的「母版像素 → 世界单位」映射完成这件事：

```bash
python -m dst_workflow map-master rei_ayanami
python -m dst_workflow map-master rei_ayanami --verify   # 只比对装配结果与母版
```

它按方向分别计算：母版内容框映射到原生角色的世界包围盒，得到该方向的全局缩放系数；每个部件按该系数等比缩放，再通过部件动画矩阵的仿射逆解算出本地 bbox 与贴图位置。旋转矩阵同样支持。头部与身体共用同一系数：头部不再「缩进原生头部范围」，而是把 `master_head_views` 指向的母版头部裁切放回母版像素坐标后按头部矩阵直接采样成画布，因此装配后的头身比与母版一致；`head_expression` 整头表情层与头底共用同一画布和 bbox，避免头部被重复计高或出现重影。

输出 `review/master-mapping.json` 记录每个方向的缩放系数、部件母版区域、画布尺寸与贴图偏移。映射部件在 `parts.json` 标记 `production_method=master_mapped`、`geometry_mode=shared_master_scale` 和 `per_part_rescale=false`，防止后续流程重新逐件拉伸。`--verify` 输出装配结果与母版的宽高比偏差，作为「装配结果是否仍等于母版画面」的量化指标。

部件归属由 `project.json` 的 `master_part_mask` 决定。当前整图 profile 默认 `seeded`：按母版自身的墨线分割，每个部件从 `master_body_seeds` 的人工种子或原生对应区域的自动种子出发，以墨线为墙做加权测地扩张；两个部件之间没有墨线时按距离中分。`null` 种子表示母版里被身体挡住的那一侧肢体，它借用另一侧同符号部件的图层与关节；被前层肢体遮住的区域用该部件主色填充，并保留身体外轮廓墨线。`isolated` 仅保留用于历史对照，其重叠矩形容易让肢体旋转时带出相邻部件碎片。`seeded` 若产生未共享的空可见部件，会在写贴图前直接失败，要求调整种子或弃用母版，不再先输出隐形部件。

`master_native_pivot_layers=true` 时，每个分割层按统一母版尺度裁成独立画布，躯干/腰片使用整图根参考点，四肢使用实际部件接触点；bbox 由 `bbox中心 = 画布中心 - 枢轴像素` 重建。动画保留原生相对运动，但待机平移接回母版关节。完整入口会在 TPS 派生后审计关节，必要时扩展父件透明画布并补接连接色，不以放宽阈值掩盖脱节。

头部组细节：`generate-masters` 按 `master_head_crop_ratio` 从母版内容框顶部到颈线离线裁切头部，并把实际路径写入 `master_head_views`；已有文件不会被覆盖，新裁切使用新文件名。`heads_raw/<方向>-face-<帧号>.png` 的历史整头表情按轮廓 IoU 配准到中性头，没有生成图的帧直接复用中性头。根部件（躯干）额外保留颈线以上 `master_neck_stub`（默认 16）个母版像素，用于在头部抬起或倾斜时补住颈部缝隙；较大动作仍需逐帧目视检查。

动画帧的肢体装配也在 `map-master` 内完成，分四步：

1. **逐帧识别肢体链。** 一帧里同一条手臂会被画成多个元素，绘制深度逐帧变化，`order` 也会随元素增减漂移（实测 87 个动画里 24 个存在同一 `order` 跨帧变成不同符号），所以肢体不能按序号跨帧聚合，只能逐帧判定：手臂按 Klei 图层语义分链（`ARM_normal` / `ARM_carry` 是远侧手臂，其余是近侧手臂），腿脚按绘制深度排序（原生数据里腿的深度顺序从不翻转，且与几何判据在全部可信帧上一致）。父件取同一条链里的元素，链内有多个候选时取偏移最小者，链内没有候选时回退到全体候选里偏移最小者——这是 `wakeup`、`buck_pst`、`lighthit_up` 这类异常结构帧的唯一出路。判定一律读取**原生动画**的矩阵而不是已重定向的矩阵，因此重复执行 `map-master` 不会改变配对。
2. **关节接回母版。** 母版比例与原生不同，原生枢轴离母版关节有一段距离，肢体一旋转就甩出身体。子件平移改为由父件矩阵乘以母版关节的父内偏移推出，按父先子后的顺序处理；根部件（躯干）保持原生矩阵。
3. **形状归一化。** 原生动画的 squash & stretch 是为原生比例调的，套到母版美术上会拉伸变形。对「动画矩阵 × 参考矩阵⁻¹」做极分解，只保留旋转与反射，丢弃缩放与各向异性，母版美术因此在任何帧都保持自身尺寸与形状。肢体与头部同样处理：头部按共用变换分组（`headbase` / `headbase_hat` / `head_expression` 一组，`hair` / `hair_hat` 一组，`hairfront` 单独一组），参考形状取自各组在原生参考姿态下的线性部分。
4. **头部接回躯干。** 头部枢轴如果保留原生世界坐标，躯干线性部分被归一化后它就不再落在母版躯干美术的颈部位置上：`knockback_high` 第 13 帧里头部在躯干框内偏 130 个世界单位（原生为 91），头与身体完全分离。改为每个头部元素按「原生枢轴在原生躯干框内的偏移」重新用归一化后的躯干矩阵求解平移，头部相对躯干的运动因此与原生逐帧一致。`head_expression` 是整头表情图，工程里刻意把它放在 `headbase` 的矩阵上，所以它的原生来源取 `headbase` 而不是原生 `face`（两者相差约 63 个世界单位）。

凌波丽实测：肢体元素缩放比原为 0.202–2.187、20.9% 落在 0.9–1.1 之外；头部原为 0.711–1.277、14.0% 落在 0.95–1.05 之外。归一化后全部肢体与全部 9135 个头部元素的缩放比都回到参考值，攻击与出拳帧里被压扁拉宽的头部恢复母版头形；头部接回躯干后，头在躯干框内的偏移与原生逐帧相同，头部抬起超过颈部补片覆盖范围（6 个世界单位）的帧由 218 帧降到 43 帧，最大抬起由 55 降到 19.4，最坏帧目视无露缝；三向待机宽高比偏差 0.0009 / 0.0018 / 0.0022 与对齐误差 22.7 / 21.8 / 23.9 完全不变。重复执行 `map-master` 逐元素一致（88287 个动画元素零差异）。

已知限制：种子与母版一一对应，换母版必须重读；`isolated` 保留用于对照；`arm_upper_skin` 不在层级链里（凌波丽为 1 像素透明占位）；异常结构帧依赖回退规则；`knockback` 一类把头甩到躯干侧面的原生姿态在 0.70 头身比下会显得头很大；动画帧仍需人工视觉验收。

## 8. 修图、重组与验收

透明 PNG 优先。人工裁切的高分辨率部件可命名为 `layers_edited/<符号>-<四位帧号>.png`，再用 `refit-layers --part 符号/帧号` 按 `alignment` 回填；它会标记为人工基准，后续派生和断点续跑不会覆盖。旧流程的人工修图命令仍可应用任意部件；无透明通道时只移除与边缘连通的背景，不全局删除白色或黑色：

```bash
python -m dst_workflow apply-part my_character \
  --part hair/0 --image "D:/edited/hair.png"
```

追加 `--keep-background` 可保留原图，`--threshold` 可调整边缘背景移除阈值。随后执行：

```bash
python -m dst_workflow compose my_character
python -m dst_workflow validate-character my_character
python -m dst_workflow render-review my_character
python -m dst_workflow audit-master my_character
python -m dst_workflow audit-geometry my_character
python -m dst_workflow view --character my_character --port 8766
```

`audit-master` 输出 `review/master-comparison.png` 和同名 JSON：三向分别展示母版、实际装配和差分，并记录宽高比与内容对齐误差。`review/part-transform-audit.json` 另外列出旧流程部件的 X/Y 非等比缩放，帮助定位逐件拉伸造成的变形。它们只做审计，不自动修正比例；正面未通过视觉对照前不得进入批量生产。

`audit-geometry` 输出 `review/geometry-audit.json`：逐件记录当前与原生的世界坐标包围盒、最长边比例、面积比例和枢轴距离。当前整图 profile 用 `geometry_review` 收紧各肢段尺寸复核范围。`pass` 表示无硬错误和待复核项；尺寸超范围或疑似跳变返回 `review`，必须结合逐帧图人工确认；缺帧、非预期隐形和真实关节脱节返回 `fail`。流程刻意隐藏的部件会记为 `suppressed_skipped`，不再误报为隐形。

`validate-character` 只检查文件、尺寸和透明通道，不代表视觉质量通过。必须检查 `review/animation-review.png`，并在真实播放器检查 `idle_down`、`idle_facing5`、`idle_up`、跑步和攻击中的轮廓、连接点、遮挡、风格一致性与帧间闪烁。旧 `generate-concept`、`generate-layers` 和 `generate-parts` 保留用于早期探索和局部试验，不再是推荐的完整生产路径。

## 9. 导出并安装角色 Mod

母版驱动项目的完整顺序是：`map-master` → `derive-layers` → 再执行一次 `map-master`。第二次映射负责把派生阶段新增的 `head_expression` 画布与动画几何同步，不能只运行一次映射后直接打包。

```bash
python -m dst_workflow map-master rei_ayanami_cute
python -m dst_workflow derive-layers rei_ayanami_cute
python -m dst_workflow map-master rei_ayanami_cute
python -m dst_workflow render-review rei_ayanami_cute
python -m dst_workflow audit-geometry rei_ayanami_cute
python -m dst_workflow validate-character rei_ayanami_cute
python -m dst_workflow export-mod rei_ayanami_cute
```

`export-mod` 不依赖 Klei Mod Tools，直接生成：

- `work/mods/<角色名>/anim/<角色名>.zip`：重新打包的 BILD build、DXT5/BC3 或未压缩 RGBA 图集，以及自定义角色 bank 的 ANIM 动画。
- `modmain.lua`、`modinfo.lua`、`scripts/prefabs/<角色名>.lua`：可注册的基础角色，默认 150 生命、150 饥饿、200 理智，复用 Wendy 声音与台词。
- 选人肖像（含 `_oval` 区域）、存档头像、玩家列表头像、小地图图标和 Mod 图标。
- `work/mods/<角色名>.zip`：包含同名顶层目录的可分发压缩包。

导出会逐帧回读全部非空部件，检查尺寸及透明通道加权后的像素差，避免只验证二进制头却出现 UV 翻转、通道交换或原生顶点与新画布不匹配。报告写入 `export-manifest.json`。

`project.json` 可设置 `export_blue_recolor: [R, G, B]`，只在导出动画图集时重映射青蓝像素，用于抵消原生世界色彩分级造成的浅蓝发黄；UI 和源母版不被改写，回读时也会对源图应用同一规则。凌波丽当前使用 `[70, 160, 210]`，动画图集采用未压缩 RGBA。

追加 `--install` 会复制到本机游戏 `mods/<角色名>`；若已有同名目录，先保留为 `<角色名>.backup`：

```bash
python -m dst_workflow export-mod rei_ayanami_cute --install
```

基础导出提供完整可加载角色骨架，不代表专属技能、专属物品、全部台词或创意工坊发布已经完成。进游戏后仍需检查选人界面、三向待机、跑步、攻击、死亡与复活。

新版已实际完成选人 UI、三向正侧背、移动、长矛装备与攻击目标、空手拳击、死亡和复活验收；服务器确认 `REI_SPEAR_EQUIPPED`、`REI_PUNCH_READY`、`REI_KILL_SENT`、`REI_RESPAWN_SENT`，正式包独立 `SpawnPrefab` 输出 `REI_SPAWN_OK`。客户端与服务器日志保存在 `work/mods/rei_ayanami_cute/client-validation.log` 和 `server-validation.log`，客户端无 Mod/Lua 错误。179 个非空部件回读平均 MAE 1.0714、最差 5.3885。手部关节的进一步美术修整与全部表情的独立精绘仍属于非阻塞后续工作。

## AI 图片生命周期（硬约束）

根目录 `AGENTS.md` 与 `style/art_lifecycle.json` 对所有角色生效：同一角色的 AI 图不得用于该角色的反复参考修改；失败图片永久 `deprecated`，未验收图片默认 `pending_review`，只有哈希一致的 `accepted` 图片才可作为其他角色任务的参考。禁止覆盖、改名、裁切或拼板来复用弃用图片。

`dst_workflow/artguard.py` 在生图前检查参考角色、验收状态和内容哈希，并为已有输出自动分配 `-r02` 等新文件名。新图和引用链会登记到生命周期文件。`dst_anime_mod_v2` 及旧绫波丽锚点已弃用，历史高松灯不得作为正例。

## 风格配置

项目级 `.kimi-code/skills/dst-character-art/SKILL.md` 约束生产过程和视觉验收。每个角色由 `project.json` 的 `style_profile` 选择 `style/<名称>.json`，生图代码会实际读取该配置；修改画风时优先修改或新增 profile，不要在多个命令中散落提示词。

- `dst_ink_v1`：旧版原生墨线路线，头高占比约 65%–75%。
- `anime_chibi_v1`：干净、可爱、平静、通用二次元路线，采用轻薄赛璐璐与克制表情。
- `eva_chibi_v1`：在相同 Q 版比例基础上贴近 1995 年《新世纪福音战士》TV 原始动画。使用清淡赛璐璐、略小略窄的简洁红瞳、少量高光和平淡表情，明确排除通用现代萌系大眼、粗睫毛、重腮红和油亮头发。局部与整头表情都会附加低强度、非写实的表情约束。
- `dst_anime_mod_v2`：早期整角色母版试验，保留作历史对照，不再作为细长四肢的生产依据。
- `dst_anime_parts_v1`：整图优先的二次元 Mod 路线。每个朝向生成一张带数值四肢比例、清晰部件边界和原生握拳的完整母版，再用统一等比映射离线拆件；禁止同角色母版逐件 AI 重画。原生关节枢轴、连接端、世界坐标尺度与动画矩阵是硬约束，具体配置和验收见 `.kimi-code/skills/dst-anime-mod-art/`。

`anime_chibi_v1` 与 `eva_chibi_v1` 参考 Pinkwitch 和 Meruru 的实际 Mod 渲染，目标头高占比约 58%–64%，保留其历史整图流程。`dst_anime_parts_v1` 则通过 `master_view_references` 为每个朝向选择对应 Mod 合成帧，以 `master_independent_views` 禁止正面 AI 母版进入侧背面参考链，并用 `geometry_review` 设置拆件后的世界尺寸复核范围。旧 `identity_free_parts`、`free_canvas_parts` 与 `apply-part --free-canvas` 只用于历史逐件项目；正式整图路线统一使用 `map-master` 和 `audit-geometry`。

`work/characters/rei_ayanami_cute/` 是独立的凌波丽新版项目，不覆盖旧版。当前使用 `eva_chibi_v1`，五轮风格试验和 `masters/style-comparison.png` 对照图均保留。项目已完成三向母版、部件派生、87 个原生动作的重定向与 Mod 导出；整头差分帧目前复用各朝向中性头，不代表全部表情已单独精绘。

`work/style-lab/dst-anime-v2/` 仅保留整图历史试验，其中高松灯已弃用，不再作为一致性证据。早期 `part-first/part-consistency.png` 只代表原生 alpha 排障检查，不再作为正式定形标准。当前正式验收使用 `review/geometry-audit.json`：允许自定义画布和 alpha，检查世界轮廓、关节、缺帧与动作包络，并要求视觉复核。独立安全样本的手/腿/脚画布均已改变，12 类动作 2277 个部件实例检查通过，143 帧导出回读通过，见 `part-first/free-canvas-safe-assembly.png`。另一套大臂自由轮廓组合因 `punch_up` 第 2、3 帧连接超限已永久弃用，不继续修改。

`analyze-mod` 会同时导出角色 bigportrait 的完整纹理、XML 实际显示区和元数据；UV 裁切按 KTEX 翻转使用 `y = 1 - v`。`generate-portrait <角色名>` 可生成带专属盾形/徽章边框的立绘，`export-mod` 优先把项目 `portrait.png` 用于 bigportrait。UI 压缩 KTEX 使用红蓝通道修正，独立副本导出回读平均通道误差约 1.9/255，见 `portrait-export-verification.png`；尚未安装到游戏验收。

## 本次实际生产案例

- `work/characters/ash_moth/`：流程调试案例。包含四向母版、区域参考、核心拆层、局部表情、人工边界返修、头像和完整部件清单。
- `work/characters/rei_ayanami/`：旧版凌波丽完整离线动画案例，保留原有墨线风格资产。
- `work/characters/rei_ayanami_cute/`：新版 EVA 二次元角色项目，包含三向母版、部件、动画预览和完整基础 Mod 导出。
- `work/characters/rei_native_custom/`：已弃用的工程排障样本。保留混合分割、TPS、自动补桥与导出回读证据；源母版比例和拆件视觉验收未通过，所有派生图不得作为后续生产参考。
- 每个完整案例的 `turnaround.png` 是四向母版，`sprite-gallery.png` 是部件总览，`review/animation-review.png` 是真实动画帧总览，`review/production-summary.json` 是生产方式与未完成项清单。

打开新版预览并重新导出：

```bash
python -m dst_workflow view --character rei_ayanami_cute --port 8877
python -m dst_workflow export-mod rei_ayanami_cute
```

## 仓库边界

- 提交：解析器、预览器、生产命令、Mod 导出器、风格规范、配置模板和文档。
- 不提交：`secrets/`、`work/`、`.cache/`、依赖目录、日志和验证截图。
- 当前基础 Mod 导出包含角色注册、原生动作、自定义贴图和 UI；专属技能、完整专属台词与 Steam 创意工坊发布不在自动流程内。

Changelog 采用根目录 `CHANGELOG.md`，新条目置于顶部，记录时间、文件、内容和原因。
