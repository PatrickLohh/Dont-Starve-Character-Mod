from __future__ import annotations

import math
import statistics
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .extract import write_json
from .klei import load_json


# Big enough for a master-proportioned character whose head moves in the
# animations; a clipped review frame hides real problems.
REVIEW_CANVAS = (800, 900)
REVIEW_SCALE = 1.25
REVIEW_GIF_CANVAS = (400, 520)

DEFAULT_REVIEW_ANIMATIONS = (
    "idle_down", "idle_facing5", "idle_up",
    "run_loop_down", "run_loop_facing5", "run_loop_up",
    "punch_down", "punch_facing5", "punch_up",
    "atk_down", "atk_facing5", "atk_up",
)


@lru_cache(maxsize=16)
def animation_variants(project: Path) -> dict[str, tuple[dict[str, Any], ...]]:
    """Every stored animation per full name, in load order.

    One archive can define the same animation in several banks; the bank name is
    the animation's `root`.
    """
    result: dict[str, list[dict[str, Any]]] = {}
    for path in sorted((project / "animations").glob("*.json")):
        for animation in load_json(path)["animations"]:
            result.setdefault(animation["full_name"], []).append(animation)
    return {name: tuple(items) for name, items in result.items()}


@lru_cache(maxsize=32)
def animations(project: Path, bank: str | None = None) -> dict[str, dict[str, Any]]:
    """Animations by full name, preferring `bank` when a name has variants."""
    result = {}
    for name, items in animation_variants(project).items():
        chosen = items[-1]
        if bank:
            for item in items:
                if item.get("root") == bank:
                    chosen = item
                    break
        result[name] = chosen
    return result


def referenced_frames(project: Path) -> set[tuple[str, int]]:
    """Every (symbol, frame) any stored animation still draws.

    A frame no animation names is never painted by the engine, whatever else
    the project still holds for it.
    """
    used: set[tuple[str, int]] = set()
    for items in animation_variants(project).values():
        for animation in items:
            for frame in animation["frames"]:
                for element in frame["elements"]:
                    used.add((element["symbol"], element["frame"]))
    return used


@lru_cache(maxsize=16)
def _build(project: Path) -> dict[str, Any]:
    return load_json(project / "build.json")


@lru_cache(maxsize=512)
def _sprite(path: Path) -> Image.Image:
    return Image.open(path).convert("RGBA")


def symbol_frame(symbol: dict[str, Any], number: int, exact: bool = False) -> dict[str, Any] | None:
    selected = None
    for frame in symbol["frames"]:
        if frame["frame"] > number:
            break
        selected = frame
        if exact and frame["frame"] == number:
            return frame
    return None if exact and (selected is None or selected["frame"] != number) else selected


def render_element(
    project: Path,
    build_frame: dict[str, Any],
    element: dict[str, Any],
    canvas: tuple[int, int],
    scale: float,
) -> Image.Image:
    origin_x, origin_y = canvas[0] / 2, canvas[1] - 100
    image = _sprite(project / build_frame["image"])
    x, y, width, height = build_frame["bbox"]
    a, b, c, d, tx, ty = element["matrix"]
    offset_x, offset_y = x - width / 2, y - height / 2
    determinant = a * d - b * c
    if abs(determinant) < 1e-8:
        return Image.new("RGBA", canvas, (32, 35, 38, 0))
    ia, ib, ic, id_ = d / determinant, -b / determinant, -c / determinant, a / determinant
    source_tx = tx + a * offset_x + c * offset_y
    source_ty = ty + b * offset_x + d * offset_y
    coefficients = (
        ia / scale, ic / scale,
        -ia * (origin_x / scale + source_tx) - ic * (origin_y / scale + source_ty),
        ib / scale, id_ / scale,
        -ib * (origin_x / scale + source_tx) - id_ * (origin_y / scale + source_ty),
    )
    return image.transform(canvas, Image.Transform.AFFINE, coefficients,
                           resample=Image.Resampling.BICUBIC)


def visible(element: dict[str, Any], equipment: str) -> bool:
    if element["layer"] in ("HEAD_HAT", "HAIR_HAT"):
        return False
    if equipment == "unarmed" and element["layer"] == "ARM_carry":
        return False
    if equipment != "unarmed" and element["layer"] == "ARM_normal":
        return False
    return True


def render_frame(
    project: Path,
    animation_name: str,
    frame_index: int = 0,
    canvas: tuple[int, int] = (600, 650),
    scale: float = 1.25,
    equipment: str = "unarmed",
    symbol_map: dict[str, str] | None = None,
    hide: frozenset[str] | set[str] | None = None,
    bank: str | None = None,
) -> Image.Image:
    animation = animations(project, bank).get(animation_name)
    if animation is None:
        raise KeyError(f"Unknown animation: {animation_name}")
    frame = animation["frames"][min(frame_index, len(animation["frames"]) - 1)]
    build = _build(project)
    output = Image.new("RGBA", canvas, (32, 35, 38, 0))
    for element in reversed(frame["elements"]):
        if not visible(element, equipment):
            continue
        symbol_name = element["symbol"]
        if symbol_map:
            symbol_name = symbol_map.get(symbol_name, symbol_name)
        if hide and (element["symbol"] in hide or symbol_name in hide):
            continue
        if equipment != "unarmed" and symbol_name == "swap_object":
            symbol_name = "swap_spear"
        symbol = build["symbols"].get(symbol_name)
        build_frame = symbol_frame(symbol, element["frame"]) if symbol else None
        if not build_frame or not (project / build_frame["image"]).is_file():
            continue
        layer = render_element(project, build_frame, element, canvas, scale)
        output = Image.alpha_composite(output, layer)
    return output


def proportion_metrics(
    project: Path,
    animation_name: str = "idle_down",
    symbol_map: dict[str, str] | None = None,
    bank: str | None = None,
) -> dict[str, Any]:
    animation = animations(project, bank)[animation_name]
    build = load_json(project / "build.json")
    groups = {"head": {"hair", "headbase", "face", "head_expression"},
              "torso": {"torso", "torso_pelvis"},
              "arms": {"arm_upper", "arm_lower", "hand"}, "legs": {"leg", "foot"}}
    boxes = {name: [] for name in groups}
    all_boxes = []
    for element in animation["frames"][0]["elements"]:
        if not visible(element, "unarmed"):
            continue
        symbol_name = symbol_map.get(element["symbol"], element["symbol"]) if symbol_map else element["symbol"]
        symbol = build["symbols"].get(symbol_name)
        frame = symbol_frame(symbol, element["frame"]) if symbol else None
        if not frame or not (project / frame["image"]).is_file():
            continue
        image = _sprite(project / frame["image"])
        if image.getchannel("A").getextrema()[1] < 8:
            # A suppressed layer draws nothing, so it must not move a proportion box.
            continue
        a, b, c, d, tx, ty = element["matrix"]
        x, y, width, height = frame["bbox"]
        points = [
            (tx + a * px + c * py, ty + b * px + d * py)
            for px, py in (
                (x - width / 2, y - height / 2), (x + width / 2, y - height / 2),
                (x + width / 2, y + height / 2), (x - width / 2, y + height / 2),
            )
        ]
        box = (min(p[0] for p in points), min(p[1] for p in points),
               max(p[0] for p in points), max(p[1] for p in points))
        all_boxes.append(box)
        for group, names in groups.items():
            if element["symbol"] in names:
                boxes[group].append(box)

    def union(items: list[tuple[float, ...]]) -> list[float] | None:
        if not items:
            return None
        return [min(box[0] for box in items), min(box[1] for box in items),
                max(box[2] for box in items), max(box[3] for box in items)]

    united = {name: union(items) for name, items in boxes.items()}
    full = union(all_boxes)
    if not full or not united["head"]:
        raise ValueError(f"Cannot measure {project.name}")
    total_height = full[3] - full[1]
    head = united["head"]
    return {
        "animation": animation_name,
        "full_box_native_units": [round(value, 3) for value in full],
        "group_boxes_native_units": {name: [round(value, 3) for value in box] if box else None
                                      for name, box in united.items()},
        "head_height_ratio": round((head[3] - head[1]) / total_height, 4),
        "head_width_to_height": round((head[2] - head[0]) / (total_height), 4),
        "full_width_to_height": round((full[2] - full[0]) / total_height, 4),
    }


def build_cast_reference(root: Path, names: list[str], output: Path) -> dict[str, Any]:
    views = ("idle_down", "idle_facing5", "idle_up")
    cell_width, cell_height, label_height = 400, 440, 34
    sheet = Image.new("RGB", (cell_width * len(names), (cell_height + label_height) * len(views)), "#e8e2d6")
    draw = ImageDraw.Draw(sheet)
    measurements = {}
    for column, name in enumerate(names):
        project = root / name
        measurements[name] = {view: proportion_metrics(project, view) for view in views}
        for row, view in enumerate(views):
            rendered = render_frame(project, view, canvas=(600, 650), scale=1.25)
            foreground = rendered.crop(rendered.getchannel("A").getbbox())
            foreground.thumbnail((cell_width - 24, cell_height - 18), Image.Resampling.LANCZOS)
            x = column * cell_width + (cell_width - foreground.width) // 2
            y = row * (cell_height + label_height) + label_height + cell_height - foreground.height - 8
            sheet.paste(foreground, (x, y), foreground)
            draw.text((column * cell_width + 12, row * (cell_height + label_height) + 10),
                      f"{name} | {view}", fill="#24211f")
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, optimize=True)
    front_metrics = [metrics["idle_down"] for metrics in measurements.values()]
    result = {
        "format_version": 1,
        "source": "Measured from native Klei animation matrices and composited sprites",
        "characters": measurements,
        "front_median": {
            key: round(statistics.median(metrics[key] for metrics in front_metrics), 4)
            for key in ("head_height_ratio", "head_width_to_height", "full_width_to_height")
        },
        "reference_board": str(output),
    }
    write_json(output.with_suffix(".json"), result)
    return result


def render_review(
    project: Path,
    names: tuple[str, ...] = DEFAULT_REVIEW_ANIMATIONS,
    runtime: Any | None = None,
    bank: str | None = None,
) -> Path:
    from .runtime import render_runtime_frame

    output_dir = project / "review"
    output_dir.mkdir(exist_ok=True)
    cell_width, cell_height, label_height = 600, 680, 30
    sheet = Image.new("RGB", (cell_width * 3, (cell_height + label_height) * math.ceil(len(names) / 3)), "#e8e2d6")
    draw = ImageDraw.Draw(sheet)
    available = animations(project, bank)
    for index, name in enumerate(names):
        if name not in available:
            continue
        animation = available[name]
        equipment = "spear" if name.startswith(("atk", "spearjab", "toolpunch")) else "unarmed"
        frames = sorted({0, len(animation["frames"]) // 2, len(animation["frames"]) - 1})
        images = [render_runtime_frame(project, name, frame, canvas=REVIEW_CANVAS,
                                       scale=REVIEW_SCALE, equipment=equipment,
                                       runtime=runtime, bank=bank)
                  for frame in frames]
        if name.startswith(("run_loop", "punch", "atk")):
            gif_frames = [render_runtime_frame(project, name, frame, canvas=REVIEW_GIF_CANVAS,
                                               scale=1, equipment=equipment,
                                               runtime=runtime, bank=bank)
                          for frame in range(len(animation["frames"]))]
            gif_frames[0].save(output_dir / f"{name}.gif", save_all=True, append_images=gif_frames[1:],
                               duration=round(1000 / animation["frame_rate"]), loop=0, disposal=2)
        preview = Image.new("RGB", (cell_width, cell_height), "#202326")
        for column, image in enumerate(images):
            bounds = image.getchannel("A").getbbox()
            content = image.crop(bounds) if bounds else image
            content.thumbnail((cell_width // 3 - 12, cell_height - 20), Image.Resampling.LANCZOS)
            px = column * (cell_width // 3) + (cell_width // 3 - content.width) // 2
            preview.paste(content, (px, cell_height - content.height - 10), content)
        x = (index % 3) * cell_width
        y = (index // 3) * (cell_height + label_height)
        sheet.paste(preview, (x, y + label_height))
        draw.text((x + 10, y + 9), f"{name} | frames {frames}", fill="#24211f")
        images[0].save(output_dir / f"{name}.png", optimize=True)
    sheet.save(output_dir / "animation-review.png", optimize=True)
    summary: dict[str, Any] = {
        "animations": [name for name in names if name in available],
        "bank": bank,
        "visual_review": "required; exported frames do not constitute automatic art approval",
    }
    parts_file = project / "parts.json"
    if parts_file.is_file():
        parts = load_json(parts_file)["parts"]
        methods: dict[str, int] = {}
        for part in parts:
            method = part.get("production_method", "legacy")
            methods[method] = methods.get(method, 0) + 1
        summary["parts"] = len(parts)
        summary["production_methods"] = methods
        summary["unfinished"] = [part["id"] for part in parts if part["status"] not in ("applied", "generated")]
    write_json(output_dir / "production-summary.json", summary)
    return output_dir / "animation-review.png"
