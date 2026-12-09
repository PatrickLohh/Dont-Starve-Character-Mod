from __future__ import annotations

import base64
import io
import json
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from .cloudvision import _json_object, _request, _response_text
from .extract import write_json
from .klei import load_json
from .production import _remove_edge_background


DEFAULT_VISION_SECRET = Path("secrets/qwen.local.json")


def analyze_part_polygons(
    image_path: Path,
    direction: str,
    seed_templates: dict[str, list[int] | None],
    symbol_labels: dict[str, str],
    secret_file: Path = DEFAULT_VISION_SECRET,
    dry_run: bool = False,
    head_crop_ratio: float = 0.60,
) -> dict[str, Any]:
    secret = json.loads(secret_file.read_text(encoding="utf-8"))
    model = secret.get("vision_model", "qwen3-vl-plus")
    endpoint = secret["base_url"].rstrip("/") + "/chat/completions"
    with Image.open(image_path) as image:
        source = image.convert("RGB")
    width, height = source.size
    transparent = _remove_edge_background(source, 32)
    content = transparent.getchannel("A").getbbox() or (0, 0, width, height)
    neck_y = content[1] + (content[3] - content[1]) * head_crop_ratio
    crop_box = (
        max(0, content[0] - 24), max(0, round(neck_y) - 24),
        min(width, content[2] + 24), min(height, content[3] + 24),
    )
    body = source.crop(crop_box)
    enlarge = min(3.0, 1536 / max(body.size))
    if enlarge > 1:
        body = body.resize(
            (round(body.width * enlarge), round(body.height * enlarge)),
            Image.Resampling.LANCZOS,
        )
    buffer = io.BytesIO()
    body.save(buffer, format="PNG")
    body_url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    crop_width, crop_height = crop_box[2] - crop_box[0], crop_box[3] - crop_box[1]
    aliases = {f"p{index:02d}": key for index, key in enumerate(seed_templates, 1)}
    hints = []
    for alias, key in aliases.items():
        seed = seed_templates[key]
        symbol = key.split("/")[0]
        point = None
        if seed is not None:
            normalized = [
                (seed[0] - crop_box[0]) / crop_width,
                (seed[1] - crop_box[1]) / crop_height,
            ]
            if all(0 <= value <= 1 for value in normalized):
                point = [round(value, 4) for value in normalized]
        hints.append({"id": alias, "part": symbol_labels.get(symbol, symbol), "approximate_point": point})
    direction_label = {"front": "正面", "side": "右侧面", "back": "背面"}[direction]
    prompt = (
        f"分析这张{direction_label}角色的身体局部放大图，为饥荒原生动画拆件标定像素区域。"
        "只读取图片并输出坐标，不生成或修改图片。输入清单里的每个 id 都是一个独立部件实例。"
        "必须逐个输出全部 id；即使左右两侧属于同一类型，也绝不能合并成一个键。"
        "所有部件多边形的并集必须完整覆盖图中全部可见身体，尤其不能漏掉白色衣服、肩部、袖口、握拳和鞋。"
        "不要只描深色区域，不要为了避开邻接部件而留下空隙；关节接缝允许重叠少量像素。"
        "torso 包含颈部以下的上躯干，torso_pelvis 包含腰臀；arm_upper 包含肩到肘（含肩部衣袖），"
        "arm_lower 包含肘到腕（含袖口），hand 是完整握拳，leg 是髋到踝，foot 是完整鞋脚。"
        "完全被遮挡的部件才输出 null。坐标均使用相对于这张局部图宽高的归一化值，x 向右、y 向下，范围 0 到 1。"
        "每个多边形使用 8 到 24 个按真实外轮廓顺序排列的顶点，不重复闭合点，坐标保留至少 4 位小数。"
        "还要给出该部件与父部件连接的关节点：arm_upper 取肩点，arm_lower 取肘点，hand 取腕点，"
        "leg 取髋点，foot 取踝点，torso_pelvis 取与躯干上段的连接点，torso 取腰部参考原点。"
        "关节点必须位于该部件实际连接端附近，不能取几何中心。"
        "输出严格 JSON：{\"parts\": {p01: [[x, y], ...] 或 null}, \"joints\": {p01: [x, y] 或 null}}。"
        "两个对象必须且只能包含输入清单中的全部 id，不要使用部件类型作为键。"
        f"部件及近似参考点：{json.dumps(hints, ensure_ascii=False)}"
    )
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": body_url}},
            ],
        }],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    if dry_run:
        return {"endpoint": endpoint, "model": model, "payload": payload, "crop_box": crop_box}
    response = _request(endpoint, secret["api_key"], payload, int(secret.get("timeout_seconds", 180)))
    result = _json_object(_response_text(response))
    parts = result.get("parts")
    joints = result.get("joints")
    if not isinstance(parts, dict) or set(parts) != set(aliases):
        actual = list(parts) if isinstance(parts, dict) else type(parts).__name__
        raise ValueError(f"视觉服务返回的部件区域不完整: expected={list(aliases)}, actual={actual}")
    if not isinstance(joints, dict) or set(joints) != set(aliases):
        actual = list(joints) if isinstance(joints, dict) else type(joints).__name__
        raise ValueError(f"视觉服务返回的关节点不完整: expected={list(aliases)}, actual={actual}")

    def full_point(point: list[float]) -> list[float]:
        return [
            (crop_box[0] + point[0] * crop_width) / width,
            (crop_box[1] + point[1] * crop_height) / height,
        ]

    converted_parts = {}
    for alias, polygon in parts.items():
        key = aliases[alias]
        if polygon is None:
            converted_parts[key] = None
            continue
        if not isinstance(polygon, list) or not 6 <= len(polygon) <= 24:
            raise ValueError(f"视觉服务返回了无效部件多边形: {key}")
        for point in polygon:
            if (not isinstance(point, list) or len(point) != 2
                    or any(not isinstance(value, (int, float)) or not 0 <= value <= 1 for value in point)):
                raise ValueError(f"视觉服务返回了无效多边形坐标: {key}")
        converted_parts[key] = [full_point(point) for point in polygon]
    converted_joints = {}
    for alias, point in joints.items():
        key = aliases[alias]
        if point is None:
            converted_joints[key] = None
            continue
        if (not isinstance(point, list) or len(point) != 2
                or any(not isinstance(value, (int, float)) or not 0 <= value <= 1 for value in point)):
            raise ValueError(f"视觉服务返回了无效关节点: {key}")
        converted_joints[key] = full_point(point)
    return {
        "parts": converted_parts,
        "joints": converted_joints,
        "model": model,
        "crop_box": list(crop_box),
    }


def materialize_part_layers(
    project: Path,
    direction: str,
    analysis: dict[str, Any],
) -> dict[str, Any]:
    from .artguard import mark_deprecated

    config = load_json(project / "project.json")
    master_path = project / config["master_views"][direction]
    master = _remove_edge_background(Image.open(master_path).convert("RGB"), 32)
    output_dir = project / "layers_vision" / direction / uuid.uuid4().hex[:12]
    output_dir.mkdir(parents=True, exist_ok=True)
    layers = {}
    union = Image.new("L", master.size, 0)
    from PIL import ImageChops
    for key, polygon in analysis["parts"].items():
        if polygon is None:
            layers[key] = None
            continue
        mask = Image.new("L", master.size, 0)
        points = [(round(point[0] * master.width), round(point[1] * master.height)) for point in polygon]
        ImageDraw.Draw(mask).polygon(points, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(0.6))
        union = ImageChops.lighter(union, mask)
        layer = master.copy()
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        filename = key.replace("/", "-").replace("#", "-") + ".png"
        output = output_dir / filename
        layer.save(output, optimize=True)
        layers[key] = output.relative_to(project).as_posix()
    content = master.getchannel("A").getbbox()
    head_path = project / config.get("master_head_views", {}).get(direction, "")
    if content and head_path.is_file():
        with Image.open(head_path) as head:
            neck_y = content[1] + head.height
    elif content:
        ratio = float(config.get("master_head_crop_ratio", 0.60))
        neck_y = content[1] + round((content[3] - content[1]) * ratio)
    else:
        neck_y = 0
    expected = master.getchannel("A").point(lambda value: 255 if value > 8 else 0)
    ImageDraw.Draw(expected).rectangle((0, 0, master.width, neck_y), fill=0)
    union = ImageChops.multiply(union.point(lambda value: 255 if value > 8 else 0), expected)
    body_pixels = expected.histogram()[255]
    covered_pixels = union.histogram()[255]
    coverage = covered_pixels / body_pixels if body_pixels else 0.0
    minimum = float(config.get("vision_min_body_coverage", 0.90))
    joints = {
        key: None if point is None else [round(point[0] * master.width), round(point[1] * master.height)]
        for key, point in analysis["joints"].items()
    }
    report = {
        "direction": direction,
        "master": config["master_views"][direction],
        "model": analysis.get("model"),
        "crop_box": analysis.get("crop_box"),
        "parts": analysis["parts"],
        "joints": joints,
        "layers": layers,
        "body_coverage": round(coverage, 4),
        "minimum_body_coverage": minimum,
        "status": "pass" if coverage >= minimum else "rejected_incomplete_coverage",
    }
    write_json(output_dir / "analysis.json", report)
    if coverage < minimum:
        mark_deprecated(
            [project / relative for relative in layers.values() if relative],
            f"视觉拆件身体覆盖率仅 {coverage:.2%}，低于 {minimum:.0%}，永久弃用该组拆件",
        )
        raise ValueError(
            f"视觉拆件身体覆盖率不足: {direction} {coverage:.2%} < {minimum:.0%}; "
            f"报告: {output_dir / 'analysis.json'}"
        )
    config.setdefault("master_part_layers", {})[direction] = layers
    config.setdefault("master_part_joints", {})[direction] = joints
    write_json(project / "project.json", config)
    return report
