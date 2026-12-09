from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .klei import load_json
from .production import _remove_edge_background, allocate_part_output
from .extract import write_json


def _landmarks(image: Image.Image, pivot: tuple[float, float], count: int = 32) -> np.ndarray:
    alpha = np.asarray(image.getchannel("A")) > 8
    ys, xs = np.nonzero(alpha)
    if not len(xs):
        raise ValueError("Cannot derive deformation landmarks from an empty sprite")
    center = np.array([xs.mean(), ys.mean()])
    points = [center, np.asarray(pivot, dtype=float)]
    angles = np.arctan2(ys - center[1], xs - center[0])
    radii = np.hypot(xs - center[0], ys - center[1])
    for index in range(count):
        angle = -math.pi + index * math.tau / count
        difference = np.abs(np.angle(np.exp(1j * (angles - angle))))
        sector = difference <= math.pi / count
        candidates = np.nonzero(sector)[0]
        if not len(candidates):
            candidates = np.argsort(difference)[:3]
        chosen = candidates[np.argmax(radii[candidates])]
        points.append(np.array([xs[chosen], ys[chosen]], dtype=float))
    return np.asarray(points)


def _radial_basis(distances: np.ndarray) -> np.ndarray:
    squared = distances * distances
    return squared * np.log(squared + 1e-12)


def _tps_weights(source: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    count = len(source)
    distances = source[:, None, :] - source[None, :, :]
    kernel = _radial_basis(np.linalg.norm(distances, axis=2))
    affine = np.column_stack([np.ones(count), source])
    system = np.zeros((count + 3, count + 3))
    system[:count, :count] = kernel + np.eye(count) * 0.0001
    system[:count, count:] = affine
    system[count:, :count] = affine.T
    destination = np.zeros((count + 3, 2))
    destination[:count] = target
    weights = np.linalg.solve(system, destination)
    return weights[:count], weights[count:]


def _sample(image: np.ndarray, coordinates: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    height, width = shape
    x = np.clip(coordinates[:, 0], 0, width - 1)
    y = np.clip(coordinates[:, 1], 0, height - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    fx, fy = x - x0, y - y0
    result = (
        image[y0, x0] * ((1 - fx) * (1 - fy))[:, None]
        + image[y0, x1] * (fx * (1 - fy))[:, None]
        + image[y1, x0] * ((1 - fx) * fy)[:, None]
        + image[y1, x1] * (fx * fy)[:, None]
    )
    return np.clip(result, 0, 255).astype(np.uint8)


def _source_art(project: Path, task: dict[str, Any], image_path: Path, mirror: bool) -> Image.Image:
    native = task["native_geometry"]
    source = _remove_edge_background(Image.open(image_path), 32)
    box = source.getchannel("A").getbbox()
    if box is None:
        raise ValueError(f"No visible source art in {image_path}")
    content = source.crop(box)
    if mirror:
        content = content.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    target_box = native["content_box"]
    width, height = target_box[2] - target_box[0], target_box[3] - target_box[1]
    scale = min(width / content.width, height / content.height)
    content = content.resize((max(1, round(content.width * scale)),
                              max(1, round(content.height * scale))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", tuple(round(value) for value in native["target_size"]))
    x = round(target_box[0] + (width - content.width) / 2)
    y = round(target_box[1] + (height - content.height) / 2)
    canvas.paste(content, (x, y), content)
    pixels = np.asarray(canvas).copy()
    known = pixels[..., 3] > 0
    height, width = known.shape
    for _ in range(max(height, width)):
        if known.all():
            break
        updated = known.copy()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            source_y = slice(max(0, -dy), min(height, height - dy))
            source_x = slice(max(0, -dx), min(width, width - dx))
            target_y = slice(max(0, dy), min(height, height + dy))
            target_x = slice(max(0, dx), min(width, width + dx))
            missing = ~known[target_y, target_x] & known[source_y, source_x]
            target_pixels = pixels[target_y, target_x]
            target_pixels[missing] = pixels[source_y, source_x][missing]
            pixels[target_y, target_x] = target_pixels
            target_known = updated[target_y, target_x]
            target_known[missing] = True
            updated[target_y, target_x] = target_known
        known = updated
    return Image.fromarray(pixels, "RGBA")


def native_shape_distance(project: Path, source_task: dict[str, Any], task: dict[str, Any]) -> float:
    source_image = Image.open(project / source_task["source_image"]).convert("RGBA")
    target_image = Image.open(project / task["source_image"]).convert("RGBA")
    source_geometry = source_task["native_geometry"]
    target_geometry = task["native_geometry"]
    source_pivot = (
        source_geometry["target_size"][0] / 2 - source_geometry["bbox"][0],
        source_geometry["target_size"][1] / 2 - source_geometry["bbox"][1],
    )
    target_pivot = (
        target_geometry["target_size"][0] / 2 - target_geometry["bbox"][0],
        target_geometry["target_size"][1] / 2 - target_geometry["bbox"][1],
    )
    source_points = _landmarks(source_image, source_pivot)
    target_points = _landmarks(target_image, target_pivot)
    source_scale = max(source_image.size)
    target_scale = max(target_image.size)
    radial_source = np.linalg.norm(source_points[2:] - source_points[0], axis=1) / source_scale
    radial_target = np.linalg.norm(target_points[2:] - target_points[0], axis=1) / target_scale
    radial = float(np.sqrt(np.mean((radial_source - radial_target) ** 2)))
    pivot = math.dist(source_pivot, target_pivot) / max(source_scale, target_scale)
    source_box = source_geometry["content_box"]
    target_box = target_geometry["content_box"]
    source_aspect = (source_box[2] - source_box[0]) / max(1, source_box[3] - source_box[1])
    target_aspect = (target_box[2] - target_box[0]) / max(1, target_box[3] - target_box[1])
    aspect = abs(math.log(source_aspect / target_aspect))
    return radial + 0.5 * pivot + 0.5 * aspect


def _nearest_pixel(image: Image.Image, pivot: tuple[float, float]) -> tuple[int, int] | None:
    alpha = np.asarray(image.getchannel("A")) > 8
    ys, xs = np.nonzero(alpha)
    if not len(xs):
        return None
    distances = (xs - pivot[0]) ** 2 + (ys - pivot[1]) ** 2
    index = int(np.argmin(distances))
    return int(xs[index]), int(ys[index])


def apply_native_tps(project: Path, task: dict[str, Any], source_task: dict[str, Any],
                     image_path: Path, mirror: bool = False) -> Path:
    source_native_image = Image.open(project / source_task["source_image"]).convert("RGBA")
    target_native_image = Image.open(project / task["source_image"]).convert("RGBA")
    source_geometry = source_task["native_geometry"]
    target_geometry = task["native_geometry"]
    source_box = source_geometry["content_box"]
    target_box = target_geometry["content_box"]
    source_pivot = (
        source_geometry["target_size"][0] / 2 - source_geometry["bbox"][0],
        source_geometry["target_size"][1] / 2 - source_geometry["bbox"][1],
    )
    target_pivot = (
        target_geometry["target_size"][0] / 2 - target_geometry["bbox"][0],
        target_geometry["target_size"][1] / 2 - target_geometry["bbox"][1],
    )
    source_points = _landmarks(source_native_image, source_pivot)
    target_points = _landmarks(target_native_image, target_pivot)
    kernel_weights, affine_weights = _tps_weights(target_points, source_points)
    target_width, target_height = (round(value) for value in target_geometry["target_size"])
    yy, xx = np.mgrid[:target_height, :target_width]
    coordinates = np.column_stack([xx.ravel(), yy.ravel()]).astype(float)
    differences = coordinates[:, None, :] - target_points[None, :, :]
    kernel = _radial_basis(np.linalg.norm(differences, axis=2))
    affine = np.column_stack([np.ones(len(coordinates)), coordinates])
    mapped = kernel @ kernel_weights + affine @ affine_weights
    art = _source_art(project, source_task, image_path, mirror)
    rgb = _sample(np.asarray(art)[..., :3].astype(float), mapped,
                  (art.height, art.width)).reshape(target_height, target_width, 3)
    alpha = _sample(np.asarray(source_native_image.getchannel("A")).astype(float)[..., None],
                    mapped, (source_native_image.height, source_native_image.width))
    alpha = alpha.reshape(target_height, target_width)
    output = Image.fromarray(np.dstack([rgb, alpha]), "RGBA")
    current_joint = _nearest_pixel(output, target_pivot)
    native_joint = _nearest_pixel(target_native_image, target_pivot)
    joint_bridge = False
    if current_joint is not None and native_joint is not None and current_joint != native_joint:
        ImageDraw.Draw(output).line([current_joint, native_joint],
                                    fill=output.getpixel(current_joint), width=1)
        joint_bridge = True
    destination = allocate_part_output(project, task)
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.save(destination, optimize=True)
    task.update({
        "status": "applied",
        "applied_from": str(image_path),
        "production_method": "derived_tps",
        "output_size": list(output.size),
        "target_size": list(output.size),
        "content_box": list(output.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox() or (0, 0, 1, 1)),
        "geometry_mode": "native_tps",
        "derived_from": source_task["id"],
        "deformation_landmarks": len(source_points),
        "joint_bridge": joint_bridge,
    })
    return destination


def bridge_task_joint(project: Path, task: dict[str, Any]) -> bool:
    build = load_json(project / "build.json")
    frame = next(item for item in build["symbols"][task["symbol"]]["frames"]
                 if item["frame"] == task["frame"])
    output = Image.open(project / frame["image"]).convert("RGBA")
    native_image = Image.open(project / task["source_image"]).convert("RGBA")
    geometry = task["native_geometry"]
    native_pivot = (
        geometry["target_size"][0] / 2 - geometry["bbox"][0],
        geometry["target_size"][1] / 2 - geometry["bbox"][1],
    )
    output_pivot = (
        frame["bbox"][2] / 2 - frame["bbox"][0],
        frame["bbox"][3] / 2 - frame["bbox"][1],
    )
    current_joint = _nearest_pixel(output, output_pivot)
    native_joint = _nearest_pixel(native_image, native_pivot)
    if current_joint is None or native_joint is None:
        return False
    desired = (
        round(output_pivot[0] + native_joint[0] - native_pivot[0]),
        round(output_pivot[1] + native_joint[1] - native_pivot[1]),
    )
    if desired == current_joint:
        task["joint_bridge"] = False
        return False
    ImageDraw.Draw(output).line([current_joint, desired], fill=output.getpixel(current_joint), width=1)
    destination = allocate_part_output(project, task)
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.save(destination, optimize=True)
    task["output_size"] = list(output.size)
    task["target_size"] = list(output.size)
    task["content_box"] = list(output.getchannel("A").point(lambda value: 255 if value > 8 else 0).getbbox() or (0, 0, 1, 1))
    task["joint_bridge"] = True
    return True


def _element_local_point(element: dict[str, Any], frame: dict[str, Any], child: dict[str, Any]) -> tuple[float, float]:
    a, b, c, d, tx, ty = element["matrix"]
    center_x, center_y, width, height = frame["bbox"]
    offset_x, offset_y = center_x - width / 2, center_y - height / 2
    determinant = a * d - b * c
    dx = child["matrix"][4] - tx - a * offset_x - c * offset_y
    dy = child["matrix"][5] - ty - b * offset_x - d * offset_y
    return (d * dx - c * dy) / determinant, (a * dy - b * dx) / determinant


def bridge_parent_joint(project: Path, animation_name: str, frame_index: int,
                        child_order: int, rig_root: Path, parent_order: int | None = None) -> bool:
    from .mapping import PART_PARENTS
    from .render import animations, symbol_frame

    child = next(item for item in animations(project)[animation_name]["frames"][frame_index]["elements"]
                 if item["order"] == child_order)
    parent_symbol = PART_PARENTS[child["symbol"]]
    parents = [item for item in animations(project)[animation_name]["frames"][frame_index]["elements"]
               if item["symbol"] == parent_symbol]
    parent = next((item for item in parents if item["order"] == parent_order), None) \
        if parent_order is not None else None
    if parent is None:
        parent = min(parents, key=lambda item: math.dist(item["matrix"][4:6], child["matrix"][4:6]))
    native_child = next(item for item in animations(rig_root)[animation_name]["frames"][frame_index]["elements"]
                        if item["order"] == child_order)
    native_parent = next(item for item in animations(rig_root)[animation_name]["frames"][frame_index]["elements"]
                         if item["order"] == parent["order"])
    build = load_json(project / "build.json")
    native_build = load_json(rig_root / "build.json")
    frame = symbol_frame(build["symbols"][parent["symbol"]], parent["frame"], exact=True)
    native_frame = symbol_frame(native_build["symbols"][native_parent["symbol"]], native_parent["frame"], exact=True)
    output = Image.open(project / frame["image"]).convert("RGBA")
    native_image = Image.open(rig_root / native_frame["image"]).convert("RGBA")
    current_local = _element_local_point(parent, frame, child)
    native_local = _element_local_point(native_parent, native_frame, native_child)
    current_joint = _nearest_pixel(output, current_local)
    native_joint = _nearest_pixel(native_image, native_local)
    if current_joint is None or native_joint is None:
        return False
    desired = (
        round(current_local[0] + native_joint[0] - native_local[0]),
        round(current_local[1] + native_joint[1] - native_local[1]),
    )
    tasks = load_json(project / "parts.json")
    task = next(item for item in tasks["parts"]
                if item["symbol"] == parent["symbol"] and item["frame"] == parent["frame"])
    changed = desired != current_joint
    if changed:
        old_pivot = (
            output.width / 2 - frame["bbox"][0],
            output.height / 2 - frame["bbox"][1],
        )
        left = max(0, 4 - min(current_joint[0], desired[0]))
        top = max(0, 4 - min(current_joint[1], desired[1]))
        right = max(0, max(current_joint[0], desired[0]) + 5 - output.width)
        bottom = max(0, max(current_joint[1], desired[1]) + 5 - output.height)
        if left or top or right or bottom:
            expanded = Image.new("RGBA", (output.width + left + right, output.height + top + bottom))
            expanded.paste(output, (left, top), output)
            output = expanded
            current_joint = (current_joint[0] + left, current_joint[1] + top)
            desired = (desired[0] + left, desired[1] + top)
            frame["bbox"] = [
                output.width / 2 - (old_pivot[0] + left),
                output.height / 2 - (old_pivot[1] + top),
                float(output.width), float(output.height),
            ]
        ImageDraw.Draw(output).line([current_joint, desired], fill=output.getpixel(current_joint), width=1)
        destination = allocate_part_output(project, task)
        destination.parent.mkdir(parents=True, exist_ok=True)
        output.save(destination, optimize=True)
        frame["image"] = task["target_image"]
        task["target_size"] = list(output.size)
        task["output_size"] = list(output.size)
        task["content_box"] = list(output.getchannel("A").getbbox() or (0, 0, 1, 1))
    bridges = task.setdefault("parent_joint_bridges", [])
    evidence = {"animation": animation_name, "frame": frame_index, "child_order": child_order}
    if evidence not in bridges:
        bridges.append(evidence)
    write_json(project / "parts.json", tasks)
    write_json(project / "build.json", build)
    return desired != current_joint
