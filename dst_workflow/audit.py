from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageStat

from .extract import write_json
from .klei import load_json
from .render import (
    DEFAULT_REVIEW_ANIMATIONS, animations, render_element, render_frame, symbol_frame, visible,
)


DIRECTIONS = (("front", "idle_down"), ("side", "idle_facing5"), ("back", "idle_up"))
HEAD_SYMBOLS = frozenset({
    "hair", "hairfront", "headbase", "headbase_hat", "face", "cheeks", "head_expression",
})


def _content(image: Image.Image, master: bool) -> tuple[Image.Image, list[int]]:
    image = image.convert("RGBA")
    if master:
        difference = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, "white")).convert("L")
        bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
    else:
        bounds = image.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("Cannot audit an empty character image")
    return image.crop(bounds), list(bounds)


def _panel(image: Image.Image) -> Image.Image:
    content = image.copy()
    content.thumbnail((440, 720), Image.Resampling.LANCZOS)
    panel = Image.new("RGBA", (500, 760), "#e8e2d6")
    panel.paste(content, ((500 - content.width) // 2, 750 - content.height), content)
    return panel


def _foreground_box(image: Image.Image) -> list[int]:
    image = image.convert("RGBA")
    if image.getchannel("A").getextrema()[0] < 250:
        bounds = image.getchannel("A").getbbox()
    else:
        difference = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, "white")).convert("L")
        bounds = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
    if not bounds:
        raise ValueError("Empty foreground")
    return list(bounds)


def _drawn_box(image: Image.Image) -> tuple[int, int, int, int] | None:
    """Bounds of what is actually painted, ignoring the one pixel a suppressed layer keeps."""
    return image.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox()


def measured_head_ratio(project: Path, animation_name: str) -> float | None:
    """Head height over character height, measured on the drawn pixels.

    The frame rectangles cannot answer this for a mapped canvas: the canvas is
    padded and can be rotated, so only the render shows the real extent.
    """
    animation = animations(project)[animation_name]
    body = {
        element["symbol"] for element in animation["frames"][0]["elements"]
    } - HEAD_SYMBOLS
    canvas, scale = (900, 1000), 1.7
    head = _drawn_box(render_frame(
        project, animation_name, canvas=canvas, scale=scale, hide=body))
    full = _drawn_box(render_frame(project, animation_name, canvas=canvas, scale=scale))
    if not head or not full or full[3] == full[1]:
        return None
    return round((head[3] - head[1]) / (full[3] - full[1]), 4)


def audit_part_transforms(project: Path) -> dict[str, Any]:
    tasks = load_json(project / "parts.json")["parts"]
    accepted = {"master_layer", "master_body", "manual", "expression"}
    entries = []
    skipped = 0
    for task in tasks:
        if task.get("production_method") not in accepted:
            continue
        source_value = task.get("applied_from")
        if not source_value:
            skipped += 1
            continue
        source = Path(source_value)
        if not source.is_absolute():
            candidates = [project / source, Path.cwd() / source]
            source = next((path for path in candidates if path.is_file()), source)
        target = project / task["target_image"]
        if not source.is_file() or not target.is_file():
            skipped += 1
            continue
        try:
            source_box = _foreground_box(Image.open(source))
            target_box = _foreground_box(Image.open(target))
        except (OSError, ValueError):
            skipped += 1
            continue
        source_width = source_box[2] - source_box[0]
        source_height = source_box[3] - source_box[1]
        target_width = target_box[2] - target_box[0]
        target_height = target_box[3] - target_box[1]
        if not source_width or not source_height:
            skipped += 1
            continue
        sx, sy = target_width / source_width, target_height / source_height
        anisotropy = abs(sx - sy) / max(sx, sy)
        rounding_tolerance = 1 / min(target_width, target_height)
        significant_anisotropy = max(0, anisotropy - rounding_tolerance)
        entries.append({
            "id": task["id"], "method": task["production_method"],
            "scale_x": round(sx, 5), "scale_y": round(sy, 5),
            "anisotropy": round(anisotropy, 5),
            "rounding_tolerance": round(rounding_tolerance, 5),
            "significant_anisotropy": round(significant_anisotropy, 5),
            "source": str(source), "target": str(target),
        })
    entries.sort(key=lambda entry: entry["anisotropy"], reverse=True)
    report = {
        "note": "Different part sizes are expected; unequal X/Y scaling is the distortion diagnostic, not proof of a wrong artistic choice",
        "checked": len(entries), "skipped": skipped,
        "anisotropic_over_2_percent": sum(entry["significant_anisotropy"] > 0.02 for entry in entries),
        "anisotropic_over_10_percent": sum(entry["significant_anisotropy"] > 0.10 for entry in entries),
        "worst": entries[:25],
    }
    write_json(project / "review" / "part-transform-audit.json", report)
    return report


def audit_master(project: Path) -> Path:
    config = load_json(project / "project.json")
    output_dir = project / "review"
    output_dir.mkdir(exist_ok=True)
    sheet = Image.new("RGB", (1500, 800 * len(DIRECTIONS)), "#e8e2d6")
    draw = ImageDraw.Draw(sheet)
    report: dict[str, Any] = {
        "method": "Content-bounds normalization only; this is an audit, not a proportion correction",
        "visual_review": "required before any batch production",
        "directions": {},
    }
    transform_report = audit_part_transforms(project)
    report["part_transforms"] = {key: value for key, value in transform_report.items() if key != "worst"}
    for row, (direction, animation_name) in enumerate(DIRECTIONS):
        master_source = Image.open(project / config["master_views"][direction])
        game_source = render_frame(project, animation_name, canvas=(700, 850), scale=1.7)
        master, master_box = _content(master_source, True)
        game, game_box = _content(game_source, False)
        master_panel = _panel(master)
        game_panel = _panel(game)
        difference = ImageChops.difference(master_panel, game_panel)
        mae = sum(ImageStat.Stat(difference).mean) / 3
        master_ratio = master.width / master.height
        game_ratio = game.width / game.height
        head_path = project / config.get("master_head_views", {}).get(direction, f"masters/head-{direction}.png")
        master_head_ratio = None
        if head_path.is_file():
            master_head_ratio = round(
                Image.open(head_path).height / (master_box[3] - master_box[1]), 4)
        report["directions"][direction] = {
            "animation": animation_name,
            "master_content_box": master_box,
            "game_content_box": game_box,
            "master_aspect": round(master_ratio, 4),
            "game_aspect": round(game_ratio, 4),
            "aspect_delta": round(game_ratio - master_ratio, 4),
            "master_head_ratio": master_head_ratio,
            "game_measured_head_ratio": measured_head_ratio(project, animation_name),
            "content_aligned_mae": round(mae, 3),
            "note": "MAE is only an alignment diagnostic; shape, identity, joints and layer seams need visual approval",
        }
        y = row * 800
        sheet.paste(master_panel, (0, y + 40), master_panel)
        sheet.paste(game_panel, (500, y + 40), game_panel)
        sheet.paste(difference, (1000, y + 40), difference)
        draw.text((16, y + 14), f"{direction} | MASTER", fill="#24211f")
        draw.text((516, y + 14), f"{animation_name} | ASSEMBLED", fill="#24211f")
        draw.text((1016, y + 14), f"DIFF | aspect {master_ratio:.3f} vs {game_ratio:.3f} | MAE {mae:.2f}", fill="#24211f")
    output = output_dir / "master-comparison.png"
    sheet.save(output, optimize=True)
    write_json(output_dir / "master-comparison.json", report)
    return output


MOTION_BODY = frozenset({"torso", "torso_pelvis", "arm_upper", "arm_lower", "hand", "leg", "foot"})
MOTION_DIRECTIONS = {"front": "idle_down", "side": "idle_facing5", "back": "idle_up"}


def _opaque_distance(image: Image.Image, point: tuple[float, float], scale: float) -> float:
    alpha = np.asarray(image.getchannel("A")) > 8
    x = image.width / 2 + point[0] * scale
    y = image.height - 100 + point[1] * scale
    radius = math.ceil(16 * scale)
    left, top = max(0, round(x) - radius), max(0, round(y) - radius)
    right, bottom = min(image.width, round(x) + radius + 1), min(image.height, round(y) + radius + 1)
    if left >= right or top >= bottom:
        return 16.0
    mask = alpha[top:bottom, left:right]
    if not mask.any():
        return 16.0
    ys, xs = np.nonzero(mask)
    return round(min(
        16.0, float(np.min(np.hypot(left + xs - x, top + ys - y))) / scale), 3)


def _local_point(element: dict[str, Any], root: dict[str, Any]) -> tuple[float, float]:
    from .mapping import invert_affine
    return invert_affine(root["matrix"], (element["matrix"][4], element["matrix"][5]))


def _motion_sheet(project: Path, rig_root: Path, names: tuple[str, ...], output: Path) -> None:
    for name in names:
        if not name.startswith(("run_", "punch_", "atk_")):
            continue
        animation = animations(project)[name]
        columns = 4
        rows = math.ceil(len(animation["frames"]) / columns)
        sheet = Image.new("RGB", (columns * 240, rows * 440), "#e8e2d6")
        draw = ImageDraw.Draw(sheet)
        for index in range(len(animation["frames"])):
            x, y = (index % columns) * 240, (index // columns) * 440
            for column, (root, label) in enumerate(((rig_root, "NATIVE"), (project, "CURRENT"))):
                image = render_frame(root, name, index, canvas=(400, 520), scale=1)
                image = image.resize((200, 260), Image.Resampling.LANCZOS)
                panel = Image.new("RGBA", (200, 260), "#e8e2d6")
                panel.alpha_composite(image)
                sheet.paste(panel.convert("RGB"), (x + column * 110, y + 24))
                draw.text((x + column * 110 + 4, y + 26), label, fill="#b73535" if column else "#24211f")
            draw.text((x + 8, y + 8), f"{name} | frame {index}", fill="#24211f")
        sheet.save(output / f"motion-{name}.png", optimize=True)


def audit_motion(project: Path, rig_root: Path, names: tuple[str, ...] = DEFAULT_REVIEW_ANIMATIONS,
                 draw_sheets: bool = True) -> dict[str, Any]:
    from .mapping import (
        PART_PARENTS, _animation_directions, _body_elements, _native_elements, _native_matrices,
        _pair_limbs, _reference_limbs,
    )
    build = load_json(project / "build.json")
    native_build = load_json(rig_root / "build.json")
    current_animations = animations(project)
    native_animations = animations(rig_root)
    directions = _animation_directions(project, native_animations)
    native_matrices = _native_matrices(native_animations)
    references = {}
    idle_offsets = {}
    for direction, idle_name in MOTION_DIRECTIONS.items():
        idle_native = native_animations[idle_name]["frames"][0]
        references[direction] = _reference_limbs(_body_elements(native_animations, native_build, idle_name))
        pairs = _pair_limbs(idle_native["elements"], references[direction])
        native_root = next(e for e in idle_native["elements"] if e["symbol"] == "torso")
        current_root = next(e for e in current_animations[idle_name]["frames"][0]["elements"]
                            if e["symbol"] == "torso")
        current_by_order = {e["order"]: e for e in current_animations[idle_name]["frames"][0]["elements"]}
        for element in idle_native["elements"]:
            if element["symbol"] not in MOTION_BODY:
                continue
            key = (element["symbol"], pairs.get(element["order"], (None, 0))[1])
            if key not in idle_offsets:
                idle_offsets[key] = (
                    _local_point(element, native_root),
                    _local_point(current_by_order[element["order"]], current_root),
                )
    output = project / "review"
    output.mkdir(exist_ok=True)
    missing: Counter[str] = Counter()
    invisible: Counter[str] = Counter()
    separated: Counter[str] = Counter()
    jumps: Counter[str] = Counter()
    frames: list[dict[str, Any]] = []
    checked = 0
    distances = []
    native_distances = []
    relative_errors = []
    for name in names:
        if name not in current_animations:
            continue
        if name not in native_animations:
            raise KeyError(f"No native reference for {name}")
        direction = directions.get(name)
        reference = references.get(direction, {})
        previous = {}
        for index, frame in enumerate(current_animations[name]["frames"]):
            native_pose = _native_elements(frame["elements"], native_matrices, name, index)
            pairs = _pair_limbs(native_pose, reference) if reference else {}
            by_order = {element["order"]: element for element in frame["elements"]}
            native_by_order = {element["order"]: element
                               for element in native_animations[name]["frames"][index]["elements"]}
            root = next((element for element in frame["elements"] if element["symbol"] == "torso"), None)
            native_root = next((element for element in native_by_order.values()
                                if element["symbol"] == "torso"), None)
            errors = []
            frame_distances = []
            for element in frame["elements"]:
                symbol = element["symbol"]
                if symbol not in MOTION_BODY or not visible(element, "unarmed"):
                    continue
                checked += 1
                sprite = symbol_frame(build["symbols"].get(symbol), element["frame"], exact=True)
                native_element = native_by_order[element["order"]]
                native_sprite = symbol_frame(
                    native_build["symbols"].get(symbol), native_element["frame"], exact=True)
                if native_sprite is None or not (rig_root / native_sprite["image"]).is_file():
                    continue
                native_alpha = Image.open(rig_root / native_sprite["image"]).convert("RGBA").getchannel("A")
                if native_alpha.point(lambda value: 255 if value > 8 else 0).getbbox() is None:
                    continue
                part_id = f"{symbol}/{element['frame']}"
                if sprite is None:
                    missing[part_id] += 1
                    errors.append(f"missing:{part_id}")
                    continue
                if not (project / sprite["image"]).is_file():
                    missing[part_id] += 1
                    errors.append(f"missing_image:{part_id}")
                    continue
                alpha = Image.open(project / sprite["image"]).convert("RGBA").getchannel("A")
                if alpha.point(lambda value: 255 if value > 8 else 0).getbbox() is None:
                    invisible[part_id] += 1
                    errors.append(f"invisible:{part_id}")
                pair = pairs.get(element["order"])
                parent = by_order.get(pair[0]) if pair and pair[0] is not None else None
                if parent and visible(parent, "unarmed"):
                    child_art = render_element(project, sprite, element, (700, 850), 2)
                    parent_sprite = symbol_frame(build["symbols"][parent["symbol"]], parent["frame"], exact=True)
                    native_parent = native_by_order[pair[0]]
                    native_parent_sprite = symbol_frame(
                        native_build["symbols"][native_parent["symbol"]], native_parent["frame"], exact=True)
                    if parent_sprite is not None and native_parent_sprite is not None:
                        parent_art = render_element(project, parent_sprite, parent, (700, 850), 2)
                        child_distance = _opaque_distance(child_art, element["matrix"][4:6], 2)
                        parent_distance = _opaque_distance(parent_art, element["matrix"][4:6], 2)
                        distance = round(math.hypot(child_distance, parent_distance), 3)
                        native_child_art = render_element(rig_root, native_sprite, native_element, (700, 850), 2)
                        native_parent_art = render_element(
                            rig_root, native_parent_sprite, native_parent, (700, 850), 2)
                        native_child_distance = _opaque_distance(
                            native_child_art, native_element["matrix"][4:6], 2)
                        native_parent_distance = _opaque_distance(
                            native_parent_art, native_element["matrix"][4:6], 2)
                        native_distance = round(math.hypot(native_child_distance, native_parent_distance), 3)
                        excess = round(max(0, distance - native_distance), 3)
                        key = f"{PART_PARENTS[symbol]}->{symbol}"
                        distances.append(distance)
                        native_distances.append(native_distance)
                        frame_distances.append({"joint": key, "child": child_distance,
                                                "parent": parent_distance, "combined": distance,
                                                "native": native_distance, "excess": excess,
                                                "child_order": element["order"],
                                                "parent_order": parent["order"]})
                        if distance > 8 and excess > 4:
                            separated[key] += 1
                            errors.append(f"joint:{key}:{distance}:native:{native_distance}")
                if root is not None and native_root is not None:
                    key = (symbol, pair[1] if pair else 0)
                    if key in idle_offsets:
                        actual = _local_point(element, root)
                        expected = _local_point(native_element, native_root)
                        idle_native_point, idle_current_point = idle_offsets[key]
                        delta = (actual[0] - idle_current_point[0], actual[1] - idle_current_point[1])
                        native_delta = (expected[0] - idle_native_point[0], expected[1] - idle_native_point[1])
                        error = math.hypot(delta[0] - native_delta[0], delta[1] - native_delta[1])
                        relative_errors.append(error)
                        if key in previous and error > 8:
                            previous_error, previous_expected = previous[key]
                            excess_jump = abs(error - previous_error) - math.dist(expected, previous_expected)
                            if excess_jump > 12:
                                jumps[f"{symbol}:{key[1]}"] += 1
                                errors.append(f"jump:{symbol}:{round(excess_jump, 2)}")
                        previous[key] = (error, expected)
            if errors:
                frames.append({"animation": name, "frame": index, "errors": errors,
                               "joints": frame_distances})
    report = {
        "format_version": 1,
        "animations": [name for name in names if name in current_animations],
        "checked_body_elements": checked,
        "missing_frame_occurrences": sum(missing.values()),
        "invisible_body_occurrences": sum(invisible.values()),
        "joint_gap_over_8_occurrences": sum(separated.values()),
        "suspected_jump_occurrences": sum(jumps.values()),
        "missing_frames": dict(sorted(missing.items())),
        "invisible_parts": dict(sorted(invisible.items())),
        "joint_gaps": dict(sorted(separated.items())),
        "suspected_jumps": dict(sorted(jumps.items())),
        "joint_distance_max": max(distances, default=0),
        "relative_translation_error_max": max(relative_errors, default=0),
        "failure_frames": frames,
        "thresholds": {"alpha": 8, "joint_world_units": 8, "jump_world_units": 12},
        "visual_review": "required; joint metrics supplement frame-by-frame visual checks",
    }
    report["review_warnings"] = sum(jumps.values())
    report["status"] = "fail" if any((missing, invisible, separated)) else "review" if jumps else "pass"
    write_json(output / "motion-audit.json", report)
    if draw_sheets:
        _motion_sheet(project, rig_root, report["animations"], output)
    return report


GEOMETRY_BODY = frozenset({"arm_upper", "arm_upper_skin", "arm_lower", "hand", "leg", "foot"})


def _rendered_geometry(project: Path, sprite: dict[str, Any], element: dict[str, Any]) -> dict[str, Any]:
    canvas, scale = (700, 850), 2
    image = render_element(project, sprite, element, canvas, scale)
    alpha = image.getchannel("A")
    box = alpha.point(lambda value: 255 if value > 8 else 0).getbbox()
    if not box:
        raise ValueError("Empty rendered part")
    area = int((np.asarray(alpha) > 8).sum())
    origin_x, origin_y = canvas[0] / 2, canvas[1] - 100
    world_box = [
        (box[0] - origin_x) / scale, (box[1] - origin_y) / scale,
        (box[2] - origin_x) / scale, (box[3] - origin_y) / scale,
    ]
    return {
        "world_box": world_box,
        "width": world_box[2] - world_box[0],
        "height": world_box[3] - world_box[1],
        "area": area / (scale * scale),
        "pivot_distance": _opaque_distance(image, element["matrix"][4:6], scale),
    }


def audit_part_geometry(project: Path, rig_root: Path) -> dict[str, Any]:
    from .mapping import MAPPED_METHOD, SUPPRESSED_BODY_SYMBOLS

    config_path = project / "project.json"
    config = load_json(config_path) if config_path.is_file() else {}
    review = config.get("geometry_review", {})
    extent_review = review.get("extent_ratio", [0.5, 2.0])
    area_review = review.get("area_ratio", [0.35, 3.0])
    extent_by_symbol = review.get("extent_ratio_by_symbol", {})
    build = load_json(project / "build.json")
    native_build = load_json(rig_root / "build.json")
    tasks_path = project / "parts.json"
    tasks = load_json(tasks_path)["parts"] if tasks_path.is_file() else []
    suppressed_symbols = {
        task["symbol"] for task in tasks
        if task.get("production_method") == MAPPED_METHOD and task["symbol"] in SUPPRESSED_BODY_SYMBOLS
    }
    suppressed_skipped = 0
    entries = []
    for direction, animation_name in MOTION_DIRECTIONS.items():
        current_animation = animations(project)[animation_name]
        native_animation = animations(rig_root)[animation_name]
        native_by_order = {item["order"]: item for item in native_animation["frames"][0]["elements"]}
        for element in current_animation["frames"][0]["elements"]:
            symbol_name = element["symbol"]
            if symbol_name not in GEOMETRY_BODY or not visible(element, "unarmed"):
                continue
            if symbol_name in suppressed_symbols:
                suppressed_skipped += 1
                continue
            native_element = native_by_order.get(element["order"])
            if native_element is None:
                continue
            sprite = symbol_frame(build["symbols"].get(symbol_name), element["frame"], exact=True)
            native_sprite = symbol_frame(
                native_build["symbols"].get(symbol_name), native_element["frame"], exact=True)
            entry: dict[str, Any] = {
                "direction": direction, "order": element["order"],
                "id": f"{symbol_name}/{element['frame']}", "errors": [], "warnings": [],
            }
            if sprite is None or not (project / sprite["image"]).is_file():
                entry["errors"].append("missing_sprite")
                entries.append(entry)
                continue
            if native_sprite is None or not (rig_root / native_sprite["image"]).is_file():
                continue
            image = Image.open(project / sprite["image"]).convert("RGBA")
            native_image = Image.open(rig_root / native_sprite["image"]).convert("RGBA")
            if not image.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox():
                entry["errors"].append("invisible_sprite")
                entries.append(entry)
                continue
            if not native_image.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox():
                continue
            current = _rendered_geometry(project, sprite, element)
            native = _rendered_geometry(rig_root, native_sprite, native_element)
            alpha_matches = image.size == native_image.size and ImageChops.difference(
                image.getchannel("A"), native_image.getchannel("A")).getbbox() is None
            extent_ratio = max(current["width"], current["height"]) / max(native["width"], native["height"])
            area_ratio = current["area"] / native["area"]
            expected_extent = extent_by_symbol.get(symbol_name, extent_review)
            pivot_excess = max(0, current["pivot_distance"] - native["pivot_distance"])
            if current["pivot_distance"] > 8 and pivot_excess > 4:
                entry["errors"].append("pivot_detached")
            if not expected_extent[0] <= extent_ratio <= expected_extent[1]:
                entry["warnings"].append("extent_outside_review_range")
            if not area_review[0] <= area_ratio <= area_review[1]:
                entry["warnings"].append("area_outside_review_range")
            entry.update({
                "canvas_changed": image.size != native_image.size,
                "alpha_matches_native": alpha_matches,
                "current_world_box": [round(value, 3) for value in current["world_box"]],
                "native_world_box": [round(value, 3) for value in native["world_box"]],
                "extent_ratio": round(extent_ratio, 4),
                "expected_extent_ratio": expected_extent,
                "area_ratio": round(area_ratio, 4),
                "expected_area_ratio": area_review,
                "pivot_distance": current["pivot_distance"],
                "native_pivot_distance": native["pivot_distance"],
            })
            entries.append(entry)
    errors = sum(bool(entry["errors"]) for entry in entries)
    warnings = sum(bool(entry["warnings"]) for entry in entries)
    return {
        "status": "fail" if errors else "pass",
        "checked": len(entries),
        "suppressed_skipped": suppressed_skipped,
        "errors": errors,
        "warnings": warnings,
        "custom_canvas_allowed": True,
        "alpha_equality_required": False,
        "thresholds": {
            "pivot_world_units": 8, "pivot_excess_over_native": 4,
            "extent_review_ratio": extent_review, "extent_review_ratio_by_symbol": extent_by_symbol,
            "area_review_ratio": area_review,
        },
        "entries": entries,
        "visual_review": "required; changed alpha and canvas are expected, not failures",
    }


def audit_geometry(project: Path, rig_root: Path, names: tuple[str, ...] = DEFAULT_REVIEW_ANIMATIONS,
                   draw_sheets: bool = True) -> dict[str, Any]:
    parts = audit_part_geometry(project, rig_root)
    motion = audit_motion(project, rig_root, names, draw_sheets)
    if parts["status"] == "fail" or motion["status"] == "fail":
        status = "fail"
    elif motion["status"] == "review" or parts["warnings"]:
        status = "review"
    else:
        status = "pass"
    report = {
        "format_version": 1,
        "status": status,
        "policy": "native joints and world-space envelope; custom canvas and alpha allowed",
        "part_geometry": parts,
        "motion": motion,
    }
    write_json(project / "review" / "geometry-audit.json", report)
    return report
