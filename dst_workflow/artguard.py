from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "style" / "art_lifecycle.json"


def _load() -> dict[str, Any]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _key(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def _entry(path: Path) -> dict[str, Any] | None:
    return _load().get("entries", {}).get(_key(path))


def _generated_metadata(path: Path) -> dict[str, Any] | None:
    metadata_path = path.with_suffix(".json")
    if not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if "prompt" in metadata and "generated_size" in metadata:
        return metadata
    return None


def allocate_output(output: Path) -> Path:
    if not output.exists() and _entry(output) is None:
        return output
    stem = re.sub(r"(?:-r\d{2})+$", "", output.stem)
    for number in range(2, 10000):
        candidate = output.with_name(f"{stem}-r{number:02d}{output.suffix}")
        if not candidate.exists() and _entry(candidate) is None:
            return candidate
    raise RuntimeError(f"无法分配新的图片输出路径: {_key(output)}")


def assert_references_allowed(references: list[Path], character: str | None = None) -> None:
    for path in references:
        entry = _entry(path)
        metadata = _generated_metadata(path)
        if entry:
            status = entry.get("status")
            if status != "accepted":
                raise RuntimeError(f"参考图未验收或已永久弃用 ({status}): {_key(path)}: {entry.get('reason', '')}")
            digest = entry.get("sha256")
            if digest and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"已验收参考图内容发生变化，需要重新验收: {_key(path)}")
        elif metadata is not None:
            raise RuntimeError(f"AI 参考图未登记为 accepted，默认 pending_review: {_key(path)}")
        reference_character = (entry or {}).get("character") or (metadata or {}).get("character")
        if character and reference_character == character:
            raise RuntimeError(f"禁止同一角色参考自身 AI 图反复修改: {character}: {_key(path)}")


def is_deprecated(path: Path) -> bool:
    entry = _entry(path)
    return bool(entry and entry.get("status") in ("deprecated", "rejected"))


def assert_output_available(output: Path) -> None:
    entry = _entry(output)
    if entry and entry.get("status") in ("deprecated", "rejected"):
        raise RuntimeError(f"弃用输出路径不可覆盖或复用: {_key(output)}: {entry.get('reason', '')}")
    if output.is_file() and _generated_metadata(output) is not None:
        raise RuntimeError(f"已有 AI 图不可覆盖，请使用新的输出文件名: {_key(output)}")


def record_generated(output: Path, references: list[Path], session: str | None,
                     character: str | None = None) -> None:
    registry = _load()
    key = _key(output)
    previous = registry.get("entries", {}).get(key)
    if previous and previous.get("status") == "deprecated":
        raise RuntimeError(f"永久弃用记录不可被新生成覆盖: {key}")
    registry.setdefault("entries", {})[key] = {
        "status": "pending_review",
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "session": session,
        "character": character,
        "references": [_key(path) for path in references],
    }
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mark_accepted(paths: list[Path]) -> None:
    registry = _load()
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)
        key = _key(path)
        entry = registry.setdefault("entries", {}).setdefault(key, {})
        if entry.get("status") == "deprecated":
            raise RuntimeError(f"永久弃用图片不可恢复验收: {key}")
        entry["status"] = "accepted"
        entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        entry.pop("reason", None)
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mark_deprecated(paths: list[Path], reason: str) -> None:
    registry = _load()
    for path in paths:
        key = _key(path)
        entry = registry.setdefault("entries", {}).setdefault(key, {})
        if entry.get("status") == "deprecated":
            continue
        entry["status"] = "deprecated"
        entry["reason"] = reason
        if path.is_file():
            entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
