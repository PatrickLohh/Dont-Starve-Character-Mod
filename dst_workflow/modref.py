from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image

from .extract import (
    DEFAULT_ANIMATIONS,
    DEFAULT_GAME_DIR,
    _append_atlases,
    _export_sprites,
    _read_archive,
    safe_name,
    write_json,
)
from .klei import decode_ktex, parse_anim, parse_build
from .render import proportion_metrics, render_review
from .runtime import (
    LIMB_RUNTIME_KIND,
    RUNTIME_FILE,
    RUNTIME_KIND,
    load_runtime,
    parse_headlayers,
    parse_posemap,
)


GAMEPLAY_PREFIXES = ("idle", "run_loop", "punch", "atk", "walk")


def _game_anim_dir(game_dir: Path) -> Path:
    return game_dir / "data" / "anim"


def _native_build(game_dir: Path) -> dict[str, Any]:
    archive = _game_anim_dir(game_dir) / "wilson.zip"
    if not archive.is_file():
        raise FileNotFoundError(f"Native character archive not found: {archive}")
    with zipfile.ZipFile(archive) as zipped:
        return parse_build(zipped.read("build.bin"))


def _native_animations(game_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for pack in DEFAULT_ANIMATIONS:
        archive = _game_anim_dir(game_dir) / f"{pack}.zip"
        if not archive.is_file():
            continue
        with zipfile.ZipFile(archive) as zipped:
            result[pack] = parse_anim(zipped.read("anim.bin"))
    if not result:
        raise FileNotFoundError(f"No native animation packs under {_game_anim_dir(game_dir)}")
    return result


def _mod_animations(members: dict[str, bytes]) -> dict[str, Any] | None:
    if "anim.bin" not in members:
        return None
    return parse_anim(members["anim.bin"])


def _gameplay_names(animation: dict[str, Any]) -> set[str]:
    return {
        item["full_name"]
        for item in animation["animations"]
        if item["full_name"].startswith(GAMEPLAY_PREFIXES)
    }


def _content_box(path: Path) -> list[int] | None:
    with Image.open(path) as image:
        box = image.getchannel("A").getbbox()
    return list(box) if box else None


def extract_bigportrait(mod_dir: Path, output: Path, character: str) -> dict[str, Any] | None:
    portrait_dir = mod_dir / "bigportraits"
    candidates = sorted(
        path for path in portrait_dir.glob("*.xml")
        if not path.stem.endswith("_none") and path.with_suffix(".tex").is_file()
    )
    if not candidates:
        return None
    xml_path = next((path for path in candidates if path.stem == character), candidates[0])
    root = ET.parse(xml_path).getroot()
    element = root.find(".//Element")
    if element is None:
        raise ValueError(f"Portrait atlas has no Element: {xml_path}")
    uv = [float(element.attrib[key]) for key in ("u1", "u2", "v1", "v2")]
    image, texture_info = decode_ktex(xml_path.with_suffix(".tex").read_bytes())
    u1, u2, v1, v2 = uv
    box = (
        round(u1 * image.width), round((1 - v2) * image.height),
        round(u2 * image.width), round((1 - v1) * image.height),
    )
    portrait = image.crop(box)
    output.mkdir(parents=True, exist_ok=True)
    image.save(output / "portrait-full.png", optimize=True)
    portrait.save(output / "portrait.png", optimize=True)
    result = {
        "source": str(xml_path),
        "element": element.attrib.get("name"),
        "uv": uv,
        "texture": texture_info,
        "content_size": list(portrait.size),
    }
    write_json(output / "portrait.json", result)
    return result


def _append_build(
    project: Path, build: dict[str, Any], archive: Path, source_name: str
) -> list[str]:
    """Merge another build archive into the project without clobbering symbols."""
    members = _read_archive(archive)
    extra = parse_build(members["build.bin"])
    atlas_images: list[Image.Image] = []
    _append_atlases(extra, members, source_name, project, atlas_images)
    added: list[str] = []
    for symbol_name, symbol in extra["symbols"].items():
        if symbol_name in build["symbols"]:
            continue
        for frame in symbol["frames"]:
            frame["source_build"] = source_name
        build["symbols"][symbol_name] = symbol
        added.append(symbol_name)
    build["atlases"].extend(extra["atlases"])
    _export_sprites(extra, project, atlas_images, only_new=set(added))
    return added


def _append_equipment(
    project: Path, game_dir: Path, build: dict[str, Any], equipment: str
) -> list[str]:
    """Add a native equipment build so weapon animations show the weapon."""
    archive = game_dir / "data" / "anim" / f"swap_{equipment}.zip"
    if not archive.is_file():
        return []
    return _append_build(project, build, archive, f"swap_{equipment}")


def _first(paths: list[Path]) -> Path | None:
    return paths[0] if paths else None


def _parse_limb_groups(text: str) -> dict[str, list[str]]:
    """Parse a Lua `limb_groups = { arms = { "a", "b" }, ... }` table."""
    match = re.search(r"limb_groups\s*=\s*\{(.*?)\n\}", text, re.S)
    if not match:
        return {}
    groups: dict[str, list[str]] = {}
    for name, body in re.findall(r"(\w+)\s*=\s*\{([^{}]*)\}", match.group(1)):
        symbols = re.findall(r'"([^"]+)"', body)
        if symbols:
            groups[name] = symbols
    return groups


def _default_tint(path: Path) -> list[float] | None:
    """The single non-identity `SetMultColour` a character prefab applies."""
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="ignore")
    values: set[tuple[float, ...]] = set()
    for match in re.finditer(r"SetMultColour\(([^)]*)\)", text):
        parts = [item.strip() for item in match.group(1).split(",")]
        if len(parts) != 4:
            continue
        try:
            numbers = tuple(float(item) for item in parts)
        except ValueError:
            continue
        if numbers != (1.0, 1.0, 1.0, 1.0):
            values.add(numbers)
    if len(values) != 1:
        return None
    return list(values.pop())


def _dominant_root(chosen: dict[str, Any]) -> str | None:
    counter = Counter(
        item.get("root")
        for animation in chosen.values()
        for item in animation["animations"]
        if item.get("root")
    )
    return counter.most_common(1)[0][0] if counter else None


def _install_limb_runtime(
    output: Path, mod_dir: Path, build: dict[str, Any], roots: set[str]
) -> dict[str, Any] | None:
    """Reproduce a mod that hides native limb symbols in its default state.

    Such mods draw their own arms and legs from prefixed symbols and hide the
    native ones unless equipped clothing needs them, so the default state shows
    the prefixed parts only.  Returns None when the mod ships no such system.
    """
    scripts = mod_dir / "scripts"
    appearance = _first(sorted(scripts.glob("*_appearance.lua")))
    if appearance is None:
        return None
    text = appearance.read_text(encoding="utf-8", errors="ignore")
    groups = _parse_limb_groups(text)
    if not groups:
        return None
    limb_symbols = sorted({symbol for symbols in groups.values() for symbol in symbols})
    prefixes = sorted(set(re.findall(r'HideSymbol\("([A-Za-z0-9_]+)"\s*\.\.\s*symbol\)', text)))
    prefix = next(
        (item for item in prefixes
         if all(f"{item}{symbol}" in build["symbols"] for symbol in limb_symbols)),
        None,
    )
    if prefix is None:
        return None
    name_match = re.search(r'local\s+NAME\s*=\s*"([^"]+)"', text)
    bank_match = re.search(r'wilson\s*=\s*NAME\s*\.\.\s*"([^"]+)"', text)
    if not (name_match and bank_match):
        return None
    bank = name_match.group(1) + bank_match.group(1)
    if bank not in roots:
        return None
    prefab = scripts / "prefabs" / f"{name_match.group(1)}.lua"
    tint = _default_tint(prefab)
    spec = {
        "format_version": 1,
        "kind": LIMB_RUNTIME_KIND,
        "bank": bank,
        "build": build.get("name", ""),
        "prefix": prefix,
        "limb_groups": groups,
        "hide": limb_symbols,
        "tint": tint,
        "sources": {"appearance": appearance.name, "prefab": prefab.name},
    }
    write_json(output / RUNTIME_FILE, spec)
    return {
        "kind": LIMB_RUNTIME_KIND,
        "bank": bank,
        "prefix": prefix,
        "hide": limb_symbols,
        "limb_groups": groups,
        "tint": tint,
    }


def _install_runtime(
    output: Path,
    mod_dir: Path,
    build: dict[str, Any],
    animation_names: set[str],
    bank: str,
) -> dict[str, Any] | None:
    """Reproduce a mod's default-state runtime appearance inside the project.

    Handles the "head layers + direction art" system: a per-animation overlay
    bank for long hair, per-frame head base variants and side-facing limb and
    torso swaps.  Returns None when the mod does not ship that system.
    """
    scripts = mod_dir / "scripts"
    anim_dir = mod_dir / "anim"
    tracks_file = _first(sorted(scripts.glob("*_headlayers.lua")))
    poses_file = _first(sorted(scripts.glob("*_profile_posemap.lua")))
    overlay_archive = _first(sorted(anim_dir.glob("*_headlayers.zip")))
    sides_archive = _first(sorted(anim_dir.glob("*_outfit_sides.zip")))
    if not (tracks_file and poses_file and overlay_archive and sides_archive):
        return None

    tracks = parse_headlayers(tracks_file).get(bank, {})
    poses = parse_posemap(poses_file).get(bank, {})
    kept = sorted(name for name in animation_names if name in tracks)
    if not kept:
        return None

    fallback = next((name for name in build["symbols"] if name.endswith("_head_fallback")), None)
    head_symbols = {"base": "headbase", "fallback": fallback or "", "plain_suffix": "_plain"}
    required = ["headbase", "headbase_plain", fallback, f"{fallback}_plain" if fallback else ""]
    if not fallback or any(name not in build["symbols"] for name in required):
        return None

    spec_tracks = {
        name: {
            "clip": tracks[name]["clip"],
            "views": {str(facing): digits for facing, digits in sorted(tracks[name]["views"].items())},
        }
        for name in kept
    }
    spec_poses = {
        name: {str(mask): values for mask, values in sorted(poses.get(name, {}).items())}
        for name in kept
        if name in poses
    }

    overlay_bank = overlay_archive.stem
    clips = {record["clip"] for record in spec_tracks.values()}
    overlay = parse_anim(_read_archive(overlay_archive)["anim.bin"])
    kept_clips = [item for item in overlay["animations"] if item["name"] in clips]
    for item in kept_clips:
        item["source"] = overlay_bank
    write_json(
        output / "animations" / f"{safe_name(overlay_bank)}.json",
        {"source": overlay_bank, "animations": kept_clips},
    )

    added = _append_build(output, build, sides_archive, sides_archive.stem)
    side_torso = {
        "left": next((name for name in added if name.startswith("normal") and name.endswith("_left")), None),
        "right": next((name for name in added if name.startswith("normal") and name.endswith("_right")), None),
    }
    if not (side_torso["left"] and side_torso["right"]):
        return None
    side_symbols = [
        name
        for name in ("hand", "arm_upper", "arm_upper_skin", "arm_lower")
        if f"{name}_side" in build["symbols"]
    ]

    spec = {
        "format_version": 1,
        "kind": RUNTIME_KIND,
        "bank": bank,
        "build": build.get("name", ""),
        "overlay_bank": overlay_bank,
        "head_symbols": head_symbols,
        "side_symbols": side_symbols,
        "side_torso": side_torso,
        "tracks": spec_tracks,
        "poses": spec_poses,
        "sources": {
            "tracks": tracks_file.name,
            "poses": poses_file.name,
            "overlay": overlay_archive.name,
            "sides": sides_archive.name,
        },
    }
    write_json(output / RUNTIME_FILE, spec)
    return {
        "kind": RUNTIME_KIND,
        "bank": bank,
        "overlay_bank": overlay_bank,
        "animations": kept,
        "overlay_clips": len(kept_clips),
        "side_symbols": side_symbols,
        "side_torso": side_torso,
        "fallback_head": fallback,
        "hash_mismatches": sorted(name for name in kept if not tracks[name]["hash_matches"]),
    }


def analyze_mod(
    mod_dir: Path,
    character: str,
    build_archive: str,
    output_root: Path,
    game_dir: Path = DEFAULT_GAME_DIR,
    animation_source: str = "auto",
    runtime: str = "auto",
) -> dict[str, Any]:
    archive_path = mod_dir / build_archive
    if not archive_path.is_file():
        raise FileNotFoundError(f"Mod build archive not found: {archive_path}")
    output = output_root / character
    output.mkdir(parents=True, exist_ok=True)
    (output / "sprites").mkdir(exist_ok=True)
    (output / "atlases").mkdir(exist_ok=True)
    (output / "animations").mkdir(exist_ok=True)

    members = _read_archive(archive_path)
    build = parse_build(members["build.bin"])
    atlas_images: list[Image.Image] = []
    _append_atlases(build, members, character, output, atlas_images)
    _export_sprites(build, output, atlas_images)

    mod_animation = _mod_animations(members)
    native_animations = _native_animations(game_dir)
    if animation_source == "native":
        chosen = dict(native_animations)
    elif animation_source == "mod":
        if mod_animation is None:
            raise ValueError(f"Mod archive has no anim.bin: {archive_path}")
        chosen = {"mod": mod_animation}
    else:
        if mod_animation is not None and _gameplay_names(mod_animation):
            chosen = {"mod": mod_animation}
        else:
            chosen = dict(native_animations)

    animation_manifest = []
    for name, animation in chosen.items():
        keep = _gameplay_names(animation)
        if keep:
            animation["animations"] = [
                item for item in animation["animations"] if item["full_name"] in keep
            ]
        animation["source"] = name
        write_json(output / "animations" / f"{safe_name(name)}.json", animation)
        animation_manifest.append({"name": name, "count": len(animation["animations"])})

    animation_names = {
        item["name"] for animation in chosen.values() for item in animation["animations"]
    }
    roots = {
        item.get("root")
        for animation in chosen.values()
        for item in animation["animations"]
        if item.get("root")
    }
    native_bank = "wilson"
    runtime_info = None
    if runtime == "auto":
        runtime_info = _install_runtime(output, mod_dir, build, animation_names, native_bank)
        if runtime_info is None:
            runtime_info = _install_limb_runtime(output, mod_dir, build, roots)
    bank = native_bank
    if "mod" in chosen:
        bank = (runtime_info or {}).get("bank") or _dominant_root(chosen) or native_bank

    equipment_symbols = _append_equipment(output, game_dir, build, "spear")
    write_json(output / "build.json", build)
    active_runtime = load_runtime(output)
    render_review(output, runtime=active_runtime, bank=bank)
    portrait = extract_bigportrait(mod_dir, output, character)

    native = _native_build(game_dir)
    native_by_hash = {symbol["hash"]: name for name, symbol in native["symbols"].items()}
    shared: list[str] = []
    mod_only: list[str] = []
    symbols: dict[str, Any] = {}
    for name, symbol in build["symbols"].items():
        native_name = native_by_hash.get(symbol["hash"])
        (shared if native_name else mod_only).append(name)
        frames = []
        for frame in symbol["frames"]:
            sprite = output / frame["image"]
            frames.append({
                "frame": frame["frame"],
                "canvas": [round(frame["bbox"][2]), round(frame["bbox"][3])],
                "content_box": _content_box(sprite) if sprite.is_file() else None,
            })
        symbols[name] = {
            "frames": len(symbol["frames"]),
            "drawable_frames": sum(1 for item in frames if item["content_box"]),
            "native_symbol": native_name,
            "source_build": symbol["frames"][0].get("source_build") if symbol["frames"] else None,
            "frame_detail": frames,
        }
    empty_symbols = sorted(name for name, info in symbols.items() if info["drawable_frames"] == 0)

    proportions = {}
    from .render import animations as loaded_animations
    available = loaded_animations(output, bank)
    for view in ("idle_down", "idle_facing5", "idle_up"):
        if view in available:
            symbol_map = active_runtime.resolve(available[view], 0)["overrides"] if active_runtime else None
            proportions[view] = proportion_metrics(output, view, symbol_map=symbol_map, bank=bank)

    report = {
        "format_version": 1,
        "character": character,
        "mod_dir": str(mod_dir),
        "build_archive": build_archive,
        "animation_source": list(chosen),
        "bank": bank,
        "animation_packs": animation_manifest,
        "symbol_count": len(build["symbols"]),
        "equipment_symbols": equipment_symbols,
        "runtime": runtime_info,
        "portrait": portrait,
        "shared_with_native": sorted(shared),
        "mod_only_symbols": sorted(mod_only),
        "empty_symbols": empty_symbols,
        "symbols": symbols,
        "proportions": proportions,
        "review_dir": str((output / "review").resolve()),
    }
    write_json(output / "mod-analysis.json", report)
    return report
