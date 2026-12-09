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
from .extract import write_json


DEFAULT_SECRET = Path("secrets/hunyuan.local.json")


def _data_url(path: Path) -> str:
    with Image.open(path) as image:
        fmt = (image.format or "PNG").lower()
        if fmt == "jpg":
            fmt = "jpeg"
        if fmt not in ("png", "jpeg"):
            raise ValueError(f"Unsupported reference image format: {path}")
        data = path.read_bytes()
        if len(data) > 20 * 1024 * 1024:
            buffer = io.BytesIO()
            image.convert("RGBA" if fmt == "png" else "RGB").save(buffer, format="PNG", optimize=True)
            data = buffer.getvalue()
            fmt = "png"
    if len(data) > 20 * 1024 * 1024:
        raise ValueError(f"Reference image exceeds 20 MB after PNG encoding: {path}")
    return f"data:image/{fmt};base64,{base64.b64encode(data).decode('ascii')}"


def _request_json(url: str, api_key: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:2000]
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise RuntimeError(f"Hunyuan API HTTP {error.code}: {body}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 3:
                raise RuntimeError(f"Hunyuan API connection failed: {error.reason if isinstance(error, urllib.error.URLError) else error}") from error
        time.sleep(2 ** attempt)
    raise RuntimeError("Hunyuan API request failed")


def generate_image(
    prompt: str,
    references: list[Path],
    output: Path,
    secret_file: Path = DEFAULT_SECRET,
    size: str | None = None,
    seed: int = 0,
    session: str | None = None,
    dry_run: bool = False,
    character: str | None = None,
) -> Path:
    output = allocate_output(output)
    assert_output_available(output)
    assert_references_allowed(references, character)
    secret = json.loads(secret_file.read_text(encoding="utf-8"))
    model = secret.get("model", "hy-image-v3.5-preview")
    endpoint = secret.get("endpoint", "https://tokenhub.tencentmaas.com/v1/wand/hunyuan-image/v35-generation")
    if size:
        width, height = (int(value) for value in size.lower().split("x", 1))
        if not (256 <= width <= 8192 and 256 <= height <= 8192 and width * height <= 16777216):
            raise ValueError(f"Invalid Hy-Image-3.5 size: {size}")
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
            "output": str(output),
        }, ensure_ascii=False, indent=2))
        return output
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    content.extend({"type": "image_url", "image_url": {"url": _data_url(path)}} for path in references)
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "resize_max_pixels": 1048576,
    }
    if size:
        payload["size"] = size
    if seed:
        payload["seed"] = seed
    if session:
        payload["session"] = session

    response = _request_json(endpoint, secret["api_key"], payload, int(secret.get("timeout_seconds", 300)))
    try:
        image_info = response["choices"][0]["delta"]["image"]
        image_url = image_info["url"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError(f"Hunyuan response contains no final image: {response.get('error', response)}") from error
    with urllib.request.urlopen(image_url, timeout=120) as result:
        encoded = result.read()
    image = Image.open(io.BytesIO(encoded)).convert("RGBA")
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)
    write_json(output.with_suffix(".json"), {
        "model": model,
        "size": size,
        "seed": seed,
        "session": session,
        "character": character,
        "prompt": prompt,
        "references": [str(path) for path in references],
        "request_id": response.get("request_id", response.get("id")),
        "usage": response.get("tokenhub_usage", response.get("usage")),
        "generated_size": list(image.size),
    })
    record_generated(output, references, session, character)
    print(f"已保存生成图: {output} ({image.width}x{image.height})")
    return output
