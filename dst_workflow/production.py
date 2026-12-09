from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageOps

from .artguard import allocate_output
from .extract import _gallery, safe_name, write_json
from .hunyuan import DEFAULT_SECRET, generate_image
from .klei import load_json
from .render import referenced_frames


PART_ROLES = {
    "hair": "头发主体", "hair_hat": "戴帽状态的头发", "headbase": "头部底色与耳朵",
    "headbase_hat": "戴帽状态的头部", "face": "五官与表情", "cheeks": "脸颊与眼部辅助层",
    "torso": "躯干和衣服", "torso_pelvis": "腰部与下摆", "arm_upper": "上臂",
    "arm_upper_skin": "上臂皮肤", "arm_lower": "前臂", "hand": "手掌",
    "leg": "腿", "foot": "脚", "SWAP_ICON": "角色图标",
}

PART_RULES = {
    "hair": "只画当前角色的头发，不画脸、耳朵、头部皮肤或五官",
    "hair_hat": "只画戴帽状态的头发，不画帽子、脸、耳朵、头部皮肤或五官",
    "headbase": "只画米白头部底形和耳朵，不画头发、眼睛、眉毛、鼻子、嘴或其他五官",
    "headbase_hat": "只画戴帽状态的头部底形，不画帽子、头发或任何五官",
    "face": "只画双眼、眉毛、鼻子和嘴等五官线条，不画头部外轮廓、皮肤色块、耳朵或头发",
    "cheeks": "只画脸颊与眼部辅助色块，不画完整头部、头发或整套五官",
    "torso": "只画角色躯干的衣服和衣领，不画手臂、袖口、手、腿、鞋、头部或独立下摆",
    "torso_pelvis": "只画角色腰部和衣服下摆，不画躯干、手臂、手、腿或鞋",
    "arm_upper": "只画一侧上臂衣袖，可包含肩部、泡泡袖和上臂袖口，不画前臂、手、躯干或腿",
    "arm_upper_skin": "只画一侧上臂皮肤，不画衣袖、前臂、手或躯干",
    "arm_lower": "只画一侧窄长前臂和腕口，不画上臂、手、躯干或其他肢体",
    "hand": "只画一只与原生帧方向一致的握拳手，手指收拢成拳，不画张开五指、袖口、前臂、上臂或躯干",
    "leg": "只画一条腿，不画鞋、脚、腰部或另一条腿",
    "foot": "只画一只鞋和脚，不画小腿、另一条腿或另一只鞋",
}


def _project_paths(root: Path, name: str) -> tuple[Path, Path, Path]:
    project = root / name
    return project, project / "project.json", project / "parts.json"


def _load_project(root: Path, name: str) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    project, project_file, parts_file = _project_paths(root, name)
    return project, load_json(project_file), load_json(parts_file)


def _reference_path(project: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    local = project / path
    return local if local.is_file() else Path(__file__).parent.parent / path


def init_character(
    name: str,
    base_dir: Path,
    output_root: Path,
    references: list[Path],
    concept: str,
) -> Path:
    if not safe_name(name) == name:
        raise ValueError("角色目录名只能包含英文字母、数字、点、下划线和连字符")
    target, _, _ = _project_paths(output_root, name)
    if target.exists():
        raise FileExistsError(f"Character project already exists: {target}")
    if not (base_dir / "build.json").is_file():
        raise FileNotFoundError(f"Base character is not extracted: {base_dir}")
    shutil.copytree(base_dir, target)
    shutil.copytree(target / "sprites", target / "base_sprites")
    reference_dir = target / "references"
    reference_dir.mkdir()
    saved_references = []
    for index, reference in enumerate(references):
        suffix = reference.suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg"):
            raise ValueError(f"Reference must be PNG or JPEG: {reference}")
        destination = reference_dir / f"reference-{index + 1:02d}{suffix}"
        shutil.copy2(reference, destination)
        saved_references.append(destination.relative_to(target).as_posix())

    build = load_json(target / "build.json")
    core = set()
    for animation_name in ("idle_down", "idle_facing5", "idle_up"):
        for animation_file in (target / "animations").glob("*.json"):
            animation_data = load_json(animation_file)
            for animation in animation_data["animations"]:
                if animation["full_name"] == animation_name and animation["frames"]:
                    for element in animation["frames"][0]["elements"]:
                        core.add((element["symbol"], element["frame"]))
    parts = []
    for symbol_name, symbol in build["symbols"].items():
        if symbol["frames"] and symbol["frames"][0].get("source_build") != build["name"]:
            continue
        for frame in symbol["frames"]:
            relative = Path("base_sprites") / safe_name(symbol_name) / f"{frame['frame']:04d}.png"
            with Image.open(target / relative) as source:
                content_box = source.getchannel("A").getbbox()
            parts.append({
                "id": f"{symbol_name}/{frame['frame']}",
                "symbol": symbol_name,
                "frame": frame["frame"],
                "role": PART_ROLES.get(symbol_name, symbol_name),
                "source_image": relative.as_posix(),
                "target_image": frame["image"],
                "target_size": [frame["bbox"][2], frame["bbox"][3]],
                "content_box": list(content_box) if content_box else None,
                "native_geometry": {
                    "target_size": [frame["bbox"][2], frame["bbox"][3]],
                    "content_box": list(content_box) if content_box else [0, 0, frame["bbox"][2], frame["bbox"][3]],
                    "bbox": list(frame["bbox"]),
                },
                "core": (symbol_name, frame["frame"]) in core,
                "status": "pending",
            })
    write_json(target / "project.json", {
        "format_version": 1,
        "name": name,
        "base_character": build["name"],
        "concept": concept,
        "style_profile": "dst_ink_v1",
        "head_mode": "master_head",
        "body_mode": "master",
        "references": saved_references,
        "concept_image": None,
    })
    write_json(target / "parts.json", {"format_version": 1, "parts": parts})
    manifest = load_json(target / "manifest.json")
    manifest["character"] = name
    manifest["base_character"] = build["name"]
    write_json(target / "manifest.json", manifest)
    print(f"已创建角色项目: {target}")
    print(f"部件任务: {len(parts)}，三方向待机核心部件: {sum(part['core'] for part in parts)}")
    return target


def _style(root: Path, name: str) -> dict[str, Any]:
    config = load_json(root / name / "project.json")
    profile = config.get("style_profile", "dst_ink_v1")
    if safe_name(profile) != profile:
        raise ValueError(f"Invalid style profile: {profile}")
    style = load_json(Path(__file__).parent.parent / "style" / f"{profile}.json")
    if style.get("deprecated"):
        raise ValueError(f"Style profile is permanently deprecated: {profile}: {style.get('deprecated_reason', '')}")
    return style


def generate_concept(root: Path, name: str, secret_file: Path, dry_run: bool = False) -> Path:
    project, config, _ = _load_project(root, name)
    style = _style(root, name)
    prompt = f"{style['concept_prompt']}\n角色设计补充：{config['concept'] or '以用户参考图为准'}"
    references = [project / path for path in config["references"]]
    output = generate_image(prompt, references, output, secret_file, style["concept_size"], character=name, session=f"{name}-concept", dry_run=dry_run)
    if not dry_run:
        config["concept_image"] = output.relative_to(project).as_posix()
        write_json(project / "project.json", config)
    return output


def _offline_portrait(project: Path, config: dict[str, Any]) -> Path:
    canvas = Image.new("RGBA", (1024, 1024))
    outer = [(512, 36), (622, 90), (812, 130), (884, 256), (852, 720),
             (744, 900), (512, 988), (280, 900), (172, 720), (140, 256),
             (212, 130), (402, 90)]
    inner = [(512, 110), (640, 150), (782, 190), (826, 300), (794, 694),
             (704, 846), (512, 928), (320, 846), (230, 694), (198, 300),
             (242, 190), (384, 150)]
    draw = ImageDraw.Draw(canvas)
    draw.polygon(outer, fill=(22, 28, 34, 255), outline=(164, 160, 151, 255), width=8)
    draw.polygon(inner, fill=(38, 46, 53, 255), outline=(82, 91, 99, 255), width=4)
    mask = Image.new("L", canvas.size)
    ImageDraw.Draw(mask).polygon(inner, fill=255)
    noise = Image.effect_noise(canvas.size, 28).convert("L")
    texture = ImageOps.colorize(noise, (22, 28, 34), (64, 70, 75)).convert("RGBA")
    canvas.paste(texture, (0, 0), mask)
    master = _remove_edge_background(Image.open(project / config["master_views"]["front"]).convert("RGB"), 32)
    box = master.getchannel("A").getbbox()
    if not box:
        raise ValueError("Cannot create a portrait from an empty master")
    character = master.crop(box)
    character.thumbnail((610, 700), Image.Resampling.LANCZOS)
    canvas.alpha_composite(character, ((1024 - character.width) // 2, 874 - character.height))
    draw = ImageDraw.Draw(canvas)
    draw.polygon([(512, 4), (548, 42), (512, 82), (476, 42)],
                 fill=(46, 56, 64, 255), outline=(176, 170, 159, 255), width=5)
    draw.polygon([(512, 20), (530, 43), (512, 65), (494, 43)], fill=(24, 31, 37, 255))
    for left in (True, False):
        x0, x1 = (164, 390) if left else (634, 860)
        draw.arc((x0, 824, x1, 1000), 185 if left else 275, 355 if left else 95,
                 fill=(158, 153, 143, 255), width=6)
        draw.arc((x0 + 36, 852, x1 - 36, 978), 185 if left else 275, 350 if left else 90,
                 fill=(82, 91, 99, 255), width=4)
    draw.polygon([(512, 922), (540, 954), (512, 990), (484, 954)],
                 fill=(43, 52, 60, 255), outline=(166, 160, 149, 255), width=4)
    draw.line(outer + [outer[0]], fill=(164, 160, 151, 255), width=6, joint="curve")
    output = allocate_output(project / "portrait.png")
    canvas.save(output, optimize=True)
    write_json(project / "portrait.json", {
        "method": "offline_master_composite",
        "master": config["master_views"]["front"],
        "image": output.name,
        "border": ["shield", "crown_diamond", "bottom_scroll", "graphite_texture"],
        "contains_text": False,
        "ai_generated": False,
    })
    return output


def generate_portrait(root: Path, name: str, secret_file: Path, dry_run: bool = False) -> Path:
    project, config, _ = _load_project(root, name)
    if config.get("offline_portrait"):
        if dry_run:
            return project / "portrait.png"
        return _offline_portrait(project, config)
    style = _style(root, name)
    if "portrait_prompt" not in style:
        raise ValueError(f"Style profile does not support bigportrait generation: {style['id']}")
    references = [_reference_path(project, value) for value in config.get("references", [])]
    references.extend(_reference_path(project, value) for value in style.get("portrait_references", []))
    prompt = (
        f"{style['portrait_prompt']}\n角色身份与设计：{config['concept'] or '以角色参考图为准'}\n"
        f"禁止：{style.get('portrait_negative_prompt', style['negative_prompt'])}"
    )
    output = project / "portrait.png"
    output = generate_image(prompt, references, output, secret_file, "1024x1024",
                            seed=610101, character=name, session=f"{name}-{style['id']}-portrait", dry_run=dry_run)
    return output


def _generation_size(task: dict[str, Any], long_side: int) -> str:
    width, height = task["target_size"]
    ratio = width / height
    if ratio >= 1:
        generated_width = long_side
        generated_height = max(256, round(long_side / ratio / 64) * 64)
    else:
        generated_height = long_side
        generated_width = max(256, round(long_side * ratio / 64) * 64)
    return f"{generated_width}x{generated_height}"


def _remove_edge_background(image: Image.Image, threshold: int) -> Image.Image:
    result = image.convert("RGBA")
    if result.getchannel("A").getextrema()[0] < 250:
        return result
    flooded = result.convert("RGB")
    marker = (1, 2, 3)
    if any(flooded.getpixel(point) == marker for point in ((0, 0), (flooded.width - 1, flooded.height - 1))):
        marker = (254, 253, 252)
    step = max(1, max(flooded.size) // 40)
    points = set()
    for x in range(0, flooded.width, step):
        points.update(((x, 0), (x, flooded.height - 1)))
    for y in range(0, flooded.height, step):
        points.update(((0, y), (flooded.width - 1, y)))
    for point in points:
        ImageDraw.floodfill(flooded, point, marker, thresh=threshold)
    channels = [channel.point(lambda value, expected=expected: 255 if value == expected else 0)
                for channel, expected in zip(flooded.split(), marker)]
    background = ImageChops.multiply(ImageChops.multiply(channels[0], channels[1]), channels[2])
    result.putalpha(ImageChops.subtract(result.getchannel("A"), background))
    return result


def _free_canvas(project: Path, task: dict[str, Any], content: Image.Image) -> Image.Image:
    build = load_json(project / "build.json")
    frame = next(item for item in build["symbols"][task["symbol"]]["frames"] if item["frame"] == task["frame"])
    native = task.get("native_geometry")
    if native is None:
        native = {
            "target_size": list(task["target_size"]),
            "content_box": list(task["content_box"] or [0, 0, *task["target_size"]]),
            "bbox": list(frame["bbox"]),
        }
        task["native_geometry"] = native
    target_width, target_height = native["target_size"]
    original_box = native["content_box"]
    center_x, center_y = native["bbox"][:2]
    box_width = max(1, original_box[2] - original_box[0])
    box_height = max(1, original_box[3] - original_box[1])
    pivot_x = target_width / 2 - center_x
    pivot_y = target_height / 2 - center_y
    ratio_x = (pivot_x - original_box[0]) / box_width
    ratio_y = (pivot_y - original_box[1]) / box_height
    config = load_json(project / "project.json")
    templates = config.setdefault("free_canvas_templates", {})
    template = templates.get(task["symbol"])
    if template:
        head_scale = float(config.get("head_scale_by_frame", {}).get(
            str(task["frame"]), config.get("head_scale", 1)
        )) if task["symbol"] == "headbase" else 1.0
        content_scale = template.get("content_scale", 1) if task["symbol"] == "headbase" else 1
        scale = max(box_width, box_height) * content_scale * head_scale / max(content.width, content.height)
        content = content.resize((max(1, round(content.width * scale)),
                                  max(1, round(content.height * scale))), Image.Resampling.LANCZOS)
        width, height = template["canvas_size"]
        native_pivot_x, native_pivot_y = template["pivot"]
        content_x = round(native_pivot_x - ratio_x * content.width)
        content_y = round(native_pivot_y - ratio_y * content.height)
        if head_scale > 1:
            padding = 16
            shift_x = max(0, padding - content_x, padding - native_pivot_x)
            shift_y = max(0, padding - content_y, padding - native_pivot_y)
            content_x += shift_x
            content_y += shift_y
            native_pivot_x += shift_x
            native_pivot_y += shift_y
            width = math.ceil(max(content_x + content.width, native_pivot_x) + padding)
            height = math.ceil(max(content_y + content.height, native_pivot_y) + padding)
            frame["bbox"] = [width / 2 - native_pivot_x, height / 2 - native_pivot_y, float(width), float(height)]
        else:
            if content_x < 0 or content_y < 0 or content_x + content.width > width or content_y + content.height > height:
                padding = 16
                shift_x = max(0, padding - content_x, padding - native_pivot_x)
                shift_y = max(0, padding - content_y, padding - native_pivot_y)
                content_x += shift_x
                content_y += shift_y
                native_pivot_x += shift_x
                native_pivot_y += shift_y
                width = math.ceil(max(width, content_x + content.width + padding, native_pivot_x + padding))
                height = math.ceil(max(height, content_y + content.height + padding, native_pivot_y + padding))
                frame["bbox"] = [width / 2 - native_pivot_x, height / 2 - native_pivot_y, float(width), float(height)]
            else:
                frame["bbox"] = list(template["bbox"])
    else:
        scale = max(box_width, box_height) / max(content.width, content.height)
        content = content.resize((max(1, round(content.width * scale)),
                                  max(1, round(content.height * scale))), Image.Resampling.LANCZOS)
        padding = 16
        content_x, content_y = padding, padding
        native_pivot_x = padding + ratio_x * content.width
        native_pivot_y = padding + ratio_y * content.height
        shift_x = max(0, padding - min(content_x, native_pivot_x))
        shift_y = max(0, padding - min(content_y, native_pivot_y))
        content_x = round(content_x + shift_x)
        content_y = round(content_y + shift_y)
        native_pivot_x += shift_x
        native_pivot_y += shift_y
        width = math.ceil(max(content_x + content.width, native_pivot_x) + padding)
        height = math.ceil(max(content_y + content.height, native_pivot_y) + padding)
        frame["bbox"] = [width / 2 - native_pivot_x, height / 2 - native_pivot_y, float(width), float(height)]
        templates[task["symbol"]] = {
            "canvas_size": [width, height], "pivot": [native_pivot_x, native_pivot_y],
            "bbox": list(frame["bbox"]), "content_scale": scale,
        }
        write_json(project / "project.json", config)
    target = Image.new("RGBA", (width, height))
    target.paste(content, (content_x, content_y), content)
    task["target_size"] = [width, height]
    task["content_box"] = [content_x, content_y, content_x + content.width, content_y + content.height]
    task["geometry_mode"] = "free_canvas"
    write_json(project / "build.json", build)
    return target


def allocate_part_output(project: Path, task: dict[str, Any]) -> Path:
    destination = allocate_output(project / task["target_image"])
    if destination != project / task["target_image"]:
        build = load_json(project / "build.json")
        frame = next(item for item in build["symbols"][task["symbol"]]["frames"]
                     if item["frame"] == task["frame"])
        relative = destination.relative_to(project).as_posix()
        frame["image"] = relative
        task["target_image"] = relative
        write_json(project / "build.json", build)
    return destination


def apply_part(
    root: Path,
    name: str,
    part_id: str,
    image_path: Path,
    remove_background: bool = True,
    threshold: int = 32,
    native_alpha: bool = False,
    free_canvas: bool = False,
    mirror: bool = False,
) -> Path:
    if native_alpha and free_canvas:
        raise ValueError("native_alpha and free_canvas are mutually exclusive")
    project, _, tasks = _load_project(root, name)
    task = next((part for part in tasks["parts"] if part["id"] == part_id), None)
    if task is None:
        raise KeyError(f"Unknown part: {part_id}")
    source = Image.open(image_path).convert("RGBA")
    if remove_background:
        source = _remove_edge_background(source, threshold)
    content_box = source.getchannel("A").getbbox()
    if not content_box:
        raise ValueError(f"No visible foreground remains in {image_path}")
    content = source.crop(content_box)
    if mirror:
        content = ImageOps.mirror(content)
    target_width = max(1, round(task["target_size"][0]))
    target_height = max(1, round(task["target_size"][1]))
    if free_canvas:
        target = _free_canvas(project, task, content)
        target_width, target_height = target.size
    else:
        target = Image.new("RGBA", (target_width, target_height))
        original_box = task["content_box"] or [0, 0, target_width, target_height]
        box_width = max(1, original_box[2] - original_box[0])
        box_height = max(1, original_box[3] - original_box[1])
        content = content.resize((box_width, box_height), Image.Resampling.LANCZOS)
        target.paste(content, (original_box[0], original_box[1]), content)
    if native_alpha:
        base = Image.open(project / task["source_image"]).convert("RGBA")
        target.putalpha(base.getchannel("A"))
    destination = allocate_part_output(project, task)
    destination.parent.mkdir(parents=True, exist_ok=True)
    target.save(destination, optimize=True)
    task["status"] = "applied"
    task["applied_from"] = str(image_path)
    task["production_method"] = "manual"
    task["output_size"] = list(target.size)
    if mirror:
        task["mirrored"] = True
    else:
        task.pop("mirrored", None)
    write_json(project / "parts.json", tasks)
    print(f"已应用 {part_id}: {destination} ({target_width}x{target_height})")
    return destination


def suppress_parts(root: Path, name: str, part_ids: list[str]) -> None:
    project, _, tasks = _load_project(root, name)
    build = load_json(project / "build.json")
    by_id = {task["id"]: task for task in tasks["parts"]}
    missing = set(part_ids) - set(by_id)
    if missing:
        raise KeyError(f"Unknown parts: {', '.join(sorted(missing))}")
    suppressed = []
    for part_id in part_ids:
        task = by_id[part_id]
        if task["symbol"] not in build["symbols"]:
            continue
        destination = allocate_part_output(project, task)
        suppressed.append(part_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        blank = Image.new("RGBA", (1, 1))
        blank.putpixel((0, 0), (0, 0, 0, 1))
        blank.save(destination, optimize=True)
        task.update({
            "target_size": [1, 1],
            "content_box": [0, 0, 1, 1],
            "output_size": [1, 1],
            "status": "applied",
            "production_method": "suppressed",
        })
        task.pop("applied_from", None)
    write_json(project / "parts.json", tasks)
    print(f"已隐藏 {len(suppressed)} 个覆盖层: {', '.join(suppressed)}")


def generate_parts(
    root: Path,
    name: str,
    part_ids: list[str],
    all_parts: bool,
    core_only: bool,
    secret_file: Path,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    project, config, tasks = _load_project(root, name)
    selected = tasks["parts"]
    if part_ids:
        selected = [task for task in selected if task["id"] in part_ids]
        found = {task["id"] for task in selected}
        if found != set(part_ids):
            raise KeyError(f"Unknown parts: {', '.join(set(part_ids) - found)}")
    elif not all_parts:
        selected = [task for task in selected if task["core"]]
    if core_only and not all_parts:
        selected = [task for task in selected if task["core"]]
    if not force:
        selected = [task for task in selected if task["status"] not in ("applied", "generated")]
    if not selected:
        print("没有待生成部件；使用 --force 可重新生成")
        return
    style = _style(root, name)
    if style.get("generation_strategy") == "whole_master_split":
        raise ValueError("whole_master_split never generates isolated AI parts; use generate-masters and map-master")
    references = []
    if config.get("concept_image"):
        references.append(project / config["concept_image"])
    references.extend(_reference_path(project, value) for value in config.get("part_references", config["references"][:2]))
    include_base_reference = config.get("include_base_reference", True)
    excluded_base_parts = set(config.get("exclude_base_reference_parts", []))
    part_hints = config.get("part_hints", {})
    reference_map = config.get("part_reference_map", {})
    style_reference = config.get("part_style_reference")
    for index, task in enumerate(selected):
        use_base_reference = include_base_reference and task["id"] not in excluded_base_parts
        guides = [_reference_path(project, value) for value in reference_map.get(task["symbol"], [])]
        if guides or style_reference:
            geometry_note = "原生 sprite 提供方向、参考尺度与连接枢轴；同类 Mod 部件提供轮廓和材质，不要求 alpha 一致"
        else:
            geometry_note = "最后一张图是原始部件几何约束" if use_base_reference else "只依据角色设定图绘制，回填时恢复原生尺寸和锚点"
        hint = part_hints.get(task["id"])
        hint_note = f"本帧要求：{hint}。\n" if hint else ""
        if task["symbol"] in style.get("identity_free_parts", []):
            design = config.get("part_color_notes", {}).get(task["symbol"], "只使用本帧要求中的配色")
        else:
            design = config["concept"] or "以参考图为准"
        prompt = (
            f"{style['part_prompt']}\n当前部件设计/配色：{design}\n"
            f"本次只画：{task['role']}（符号 {task['symbol']}，帧 {task['frame']}）。\n"
            f"部件边界：{PART_RULES.get(task['symbol'], '严格限制在当前指定部件，不包含任何相邻部件')}。\n"
            f"{style.get('part_reference_prompt', '')}\n{hint_note}避免：{style['negative_prompt']}\n{geometry_note}。"
        )
        if guides or style_reference:
            part_references = []
            if use_base_reference:
                part_references.append(project / task["source_image"])
            part_references.extend(guides)
            if task["symbol"] not in style.get("identity_free_parts", []):
                part_references.extend(references)
        else:
            part_references = [*references]
            if use_base_reference:
                part_references.append(project / task["source_image"])
        if style_reference:
            part_references.append(_reference_path(project, style_reference))
        raw = project / "ai_raw" / f"{safe_name(task['symbol'])}-{task['frame']:04d}.png"
        raw = generate_image(
            prompt, part_references, raw, secret_file,
            _generation_size(task, style["part_long_side"]),
            seed=1000 + index, character=name, session=f"{name}-{safe_name(task['symbol'])}", dry_run=dry_run,
        )
        if not dry_run:
            apply_part(root, name, task["id"], raw, True, style["background_threshold"],
                       task["symbol"] in style.get("native_alpha_parts", []),
                       task["symbol"] in style.get("free_canvas_parts", []))
            tasks = load_json(project / "parts.json")
    if not dry_run:
        compose_character(root, name)


def compose_character(root: Path, name: str) -> Path:
    project, config, tasks = _load_project(root, name)
    build = load_json(project / "build.json")
    output = allocate_output(project / "sprite-gallery.png")
    _gallery(build, output)
    manifest = load_json(project / "manifest.json")
    manifest["sprite_count"] = sum(len(symbol["frames"]) for symbol in build["symbols"].values())
    manifest["production"] = {
        "applied_parts": sum(task["status"] in ("applied", "generated") for task in tasks["parts"]),
        "total_parts": len(tasks["parts"]),
        "core_parts": sum(task["core"] for task in tasks["parts"]),
    }
    write_json(project / "manifest.json", manifest)
    print(f"已重组部件总览: {output}")
    print(f"动画验收: python -m dst_workflow view --character {name}")
    return output


def validate_character(root: Path, name: str, core_only: bool = False) -> None:
    project, _, tasks = _load_project(root, name)
    has_animations = any((project / "animations").glob("*.json"))
    used = referenced_frames(project) if has_animations else None
    errors: list[str] = []
    warnings: list[str] = []
    checked = 0
    unreferenced = 0
    for task in tasks["parts"]:
        if core_only and not task["core"]:
            continue
        path = project / task["target_image"]
        expected = (round(task["target_size"][0]), round(task["target_size"][1]))
        if used is not None and (task.get("symbol"), task.get("frame")) not in used:
            # No animation paints this frame, so its sprite cannot reach the screen.
            unreferenced += 1
            if not path.is_file():
                warnings.append(f"未引用且缺失 {task['id']}: {path}")
                continue
            with Image.open(path) as image:
                if image.size != expected:
                    warnings.append(f"未引用且尺寸不一致 {task['id']}: {image.size} != {expected}")
            continue
        if not path.is_file():
            errors.append(f"缺失 {task['id']}: {path}")
            continue
        with Image.open(path) as image:
            if image.size != expected:
                errors.append(f"尺寸错误 {task['id']}: {image.size} != {expected}")
            if image.mode != "RGBA":
                errors.append(f"不是 RGBA {task['id']}: {image.mode}")
            if not image.getchannel("A").getbbox():
                errors.append(f"完全透明 {task['id']}")
        checked += 1
    print(f"已检查 {name} 的 {checked} 张被动画引用的部件图")
    if unreferenced:
        print(f"未引用部件 {unreferenced} 张（没有任何动画绘制，未做技术校验）")
    for warning in warnings:
        print(f"警告: {warning}")
    if errors:
        raise ValueError("\n".join(errors))
    print("技术检查通过；仍须在动画预览器中进行视觉验收")
