from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .hunyuan import _data_url


DEFAULT_VISION_SECRET = Path("secrets/vision.local.json")


def vision_available(secret_file: Path = DEFAULT_VISION_SECRET) -> bool:
    if not secret_file.is_file():
        return False
    try:
        config = json.loads(secret_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return all(config.get(key) for key in ("api_key", "base_url", "model"))


def _request(url: str, api_key: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:1000]
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"视觉服务返回 HTTP {error.code}: {body}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 2:
                reason = error.reason if isinstance(error, urllib.error.URLError) else error
                raise RuntimeError(f"无法连接视觉服务: {reason}") from error
        time.sleep(2 ** attempt)
    raise RuntimeError("视觉服务请求失败")


def _response_text(response: dict[str, Any]) -> str:
    content = response["choices"][0]["message"]["content"]
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(item.get("text", "") for item in content if isinstance(item, dict))
    raise ValueError("视觉服务没有返回文本")


def _json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        stripped = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("视觉服务没有返回 JSON 对象")
    result = json.loads(stripped[start:end + 1])
    if not isinstance(result, dict):
        raise ValueError("视觉服务返回的不是 JSON 对象")
    return result


def analyze_master(
    image_path: Path,
    direction: str,
    seed_templates: dict[str, list[float] | None],
    secret_file: Path = DEFAULT_VISION_SECRET,
    dry_run: bool = False,
) -> dict[str, Any]:
    secret = json.loads(secret_file.read_text(encoding="utf-8"))
    endpoint = secret["base_url"].rstrip("/") + "/chat/completions"
    direction_label = {"front": "正面", "side": "右侧面", "back": "背面"}[direction]
    keys = list(seed_templates)
    prompt = (
        f"分析这张{direction_label}完整角色母版，只读取图片，不修改、不生成图片。"
        "为离线拆件标定每个指定部件内部的一个代表点。坐标使用相对于整张图片宽高的归一化值，"
        "x 向右、y 向下，范围均为 0 到 1。点必须落在对应部件可见区域内，不要放在轮廓线、相邻部件或背景上。"
        "完全被遮挡的部件返回 null。另给出头顶到颈线的距离占可见角色总高的 head_crop_ratio。"
        "只返回 JSON 对象，格式为 {\"seeds\": {键: [x, y] 或 null}, \"head_crop_ratio\": 数值}。"
        f"必须且只能包含这些 seeds 键：{json.dumps(keys, ensure_ascii=False)}"
    )
    payload = {
        "model": secret["model"],
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": _data_url(image_path)}},
            ],
        }],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    if dry_run:
        return {"endpoint": endpoint, "model": secret["model"], "payload": payload}
    response = _request(endpoint, secret["api_key"], payload, int(secret.get("timeout_seconds", 120)))
    result = _json_object(_response_text(response))
    seeds = result.get("seeds")
    if not isinstance(seeds, dict) or set(seeds) != set(keys):
        raise ValueError("视觉服务返回的部件关键点不完整")
    for key, value in seeds.items():
        if value is None:
            continue
        if (not isinstance(value, list) or len(value) != 2
                or any(not isinstance(number, (int, float)) or not 0 <= number <= 1 for number in value)):
            raise ValueError(f"视觉服务返回了无效关键点: {key}")
    ratio = result.get("head_crop_ratio")
    if not isinstance(ratio, (int, float)) or not 0.4 <= ratio <= 0.85:
        raise ValueError("视觉服务返回了无效颈线比例")
    return {"seeds": seeds, "head_crop_ratio": ratio, "source": "cloud"}
