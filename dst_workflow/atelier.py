from __future__ import annotations

import hashlib
import shutil
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw

from .artguard import allocate_output, is_deprecated
from .deform import apply_native_tps, native_shape_distance
from .extract import write_json
from .hunyuan import generate_image
from .klei import load_json
from .mapping import MAPPED_METHOD, apply_master_mapping
from .production import (
    PART_ROLES, PART_RULES, _free_canvas, _generation_size, _load_project, _remove_edge_background,
    _style, allocate_part_output, compose_character, validate_character,
)
from .render import animations, build_cast_reference, render_frame, render_review


DIRECTIONS = {
    "front": {"animation": "idle_down", "label": "正面", "facing": "down"},
    "side": {"animation": "idle_facing5", "label": "右侧面", "facing": "facing5"},
    "back": {"animation": "idle_up", "label": "背面", "facing": "up"},
}
DIRECTION_RULES = {
    "front": "严格正面，保持原生待机方向，不画成四分之三侧面。",
    "side": "严格右侧面，头部厚度明显窄于正面；只允许单眼和单耳，禁止对称正面、双耳或双眼。鼻子与脸朝右。",
    "back": "严格背面，禁止眼睛、鼻子、嘴和任何正面五官，不画成侧面。",
}
PART_DIRECTIONS = {
    "hair": {0: "front", 1: "side", 2: "back"},
    "headbase": {0: "front", 1: "side", 2: "back", 3: "front", 4: "front"},
    "face": {0: "front", 4: "side"},
    "torso": {0: "front", 3: "side", 6: "back"},
    "torso_pelvis": {0: "front", 3: "side", 6: "back"},
    "arm_upper": {0: "front", 1: "side", 2: "side"},
    "arm_lower": {0: "front", 1: "side"},
    "arm_upper_skin": {0: "front"},
    "hand": {0: "front", 1: "side", 2: "side", 3: "side", 4: "back", 5: "back"},
    "leg": {0: "front", 1: "side", 2: "side", 3: "back"},
    "foot": {0: "front", 1: "side", 2: "side", 3: "back"},
    "SWAP_ICON": {0: "front"},
}


def _seed(name: str, key: str) -> int:
    return 1000 + int.from_bytes(hashlib.sha256(f"{name}:{key}".encode()).digest()[:3], "big") % 1000000


def _white_reference(image: Image.Image, size: tuple[int, int] = (768, 1024)) -> Image.Image:
    box = image.getchannel("A").getbbox()
    content = image.crop(box) if box else image
    content.thumbnail((size[0] - 100, size[1] - 100), Image.Resampling.LANCZOS)
    output = Image.new("RGB", size, "white")
    output.paste(content, ((size[0] - content.width) // 2, (size[1] - content.height) // 2), content)
    return output


def _master_sheet(project: Path) -> Path:
    names = ("front", "side", "back", "left")
    config = load_json(project / "project.json")
    sheet = Image.new("RGB", (640 * 4, 1000), "#eeeae2")
    draw = ImageDraw.Draw(sheet)
    for index, name in enumerate(names):
        relative = (config.get("master_left_view", "masters/left.png") if name == "left"
                    else config.get("master_views", {}).get(name, f"masters/{name}.png"))
        image = Image.open(project / relative).convert("RGB")
        image.thumbnail((600, 920), Image.Resampling.LANCZOS)
        sheet.paste(image, (index * 640 + (640 - image.width) // 2, 60 + (920 - image.height) // 2))
        draw.text((index * 640 + 20, 20), name, fill="#25211f")
    output = project / "turnaround.png"
    sheet.save(output, optimize=True)
    return output


def normalize_masters(root: Path, name: str, body_scale: float | None = None,
                      neck_ratio: float | None = None) -> None:
    project, config, _ = _load_project(root, name)
    scale = body_scale if body_scale is not None else config.get("master_body_scale")
    if scale is None:
        raise ValueError("Set --body-scale or project.master_body_scale first")
    if not 0.2 <= scale <= 1:
        raise ValueError("body_scale must be between 0.2 and 1")
    ratio = neck_ratio if neck_ratio is not None else config.get("master_neck_ratio", 0.56)
    if not 0.3 <= ratio <= 0.8:
        raise ValueError("neck_ratio must be between 0.3 and 0.8")
    config["master_body_scale"] = scale
    config["master_neck_ratio"] = ratio
    for direction in DIRECTIONS:
        output = project / "masters" / f"{direction}.png"
        original = project / "masters" / f"unscaled-{direction}.png"
        if not original.is_file():
            if not output.is_file():
                continue
            Image.open(output).convert("RGBA").save(original, optimize=True)
        image = Image.open(original).convert("RGBA")
        rgb = image.convert("RGB")
        difference = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).convert("L")
        bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
        if not bounds:
            continue
        neck_y = round(bounds[1] + (bounds[3] - bounds[1]) * ratio)
        head = image.crop((0, bounds[1], image.width, neck_y))
        body = image.crop((0, neck_y, image.width, bounds[3]))
        body = body.resize((body.width, max(1, round(body.height * scale))), Image.Resampling.LANCZOS)
        combined_height = head.height + body.height
        result = Image.new("RGBA", image.size, (255, 255, 255, 255))
        y = (image.height - combined_height) // 2
        result.paste(head, (0, y), head)
        result.paste(body, (0, y + head.height), body)
        result.convert("RGB").save(output, optimize=True)
    side = project / "masters" / "side.png"
    if side.is_file():
        Image.open(side).convert("RGBA").transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(
            project / "masters" / "left.png", optimize=True)
    write_json(project / "project.json", config)
    _master_sheet(project)


def _whole_master_split(style: dict[str, Any]) -> bool:
    return style.get("generation_strategy") == "whole_master_split"


def _prepare_master_head(project: Path, config: dict[str, Any], direction: str,
                         style: dict[str, Any], force: bool = False) -> None:
    head_views = config.setdefault("master_head_views", {})
    existing = project / head_views[direction] if direction in head_views else None
    if existing and existing.is_file() and not force and not is_deprecated(existing):
        return
    master_path = project / config["master_views"][direction]
    image = Image.open(master_path).convert("RGB")
    difference = ImageChops.difference(image, Image.new("RGB", image.size, "white")).convert("L")
    bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
    if not bounds:
        raise ValueError(f"Master image has no visible character: {master_path}")
    ratio = float(config.get("master_head_crop_ratio", style.get("master_head_crop_ratio", 0.70)))
    if not 0.4 <= ratio <= 0.85:
        raise ValueError("master_head_crop_ratio must be between 0.4 and 0.85")
    neck_y = round(bounds[1] + (bounds[3] - bounds[1]) * ratio)
    head = image.crop((bounds[0], bounds[1], bounds[2], neck_y))
    requested = project / "masters" / f"head-{direction}.png"
    output = allocate_output(requested)
    head.save(output, optimize=True)
    head_views[direction] = output.relative_to(project).as_posix()
    write_json(project / "project.json", config)


def generate_masters(root: Path, name: str, secret_file: Path, dry_run: bool = False, force: bool = False,
                     views: list[str] | None = None) -> None:
    project, config, _ = _load_project(root, name)
    style = _style(root, name)
    whole_master = _whole_master_split(style)
    if whole_master and config.get("master_body_scale"):
        raise ValueError("whole_master_split does not allow post-generation body compression; regenerate from the original references")
    masters = project / "masters"
    masters.mkdir(exist_ok=True)
    cast = root.parent / "references" / "dst-native-cast.png"
    cast_names = ["wilson", "wendy", "willow", "wathgrithr", "wx78"]
    workspace = Path(__file__).parent.parent
    style_references = [workspace / value for value in style.get("master_references", [])]
    reference_images = style_references or [cast]
    pose_override = style.get("master_pose_reference")
    pose_reference = workspace / pose_override if pose_override else None
    include_turnaround_style = style.get("turnaround_include_style_references", True)
    if not style_references and (force or not cast.is_file()):
        build_cast_reference(root, cast_names, cast)
    base = root / config["base_character"]
    identity = [project / path for path in config.get("master_identity_references", config.get("references", []))]
    config["pipeline"] = "whole_master_split_v1" if whole_master else "master_v2"
    if whole_master:
        config["body_mode"] = "master"
        config["head_mode"] = "master_head"
        config["master_part_mask"] = config.get("master_part_mask", "seeded")
        config["master_head_crop_ratio"] = config.get(
            "master_head_crop_ratio", style.get("master_head_crop_ratio", 0.70))
        config["geometry_review"] = style.get("geometry_review", config.get("geometry_review", {}))
    config["master_views"] = config.get("master_views", {})
    write_json(project / "project.json", config)
    for direction, info in DIRECTIONS.items():
        if views and direction not in views:
            continue
        view_reference_images = [
            workspace / value for value in config.get(
                "master_view_references", style.get("master_view_references", {})).get(direction, [])
        ] or reference_images
        output = masters / f"{direction}.png"
        rig = masters / f"rig-{direction}.png"
        if force or not rig.is_file():
            native = render_frame(base, info["animation"], canvas=(700, 850), scale=1.7)
            _white_reference(native).save(rig, optimize=True)
        config["master_views"][direction] = output.relative_to(project).as_posix()
        write_json(project / "project.json", config)
        if output.is_file() and not force and not is_deprecated(output):
            if whole_master and not dry_run:
                _prepare_master_head(project, config, direction, style)
            continue
        rig_references = [pose_reference or rig] if config.get("master_include_rig", True) else []
        structure_prompt = (
            style.get("native_rig_prompt", "第一张参考图是原生游戏角色的实际合成结果：严格沿用它的头身比、短躯干、短腿、关节落点、手臂姿势和整体构图；")
            if rig_references else
            "最后一张参考图是当前角色的原创结构人台，只提供最终比例、四肢粗细、站姿、关节落点与握拳方向，不复制其简化五官、身份或色块。"
        )
        if not rig_references:
            style = dict(style)
            style["proportion_prompt"] = style.get("proportion_prompt", "").replace(
                "最后一张原生同朝向合成图提供关节落点和握拳姿势，", "")
        if direction == "front":
            references = ([*view_reference_images, *identity, *rig_references] if whole_master
                          else [pose_reference or rig, *view_reference_images, *identity])
            instruction = (
                f"绘制一名完整站立的游戏角色{info['label']}母版，不是概念立绘，不是三视图。"
                + structure_prompt
                + style.get("master_reference_prompt", "第二张图展示多名原生角色，只学习共同的画面比例、线条、眼睛与上色范式，不复制任何角色身份。")
                + style.get("proportion_prompt", "头部（包含头发）约占整体高度65%至75%，躯干短，四肢细短，手脚小；严禁六头身、七头身、动漫美少女比例、长腿、正常人体比例。")
                + style.get("identity_prompt", "")
            )
        elif whole_master and style.get("master_independent_views", True):
            references = [*view_reference_images, *identity, *rig_references]
            instruction = (
                f"直接依据原生同朝向骨架、风格参考和原始身份资料，绘制完整站立的游戏角色{info['label']}母版。"
                "这是一次独立的新生成，不是修改任何已有角色母版；发型、服装结构、配色和画风必须服从原始身份资料。"
                + structure_prompt
                + style.get("master_reference_prompt", "")
                + style.get("proportion_prompt", "")
                + style.get("identity_prompt", "")
                + DIRECTION_RULES[direction]
            )
        else:
            front = project / config["master_views"]["front"]
            turnaround_references = view_reference_images if include_turnaround_style else []
            references = [front, rig, *turnaround_references]
            instruction = (
                f"把第一张参考中的同一个角色精确转成{info['label']}完整游戏母版。"
                "不得重新设计角色：发型、服装结构、配色、头身比、线条粗细和细节必须与第一张图一致。"
            )
            if style_references and include_turnaround_style:
                instruction += (
                    "第二张图只提供该朝向的原生站姿和关节位置，不要求复制其头部大小；后续图只统一二次元 Q 版风格。"
                    + style.get("proportion_prompt", "")
                )
            elif style_references:
                instruction += (
                    "第二张图只提供该朝向的原生站姿和关节位置，不复制其身份、头部大小、五官、线条或上色。"
                    + style.get("proportion_prompt", "")
                )
            else:
                instruction += "第二张图是该朝向的原生骨架与比例依据，第三张图只用于统一原生游戏风格。"
            if direction == "side":
                instruction += "身体严格朝向画面右侧，只画一个侧面，不画正面、四分之三侧面或背面。"
            else:
                instruction += "严格背对观者，不画脸，不把背面画成正面或侧面；背面服装与头发结构必须合理延续正面。"
        prompt = (
            f"{style['master_prompt']}\n{config.get('master_prompt_extra', '')}\n{instruction}\n"
            f"角色身份与设计（同人项目必须保留指定原作身份）：{config['concept'] or '以用户身份参考图为准'}\n"
            f"禁止：{style['negative_prompt']}"
        )
        seed = _seed(name, f"master:{direction}") + int(config.get("master_seed_offset", 0))
        output = generate_image(prompt, references, output, secret_file, config.get("master_size", style["master_size"]),
                                seed=seed, character=name, session=f"{name}-{style['id']}-master", dry_run=dry_run)
        config["master_views"][direction] = output.relative_to(project).as_posix()
        write_json(project / "project.json", config)
        if whole_master and not dry_run:
            _prepare_master_head(project, config, direction, style, force=force)
    left = masters / "left.png"
    if force or not left.is_file():
        source = project / config["master_views"]["side"] if "side" in config["master_views"] else masters / "side.png"
        if source.is_file():
            if whole_master:
                left = allocate_output(left)
            Image.open(source).convert("RGBA").transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(left, optimize=True)
            config["master_left_view"] = left.relative_to(project).as_posix()
            write_json(project / "project.json", config)
    required = [project / config["master_views"][direction] for direction in DIRECTIONS
                if direction in config["master_views"]]
    if not dry_run and len(required) == len(DIRECTIONS) and all(path.is_file() for path in required) and left.is_file():
        config["turnaround"] = "turnaround.png"
        write_json(project / "project.json", config)
        if config.get("master_body_scale"):
            normalize_masters(root, name)
        else:
            _master_sheet(project)


def _part_direction(task: dict[str, Any]) -> str:
    overrides = PART_DIRECTIONS.get(task["symbol"], {})
    return overrides.get(task["frame"], "front")


MASTER_REGIONS = {
    "hair": (0.0, 0.70), "headbase": (0.08, 0.80), "face": (0.25, 0.80),
    "torso": (0.58, 0.89), "torso_pelvis": (0.68, 0.93),
    "arm_upper": (0.55, 0.91), "arm_upper_skin": (0.55, 0.91), "arm_lower": (0.58, 0.93),
    "hand": (0.65, 0.95), "leg": (0.77, 1.0), "foot": (0.84, 1.0),
}


def _master_region(master_path: Path, task: dict[str, Any], direction: str) -> Path:
    output = master_path.parent / "regions" / f"{direction}-{task['symbol']}.png"
    if not master_path.is_file():
        return output
    image = Image.open(master_path).convert("RGB")
    difference = ImageChops.difference(image, Image.new("RGB", image.size, "white")).convert("L")
    bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox() or (0, 0, image.width, image.height)
    top_ratio, bottom_ratio = MASTER_REGIONS.get(task["symbol"], (0.0, 1.0))
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    left, right = bounds[0], bounds[2]
    if task["symbol"] == "torso" and direction != "side":
        left, right = round(left + width * 0.18), round(right - width * 0.18)
    crop = image.crop((left, round(bounds[1] + height * top_ratio),
                       right, round(bounds[1] + height * bottom_ratio)))
    output = master_path.parent / "regions" / f"{direction}-{task['symbol']}.png"
    output.parent.mkdir(exist_ok=True)
    crop.save(output, optimize=True)
    return output


def _apply_fitted(project: Path, task: dict[str, Any], image_path: Path, threshold: int,
                  method: str, config: dict[str, Any], use_base_alpha: bool = False,
                  free_canvas: bool = False) -> Path:
    source = _remove_edge_background(Image.open(image_path), threshold)
    box = source.getchannel("A").getbbox()
    if not box:
        raise ValueError(f"No visible foreground in {image_path}")
    content = source.crop(box)
    if free_canvas:
        result = _free_canvas(project, task, content)
        width, height = result.size
    else:
        width, height = (round(value) for value in task["target_size"])
        target_box = task["content_box"] or [0, 0, width, height]
        box_width = max(1, target_box[2] - target_box[0])
        box_height = max(1, target_box[3] - target_box[1])
        adjustments = config.get("alignment", {}).get(task["id"], {})
        factor = float(adjustments.get("scale", 1))
        if method == "derived" or adjustments.get("stretch"):
            resized = content.resize((box_width, box_height), Image.Resampling.LANCZOS)
            x, y = target_box[0], target_box[1]
        else:
            factor *= min(box_width / content.width, box_height / content.height)
            resized = content.resize((max(1, round(content.width * factor)), max(1, round(content.height * factor))),
                                     Image.Resampling.LANCZOS)
            x = round(target_box[0] + (box_width - resized.width) / 2 + adjustments.get("dx", 0))
            y = round(target_box[1] + (box_height - resized.height) / 2 + adjustments.get("dy", 0))
        result = Image.new("RGBA", (width, height))
        result.paste(resized, (x, y), resized)
        if use_base_alpha:
            base = Image.open(project / task["source_image"]).convert("RGBA")
            result.putalpha(base.getchannel("A"))
    destination = allocate_part_output(project, task)
    destination.parent.mkdir(parents=True, exist_ok=True)
    result.save(destination, optimize=True)
    task["status"] = "applied"
    task["applied_from"] = str(image_path)
    task["output_size"] = [width, height]
    task["production_method"] = method
    return destination


def generate_layers(root: Path, name: str, secret_file: Path, part_ids: list[str] | None = None,
                    all_parts: bool = False, dry_run: bool = False, force: bool = False) -> None:
    project, config, tasks = _load_project(root, name)
    style = _style(root, name)
    if _whole_master_split(style):
        raise ValueError("whole_master_split never redraws parts with AI; use map-master for deterministic splitting")
    selected = []
    for task in tasks["parts"]:
        if task.get("optional_overlay"):
            continue
        if part_ids and task["id"] not in part_ids:
            continue
        if not part_ids and not all_parts:
            if not task["core"] or task["symbol"] in ("headbase_hat", "hair_hat"):
                continue
            if task["symbol"] in ("face", "torso_pelvis") and task["frame"] != 0:
                continue
            if task["symbol"] == "SWAP_ICON":
                continue
        elif not part_ids and all_parts:
            if task["symbol"] in ("headbase_hat", "hair_hat", "cheeks"):
                continue
        selected.append(task)
    cast = root.parent / "references" / "dst-native-cast.png"
    for task in selected:
        if task.get("production_method") in ("master_layer", "expression", "manual") and not force:
            continue
        direction = _part_direction(task)
        master_path = project / config["master_views"][direction]
        rig_path = project / "masters" / f"rig-{direction}.png"
        raw = project / "layers_raw" / f"{task['symbol']}-{task['frame']:04d}.png"
        hint = config.get("part_hints", {}).get(task["id"], "")
        if task["symbol"] == "SWAP_ICON":
            prompt = (
                f"{style['master_prompt']}\n"
                + style.get("icon_prompt", "根据第一张完整角色母版绘制该角色的原生风格头像徽记。只画头部和少量肩部，正面，粗墨线、清晰剪影、有限配色。")
                + "纯白背景，无文字、边框或额外人物。"
                + f"角色设计：{config['concept']}"
            )
            references = [master_path, cast]
            size = "1024x1024"
        else:
            region = _master_region(master_path, task, direction)
            prompt = (
                f"{style['layer_prompt']}\n"
                f"第一张图是角色{direction}方向母版中目标区域的裁剪，是身份、比例、线宽和颜色的唯一依据；"
                "它只是定位区域，不能把区域内所有内容都画出来。第二张原生透明部件只决定图层职责、视角、占空比和连接锚点。"
                f"全图只许重建这一个图层：{task['role']}（{task['symbol']}，帧 {task['frame']}）。{PART_RULES.get(task['symbol'], '')}\n"
                "第一张图与第二张图的颜色、服装或发型冲突时，永远服从第一张图；严禁复制 Wilson 的蓝条纹、礼服、发型或五官。"
                "不得改成其他方向，不得加入完整头部、头发或完整角色。仅补全该层被遮挡的少量边缘。"
                f"{DIRECTION_RULES[direction]}\n{hint}\n禁止：{style['negative_prompt']}"
            )
            references = [region, project / task["source_image"]]
            size = _generation_size(task, style["part_long_side"])
        raw = generate_image(prompt, references, raw, secret_file, size, seed=_seed(name, f"layer:{task['id']}"),
                             character=name, session=f"{name}-layers-regions-v3", dry_run=dry_run)
        if not dry_run:
            _apply_fitted(project, task, raw, style["background_threshold"], "master_layer", config)
            write_json(project / "parts.json", tasks)
    if not dry_run:
        compose_character(root, name)


def refit_layers(root: Path, name: str, part_ids: list[str]) -> None:
    project, config, tasks = _load_project(root, name)
    style = _style(root, name)
    selected = [task for task in tasks["parts"] if task["id"] in part_ids]
    found = {task["id"] for task in selected}
    if found != set(part_ids):
        raise KeyError(f"Unknown parts: {', '.join(set(part_ids) - found)}")
    for task in selected:
        filename = f"{task['symbol']}-{task['frame']:04d}.png"
        edited = project / "layers_edited" / filename
        raw = edited if edited.is_file() else project / "layers_raw" / filename
        if not raw.is_file():
            raise FileNotFoundError(f"No generated layer to refit: {raw}")
        method = "manual" if edited.is_file() else "master_layer"
        _apply_fitted(project, task, raw, style["background_threshold"], method, config)
    write_json(project / "parts.json", tasks)
    compose_character(root, name)


DEFAULT_EXPRESSIONS = {
    4: "同一角色转为严格右侧面的中性五官，只画一个眼睛、朝右的长鼻和侧面嘴形",
    2: "闭眼 blink，只改变眼睑，鼻子与嘴保持中性",
    5: "侧面闭眼 blink，保持侧面鼻形和嘴的位置",
    11: "温和闭眼，轻微放松，不改变脸型",
    15: "微笑 happy，只调整眉眼和嘴",
    16: "悲伤 sad，眉毛内侧抬起，嘴角向下",
    17: "担忧 worried，眼神和嘴轻微紧张",
    21: "愤怒 angry，皱眉咬牙，不扩大眼睛",
    23: "大喊 yell，嘴张开，眼睛保持同一角色设计",
    26: "痛苦咬牙 hurt，保持原始五官位置",
    29: "眨眼 wink，只闭合一侧眼睛",
}


def generate_expressions(root: Path, name: str, secret_file: Path, dry_run: bool = False, force: bool = False,
                         frames: list[int] | None = None) -> None:
    project, config, tasks = _load_project(root, name)
    style = _style(root, name)
    usage = _facing_usage(project)
    by_id = {task["id"]: task for task in tasks["parts"]}
    expressions = config.get("expression_frames", DEFAULT_EXPRESSIONS)
    for frame, description in expressions.items():
        frame = int(frame)
        if frames and frame not in frames:
            continue
        part_id = f"face/{frame}"
        if part_id not in by_id:
            continue
        task = by_id[part_id]
        if task.get("production_method") in ("expression", "manual") and not force:
            continue
        target_usage = usage.get(part_id, Counter())
        direction = "side" if target_usage["facing5"] > target_usage["down"] else "front"
        source_id = "face/4" if direction == "side" and frame != 4 else "face/0"
        neutral_raw = project / "layers_raw" / f"{source_id.replace('/', '-')}.png"
        neutral = neutral_raw if neutral_raw.is_file() else project / by_id[source_id]["target_image"]
        raw = project / "expressions_raw" / f"face-{frame:04d}.png"
        prompt = (
            f"{style['layer_prompt']}\n局部差分编辑，不是新角色设计。"
            "第一张图是同一角色的中性五官基准，必须保留眼睛形状、瞳孔风格、鼻子位置、线宽和配色；"
            "第二张原生部件只说明当前表情、方向和占空比。输出只能包含五官线条与眼影。"
            f"仅把中性表情改为：{description}。{DIRECTION_RULES[direction]}"
            + style.get("expression_prompt", "")
            + "绝对禁止皮肤色块、头部外轮廓、头底、头发、耳朵、脖子或完整头部；出现其中任何一项都是失败结果。"
            f"禁止：{style['negative_prompt']}"
        )
        generate_image(prompt, [neutral, project / task["source_image"]], raw, secret_file,
                       _generation_size(task, style["part_long_side"]), seed=_seed(name, f"expression:{frame}"),
                       character=name, session=f"{name}-expressions-local-v3", dry_run=dry_run)
        if not dry_run:
            _apply_fitted(project, task, raw, style["background_threshold"], "expression", config)
            task["derived_from"] = source_id
            write_json(project / "parts.json", tasks)
    if not dry_run:
        compose_character(root, name)


def _facing_usage(project: Path) -> dict[str, Counter]:
    usage: dict[str, Counter] = {}
    backup = project / "masters" / "animation-sources"
    if backup.is_dir():
        animation_values = [animation for path in backup.glob("*.json")
                            for animation in load_json(path)["animations"]]
    else:
        animation_values = list(animations(project).values())
    for animation in animation_values:
        full_name = animation["full_name"]
        facing = "down" if full_name.endswith("down") else "up" if full_name.endswith("up") else "facing5" if full_name.endswith("facing5") else "other"
        for frame in animation["frames"]:
            for element in frame["elements"]:
                usage.setdefault(f"{element['symbol']}/{element['frame']}", Counter())[facing] += 1
    return usage


def _recolor_native_head(project: Path, task: dict[str, Any], reference: Path,
                         template_project: Path | None = None) -> None:
    generated = _remove_edge_background(Image.open(reference), 32)
    skin = [(r, g, b) for r, g, b, a in generated.getdata()
            if a > 100 and r > 170 and g > 160 and b > 140]
    color = tuple(sum(pixel[channel] for pixel in skin) // len(skin) for channel in range(3)) if skin else (232, 226, 207)
    geometry = (template_project or project) / task["source_image"]
    base = Image.open(geometry).convert("RGBA")
    pixels = []
    for r, g, b, a in base.getdata():
        if a and min(r, g, b) > 180:
            shade = (r + g + b) / (3 * 255)
            pixels.append((*(round(channel * shade) for channel in color), a))
        else:
            pixels.append((r, g, b, a))
    base.putdata(pixels)
    if template_project and template_project != project:
        content = base.crop(base.getchannel("A").getbbox())
        width, height = (round(value) for value in task["target_size"])
        target_box = task["content_box"] or [0, 0, width, height]
        box_width, box_height = target_box[2] - target_box[0], target_box[3] - target_box[1]
        factor = min(box_width / content.width, box_height / content.height)
        content = content.resize((max(1, round(content.width * factor)), max(1, round(content.height * factor))),
                                 Image.Resampling.LANCZOS)
        result = Image.new("RGBA", (width, height))
        result.paste(content, (round(target_box[0] + (box_width - content.width) / 2),
                               round(target_box[1] + (box_height - content.height) / 2)), content)
    else:
        result = base
    destination = allocate_part_output(project, task)
    result.save(destination, optimize=True)
    task["status"] = "applied"
    task["production_method"] = "native_recolor"
    task["applied_from"] = str(geometry)
    task["color_source"] = str(reference)
    task["output_size"] = list(result.size)


def _sync_hairfront(project: Path, tasks: dict[str, Any]) -> None:
    build = load_json(project / "build.json")
    hair = build["symbols"].get("hair")
    if not hair:
        return
    source_tasks = {task["id"]: task for task in tasks["parts"]}
    overlay_tasks = {task["id"]: task for task in tasks["parts"] if task.get("optional_overlay")}
    frames = []
    for frame in hair["frames"]:
        number = frame["frame"]
        source_id = f"hair/{number}"
        target_id = f"hairfront/{number}"
        source_task = source_tasks[source_id]
        cloned = deepcopy(frame)
        relative = Path("sprites") / "hairfront" / f"{number:04d}.png"
        cloned["image"] = relative.as_posix()
        frames.append(cloned)
        destination = project / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        existing = overlay_tasks.get(target_id)
        if not existing or existing.get("production_method") != "manual":
            shutil.copy2(project / source_task["target_image"], destination)
            task = {
                "id": target_id, "symbol": "hairfront", "frame": number,
                "role": "原生前景刘海覆盖层", "source_image": source_task["source_image"],
                "target_image": relative.as_posix(), "target_size": source_task["target_size"],
                "content_box": source_task["content_box"], "core": False,
                "status": "applied", "production_method": "overlay",
                "derived_from": source_id, "applied_from": source_task["target_image"],
                "output_size": source_task["output_size"], "optional_overlay": True,
            }
            if existing:
                existing.update(task)
            else:
                tasks["parts"].append(task)
                overlay_tasks[target_id] = task
    build["symbols"]["hairfront"] = {"hash": -1001, "frames": frames}
    write_json(project / "build.json", build)


BODY_MASTER_REGIONS = {
    "front": {
        "torso": (410, 945, 615, 1095), "torso_pelvis": (415, 1065, 610, 1145),
        "arm_upper": (345, 965, 440, 1085), "arm_lower": (325, 1025, 410, 1125),
        "hand": (325, 1085, 415, 1160), "leg": (415, 1100, 515, 1235), "foot": (400, 1195, 515, 1260),
    },
    "side": {
        "torso": (390, 945, 610, 1095), "torso_pelvis": (390, 1065, 590, 1150),
        "arm_upper": (400, 965, 505, 1085), "arm_lower": (390, 1025, 505, 1125),
        "hand": (390, 1085, 510, 1160), "leg": (410, 1100, 555, 1235), "foot": (395, 1195, 585, 1260),
    },
    "back": {
        "torso": (400, 945, 620, 1095), "torso_pelvis": (405, 1065, 615, 1145),
        "arm_upper": (340, 965, 440, 1085), "arm_lower": (320, 1025, 410, 1125),
        "hand": (315, 1085, 415, 1160), "leg": (410, 1100, 515, 1235), "foot": (395, 1195, 515, 1260),
    },
}
BODY_MASTER_PARTS = {
    "torso": {0: "front", 3: "side", 6: "back"},
    "torso_pelvis": {0: "front", 3: "side", 6: "back"},
    "arm_upper": {0: "front", 1: "side", 2: "side"},
    "arm_lower": {0: "front", 1: "side"},
    "hand": {0: "front", 1: "side", 2: "side", 3: "side", 4: "back", 5: "back"},
    "leg": {0: "front", 1: "side", 2: "side", 3: "back"},
    "foot": {0: "front", 1: "side", 2: "side", 3: "back"},
}


def _apply_master_body(project: Path, config: dict[str, Any], tasks: dict[str, Any]) -> None:
    by_id = {task["id"]: task for task in tasks["parts"]}
    for symbol, directions in BODY_MASTER_PARTS.items():
        for frame, direction in directions.items():
            task = by_id[f"{symbol}/{frame}"]
            if task.get("production_method") == MAPPED_METHOD:
                continue
            source = Image.open(project / config["master_views"][direction]).convert("RGB")
            crop = source.crop(BODY_MASTER_REGIONS[direction][symbol])
            raw = project / "masters" / "body" / f"{direction}-{symbol}.png"
            raw.parent.mkdir(parents=True, exist_ok=True)
            crop.save(raw, optimize=True)
            _apply_fitted(project, task, raw, 8, "master_body", config)
    if "arm_upper_skin/0" in by_id:
        task = by_id["arm_upper_skin/0"]
        if task.get("production_method") == MAPPED_METHOD:
            return
        width, height = (round(value) for value in task["target_size"])
        result = Image.new("RGBA", (width, height))
        result.putpixel((width // 2, height // 2), (0, 0, 0, 1))
        result.save(project / task["target_image"], optimize=True)
        task["status"] = "applied"
        task["production_method"] = "suppressed_master_body"
        task["output_size"] = [width, height]


def _apply_master_heads(project: Path, config: dict[str, Any], tasks: dict[str, Any]) -> None:
    build = load_json(project / "build.json")
    geometry_file = project / "masters" / "head-geometry.json"
    if geometry_file.is_file():
        geometry = load_json(geometry_file)
    else:
        geometry = {}
        available_animations = animations(project)
        for direction, info in DIRECTIONS.items():
            number = {"front": 0, "side": 1, "back": 2}[direction]
            head_frame = build["symbols"]["headbase"]["frames"][number]
            hair_frame = build["symbols"]["hair"]["frames"][number]
            frame = available_animations[info["animation"]]["frames"][0]
            head_element = next(element for element in frame["elements"] if element["symbol"] == "headbase")
            hair_element = next(element for element in frame["elements"] if element["symbol"] == "hair")

            def vertical(sprite_frame: dict[str, Any], element: dict[str, Any]) -> tuple[float, float, float]:
                x, y, width, height = sprite_frame["bbox"]
                _, b, _, d, tx, ty = element["matrix"]
                center = ty + b * x + d * y
                extent = abs(b) * width / 2 + abs(d) * height / 2
                return center - extent, center + extent, ty

            hair_top, _, _ = vertical(hair_frame, hair_element)
            _, head_bottom, head_ty = vertical(head_frame, head_element)
            height = max(1, round(head_bottom - hair_top))
            master = Image.open(project / config["master_views"][direction]).convert("RGB")
            difference = ImageChops.difference(master, Image.new("RGB", master.size, "white")).convert("L")
            bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
            neck_ratio = config.get("master_neck_ratio", 0.56)
            body_scale = config.get("master_body_scale", 1)
            normalized_neck_ratio = neck_ratio / (neck_ratio + (1 - neck_ratio) * body_scale)
            neck_y = round(bounds[1] + (bounds[3] - bounds[1]) * normalized_neck_ratio)
            crop = master.crop((bounds[0], bounds[1], bounds[2], neck_y))
            crop.save(project / "masters" / f"head-{direction}.png", optimize=True)
            content = _remove_edge_background(crop, 8)
            content = content.crop(content.getchannel("A").getbbox())
            width = max(1, round(content.width * height / content.height))
            x, y, _, _ = head_frame["bbox"]
            _, b, _, d, _, _ = head_element["matrix"]
            desired_center = (hair_top + head_bottom) / 2
            new_y = (desired_center - head_ty - b * x) / d
            geometry[direction] = {"bbox": [x, new_y, width, height], "target_size": [width, height]}
        write_json(geometry_file, geometry)
    by_id = {task["id"]: task for task in tasks["parts"]}
    for direction, number in (("front", 0), ("side", 1), ("back", 2)):
        item = geometry[direction]
        content = _remove_edge_background(Image.open(project / "masters" / f"head-{direction}.png"), 8)
        content = content.crop(content.getchannel("A").getbbox())
        content = content.resize(tuple(item["target_size"]), Image.Resampling.LANCZOS)
        for symbol, frame in (("headbase", number), ("headbase_hat", number)):
            task = by_id[f"{symbol}/{frame}"]
            if task.get("production_method") == MAPPED_METHOD:
                continue
            task["target_size"] = item["target_size"]
            task["content_box"] = [0, 0, *item["target_size"]]
            task["status"] = "applied"
            task["production_method"] = "master_head"
            task["applied_from"] = f"masters/head-{direction}.png"
            task["output_size"] = item["target_size"]
            destination = allocate_part_output(project, task)
            content.save(destination, optimize=True)
            build["symbols"][symbol]["frames"][frame]["bbox"] = item["bbox"]
    for frame in (3, 4):
        task = by_id[f"headbase/{frame}"]
        source = by_id["headbase/0"]
        if source.get("production_method") == MAPPED_METHOD:
            continue
        shutil.copy2(project / source["target_image"], project / task["target_image"])
        task.update({"target_size": source["target_size"], "content_box": source["content_box"],
                     "status": "applied", "production_method": "master_head",
                     "output_size": source["target_size"], "applied_from": source["applied_from"]})
        build["symbols"]["headbase"]["frames"][frame]["bbox"] = build["symbols"]["headbase"]["frames"][0]["bbox"]
    for task in tasks["parts"]:
        if task["symbol"] not in ("hair", "hair_hat", "hairfront", "face", "cheeks"):
            continue
        width, height = (round(value) for value in task["target_size"])
        result = Image.new("RGBA", (width, height))
        result.putpixel((width // 2, height // 2), (0, 0, 0, 1))
        result.save(project / task["target_image"], optimize=True)
        task["status"] = "applied"
        task["production_method"] = "suppressed_master_head"
        task["output_size"] = [width, height]
    write_json(project / "build.json", build)
    _sync_head_expressions(project, config, tasks)


def _head_expression_direction(usage: dict[str, Counter], frame: int) -> str:
    counts = usage.get(f"face/{frame}", Counter())
    return "side" if counts["facing5"] > counts["down"] else "front"


def _whole_head_image(path: Path, size: list[int]) -> Image.Image:
    image = _remove_edge_background(Image.open(path), 8)
    bounds = image.getchannel("A").getbbox()
    if not bounds:
        raise ValueError(f"Empty whole-head image: {path}")
    content = image.crop(bounds)
    factor = min(size[0] / content.width, size[1] / content.height)
    content = content.resize((max(1, round(content.width * factor)), max(1, round(content.height * factor))),
                             Image.Resampling.LANCZOS)
    output = Image.new("RGBA", tuple(size))
    output.paste(content, ((size[0] - content.width) // 2, (size[1] - content.height) // 2), content)
    return output


def _sync_head_expressions(project: Path, config: dict[str, Any], tasks: dict[str, Any]) -> None:
    backup = project / "masters" / "animation-sources"
    backup.mkdir(parents=True, exist_ok=True)
    for source in (project / "animations").glob("*.json"):
        target = backup / source.name
        if not target.is_file():
            shutil.copy2(source, target)
    build = load_json(project / "build.json")
    geometry = load_json(project / "masters" / "head-geometry.json")
    usage = _facing_usage(project)
    existing = {task["id"]: task for task in tasks["parts"]}
    frames = []
    for number in range(33):
        direction = _head_expression_direction(usage, number)
        base_number = 1 if direction == "side" else 0
        size = geometry[direction]["target_size"]
        generated = project / "heads_raw" / f"{direction}-face-{number:04d}.png"
        source = generated if generated.is_file() else project / "masters" / f"head-{direction}.png"
        relative = Path("sprites") / "head_expression" / f"{number:04d}.png"
        destination = project / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        _whole_head_image(source, size).save(destination, optimize=True)
        frame = deepcopy(build["symbols"]["headbase"]["frames"][base_number])
        frame["frame"] = number
        frame["image"] = relative.as_posix()
        frames.append(frame)
        part_id = f"head_expression/{number}"
        task = existing.get(part_id)
        if not task:
            task = {"id": part_id, "symbol": "head_expression", "frame": number, "core": False}
            tasks["parts"].append(task)
            existing[part_id] = task
        task.update({
            "role": "母版整头表情差分", "source_image": str(source.relative_to(project)),
            "target_image": relative.as_posix(), "target_size": size,
            "content_box": [0, 0, *size], "status": "applied",
            "production_method": "head_expression" if generated.is_file() else "master_head",
            "applied_from": str(source), "output_size": size, "optional_overlay": True,
        })
    build["symbols"]["head_expression"] = {"hash": -1002, "frames": frames}
    write_json(project / "build.json", build)
    for source in backup.glob("*.json"):
        data = load_json(source)
        for animation in data["animations"]:
            for frame in animation["frames"]:
                head = next((element for element in frame["elements"] if element["symbol"] == "headbase"), None)
                if not head:
                    continue
                for element in frame["elements"]:
                    if element["symbol"] == "face":
                        element["symbol"] = "head_expression"
                        element["symbol_hash"] = -1002
                        element["matrix"] = list(head["matrix"])
        write_json(project / "animations" / source.name, data)
    write_json(project / "parts.json", tasks)


def generate_master_head_expressions(root: Path, name: str, secret_file: Path,
                                     frames: list[int] | None = None, dry_run: bool = False,
                                     force: bool = False) -> None:
    project, config, tasks = _load_project(root, name)
    if config.get("head_mode") != "master_head":
        raise ValueError("generate-head-expressions requires head_mode=master_head")
    style = _style(root, name)
    usage = _facing_usage(project)
    expressions = config.get("expression_frames", DEFAULT_EXPRESSIONS)
    for number, description in expressions.items():
        number = int(number)
        if number == 4 or (frames and number not in frames):
            continue
        direction = _head_expression_direction(usage, number)
        neutral = project / config.get("master_head_views", {}).get(direction, f"masters/head-{direction}.png")
        expression = project / "expressions_raw" / f"face-{number:04d}.png"
        if not expression.is_file():
            continue
        output = project / "heads_raw" / f"{direction}-face-{number:04d}.png"
        if output.is_file() and not force:
            continue
        prompt = (
            f"{style['master_prompt']}\n整头局部差分编辑。第一张是同一角色的完整头部母版，第二张只提供新表情。"
            "必须保持第一张的头形、头部大小、发型、刘海、接口饰件、肤色、线宽、配色、居中位置和构图完全不变，"
            "只根据第二张替换眼睛、眉毛、鼻子和嘴的表情。不得重新设计头部，不得改变画风，不得添加身体、脖子、衣服或其他部件。"
            f"新表情：{description}。" + style.get("expression_prompt", "")
            + "输出一个完整头部，纯白背景，无文字、无边框。"
        )
        generate_image(prompt, [neutral, expression], output, secret_file, "1024x1024",
                       seed=_seed(name, f"whole-head-expression:{number}"),
                       character=name, session=f"{name}-whole-head-expressions-v1", dry_run=dry_run)
    if not dry_run:
        _sync_head_expressions(project, config, tasks)
        compose_character(root, name)


def derive_layers(root: Path, name: str, force: bool = False) -> None:
    project, config, tasks = _load_project(root, name)
    usage = _facing_usage(project)
    generated_head = config.get("head_mode", "generated") == "generated"
    available = {
        task["id"] for task in tasks["parts"]
        if task.get("production_method") in (
            "master_layer", "master_body", "expression", "manual", MAPPED_METHOD,
        )
        and (task["symbol"] != "torso_pelvis" or task["frame"] == 0 or task["production_method"] == "manual")
        and (task["symbol"] != "headbase" or not generated_head or task["frame"] <= 2
             or task["production_method"] == "manual")
        and (not config.get("assembled_part_sources") or task["id"] in config["assembled_part_sources"])
    }
    by_id = {task["id"]: task for task in tasks["parts"]}
    raw_head = project / "layers_raw" / "headbase-0000.png"
    head_color_source = project / by_id["headbase/0"]["target_image"]
    if by_id["headbase/0"].get("production_method") != "manual" and raw_head.is_file():
        head_color_source = raw_head
    master_body = config.get("body_mode", "master") == "master"
    whole_master = config.get("pipeline") == "whole_master_split_v1"
    if master_body and not whole_master:
        _apply_master_body(project, config, tasks)
    for task in tasks["parts"]:
        part_id = task["id"]
        if task.get("optional_overlay") or part_id in available:
            continue
        # map-master already filled these canvases from the master; re-deriving
        # them would throw the mapping away.
        if task.get("production_method") == MAPPED_METHOD:
            continue
        symbol, frame = task["symbol"], task["frame"]
        if master_body and symbol == "arm_upper_skin":
            continue
        if symbol in ("headbase", "headbase_hat") and not generated_head:
            _recolor_native_head(project, task, head_color_source)
            continue
        source_id = None
        use_base_alpha = (not (generated_head and symbol in ("headbase", "headbase_hat"))
                          and not (master_body and symbol in BODY_MASTER_PARTS))
        if symbol in ("headbase_hat", "hair_hat"):
            source_symbol = "headbase" if symbol == "headbase_hat" else "hair"
            candidates = [key for key in available if key.startswith(source_symbol + "/")]
            source_id = min(candidates, key=lambda key: abs(int(key.split("/")[1]) - frame)) if candidates else None
        elif symbol == "cheeks":
            source_id = None
        else:
            candidates = [key for key in available if key.startswith(symbol + "/") and key != part_id]
            visible_candidates = []
            for key in candidates:
                source_path = project / by_id[key]["target_image"]
                if not source_path.is_file():
                    continue
                with Image.open(source_path) as source_image:
                    visible_pixels = sum(source_image.getchannel("A").histogram()[9:])
                    if visible_pixels >= 16:
                        visible_candidates.append(key)
            candidates = visible_candidates
            if candidates:
                target_usage = usage.get(part_id, Counter())
                source_id = max(candidates, key=lambda key: (
                    sum(target_usage[direction] * usage.get(key, Counter())[direction] for direction in ("down", "up", "facing5")),
                    -abs(int(key.split("/")[1]) - frame),
                ))
        if source_id:
            source_task = by_id[source_id]
            source_info = config.get("assembled_part_sources", {}).get(source_id, {})
            if config.get("motion_derive_method") == "tps" and symbol in BODY_MASTER_PARTS:
                source_id = min(candidates, key=lambda key: native_shape_distance(project, by_id[key], task))
                source_task = by_id[source_id]
                source_info = config.get("assembled_part_sources", {}).get(source_id, {})
                source_path = project / source_info.get("image", source_task["target_image"])
                apply_native_tps(project, task, source_task, source_path,
                                 bool(source_info.get("mirror")))
            else:
                source_path = project / source_task["target_image"]
                _apply_fitted(project, task, source_path, 0, "derived", config, use_base_alpha,
                              source_task.get("geometry_mode") == "free_canvas")
                task["derived_from"] = source_id
                task["production_method"] = "derived"
        else:
            width, height = (round(value) for value in task["target_size"])
            result = Image.new("RGBA", (width, height))
            result.putpixel((width // 2, height // 2), (0, 0, 0, 1))
            destination = allocate_part_output(project, task)
            destination.parent.mkdir(parents=True, exist_ok=True)
            result.save(destination, optimize=True)
            task["status"] = "applied"
            task["production_method"] = "suppressed"
            task["output_size"] = [width, height]
    _sync_hairfront(project, tasks)
    if config.get("head_mode") == "master_head" and not whole_master:
        _apply_master_heads(project, config, tasks)
    write_json(project / "parts.json", tasks)
    compose_character(root, name)


def _map_swap_icon(project: Path, config: dict[str, Any], tasks: dict[str, Any],
                   style: dict[str, Any]) -> None:
    task = next((item for item in tasks["parts"] if item["id"] == "SWAP_ICON/0"), None)
    head_value = config.get("master_head_views", {}).get("front")
    if task is None or not head_value:
        return
    _apply_fitted(project, task, project / head_value, style["background_threshold"],
                  MAPPED_METHOD, config)
    task["source_master"] = head_value
    task["geometry_mode"] = "master_head_uniform"
    task["per_part_rescale"] = False
    write_json(project / "parts.json", tasks)


def _produce_whole_master(root: Path, name: str) -> Path:
    from .audit import audit_geometry, audit_master

    project, config, tasks = _load_project(root, name)
    if not config.get("master_visual_approved"):
        raise ValueError("Visually approve all master views first, then set project.master_visual_approved=true before batch splitting")
    style = _style(root, name)
    rig = root / config["base_character"]
    threshold = style["background_threshold"]
    apply_master_mapping(project, rig, background_threshold=threshold)
    derive_layers(root, name)
    apply_master_mapping(project, rig, background_threshold=threshold)
    project, config, tasks = _load_project(root, name)
    _map_swap_icon(project, config, tasks, style)
    compose_character(root, name)
    validate_character(root, name)
    audit_master(project)
    geometry = audit_geometry(project, rig, draw_sheets=False)
    bridge_report = []
    if geometry["status"] == "fail":
        from .deform import bridge_parent_joint

        for _ in range(2):
            targets = {
                (frame["animation"], frame["frame"], joint["child_order"], joint["parent_order"])
                for frame in geometry["motion"]["failure_frames"]
                for joint in frame["joints"]
                if joint["combined"] > 8 and joint["excess"] > 4
            }
            if not targets:
                break
            changed = 0
            for animation_name, frame_index, child_order, parent_order in sorted(targets):
                changed += bool(bridge_parent_joint(
                    project, animation_name, frame_index, child_order, rig, parent_order))
            bridge_report.append({"targets": len(targets), "changed": changed})
            geometry = audit_geometry(project, rig, draw_sheets=False)
            if not changed or not any((
                geometry["motion"]["missing_frame_occurrences"],
                geometry["motion"]["invisible_body_occurrences"],
                geometry["motion"]["joint_gap_over_8_occurrences"],
            )):
                break
    if bridge_report:
        write_json(project / "review" / "joint-bridge-summary.json", {"passes": bridge_report})
        compose_character(root, name)
        validate_character(root, name)
    geometry = audit_geometry(project, rig, draw_sheets=True)
    output = render_review(project)
    if geometry["status"] == "fail":
        raise RuntimeError(f"Geometry audit failed; inspect {project / 'review' / 'geometry-audit.json'} before continuing")
    if geometry["status"] == "review":
        print(f"几何审计需要人工复核：{geometry['part_geometry']['warnings']} 个尺寸警告，"
              f"{geometry['motion']['suspected_jump_occurrences']} 个疑似跳变；报告: {project / 'review' / 'geometry-audit.json'}")
    return output


def produce_character(root: Path, name: str, secret_file: Path, dry_run: bool = False, force: bool = False) -> None:
    project, config, _ = _load_project(root, name)
    style = _style(root, name)
    whole_master = _whole_master_split(style)
    if config.get("master_source") == "vector":
        from .vector import generate_vector_masters
        if not dry_run:
            generate_vector_masters(root, name)
    elif config.get("master_source") != "qwen":
        generate_masters(root, name, secret_file, dry_run, force)
    if whole_master:
        if dry_run:
            print("整图拆分计划：map-master → derive-layers → map-master → 离线头像 → audit-master → audit-geometry → render-review")
            print("不会调用 generate-layers、generate-parts 或同角色 AI 表情重绘。")
            return
        output = _produce_whole_master(root, name)
    else:
        if dry_run:
            generate_layers(root, name, secret_file, dry_run=True)
            generate_layers(root, name, secret_file, part_ids=["SWAP_ICON/0"], dry_run=True)
            generate_expressions(root, name, secret_file, dry_run=True)
            return
        generate_layers(root, name, secret_file)
        generate_layers(root, name, secret_file, part_ids=["SWAP_ICON/0"])
        generate_expressions(root, name, secret_file)
        derive_layers(root, name)
        project, config, _ = _load_project(root, name)
        if config.get("head_mode") == "master_head":
            generate_master_head_expressions(root, name, secret_file)
        compose_character(root, name)
        validate_character(root, name)
        output = render_review(root / name)
    print(f"完整生产与动画帧导出完成: {output}")
