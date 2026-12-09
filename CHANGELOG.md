# Changelog

## 2026-12-09 17:52
- 变更：`style/dst_ink_v1.json`、`CHANGELOG.md`、Git 仓库配置
- 内容：清理风格文件行尾空格，完成 52 个项目文件的初始提交 `7348ab1`；添加 GitHub 私有远程仓库 `https://github.com/PatrickLohh/Dont-Starve-Character-Mod.git`，本地仓库启用 TLS 证书校验，并将 `main` 推送及设置为跟踪 `origin/main`。`secrets/`、`work/`、缓存和大型素材保持排除。

## 2026-12-09 14:52
- 变更：`dst_workflow/mannequin.py`、`dst_workflow/atelier.py`、`dst_workflow/qwen.py`、`work/characters/tomori_school/`、`work/_archive/moss_lantern/`、`plans/2026-12-09-new-character-production.md`、`style/art_lifecycle.json`、`CHANGELOG.md`
- 内容：按“先细四肢人台、再正面母版”计划迭代。原创 `moss_lantern` 按用户要求停止并归档；改用高松灯，仅使用官方原始资料与新人台。修复无原生骨架时提示词仍误称 Wilson，以及 Qwen 身份说明硬编码绫波丽的问题。混元三次与 Qwen 两次生成均未同时满足 60%–65% 头高、细四肢和握拳，9 张母版/派生图全部永久弃用；首轮 Qwen 实测头高约 43.3%。当前无 accepted 母版，未生成侧背面、未拆件、未导出 Mod。停止继续付费抽卡，下一步改评真实姿态控制后端或人工合格母版。

## 2026-12-09 11:48
- 变更：`plans/2026-12-09-new-character-production.md`、`README.md`、`style/art_lifecycle.json`、`work/characters/rei_native_custom/project.json`、`work/_archive/`、`work/_scratch/`、`CHANGELOG.md`
- 内容：制定“每轮允许新角色、先细四肢人台和母版验收、再拆件与动画”的生产计划，明确视觉失败优先于技术指标。非破坏性归档 `_backup`、`_map_test`、`_probe_lake`、`_probes`、`_verify2` 及 `_scratch` 的 15 个可移动子项，保留 `_verify` 和所有当前引用；`_scratch/rei_head_v12` 因系统锁定原样保留。根据用户复核撤销 `rei_native_custom` 的生产验收，2235 张母版、部件、评审图和立绘派生永久弃用，仅留工程审计证据，后续不作为参考。

## 2026-12-08 22:00
- 变更：`dst_workflow/mapping.py`、`dst_workflow/deform.py`、`dst_workflow/audit.py`、`dst_workflow/atelier.py`、`dst_workflow/artguard.py`、`dst_workflow/visionparts.py`、`dst_workflow/demo.py`、`work/characters/rei_native_custom/`、`work/mods/rei_native_custom/`、`work/mods/rei_native_custom.zip`、`style/art_lifecycle.json`、`README.md`、`CHANGELOG.md`
- 内容：接续失败会话“饥荒官方模组工具查询”的 `rei_native_custom` 工程，改为视觉关键点、seeded 完整分割、原生相对动作、TPS 差分与自动关节补桥的混合路线。修复枢轴 bbox 符号、槽位键查找、重映射帧原生元数据、画布外关节补桥及重复 `-r02` 路径增长；79 张低覆盖率历史视觉层永久弃用。标准构建复现 30 个静态检查 0 错误、2277 个动作实例 0 缺帧、0 隐形、0 关节间隙，7 个尺寸警告与 11 个疑似跳变已逐帧目视复核。导出 162 帧、87 动画、9 张 UI 纹理及离线盾形立绘，回读平均 MAE 2.208/255，zip 完整且当前生产无弃用引用；真实浏览器/API 已验证，真实 DST 客户端验收仍未执行。

## 2026-12-08 19:41
- 变更：`dst_workflow/deform.py`、`dst_workflow/mapping.py`、`dst_workflow/atelier.py`、`dst_workflow/production.py`、`dst_workflow/audit.py`、`dst_workflow/artguard.py`、`dst_workflow/modpack.py`、`work/characters/rei_ayanami_sailor/`、`work/mods/rei_ayanami_sailor/`、`work/mods/rei_ayanami_sailor.zip`、`style/art_lifecycle.json`、`CHANGELOG.md`
- 内容：完成绫波丽水手服三向素材与 Mod 导出。实现已装配母版坐标映射、原生轮廓 TPS 动作差分、最近源帧、颜色外延与局部关节桥接，保留自定义 alpha 和原生动画矩阵；离线生成专属盾形 bigportrait。三向母版和九组真实动画目视通过，81 个引用部件检查通过，30 个静态肢段及 2277 个动作实例无错误、无警告、无缺帧、无隐形、无关节间隙、无跳变。导出 147 帧、87 动画与 9 张 UI 纹理并完成回读，当前生产无弃用引用，25 张原始 AI 部件登记 accepted。真实游戏内验收仍未执行。

## 2026-12-08 18:27
- 变更：`demo/`、`dst_workflow/demo.py`、`dst_workflow/cloudvision.py`、`dst_workflow/cli.py`、`dst_workflow/modpack.py`、`style/guided_demo_v1.json`、`config.example.json`、`README.md`、`CHANGELOG.md`
- 内容：新增小白引导 Demo，提供只读示例、安全模板、独立项目、母版上传/混元云生成、可选云端视觉关键点、拖动校正、原生动作预览和 Mod 导出；导出文本与属性改为读取项目配置，旧项目默认输出不变。浏览器/API、视觉服务 mock、原生审计和 143 帧导出回读验证通过，测试资产已清理且未调用付费 API；AI 母版重定向仍可能被现有几何审计拒绝，Demo 不绕过该闸门。

## 2026-12-08 17:12
- 变更：`dst_workflow/qwen.py`、`dst_workflow/production.py`、`dst_workflow/cli.py`、`work/characters/rei_ayanami_sailor/project.json`、`work/characters/rei_ayanami_sailor/parts.json`、`work/characters/rei_ayanami_sailor/build.json`、`work/characters/rei_ayanami_sailor/AI_REDRAW_PLAN.md`、`work/characters/rei_ayanami_sailor/qwen_head/`、`work/characters/rei_ayanami_sailor/qwen_parts/`、`work/characters/rei_ayanami_sailor/sprites/`、`work/characters/rei_ayanami_sailor/masters/`、`work/characters/rei_ayanami_sailor/review/`、`style/art_lifecycle.json`、`CHANGELOG.md`
- 内容：完成正面、右侧与背面基准素材。独立背面头三次正面化后改用连续后脑发片，背面躯干改为无装饰后片；补齐实际动画引用的远侧手脚，并以合格素材离线镜像派生修复连接。新增覆盖层隐藏和水平镜像命令，修复自由画布重复缩小、边缘裁切及侧背头比例不一致。静态几何 36 项为 0 错误、0 警告；三向真实矩阵合成母版逐张目视通过。失败图均永久弃用，动作差分和完整动画验收仍未完成。

## 2026-12-08 16:39
- 变更：`dst_workflow/qwen.py`、`dst_workflow/cli.py`、`dst_workflow/production.py`、`work/characters/rei_ayanami_sailor/project.json`、`work/characters/rei_ayanami_sailor/AI_REDRAW_PLAN.md`、`work/characters/rei_ayanami_sailor/qwen_head/`、`work/characters/rei_ayanami_sailor/qwen_parts/`、`work/characters/rei_ayanami_sailor/sprites/`、`work/characters/rei_ayanami_sailor/review/`、`style/art_lifecycle.json`、`CHANGELOG.md`
- 内容：新增独立高精度 `qwen-head` 与部件级 `qwen-parts` 生产路径。通过用户认可的独立大头娃娃头部，并恢复原生内容框后完成躯干、上臂、小臂、握拳、裙摆、腿和鞋的真实装配。`review/qwen-front-full-proof-r03.png` 中头高约65.6%，面部、服装、握拳和腿脚均正确显示，正面无硬几何错误；侧背旧资产仍待替换，未将全角色审计标为通过。多个历史头部与错误比例结果已按生命周期永久弃用。
## 2026-12-08 16:08
- 变更：`secrets/qwen.local.json`、`work/characters/rei_ayanami_sailor/AI_REDRAW_PLAN.md`、`work/characters/rei_ayanami_sailor/project.json`、`dst_workflow/qwen.py`、`dst_workflow/cli.py`、`dst_workflow/atelier.py`、`README.md`、`work/characters/rei_ayanami_sailor/qwen_parts/`、`work/characters/rei_ayanami_sailor/sprites/`、`work/characters/rei_ayanami_sailor/review/`、`style/art_lifecycle.json`、`CHANGELOG.md`
- 内容：保存阿里云 Qwen-Image 3.0 Pro 本地凭据（仅路径入记录，不包含密钥）并建立 AI 描改计划。实现 OpenAI 兼容图像编辑调用与 `qwen-edit`、`qwen-parts` 命令，所有参考和输出继续经过 artguard。整图描改比例不稳定后改为原生 sprite 部件级描改，分别约束头发、头底、五官、躯干和手部。`review/qwen-part-proof-r02.png` 已在真实 `idle_down` 装配中通过视觉检查：齐颌短发与接口、简洁红瞳、水手服及握拳均符合要求；首版不合格头发及其派生评审图已永久弃用。下一阶段生成其余关键肢段和三向基准帧。
## 2026-12-07 20:10
- 变更：`style/dst_anime_parts_v1.json`、`style/art_lifecycle.json`、`dst_workflow/atelier.py`、`dst_workflow/artguard.py`、`work/characters/rei_ayanami_sailor/project.json`、`work/characters/rei_ayanami_sailor/references/sailor-identity-detail.png`、`work/characters/rei_ayanami_sailor/masters/`、`README.md`、`CHANGELOG.md`
- 内容：以绫波丽水手服原始资料实际调用混元生成三张独立正面母版。首轮正常人体比例失败；第二轮改用原始资料裁出的头/服装细节图仍头小身长；第三轮不发送身份图片后转为大头，但头高仍约四成，未达到 68%–75% 目标。三张 `front.png`、`front-r02.png`、`front-r03.png` 均已永久标记 `deprecated`，保留同名生成元数据，未生成侧背面、未拆件、未标为验收通过，项目保持 `master_visual_approved=false`。强化下巴位置与头身比例提示，新增 `master_identity_references` 独立控制；修复强制重做时头部裁切未同步更新及弃用母版被断点跳过的问题，下一输出将分配 `front-r04.png`/`head-front-r04.png`，防呆分配、视觉闸门、Python 与 JSON 检查通过。
## 2026-12-07 19:45
- 变更：`AGENTS.md`、`style/dst_anime_parts_v1.json`、`style/dst_mod_reference_v1.json`、`dst_workflow/atelier.py`、`dst_workflow/mapping.py`、`dst_workflow/audit.py`、`dst_workflow/production.py`、`dst_workflow/cli.py`、`.kimi-code/skills/dst-character-art/SKILL.md`、`.kimi-code/skills/dst-anime-mod-art/`、`README.md`、`work/_verify/geometry/wilson/review/`、`work/_verify/geometry/rei_free_canvas_safe/review/`、`CHANGELOG.md`
- 内容：按“先整图、再拆件”调整正式生产策略。`dst_anime_parts_v1` 改为 `whole_master_split`：各朝向从原始身份资料独立生成完整母版，提示词约束头身与各肢段数值比例、可拆分站姿和原生握拳；目视批准后仅用 `map-master` 统一等比离线拆件，禁止同角色逐件 AI 重画与事后身体压缩。完整入口接入二次映射、离线头像、视觉审批闸门、几何审计和动画导出；新增 seeded 空部件写图前防呆、映射来源元数据、可配置尺寸复核范围及 `pass/review/fail` 分级，刻意隐藏层不再误报。未调用生图 API；临时原生工程完整跑通，45 个共享尺度身体/头部部件与离线头像元数据通过，2277 个动作实例零缺帧、零隐形、零关节间隙，3 个尺寸警告和 5 个疑似跳变已逐帧复核；Wilson 与旧自由画布安全样本各 2277 个动作实例完整回归均为 `pass`。临时工程已清理。
## 2026-12-07 15:20
- 变更：`AGENTS.md`、`style/dst_anime_parts_v1.json`、`style/art_lifecycle.json`、`dst_workflow/audit.py`、`dst_workflow/production.py`、`dst_workflow/cli.py`、`.kimi-code/skills/dst-character-art/SKILL.md`、`.kimi-code/skills/dst-anime-mod-art/`、`work/_verify/geometry/`、`work/style-lab/part-first/`、`README.md`、`CHANGELOG.md`
- 内容：按七套 Mod 实测结论取消默认原生 alpha 一致要求，改为原生关节枢轴、世界坐标尺度与动画矩阵约束。新增 `free-canvas` 等比内容、自定义轮廓/画布与 bbox 重建，保留原生枢轴且与 `native-alpha` 互斥；新增 `audit-geometry`，结合世界可见轮廓、枢轴距离、缺帧、隐形、关节间距和动作跳变。原生/排障样本通过 36 个三向部件检查；安全自由轮廓样本 12 类动作 2277 个实例通过，143 帧导出回读通过。另一大臂组合在 `punch_up` 第2、3帧连接超限，已按项目约束永久弃用，未继续参考修改。

## 2026-12-07 14:45
- 变更：`AGENTS.md`、`style/art_lifecycle.json`、`style/dst_anime_mod_v2.json`、`style/dst_anime_parts_v1.json`、`dst_workflow/artguard.py`、`dst_workflow/hunyuan.py`、`dst_workflow/production.py`、`dst_workflow/atelier.py`、`.kimi-code/skills/dst-character-art/SKILL.md`、`.kimi-code/skills/dst-anime-mod-art/`、`README.md`、`CHANGELOG.md`
- 内容：将“同角色 AI 图禁止反复参考修改、失败图永久弃用、未验收图不可参考、已有结果不可覆盖”提升为项目级硬约束。新增生命周期注册表和生图前防呆，校验验收状态、内容哈希及参考图角色归属；输出冲突自动分配新文件名，新结果默认 `pending_review` 并记录引用链。永久弃用旧绫波丽整图锚点、失败试验与高松灯样本，停用 `dst_anime_mod_v2`，移除部件 profile 的 AI 材质锚点，bigportrait 不再引用当前角色 AI 母版。弃用/未验收/同角色/哈希篡改/profile 拦截、原生参考 dry-run、输出分配和注册写入均通过，无 API 调用。

## 2026-12-07 13:18
- 变更：`style/dst_anime_parts_v1.json`、`dst_workflow/production.py`、`dst_workflow/modref.py`、`dst_workflow/modpack.py`、`dst_workflow/cli.py`、`.kimi-code/skills/dst-anime-mod-art/`、`.kimi-code/skills/dst-character-art/SKILL.md`、`work/mod-analysis/`、`work/style-lab/part-first/`、`work/_verify/part-first/`、`work/_verify/portrait/`、`work/characters/tomori/project.json`、`README.md`、`CHANGELOG.md`
- 内容：按用户反馈停止整角色四肢抽卡，补充烁玛、理子、汉娜、里恩参考分析，改为少量关键部件生成；四肢不发送身份图，原生 bbox/alpha/画布/矩阵锁定比例，手部强制原生方向握拳，绫波丽与明日香基准件通过 alpha 逐像素一致及装配检查，高松灯旧部件和试样全部标记弃用。新增 `generate-portrait` 与 bigportrait 优先导出，修复 XML 立绘裁切的 UV 纵坐标和 UI 压缩 KTEX 红蓝通道互换，独立副本回读平均通道误差约 1.9/255；参考准备脚本确定性重建通过。新流程尚未完成全帧派生或真实游戏内验收。

## 2026-12-07 11:44
- 变更：`style/dst_anime_mod_v2.json`、`style/dst_mod_reference_v1.json`、`dst_workflow/atelier.py`、`.kimi-code/skills/dst-anime-mod-art/`、`.kimi-code/skills/dst-character-art/SKILL.md`、`work/style-lab/dst-anime-v2/`、`README.md`、`CHANGELOG.md`
- 内容：完成非过度 Q 版的二次元 DST Mod 画风迭代，保留 Lake/Pinkwitch/Meruru 的深褐手绘线、低饱和平涂与少量排线，改用补偿比例人台和已验收风格锚点，绫波丽四轮正面、三向及高松灯/明日香跨角色样张均已实际生成并目视检查。新增可复用 skill、提示词配方和确定性参考准备脚本；`generate-masters` 支持 profile 指定正面人台及侧背面省略风格参考，旧 profile 参考栈回归不变。本次仅完成画风与母版验证，未覆盖现有角色或重新导出 Mod。

## 2026-12-06 23:56
- 变更：`work/client-validation/`、`work/mods/rei_ayanami_cute/`、`README.md`、`CHANGELOG.md`
- 内容：补齐空手拳击验收，服务器在确认角色存在后移除武器并生成目标，日志输出 `REI_PUNCH_READY rei_ayanami_cute`，客户端攻击无错误。最终客户端与服务器日志已保存，测试进程和临时配置已清理。

## 2026-12-06 23:31
- 变更：`dst_workflow/modpack.py`、`dst_workflow/cli.py`、`work/characters/rei_ayanami_cute/project.json`、`work/mods/rei_ayanami_cute/`、`work/client-validation/`、`README.md`、`CHANGELOG.md`
- 内容：无人值守完成真实客户端迭代与验收。修复 KTEX 通道、属性 `?`、`_oval` 缺失及 worldgen 环境问题；使用纯红/纯蓝、压缩/未压缩、单 mip 和不同 Mod ID 对照排除缓存与格式问题，确认原生色彩分级会使过浅发色发黄，新增 `export_blue_recolor` 项目级青蓝像素校准，正式游戏内恢复浅青蓝。补充 `--mod-id` 输出选项和未压缩/单 mip 编码能力，回读源图同步应用调色规则，正式 179 帧平均 MAE 1.0714、最差 5.3885。实际客户端完成选人 UI、正侧背三向、移动、长矛装备和攻击目标、死亡复活；服务器记录 `REI_SPEAR_EQUIPPED`、`REI_KILL_SENT`、`REI_RESPAWN_SENT`，正式包独立 `SpawnPrefab` 输出 `REI_SPAWN_OK`，最终客户端无 Mod/Lua 错误。客户端与服务器日志、最终截图和分发 zip 已保存，23 个安装运行文件一致；实验 Mod、测试 cluster 和临时脚本已清理，手部进一步修整与独立表情精绘记录为非阻塞后续工作。

## 2026-12-06 19:53
- 变更：`dst_workflow/modpack.py`、`dst_workflow/cli.py`、`work/characters/rei_ayanami_cute/`、`work/mods/`、`.kimi-code/skills/dst-character-art/SKILL.md`、`README.md`、`NOTICE.md`、`CHANGELOG.md`
- 内容：打通新版凌波丽从三向母版到可安装 DST 角色 Mod 的完整流程。生成侧面与背面并重读关节种子，按 `map-master → derive-layers → map-master` 完成 180 帧与 87 个自定义 bank 动画，消除漏跑派生导致的 Wilson 原生头发残留。新增不依赖 Klei Mod Tools 的 `export-mod`：重新排版图集并按新画布重建顶点，编码 DXT5/BC3 KTEX，写出 BILD/ANIM、Lua 角色骨架和 9 张 UI 纹理，支持 `--install` 与分发 zip；逐帧回读检查尺寸和预乘 alpha 像素差，新版 179 帧平均 MAE 3.0241、最差 9.8521，旧版 195 帧平均 2.9468。修复 UV 上下翻转、R/B 通道、原生顶点与新画布不一致、worldgen 的 `PREFAB_SKINS`/`STRINGS` 环境差异和默认皮肤 prefab 警告。已安装到本机 `mods/rei_ayanami_cute`，独立 `ReiExportTest` 专用服务器成功生成世界并执行真实 `SpawnPrefab`，日志输出 `REI_SPAWN_OK` 且无 Mod/Lua 错误。专用服务器无渲染，客户端视觉、部分手部关节和独立表情精绘仍待验收。

## 2026-12-05 19:44
- 变更：`style/eva_chibi_v1.json`、`work/characters/rei_ayanami_cute/`、`.kimi-code/skills/dst-character-art/SKILL.md`、`README.md`、`CHANGELOG.md`
- 内容：按用户“贴近原始动漫画风”的要求，在已协调的 Q 版比例上新增第五轮凌波丽正面试样。新增独立 `eva_chibi_v1` profile，以 1995 年 EVA TV 清淡赛璐璐、略小略窄的简洁红瞳、少量高光和平淡表情为约束，排除通用现代萌系大眼、粗睫毛、重腮红与油亮头发；参考 Mod 仍只负责比例。选定 `masters/front-v5-eva.png` 为当前 `masters/front.png`，更新旧墨线／通用可爱／EVA TV 三版对照图，旧版和第四轮试验均保留。当前仍仅是正面风格试样，未扩展侧背面、部件和动画。新 profile 读取、front dry-run 和选定图一致性检查通过。

## 2026-12-05 19:12
- 变更：`style/anime_chibi_v1.json`、`dst_workflow/production.py`、`dst_workflow/atelier.py`、`.kimi-code/skills/dst-character-art/SKILL.md`、`work/characters/rei_ayanami_cute/`、`README.md`、`CHANGELOG.md`
- 内容：按用户反馈新增可爱、平静、非写实的二次元 Q 版风格，不再强制复制原生墨线与 70% 左右大头。实测参考 Mod 可见像素中 Pinkwitch/Meruru 正面头高占比约 60%/63%，新 profile 以 58%–64% 为目标，原生 rig 仅提供姿态与关节；表情、部件和头像提示统一改为干净描线、轻薄赛璐璐与低强度情绪。修复 `style_profile` 配置此前被代码忽略、始终读取旧 `dst_ink_v1` 的问题，并让母版支持参考 Mod 图片及独立比例提示。新建独立 `rei_ayanami_cute` 项目，真实生成四轮正面试样，保留全部过程与 `masters/style-comparison.png`，选定第四张为当前 `masters/front.png`；旧 `rei_ayanami` 未改动。为新项目逐帧重写 11 类可爱、克制表情说明。当前仅完成正面风格试样，未生成新侧背面、拆件或动画。Python 编译、旧/新 profile 选择、front dry-run、选定母版一致性与表情配置检查通过。

## 2026-12-05 04:26
- 变更：`dst_workflow/mapping.py`、`work/characters/rei_ayanami/`、`README.md`、`CHANGELOG.md`
- 内容：修复形状归一化引入的头部脱节回归。头部枢轴原本保留原生世界坐标，但躯干的线性部分被归一化后，原生枢轴不再落在母版躯干美术的颈部位置上：`knockback_high` 第 13 帧里头部在躯干框内偏 130 个世界单位（原生为 91），头与身体完全分离；`idle_inaction_up`、`death` 等帧也有 7–11 个单位的错位。改为每个头部元素按「原生枢轴在原生躯干框内的偏移」重新用归一化后的躯干矩阵求解平移，头部相对躯干的运动因此与原生逐帧一致（实测抽查 6 帧全部相同）。`head_expression` 是整头表情图、工程里刻意放在 `headbase` 的矩阵上，因此它的原生来源取 `headbase` 而不是原生 `face`（两者相差约 63 个世界单位）——按 order 直接查原生会让整头表情层下移 63 个单位，待机对齐误差由 22.7 升到 47.9、头身比由 0.697 升到 0.740。凌波丽实测：头部抬起超过颈部补片覆盖范围（6 个世界单位）的帧由 218 帧降到 43 帧，最大抬起由 55 降到 19.4，`hit_goo`、`spearjab_lag_down`、`death`、`knockback_high` 最坏帧目视无露缝；三向待机宽高比偏差 0.0009 / 0.0018 / 0.0022、对齐误差 22.7 / 21.8 / 23.9、头身比 0.697 / 0.699 / 0.700 与改前一致；头部缩放仍 100% 归一；重复执行 `map-master` 逐元素零差异；`validate-character` 64 张被引用部件通过、120 张未引用、警告清零。
## 2026-12-05 04:18
- 变更：`dst_workflow/mapping.py`、`work/characters/rei_ayanami/`、`README.md`、`CHANGELOG.md`
- 内容：修复动画帧里远侧肢体脱节、拖影与头部变形，共五处根因。其一，肢体配对原按每帧 `(z, order)` 排序，但 `order` 不是稳定的元素身份（87 个动画里 24 个存在同一 `order` 跨帧变成不同符号、27 个存在部分帧缺失），远侧肢体被配到近侧画布；改为逐帧按 Klei 图层语义分链（`ARM_normal` / `ARM_carry` 为远侧手臂，其余为近侧），腿脚按绘制深度排序（原生数据里腿的深度顺序从不翻转，且与几何判据在全部可信帧上一致），父件取同链元素、链内多候选取偏移最小者、无同链候选时回退到全体候选的最小偏移。其二，母版里被遮挡的远侧肢体借用对侧图层，原逻辑把它的关节设为「对侧关节 + 原生间距」，画布里的美术离自身枢轴约 50 个世界单位，动画一动就脱节；改为关节直接取对侧关节，母版姿态下两者重合且被对侧遮住，母版画面不变。其三，原生动画的 squash & stretch 是为原生比例调的，套到母版美术上会拉伸变形（肢体缩放比 0.202–2.187，20.9% 落在 0.9–1.1 之外；只做面积归一化实测无效，远侧腿仍被拉长 1.65 倍、压扁 0.72 倍）；改为对「动画矩阵 × 参考矩阵⁻¹」做极分解，只保留旋转与反射，按父先子后顺序在重定向内完成。其四，头部缩放比原为 0.711–1.277、14.0% 落在 0.95–1.05 之外，在 0.70 的头身比上非常显眼；头部按共用变换分组（`headbase` / `headbase_hat` / `head_expression` 一组、`hair` / `hair_hat` 一组、`hairfront` 单独一组）各自取参考形状，`hairfront` 与头部主体之间最大 14.3° 的独立旋转保持不变。其五，配对原本读已重定向的矩阵，而该距离永远不为 0（子件枢轴已移到母版关节），同链多候选时第二次运行会换父件；改为配对一律读原生动画矩阵——工程 88287 个元素全部可按「动画名 / 帧号 / order」在 rig 中查到，差异仅 1479 处 `face` → `head_expression` 改名——重复执行 `map-master` 现在逐元素零差异。凌波丽实测：三向待机宽高比偏差 0.0009 / 0.0018 / 0.0022、对齐误差 22.7 / 21.8 / 23.9、头身比 0.697 / 0.699 / 0.700 全部与改前一致；全部肢体与 9135 个头部元素的缩放比回到参考值；攻击与出拳帧里被压扁拉宽的头部恢复母版头形；检查帧无大碎片；`validate-character` 64 张被引用部件通过、120 张未引用、警告清零。
## 2026-12-05 03:40
- 变更：`dst_workflow/mapping.py`、`dst_workflow/render.py`、`dst_workflow/audit.py`、`work/characters/rei_ayanami/`、`README.md`、`CHANGELOG.md`
- 内容：修复头部组比例与母版不符。根因是头部被「缩进原生头部世界范围」而不是按母版比例放置，装配头/身宽比 1.15 而母版为 1.75，侧面头部与身体之间出现空隙；另外全部 33 个 `head_expression` 帧都被写成背面头底的画布，正面待机里整头表情层比头底大约 6%，形成重影。改为：头部把 `masters/head-<方向>.png` 放回母版像素坐标后按头部矩阵采样，与身体共用同一「母版像素 → 世界单位」映射；表情帧按朝向各自配准到中性头（轮廓 IoU 在缩放 ±6%、位移 ±12 像素内搜索），全部 33 帧与头底共用画布和 bbox；根部件额外保留颈线以上 16 个母版像素的颈部像素，待机像素级不变（实测三向待机差值全为 0），只在动画里补住头部抬起或倾斜时的颈部缝隙。`proportion_metrics` 跳过不绘制任何像素的占位层，`audit-master` 的头身比改为按渲染像素测量并新增 `master_head_ratio`，评审画布由 600×650 放大到 800×900 以免大头部在动画帧里被裁切。凌波丽实测：宽高比偏差由 -0.0844/-0.065/-0.089 降到 0.0009/0.0018/0.0022，待机对齐误差由 45.0/47.5/43.6 降到 22.7/21.8/23.9，头身比 0.697/0.699/0.700 对母版 0.698/0.698/0.698。

## 2026-12-04 22:34
- 变更：`dst_workflow/mapping.py`、`dst_workflow/render.py`、`dst_workflow/production.py`、`work/characters/rei_ayanami/`、`README.md`、`CHANGELOG.md`
- 内容：修复动画帧肢体碎片。根因是部件归属用「原生身体框 → 母版身体框」的各向异性矩形，矩形互相重叠时前层部件吞掉后层美术，肢体旋转后带出外推填充的色块。改为 `master_part_mask = "seeded"`：每个部件从 `master_body_seeds` 的人工种子出发，以墨线为墙做加权测地分割（前层部件每级领先 6 像素），无墨线处按距离中分；母版里被遮挡的远侧肢体用 `null` 种子标记并借用另一侧图层，关节按原生姿态位移平移；被前层遮住的区域用部件主色填充并保留身体外轮廓墨线；关节接触估计放宽到 6 像素并增加最近点回退。凌波丽三向共 36 个种子条目，实测 42 个部件全部落地、无未播种部件；待机装配与母版对齐误差保持 45.0/47.5/43.6（与改前一致），跑步、出拳、攻击帧的躯干条纹与白色楔形碎片消除，躯干画布不再出现橙、灰、绿色块。`validate-character` 改为区分被任何动画引用的帧（严格校验）与未引用帧（只警告），`_referenced_frames` 统一到 `render.referenced_frames`。

## 2026-12-04 20:05
- 变更：`dst_workflow/render.py`、`dst_workflow/runtime.py`、`dst_workflow/modref.py`、`dst_workflow/cli.py`、`README.md`、`CHANGELOG.md`
- 内容：修复 `render_frame` 逆矩阵把 b 与 c 互换的缺陷——锚点按 `X=a·bx+c·by+tx` 计算而线性部分按转置渲染，导致所有带旋转的帧部件漂移（长矛不在手上、脸与头脱开）。用 alpha 加权质心逐元素实测 666 个元素：修复前最大偏差 159px，修复后平均 0.029px、最大 0.73px。新增按动画 `root`（即 bank 名）选默认 bank，修正缇比此前误用 `pinkwitch_wilsonbeefalo` 骑乘变体的问题（`run_loop_facing5` 12→16 帧、`atk_facing5` 17→19 帧）。新增 `limb_swap` 运行时：缇比默认态隐藏原生 `arm_upper_skin`/`arm_lower`/`leg`/`foot`、改画 `pw_appearance_*` 并套用 0.94 默认色调；默认未装备脚部装扮，因此不画脚。`render_frame` 增加 `hide` 与 `bank` 参数，报告增加 `bank`、`drawable_frames` 与 `empty_symbols`。三个参考 Mod 的还原图与验收帧已重新导出；凌波丽重跑 `audit-master`，侧面手臂分离确认源于侧面部件锚定而非渲染器缺陷。

## 2026-12-04 18:20
- 变更：`dst_workflow/mapping.py`、`dst_workflow/cli.py`、`README.md`
- 内容：新增 `map-master` 命令，用共享的「母版像素 → 世界单位」映射装配部件，取代逐件独立 X/Y 拉伸。按方向计算全局缩放系数，部件经仿射逆解定位，支持旋转矩阵；头部与身体共用同一系数，`head_expression` 整头表情层同步缩放避免重复计高。区域改为母版内容框比例坐标，跟随角色而非写死像素。在凌波丽副本上实测三向装配与母版的宽高比偏差为 -4.6%/+4.0%/-7.1%，此前为 +5.0%/+4.3%/+8.7%。侧面原生手臂锚点与正面不同，仍需按方向单独标定与人工验收。

## 2026-12-04 17:40
- 变更：`dst_workflow/modref.py`、`dst_workflow/cli.py`、`style/dst_mod_reference_v1.json`、`README.md`、`.kimi-code/skills/dst-character-art/SKILL.md`
- 内容：新增 `analyze-mod` 命令，把创意工坊角色 Mod 的 build/anim/贴图解包并输出结构报告与验收帧，取代此前一次性脚本，使参考 Mod 分析可复现。实测三个参考 Mod：核心部件沿用原生符号名因而哈希一致，原生 `player_idles` 等动画包可直接驱动 Mod 的 build；每张部件图画布尺寸等于该帧 `bbox` 宽高（像素与世界单位 1:1），同符号各帧共用画布；头部组共用正方画布、躯干组共用画布、四肢各有固定规格。据此固化 `style/dst_mod_reference_v1.json`，明确禁止逐件独立 X/Y 非等比缩放，这是此前生产失败的根因。

## 2026-12-04 16:11
- 变更：`work/references/character-mod-renders/`、`CHANGELOG.md`
- 内容：正式导出 Lake、Pinkwitch、Meruru 修复后的三向待机、跑步和拳击静态参考，共 37 张 PNG；Pinkwitch 使用自有动画库，Meruru 侧面使用专用侧身体件与右向躯干。展示总览按角色统一比例、按动作统一取景，原始透明帧保留；这些图片用于美术参考，不代替游戏内运行验收。

## 2026-12-04 15:41
- 变更：`dst_workflow/klei.py`、`README.md`、`work/characters/wilson/`、`work/characters/wendy/`、`work/characters/willow/`、`work/characters/wathgrithr/`、`work/characters/wx78/`、`work/references/dst-native-cast.png`、`work/references/dst-native-cast.json`、`CHANGELOG.md`
- 内容：修复解包时忽略 BILD 顶点 XY、将 UV 内容拉伸到整个 bbox 的问题，改为在完整透明画布内逐三角形恢复纹理与位置；重新导出五名原生角色及比例参考。Pinkwitch 单部件内容框回归、Wilson 87 个动画的 253 个采样帧、成品 Mod 静态合成和浏览器正面/侧面/跑步均已验证；旧同人项目的部件与内容框尚未迁移。

## 2026-12-04 14:43
- 变更：`work/references/character-mods/`、`CHANGELOG.md`
- 内容：从本机 Steam 创意工坊下载目录完整复制 `lake（小红帽）`、`缇比 · 神树`、`冰上梅露露 Meruru` 三个角色 Mod，作为后续同人角色实现参考；保留原目录不变，并逐目录确认副本与来源一致。

## 2026-12-04 14:39
- 变更：`/tmp/handoff-yhf6RF.md`、`CHANGELOG.md`
- 内容：新增新会话交接文档，汇总凌波丽同人生产目标、参考 Mod 阻塞、已否决的比例与拆层方式、可复用审计工具、动画备份和恢复工作顺序；不包含密钥或最终合格声明。

## 2026-12-04 14:32
- 变更：`dst_workflow/audit.py`、`README.md`、`work/characters/rei_ayanami/review/`、`CHANGELOG.md`
- 内容：为 `audit-master` 增加部件 X/Y 独立缩放审计，输出 `part-transform-audit.json`。实测当前正、侧、背躯干存在约 23%、41%、39% 的轴向缩放差异，确认身体变形来源；数据仅用于诊断，未继续生成或返修角色。

## 2026-12-04 14:24
- 变更：`dst_workflow/`、`style/`、`.kimi-code/skills/dst-character-art/`、`README.md`、`NOTICE.md`、`work/references/`、`work/characters/ash_moth/`、`work/characters/vesper_warden/`、`work/characters/rei_ayanami/`、`CHANGELOG.md`
- 内容：实现原生角色比例参考、多方向母版、区域拆层、局部与整头差分、原生帧派生、离线重贴合和动画导出，并实际生产灰烬蛾与凌波丽案例。复盘确认先生成后压缩、逐件独立缩放和复用原生头形造成比例与装配失败；新增 `audit-master` 三向母版/装配/差分审计，当前凌波丽直接母版头部可用，但身体与统一坐标系仍未通过验收，不将现有资产标为最终完成版本。

## 2026-12-04 11:54
- 变更：`work/characters/tomori/`、`CHANGELOG.md`
- 内容：根据用户反馈返修头发、脸底和五官错位。用固定帧离线重组与透明通道质心对比定位到正面头底下移、头发上移及侧面头形/五官结构不匹配，调整正面层级位置，恢复侧面头形与长鼻/嘴部几何并修正发洞覆盖；修正已固化到装配脚本。三方向待机和跑步已在真实浏览器复核，132 张全量技术检查及 Wilson 像素差异检查通过。

## 2026-12-04 02:40
- 变更：`work/characters/tomori/`、`dst_workflow/production.py`、`style/dst_ink_v1.json`、`.venv/`、`.cache/u2net/`、`.cache/sam/`
- 内容：完成高松灯全部 132 个原生部件的生成、AI 抠图、语义拆层、几何纹理派生和回填；引入本地 rembg/ISNet 与 SAM 模型，替换硬多边形裁切，并按项目支持单帧提示和选择性关闭 Wilson 原图参考。修复双重发层、躯干预制手臂、裙摆越界、表情带整头及特殊动作错位；全量 RGBA/尺寸检查通过，132 张均非 Wilson 像素原图，浏览器已检查三方向待机、跑步、空手拳击和长矛攻击。`hair_hat` 暂为抑制层，帽子/特殊骨骼外观与游戏内 Lua 打包仍属后续工作。

## 2026-12-03 23:00
- 变更：`work/references/tomori/`、`work/characters/tomori/`、`dst_workflow/production.py`、`style/dst_ink_v1.json`
- 内容：依据官方角色页下载高松灯全身及头部参考，创建同人角色项目并真实生成三轮 DST 三视图和两轮关键部件；完成 10 个正面部件的人工分离、回填及浏览器待机检查。风格规范支持用户指定的同人身份，部件生产支持按项目关闭额外参考图和 Wilson 原图参考，并移除角色专属的触角、礼服提示；侧面、背面、动作帧及最终美术精修仍未完成。

## 2026-12-03 22:16
- 变更：`work/characters/ash_moth/`、`dst_workflow/production.py`、`style/dst_ink_v1.json`
- 内容：新建原创角色“灰烬蛾”，真实生成三视图并完成 10 个正面待机关键部件的两轮试产、人工边界清理、回填与浏览器动画检查；为各符号增加单部件边界约束，改用可边缘移除的纯白背景，修复首轮伪透明棋盘格和相邻部件混入问题。侧面、背面及全部动作帧尚未生成，未进入批量生产。

## 2026-12-03 21:43
- 变更：`/tmp/handoff-sOrcbZ.md`
- 内容：新增供新会话使用的交接文档，汇总当前能力、技术约束、验证边界、Git 状态和原创角色部件试产的下一步；不包含 API 密钥。

## 2026-12-03 20:03
- 变更：`viewer/viewer.js`、`viewer/index.html`、`viewer/viewer.css`
- 内容：修复播放中部件按钮逐帧重建导致点击失效、空 `img` 显示破图的问题；选中部件时暂停并固定当前帧，正常显示对应透明精灵图。

## 2026-12-03 19:50
- 变更：`dst_workflow/stategraph.py`、`dst_workflow/extract.py`、`dst_workflow/cli.py`、`viewer/`、`README.md`
- 内容：导入 SGwilson 的 453 个状态、状态内事件和全局转移；新增动作族/朝向文件夹、状态机路径完整播放、可配置循环帧数，以及空手/长矛装备状态和 `swap_object` 替换；修复播放中小数帧索引导致切换动画包偶发报错的问题。

## 2026-12-03 19:09
- 变更：`viewer/viewer.js`、`dst_workflow/extract.py`、`README.md`
- 内容：修复把原生符号中心点误当成左上角造成的脸部、手部及躯干半尺寸偏移；默认补充 `player_attacks`，并完成三方向待机、跑步、拳击及全部 87 个动画的坐标回归检查。

## 2026-12-03 18:49
- 变更：`dst_workflow/`、`viewer/`、`.kimi-code/skills/dst-character-art/`、`style/dst_ink_v1.json`、`README.md`、`NOTICE.md`
- 内容：实现 KTEX/BILD/ANIM 原生解包、独立透明部件与总览导出、完整动画浏览器预览，以及混元角色设定、逐件生成、背景处理、锚点回填、重组和技术检查工作流；增加项目级美术规范与参考来源说明。

## 2026-12-03 18:12
- 变更：`.gitignore`、`requirements.txt`、`secrets/hunyuan.local.json`、`config.example.json`
- 内容：初始化 Git 工作区，隔离游戏资产、缓存、验证产物和本地密钥；记录混元生图的可公开配置与 Python 依赖。
