from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from .klei import decode_ktex, parse_anim, parse_build, render_symbol_frame
from .stategraph import parse_stategraph


DEFAULT_GAME_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Don't Starve Together")
DEFAULT_ANIMATIONS = ("player_basic", "player_actions", "player_idles", "player_attacks")


def safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._")
    return cleaned or "unnamed"


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _gallery(build: dict, output: Path) -> None:
    entries = [(name, symbol["frames"][0]) for name, symbol in build["symbols"].items() if symbol["frames"]]
    if not entries:
        return
    cell_width, cell_height, columns = 240, 250, 5
    rows = math.ceil(len(entries) / columns)
    image = Image.new("RGB", (columns * cell_width, rows * cell_height), "#20242a")
    draw = ImageDraw.Draw(image)
    for index, (name, frame) in enumerate(entries):
        sprite = Image.open(output.parent / frame["image"]).convert("RGBA")
        sprite.thumbnail((210, 205), Image.Resampling.LANCZOS)
        x = (index % columns) * cell_width
        y = (index // columns) * cell_height
        for cy in range(y + 10, y + 220, 20):
            for cx in range(x + 10, x + 230, 20):
                color = "#363c45" if (cx // 20 + cy // 20) % 2 else "#2b3038"
                draw.rectangle((cx, cy, min(cx + 19, x + 229), min(cy + 19, y + 219)), fill=color)
        image.paste(sprite, (x + (cell_width - sprite.width) // 2, y + 10 + (205 - sprite.height) // 2), sprite)
        draw.text((x + 12, y + 224), f"{name}  [{len(build['symbols'][name]['frames'])} frames]", fill="#f0e6d2")
    image.save(output)


def _read_archive(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {Path(name).name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}


def _append_atlases(
    build: dict,
    members: dict[str, bytes],
    source_name: str,
    output: Path,
    atlas_images: list[Image.Image],
) -> int:
    offset = len(atlas_images)
    for index, atlas in enumerate(build["atlases"]):
        image, info = decode_ktex(members[atlas["name"]])
        image_name = f"{safe_name(source_name)}-atlas-{index}.png"
        image.save(output / "atlases" / image_name, optimize=True)
        atlas.update(info)
        atlas["image"] = f"atlases/{image_name}"
        atlas_images.append(image)
    return offset


def _export_sprites(build: dict, output: Path, atlas_images: list[Image.Image], only_new: set[str] | None = None) -> int:
    count = 0
    for symbol_name, symbol in build["symbols"].items():
        if only_new is not None and symbol_name not in only_new:
            continue
        for frame in symbol["frames"]:
            relative = Path("sprites") / safe_name(symbol_name) / f"{frame['frame']:04d}.png"
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            render_symbol_frame(frame, atlas_images).save(destination, optimize=True)
            frame["image"] = relative.as_posix()
            count += 1
    return count


def extract_character(
    game_dir: Path,
    character: str,
    output_root: Path,
    animation_names: tuple[str, ...] = DEFAULT_ANIMATIONS,
    equipment_names: tuple[str, ...] = ("swap_spear",),
) -> Path:
    anim_dir = game_dir / "data" / "anim"
    build_archive = anim_dir / f"{character}.zip"
    if not build_archive.is_file():
        raise FileNotFoundError(f"Character build archive not found: {build_archive}")
    output = output_root / character
    raw = output / "raw" / character
    raw.mkdir(parents=True, exist_ok=True)
    (output / "atlases").mkdir(parents=True, exist_ok=True)

    members = _read_archive(build_archive)
    for name, data in members.items():
        (raw / name).write_bytes(data)
    build = parse_build(members["build.bin"])
    atlas_images = []
    _append_atlases(build, members, character, output, atlas_images)
    for symbol in build["symbols"].values():
        for frame in symbol["frames"]:
            frame["source_build"] = character
    sprite_count = _export_sprites(build, output, atlas_images)
    shared_builds = []

    animation_manifest = []
    for animation_name in animation_names:
        archive_path = anim_dir / f"{animation_name}.zip"
        if not archive_path.is_file():
            raise FileNotFoundError(f"Animation archive not found: {archive_path}")
        animation_members = _read_archive(archive_path)
        animation_raw = output / "raw" / animation_name
        animation_raw.mkdir(parents=True, exist_ok=True)
        for name, data in animation_members.items():
            (animation_raw / name).write_bytes(data)
        parsed = parse_anim(animation_members["anim.bin"])
        parsed["source"] = animation_name
        write_json(output / "animations" / f"{safe_name(animation_name)}.json", parsed)
        animation_manifest.append({
            "name": animation_name,
            "path": f"animations/{safe_name(animation_name)}.json",
            "count": len(parsed["animations"]),
        })

        if "build.bin" in animation_members:
            shared = parse_build(animation_members["build.bin"])
            atlas_offset = _append_atlases(shared, animation_members, animation_name, output, atlas_images)
            new_symbols = set(shared["symbols"]) - set(build["symbols"])
            for symbol_name in new_symbols:
                symbol = shared["symbols"][symbol_name]
                for frame in symbol["frames"]:
                    frame["atlas"] += atlas_offset
                    frame["source_build"] = animation_name
                build["symbols"][symbol_name] = symbol
            sprite_count += _export_sprites(shared, output, atlas_images, new_symbols)
            shared_builds.append({"name": animation_name, "added_symbols": sorted(new_symbols)})
            build["atlases"].extend(shared["atlases"])

    equipment = []
    equipment_labels = {"spear": "长矛"}
    for equipment_name in equipment_names:
        archive_path = anim_dir / f"{equipment_name}.zip"
        if not archive_path.is_file():
            raise FileNotFoundError(f"Equipment archive not found: {archive_path}")
        equipment_members = _read_archive(archive_path)
        equipment_raw = output / "raw" / equipment_name
        equipment_raw.mkdir(parents=True, exist_ok=True)
        for name, data in equipment_members.items():
            (equipment_raw / name).write_bytes(data)
        equipment_build = parse_build(equipment_members["build.bin"])
        atlas_offset = _append_atlases(equipment_build, equipment_members, equipment_name, output, atlas_images)
        new_symbols = set(equipment_build["symbols"]) - set(build["symbols"])
        for symbol_name in new_symbols:
            symbol = equipment_build["symbols"][symbol_name]
            for frame in symbol["frames"]:
                frame["atlas"] += atlas_offset
                frame["source_build"] = equipment_name
            build["symbols"][symbol_name] = symbol
        sprite_count += _export_sprites(equipment_build, output, atlas_images, new_symbols)
        build["atlases"].extend(equipment_build["atlases"])
        equipment_id = equipment_name.removeprefix("swap_")
        source_symbol = equipment_name if equipment_name in equipment_build["symbols"] else next(iter(equipment_build["symbols"]))
        equipment.append({
            "id": equipment_id,
            "name": equipment_labels.get(equipment_id, equipment_id),
            "build": equipment_name,
            "source_symbol": source_symbol,
            "target_symbol": "swap_object",
        })

    scripts_archive = game_dir / "data" / "databundles" / "scripts.zip"
    with zipfile.ZipFile(scripts_archive) as archive:
        stategraph_source = archive.read("scripts/stategraphs/SGwilson.lua").decode("utf-8")
    (output / "raw" / "SGwilson.lua").write_text(stategraph_source, encoding="utf-8")
    stategraph = parse_stategraph(stategraph_source)
    write_json(output / "stategraphs" / "wilson.json", stategraph)

    write_json(output / "build.json", build)
    _gallery(build, output / "sprite-gallery.png")
    manifest = {
        "format_version": 1,
        "character": character,
        "build": "build.json",
        "gallery": "sprite-gallery.png",
        "sprite_count": sprite_count,
        "animations": animation_manifest,
        "shared_builds": shared_builds,
        "equipment": equipment,
        "stategraph": "stategraphs/wilson.json",
        "source": str(build_archive),
    }
    write_json(output / "manifest.json", manifest)
    print(f"已解包 {character}: {sprite_count} 张部件精灵图，{sum(a['count'] for a in animation_manifest)} 个动画")
    print(f"部件总览: {output / 'sprite-gallery.png'}")
    return output
