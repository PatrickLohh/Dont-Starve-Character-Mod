from __future__ import annotations

import argparse
import json
from pathlib import Path

from .atelier import (
    derive_layers, generate_expressions, generate_layers, generate_master_head_expressions,
    generate_masters, normalize_masters, produce_character, refit_layers,
)
from .audit import audit_master
from .cloudvision import DEFAULT_VISION_SECRET
from .demo import serve_demo
from .extract import DEFAULT_ANIMATIONS, DEFAULT_GAME_DIR, extract_character
from .hunyuan import DEFAULT_SECRET
from .production import (
    apply_part, compose_character, generate_concept, generate_parts, generate_portrait,
    init_character, suppress_parts, validate_character,
)
from .mapping import apply_master_mapping, verify_master_mapping
from .modref import analyze_mod
from .modpack import export_mod
from .qwen import DEFAULT_QWEN_SECRET, generate_qwen_head, generate_qwen_masters, generate_qwen_parts
from .render import build_cast_reference, render_review
from .vector import generate_vector_masters
from .view import serve_character


def main() -> None:
    parser = argparse.ArgumentParser(prog="dst-workflow", description="饥荒联机版角色资产与 AI 生产工作流")
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract = subparsers.add_parser("extract", help="解包角色图集、部件与原生动画")
    extract.add_argument("--character", default="wilson")
    extract.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    extract.add_argument("--output", type=Path, default=Path("work/characters"))
    extract.add_argument("--animations", nargs="+", default=list(DEFAULT_ANIMATIONS))
    extract.add_argument("--equipment", nargs="+", default=["swap_spear"], help="用于持械预览的装备 build")

    view = subparsers.add_parser("view", help="启动原生角色动画预览器")
    view.add_argument("--character", default="wilson")
    view.add_argument("--root", type=Path, default=Path("work/characters"))
    view.add_argument("--port", type=int, default=8765)
    view.add_argument("--no-browser", action="store_true")

    demo = subparsers.add_parser("demo", help="启动面向小白的安全模板角色工坊 Demo")
    demo.add_argument("--root", type=Path, default=Path("work/characters"))
    demo.add_argument("--mods-root", type=Path, default=Path("work/mods"))
    demo.add_argument("--work-root", type=Path, default=Path("work/demo"))
    demo.add_argument("--sample", default="rei_ayanami_cute")
    demo.add_argument("--vision-secret", type=Path, default=DEFAULT_VISION_SECRET)
    demo.add_argument("--port", type=int, default=8780)
    demo.add_argument("--no-browser", action="store_true")

    init = subparsers.add_parser("init-character", help="从原生角色创建独立 AI 生产项目")
    init.add_argument("name")
    init.add_argument("--base", default="wilson")
    init.add_argument("--root", type=Path, default=Path("work/characters"))
    init.add_argument("--reference", type=Path, action="append", default=[])
    init.add_argument("--concept", default="")

    concept = subparsers.add_parser("generate-concept", help="旧流程：生成角色概念三视图")
    concept.add_argument("name")
    concept.add_argument("--root", type=Path, default=Path("work/characters"))
    concept.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    concept.add_argument("--dry-run", action="store_true")

    portrait = subparsers.add_parser("generate-portrait", help="生成带角色 Mod 专属边框的 bigportrait 立绘")
    portrait.add_argument("name")
    portrait.add_argument("--root", type=Path, default=Path("work/characters"))
    portrait.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    portrait.add_argument("--dry-run", action="store_true")

    masters = subparsers.add_parser("generate-masters", help="新流程：按原生比例逐向生成游戏角色母版")
    masters.add_argument("name")
    masters.add_argument("--root", type=Path, default=Path("work/characters"))
    masters.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    masters.add_argument("--force", action="store_true")
    masters.add_argument("--view", choices=["front", "side", "back"], action="append", help="只重做指定朝向，可重复")
    masters.add_argument("--dry-run", action="store_true")

    vector = subparsers.add_parser("generate-vector-masters", help="不调用 AI，按固定坐标绘制三向矢量母版")
    vector.add_argument("name")
    vector.add_argument("--root", type=Path, default=Path("work/characters"))

    qwen = subparsers.add_parser("qwen-edit", help="用 Qwen-Image 3.0 Pro 按原生结构描改角色母版")
    qwen.add_argument("name")
    qwen.add_argument("--root", type=Path, default=Path("work/characters"))
    qwen.add_argument("--secret", type=Path, default=DEFAULT_QWEN_SECRET)
    qwen.add_argument("--view", choices=["front", "side", "back"], action="append", help="只处理指定朝向，可重复")
    qwen.add_argument("--dry-run", action="store_true")

    qwen_parts = subparsers.add_parser("qwen-parts", help="用 Qwen 按原生 sprite 逐件描改，保持部件边界和连接枢轴")
    qwen_parts.add_argument("name")
    qwen_parts.add_argument("--root", type=Path, default=Path("work/characters"))
    qwen_parts.add_argument("--secret", type=Path, default=DEFAULT_QWEN_SECRET)
    qwen_parts.add_argument("--part", action="append", required=True, help="部件 ID，例如 hair/0；可重复")
    qwen_parts.add_argument("--dry-run", action="store_true")

    qwen_head = subparsers.add_parser("qwen-head", help="独立生成高精度完整角色头部，不受 Wilson 头形约束")
    qwen_head.add_argument("name")
    qwen_head.add_argument("--root", type=Path, default=Path("work/characters"))
    qwen_head.add_argument("--secret", type=Path, default=DEFAULT_QWEN_SECRET)
    qwen_head.add_argument("--view", choices=["front", "side", "back"], default="front")
    qwen_head.add_argument("--dry-run", action="store_true")

    normalize = subparsers.add_parser("normalize-masters", help="不调用 API，按原生头身比压缩母版身腿")
    normalize.add_argument("name")
    normalize.add_argument("--root", type=Path, default=Path("work/characters"))
    normalize.add_argument("--body-scale", type=float)
    normalize.add_argument("--neck-ratio", type=float)

    layers = subparsers.add_parser("generate-layers", help="旧流程：参考整图逐件 AI 重画；整图拆分策略请用 map-master")
    layers.add_argument("name")
    layers.add_argument("--root", type=Path, default=Path("work/characters"))
    layers.add_argument("--part", action="append", default=[], help="部件 ID，例如 hair/0；可重复")
    layers.add_argument("--all-parts", action="store_true", help="逐张生成全部帧；通常应使用 derive-layers")
    layers.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    layers.add_argument("--force", action="store_true")
    layers.add_argument("--dry-run", action="store_true")

    refit = subparsers.add_parser("refit-layers", help="不调用 API，按 alignment 重贴合已生成部件")
    refit.add_argument("name")
    refit.add_argument("--root", type=Path, default=Path("work/characters"))
    refit.add_argument("--part", action="append", required=True)

    expressions = subparsers.add_parser("generate-expressions", help="从中性五官局部生成少量受控表情差分")
    expressions.add_argument("name")
    expressions.add_argument("--root", type=Path, default=Path("work/characters"))
    expressions.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    expressions.add_argument("--force", action="store_true")
    expressions.add_argument("--frame", type=int, action="append", default=[], help="只重做指定 face 帧，可重复")
    expressions.add_argument("--dry-run", action="store_true")

    head_expressions = subparsers.add_parser("generate-head-expressions", help="以完整母版头部生成整头表情差分")
    head_expressions.add_argument("name")
    head_expressions.add_argument("--root", type=Path, default=Path("work/characters"))
    head_expressions.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    head_expressions.add_argument("--frame", type=int, action="append", default=[])
    head_expressions.add_argument("--force", action="store_true")
    head_expressions.add_argument("--dry-run", action="store_true")

    derive = subparsers.add_parser("derive-layers", help="从已生成基准图层派生剩余原生动画帧")
    derive.add_argument("name")
    derive.add_argument("--root", type=Path, default=Path("work/characters"))
    derive.add_argument("--force", action="store_true")

    produce = subparsers.add_parser("produce-character", help="执行完整母版、离线拆件、统一映射、几何审计和动画导出")
    produce.add_argument("name")
    produce.add_argument("--root", type=Path, default=Path("work/characters"))
    produce.add_argument("--secret", type=Path, default=DEFAULT_SECRET)
    produce.add_argument("--force", action="store_true")
    produce.add_argument("--dry-run", action="store_true")

    mapping = subparsers.add_parser("map-master", help="用统一坐标映射把母版切分装配到部件画布")
    mapping.add_argument("name")
    mapping.add_argument("--root", type=Path, default=Path("work/characters"))
    mapping.add_argument("--rig", type=Path, default=Path("work/characters/wilson"), help="提供原生骨架与世界坐标的基准角色")
    mapping.add_argument("--direction", action="append", choices=["front", "side", "back"])
    mapping.add_argument("--verify", action="store_true", help="只比对装配结果与母版，不写入")

    mod = subparsers.add_parser("analyze-mod", help="分析创意工坊角色 Mod 的资产结构并导出参考帧")
    mod.add_argument("character", help="输出目录名，例如 lake")
    mod.add_argument("--mod-dir", type=Path, required=True, help="Mod 根目录")
    mod.add_argument("--build", required=True, help="角色 build 压缩包相对路径，例如 anim/lake.zip")
    mod.add_argument("--output", type=Path, default=Path("work/mod-analysis"))
    mod.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    mod.add_argument("--animation-source", choices=["auto", "native", "mod"], default="auto")
    mod.add_argument("--runtime", choices=["auto", "off"], default="auto",
                     help="还原 Mod 的默认运行时外观（头部图层、朝向换件、肢体替换与默认色调），auto 为检测到即启用")

    cast = subparsers.add_parser("reference-cast", help="合成多名原生角色并测量实际游戏比例")
    cast.add_argument("--root", type=Path, default=Path("work/characters"))
    cast.add_argument("--characters", nargs="+", default=["wilson", "wendy", "willow", "wathgrithr", "wx78"])
    cast.add_argument("--output", type=Path, default=Path("work/references/dst-native-cast.png"))

    audit = subparsers.add_parser("audit-master", help="对照母版与实际装配，输出三向差异审计")
    audit.add_argument("name")
    audit.add_argument("--root", type=Path, default=Path("work/characters"))

    review = subparsers.add_parser("render-review", help="用原生矩阵导出待机、跑步与攻击验收图")
    review.add_argument("name")
    review.add_argument("--root", type=Path, default=Path("work/characters"))

    generate = subparsers.add_parser("generate-parts", help="旧流程：逐件生成并回填角色贴图")
    generate.add_argument("name")
    generate.add_argument("--root", type=Path, default=Path("work/characters"))
    generate.add_argument("--part", action="append", default=[], help="部件 ID，例如 hair/0；可重复")
    generate.add_argument("--all-parts", action="store_true", help="生成全部帧，而不只是三方向待机核心部件")
    generate.add_argument("--core-only", action="store_true")
    generate.add_argument("--force", action="store_true")
    generate.add_argument("--dry-run", action="store_true")
    generate.add_argument("--secret", type=Path, default=DEFAULT_SECRET)

    apply = subparsers.add_parser("apply-part", help="将生成图或人工修图应用到指定部件")
    apply.add_argument("name")
    apply.add_argument("--part", required=True)
    apply.add_argument("--image", type=Path, required=True)
    apply.add_argument("--root", type=Path, default=Path("work/characters"))
    apply.add_argument("--keep-background", action="store_true")
    apply.add_argument("--threshold", type=int, default=32)
    apply.add_argument("--native-alpha", action="store_true", help="排障：用原生部件 alpha 锁定外轮廓，仅替换内部美术")
    apply.add_argument("--free-canvas", action="store_true", help="正式定形：等比内容、自定义轮廓与画布，保留原生连接枢轴")
    apply.add_argument("--mirror", action="store_true", help="离线派生时水平镜像，匹配目标原生帧的左右方向")

    suppress = subparsers.add_parser("suppress-parts", help="隐藏被完整头部替代的五官、头发等覆盖层")
    suppress.add_argument("name")
    suppress.add_argument("--part", action="append", required=True, help="部件 ID，可重复")
    suppress.add_argument("--root", type=Path, default=Path("work/characters"))

    compose = subparsers.add_parser("compose", help="按原生锚点重组并更新部件总览")
    compose.add_argument("name")
    compose.add_argument("--root", type=Path, default=Path("work/characters"))

    validate = subparsers.add_parser("validate-character", help="检查角色部件文件、尺寸与透明通道")
    validate.add_argument("name")
    validate.add_argument("--root", type=Path, default=Path("work/characters"))
    validate.add_argument("--core-only", action="store_true")

    export = subparsers.add_parser("export-mod", help="导出可安装的完整 DST 角色 Mod")
    export.add_argument("name")
    export.add_argument("--root", type=Path, default=Path("work/characters"))
    export.add_argument("--output", type=Path, default=Path("work/mods"))
    export.add_argument("--install", action="store_true", help="同时复制到本机 DST mods 目录")
    export.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    export.add_argument("--mod-id", help="输出和注册时使用的独立 Mod ID")

    motion = subparsers.add_parser("audit-motion", help="逐帧检查部件缺帧、消失、关节间隙与动作跳变")
    motion.add_argument("name")
    motion.add_argument("--root", type=Path, default=Path("work/characters"))
    motion.add_argument("--rig", type=Path, default=Path("work/characters/wilson"))
    motion.add_argument("--animation", action="append", default=[], help="只检查指定动作，可重复")
    motion.add_argument("--no-sheets", action="store_true", help="不导出逐帧对照图")

    geometry = subparsers.add_parser("audit-geometry", help="按世界坐标审计自定义轮廓、连接枢轴与动作包络")
    geometry.add_argument("name")
    geometry.add_argument("--root", type=Path, default=Path("work/characters"))
    geometry.add_argument("--rig", type=Path, default=Path("work/characters/wilson"))
    geometry.add_argument("--animation", action="append", default=[], help="只检查指定动作，可重复")
    geometry.add_argument("--no-sheets", action="store_true", help="不导出逐帧对照图")

    deprecated = subparsers.add_parser("deprecate-art", help="永久弃用验收失败图片，禁止后续参考")
    deprecated.add_argument("paths", nargs="+", type=Path)
    deprecated.add_argument("--reason", required=True)

    args = parser.parse_args()
    if args.command == "extract":
        extract_character(args.game_dir, args.character, args.output, tuple(args.animations), tuple(args.equipment))
    elif args.command == "view":
        serve_character(args.root / args.character, Path(__file__).parent.parent / "viewer", args.port, not args.no_browser)
    elif args.command == "demo":
        serve_demo(args.root, args.mods_root, args.work_root, args.port, not args.no_browser,
                   args.vision_secret, args.sample)
    elif args.command == "init-character":
        init_character(args.name, args.root / args.base, args.root, args.reference, args.concept)
    elif args.command == "generate-concept":
        generate_concept(args.root, args.name, args.secret, args.dry_run)
    elif args.command == "generate-portrait":
        print(generate_portrait(args.root, args.name, args.secret, args.dry_run))
    elif args.command == "generate-masters":
        generate_masters(args.root, args.name, args.secret, args.dry_run, args.force, args.view)
    elif args.command == "generate-vector-masters":
        print(generate_vector_masters(args.root, args.name))
    elif args.command == "qwen-edit":
        generate_qwen_masters(args.root, args.name, args.secret, args.view, args.dry_run)
    elif args.command == "qwen-parts":
        generate_qwen_parts(args.root, args.name, args.part, args.secret, args.dry_run)
    elif args.command == "qwen-head":
        print(generate_qwen_head(args.root, args.name, args.secret, args.dry_run, args.view))
    elif args.command == "normalize-masters":
        normalize_masters(args.root, args.name, args.body_scale, args.neck_ratio)
    elif args.command == "generate-layers":
        generate_layers(args.root, args.name, args.secret, args.part, args.all_parts, args.dry_run, args.force)
    elif args.command == "refit-layers":
        refit_layers(args.root, args.name, args.part)
    elif args.command == "generate-expressions":
        generate_expressions(args.root, args.name, args.secret, args.dry_run, args.force, args.frame)
    elif args.command == "generate-head-expressions":
        generate_master_head_expressions(args.root, args.name, args.secret, args.frame, args.dry_run, args.force)
    elif args.command == "derive-layers":
        derive_layers(args.root, args.name, args.force)
    elif args.command == "produce-character":
        produce_character(args.root, args.name, args.secret, args.dry_run, args.force)
    elif args.command == "map-master":
        if args.verify:
            print(verify_master_mapping(args.root / args.name, args.rig))
        else:
            report = apply_master_mapping(args.root / args.name, args.rig, args.direction)
            print(f"统一映射已应用: {len(report['applied_parts'])} 个部件")
            for direction, info in report["directions"].items():
                print(f"  {direction}: 比例 {info['scale_world_per_master_pixel']}")
            print("映射报告: review/master-mapping.json")
    elif args.command == "analyze-mod":
        report = analyze_mod(args.mod_dir, args.character, args.build, args.output, args.game_dir,
                             args.animation_source, args.runtime)
        print(f"已分析 Mod 角色 {args.character}: {report['symbol_count']} 个符号")
        print(f"与原生同名符号 {len(report['shared_with_native'])} 个，Mod 专有符号 {len(report['mod_only_symbols'])} 个")
        print(f"动画来源: {', '.join(report['animation_source'])}（bank {report['bank']}）")
        runtime = report.get("runtime")
        if runtime and runtime["kind"] == "head_layers":
            print(f"运行时外观: {runtime['kind']}（叠加层 {runtime['overlay_bank']}，"
                  f"{len(runtime['animations'])} 个动画，{runtime['overlay_clips']} 个叠加片段）")
        elif runtime:
            tint = runtime.get("tint")
            print(f"运行时外观: {runtime['kind']}（隐藏原生肢体 {len(runtime['hide'])} 个符号"
                  + (f"，默认色调 {tint}" if tint else "") + "）")
        else:
            print("运行时外观: 未检测到需要还原的运行时系统")
        if report.get("empty_symbols"):
            print(f"空符号（build 内无顶点，引擎同样不画）: {', '.join(report['empty_symbols'])}")
        print(f"分析报告: {args.output / args.character / 'mod-analysis.json'}")
    elif args.command == "reference-cast":
        build_cast_reference(args.root, args.characters, args.output)
    elif args.command == "audit-master":
        print(audit_master(args.root / args.name))
    elif args.command == "render-review":
        print(render_review(args.root / args.name))
    elif args.command == "audit-motion":
        from .audit import audit_motion
        from .render import DEFAULT_REVIEW_ANIMATIONS
        report = audit_motion(args.root / args.name, args.rig,
                              tuple(args.animation) or DEFAULT_REVIEW_ANIMATIONS, not args.no_sheets)
        print(json.dumps({key: value for key, value in report.items() if key != "failure_frames"},
                         ensure_ascii=False, indent=2))
    elif args.command == "audit-geometry":
        from .audit import audit_geometry
        from .render import DEFAULT_REVIEW_ANIMATIONS
        report = audit_geometry(args.root / args.name, args.rig,
                                tuple(args.animation) or DEFAULT_REVIEW_ANIMATIONS, not args.no_sheets)
        print(json.dumps({
            "status": report["status"],
            "part_geometry": {key: value for key, value in report["part_geometry"].items() if key != "entries"},
            "motion": {key: value for key, value in report["motion"].items() if key != "failure_frames"},
        }, ensure_ascii=False, indent=2))
    elif args.command == "generate-parts":
        generate_parts(args.root, args.name, args.part, args.all_parts, args.core_only, args.secret, args.dry_run, args.force)
    elif args.command == "apply-part":
        apply_part(args.root, args.name, args.part, args.image, not args.keep_background, args.threshold,
                   args.native_alpha, args.free_canvas, args.mirror)
    elif args.command == "suppress-parts":
        suppress_parts(args.root, args.name, args.part)
    elif args.command == "compose":
        compose_character(args.root, args.name)
    elif args.command == "validate-character":
        validate_character(args.root, args.name, args.core_only)
    elif args.command == "deprecate-art":
        from .artguard import mark_deprecated
        mark_deprecated(args.paths, args.reason)
        print(f"已永久弃用 {len(args.paths)} 个图片路径")
    elif args.command == "export-mod":
        report = export_mod(args.root, args.name, args.output,
                            args.game_dir / "mods" if args.install else None, args.mod_id)
        print(json.dumps(report, ensure_ascii=False, indent=2))
