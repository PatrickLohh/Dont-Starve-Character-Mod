from __future__ import annotations

import base64
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

from .artguard import allocate_output, assert_output_available, assert_references_allowed, record_generated
from .extract import safe_name, write_json
from .hunyuan import _data_url
from .klei import load_json
from .production import PART_ROLES, PART_RULES, _generation_size, _reference_path, _style


DEFAULT_QWEN_SECRET = Path("secrets/qwen.local.json")
DIRECTIONS = {
    "front": {"label": "正面", "seed_offset": 0},
    "side": {"label": "严格右侧面，只允许单眼和单耳，鼻子与脸朝右", "seed_offset": 101},
    "back": {"label": "严格背面，不画眼睛、鼻子、嘴或任何正面五官", "seed_offset": 202},
}


def _request_json(url: str, api_key: str, payload: dict[str, Any], timeout: int) -> tuple[dict[str, Any], str | None]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8")), response.headers.get("x-request-id")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:2000]
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise RuntimeError(f"Qwen API HTTP {error.code}: {body}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 3:
                reason = error.reason if isinstance(error, urllib.error.URLError) else error
                raise RuntimeError(f"Qwen API connection failed: {reason}") from error
        time.sleep(2 ** attempt)
    raise RuntimeError("Qwen API request failed")


def generate_qwen_edit(
    prompt: str,
    references: list[Path],
    output: Path,
    secret_file: Path = DEFAULT_QWEN_SECRET,
    size: str = "1024x1024",
    seed: int = 20261208,
    negative_prompt: str = "",
    character: str | None = None,
    session: str | None = None,
    dry_run: bool = False,
    prompt_extend: bool = True,
) -> Path:
    output = allocate_output(output)
    assert_output_available(output)
    assert_references_allowed(references, character)
    secret = json.loads(secret_file.read_text(encoding="utf-8"))
    model = secret.get("model", "qwen-image-3.0-pro")
    endpoint = secret["base_url"].rstrip("/") + "/images/generations"
    if dry_run:
        print(json.dumps({
            "dry_run": True,
            "endpoint": endpoint,
            "model": model,
            "size": size,
            "seed": seed,
            "session": session,
            "reference_count": len(references),
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "output": str(output),
        }, ensure_ascii=False, indent=2))
        return output
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "image": [_data_url(path) for path in references],
        "n": 1,
        "size": size,
        "response_format": "b64_json",
        "watermark": False,
        "prompt_extend": prompt_extend,
        "seed": seed,
    }
    if negative_prompt:
        payload["negative_prompt"] = negative_prompt
    response, request_id = _request_json(endpoint, secret["api_key"], payload, int(secret.get("timeout_seconds", 300)))
    try:
        encoded = response["data"][0]["b64_json"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError(f"Qwen response contains no image: {response.get('error', response)}") from error
    image = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGBA")
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)
    write_json(output.with_suffix(".json"), {
        "model": model,
        "size": size,
        "seed": seed,
        "session": session,
        "character": character,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "references": [str(path) for path in references],
        "request_id": request_id,
        "usage": response.get("usage"),
        "generated_size": list(image.size),
    })
    record_generated(output, references, session, character)
    print(f"已保存生成图: {output} ({image.width}x{image.height})")
    return output


def generate_qwen_masters(
    root: Path,
    name: str,
    secret_file: Path = DEFAULT_QWEN_SECRET,
    views: list[str] | None = None,
    dry_run: bool = False,
) -> None:
    project = root / name
    config = load_json(project / "project.json")
    style = _style(root, name)
    structure_map = config.get("qwen_structure_references", {})
    identity = [_reference_path(project, value) for value in config.get("qwen_identity_references", [])]
    base_seed = int(config.get("qwen_seed", 20261208))
    for direction, info in DIRECTIONS.items():
        if views and direction not in views:
            continue
        if direction not in structure_map:
            raise KeyError(f"Missing Qwen structure reference: {direction}")
        structure = _reference_path(project, structure_map[direction])
        references = [structure, *identity]
        prompt = (
            f"{style['master_prompt']}\n"
            "仅进行外观编辑，禁止语义重构、重新构图或重新设计人体。"
            "第一张图所有角色轮廓与关键点的像素位置必须保持：头顶、下巴、肩、肘、腕、髋、膝、踝、脚底和双手，"
            "不得放大或缩小头部，不得改变头身比，不得移动任何关节，不得添加或删除肢体。"
            + config.get("qwen_identity_prompt", "后续图片只提供绫波丽的原始身份、简洁红瞳、浅青蓝短发、两侧接口与水手服。")
            + f"当前朝向：{info['label']}。\n"
            f"角色身份与设计：{config['concept']}\n"
            "只替换角色身份外观、线条、配色和服装材质，保持原图结构、握拳和动画关节。"
        )
        output = project / "qwen_raw" / f"{direction}.png"
        output = generate_qwen_edit(
            prompt,
            references,
            output,
            secret_file,
            config.get("master_size", "1024x1024"),
            base_seed + info["seed_offset"],
            style.get("negative_prompt", ""),
            character=name,
            session=f"{name}-qwen-image-3.0-pro-redraw",
            dry_run=dry_run,
            prompt_extend=config.get("qwen_prompt_extend", False),
        )
        config.setdefault("qwen_views", {})[direction] = output.relative_to(project).as_posix()
        config["master_source"] = "qwen"
        write_json(project / "project.json", config)


def generate_qwen_parts(
    root: Path,
    name: str,
    part_ids: list[str],
    secret_file: Path = DEFAULT_QWEN_SECRET,
    dry_run: bool = False,
) -> None:
    project = root / name
    config = load_json(project / "project.json")
    tasks = load_json(project / "parts.json")["parts"]
    by_id = {task["id"]: task for task in tasks}
    missing = set(part_ids) - set(by_id)
    if missing:
        raise KeyError(f"Unknown parts: {', '.join(sorted(missing))}")
    style = _style(root, name)
    reference_map = config.get("part_reference_map", {})
    colour_notes = config.get("part_color_notes", {})
    for index, part_id in enumerate(part_ids):
        task = by_id[part_id]
        symbol = task["symbol"]
        references = [project / task["source_image"]]
        part_references = config.get("part_reference_overrides", {}).get(part_id, reference_map.get(symbol, []))
        references.extend(_reference_path(project, value) for value in part_references)
        if symbol in {"hair", "hair_hat", "headbase", "headbase_hat", "face", "cheeks"}:
            references.append(project / "references" / "sailor-face.png")
        elif symbol in {"torso", "torso_pelvis"} and part_id not in config.get("part_identity_overrides", {}):
            references.append(project / "references" / "sailor-identity-detail.png")
        colour = config.get("part_color_overrides", {}).get(part_id, colour_notes.get(symbol, "服从原生部件的配色"))
        prompt = (
            "只对第一张原生透明 sprite 做局部描改，不生成完整人物，不重新设计身体结构。"
            f"当前唯一目标是 {task['role']}（{symbol}，帧 {task['frame']}）。"
            f"严格保持该部件的外轮廓、方向、关节连接端、透明画布和枢轴，不改变任何连接位置。"
            f"部件边界：{PART_RULES.get(symbol, '只能包含当前部件，不能包含相邻部位')}。"
            "使用1995年EVA TV清淡赛璐璐、干净细描线和少量平淡阴影，保持原生饥荒小尺寸可读性。"
            f"当前部件配色：{colour}。"
            "输出只有当前一个部件，纯白均匀背景，无其他身体部分、完整人物、辅助线、文字、水印或边框。"
        )
        if symbol == "hand":
            prompt += "手必须与原生帧同方向握拳，四指收拢，禁止张开五指或摊开手掌。"
        if symbol == "hair":
            prompt += "必须是齐颌短发：刘海接近眉毛，两侧发梢到下颌，头顶圆润，禁止向上蓬松或竖起的 wig 感；两侧保留黑灰接口饰件。"
        if symbol == "hair" and task["frame"] == 2:
            prompt += "这是纯背面后脑发片，整片头发连续覆盖后脑，只有下缘露出颈部。绝对禁止脸洞、脸部开口、刘海框、正面鬓角或任何五官。"
        if symbol == "face":
            prompt += "只画简洁深红瞳、小鼻小嘴，眼睛略小略窄，禁止心形高光、粗睫毛和夸张表情。"
        hint = config.get("part_hints", {}).get(part_id, "")
        if hint:
            prompt += f"本帧附加要求：{hint}。"
        output = project / "qwen_parts" / f"{safe_name(symbol)}-{task['frame']:04d}.png"
        generate_qwen_edit(
            prompt,
            references,
            output,
            secret_file,
            _generation_size(task, style["part_long_side"]),
            int(config.get("qwen_seed", 20261208)) + index * 37,
            style.get("negative_prompt", "") + "、完整人物、其他身体部分、相邻部件",
            character=name,
            session=f"{name}-qwen-part-redraw",
            dry_run=dry_run,
            prompt_extend=config.get("qwen_prompt_extend", False),
        )


def generate_qwen_head(
    root: Path,
    name: str,
    secret_file: Path = DEFAULT_QWEN_SECRET,
    dry_run: bool = False,
    view: str = "front",
) -> Path:
    if view not in DIRECTIONS:
        raise ValueError(f"Unknown head view: {view}")
    project = root / name
    config = load_json(project / "project.json")
    direction_prompt = {
        "front": "严格正面，双眼与双耳结构清楚。",
        "side": "严格右侧面，只允许单眼和单耳，鼻子与脸朝右，禁止对称正面。",
        "back": "严格背面，不画眼睛、鼻子、嘴或任何正面五官。",
    }[view]
    prompt = (
        "独立绘制一个大头娃娃风格的完整角色头部，不包含身体，不参考Wilson的头形。"
        "头部轮廓必须圆润宽大、额头饱满、下巴短而圆，不能画成成人瓜子脸、长脸或写实美少女头像。"
        "角色身份固定为绫波丽：浅青蓝齐颌短发、两侧黑灰接口、简洁深红瞳、安静平淡的小鼻小嘴。"
        "五官在大头娃娃脸上要小巧、简洁、低强度，不要心形或星形高光，不要粗睫毛和重腮红。"
        "使用1995年EVA TV清淡赛璐璐与干净细线，保持精致发丝和明确的原生Mod式Q版轮廓。"
        "其他成功角色Mod只提供大头娃娃的造型、正脸比例和小尺寸可读性，不复制其花饰、眼睛或身份。"
        f"{direction_prompt}输出只有头部和必要的颈部接口，纯白均匀背景，无身体、衣服、文字、水印或边框。"
    )
    references = [
        _reference_path(project, f"work/references/character-mod-proportions/rien/{view}.png"),
    ]
    if view != "back":
        references.insert(0, _reference_path(project, f"work/references/character-mod-proportions/pinkwitch/{view}.png"))
    output = generate_qwen_edit(
        prompt,
        references,
        project / "qwen_head" / f"{view}.png",
        secret_file,
        "1024x1024",
        int(config.get("qwen_seed", 20261208)) + 500 + DIRECTIONS[view]["seed_offset"],
        "现代萌系、巨大眼睛、心形高光、粗睫毛、重腮红、Wilson、身体、文字、水印",
        character=name,
        session=f"{name}-qwen-independent-head",
        dry_run=dry_run,
        prompt_extend=config.get("qwen_prompt_extend", False),
    )
    config.setdefault("qwen_head_views", {})[view] = output.relative_to(project).as_posix()
    write_json(project / "project.json", config)
    return output
