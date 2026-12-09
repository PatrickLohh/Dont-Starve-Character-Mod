from __future__ import annotations

import io
import json
import shutil
import struct
import zipfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from .klei import decode_ktex, parse_anim, parse_build, render_symbol_frame
from .production import _remove_edge_background
from .render import referenced_frames


ATLAS_SIZE = 2048
ATLAS_PADDING = 4
KTEX_HEADER = 0xFFFD8220


def klei_hash(value: str) -> int:
    result = 0
    for byte in value.encode("utf-8"):
        result = (byte + (result << 6) + (result << 16) - result) & 0xFFFFFFFF
    return result


def _string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return struct.pack("<i", len(encoded)) + encoded


def _hashes(values: dict[int, str]) -> bytes:
    output = [struct.pack("<I", len(values))]
    for hash_id, value in values.items():
        output.extend((struct.pack("<Ii", hash_id & 0xFFFFFFFF, len(value.encode("utf-8"))), value.encode("utf-8")))
    return b"".join(output)


def encode_ktex(image: Image.Image, swap_rb: bool = False, uncompressed: bool = False,
                single_mip: bool = False) -> bytes:
    image = image.convert("RGBA")
    mipmaps = []
    current = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    while True:
        width, height = current.size
        if uncompressed:
            red, green, blue, alpha = current.split()
            pixels = Image.merge("RGBA", (blue, green, red, alpha)).tobytes() if swap_rb else current.tobytes()
            pitch = width * 4
            expected = width * height * 4
        else:
            red, green, blue, alpha = current.split()
            encoded = Image.merge("RGBA", (blue, green, red, alpha)) if swap_rb else current
            buffer = io.BytesIO()
            encoded.save(buffer, format="DDS", pixel_format="DXT5")
            pixels = buffer.getvalue()[128:]
            pitch = max(1, (width + 3) // 4) * 16
            expected = pitch * max(1, (height + 3) // 4)
        if len(pixels) != expected:
            raise ValueError(f"Unexpected texture size for {width}x{height}: {len(pixels)} != {expected}")
        mipmaps.append((width, height, pitch, pixels))
        if single_mip or current.size == (1, 1):
            break
        current = current.resize((max(1, width // 2), max(1, height // 2)), Image.Resampling.LANCZOS)
    compression = 4 if uncompressed else 2
    header = (KTEX_HEADER & ~(0x1F << 13) & ~(0x1F << 4)) | (len(mipmaps) << 13) | (compression << 4)
    output = [b"KTEX", struct.pack("<I", header)]
    output.extend(struct.pack("<HHHI", width, height, pitch, len(pixels)) for width, height, pitch, pixels in mipmaps)
    output.extend(pixels for _, _, _, pixels in mipmaps)
    return b"".join(output)


def _encode_build(build: dict[str, Any], name: str) -> bytes:
    output = [b"BILD", struct.pack("<iII", 6, len(build["symbols"]), sum(
        len(symbol["frames"]) for symbol in build["symbols"].values()))]
    output.append(_string(name))
    output.append(struct.pack("<I", len(build["atlases"])))
    output.extend(_string(atlas["name"]) for atlas in build["atlases"])
    vertices = []
    hashes = {}
    for symbol_name, symbol in build["symbols"].items():
        hashes[symbol["hash"] & 0xFFFFFFFF] = symbol_name
        output.append(struct.pack("<II", symbol["hash"] & 0xFFFFFFFF, len(symbol["frames"])))
        for frame in symbol["frames"]:
            output.append(struct.pack("<II", frame["frame"], frame.get("duration", 1)))
            output.append(struct.pack("<ffff", *frame["bbox"]))
            output.append(struct.pack("<II", len(vertices), len(frame["vertices"])))
            vertices.extend(frame["vertices"])
    output.append(struct.pack("<I", len(vertices)))
    output.extend(struct.pack("<ffffff", *vertex) for vertex in vertices)
    output.append(_hashes(hashes))
    return b"".join(output)


def _encode_anim(packs: list[dict[str, Any]], bank: str) -> bytes:
    clips = [clip for pack in packs for clip in pack["animations"]]
    bank_hash = klei_hash(bank)
    hashes = {bank_hash: bank}
    output = [b"ANIM", struct.pack("<iiIII", 4, sum(
        len(frame["elements"]) for clip in clips for frame in clip["frames"]),
        sum(len(clip["frames"]) for clip in clips), 0, len(clips))]
    for clip in clips:
        output.append(_string(clip["name"]))
        output.append(struct.pack("<BIfI", clip["facing"], bank_hash, clip["frame_rate"], len(clip["frames"])))
        for frame in clip["frames"]:
            output.append(struct.pack("<ffff", *frame["bbox"]))
            output.append(struct.pack("<I", len(frame["events"])))
            for event in frame["events"]:
                event_hash = klei_hash(event)
                hashes[event_hash] = event
                output.append(struct.pack("<I", event_hash))
            output.append(struct.pack("<I", len(frame["elements"])))
            for element in frame["elements"]:
                symbol_hash = element["symbol_hash"] & 0xFFFFFFFF
                layer_hash = element["layer_hash"] & 0xFFFFFFFF
                hashes[symbol_hash] = element["symbol"]
                hashes[layer_hash] = element["layer"]
                matrix = [*element["matrix"], element["z"]]
                output.append(struct.pack("<III", symbol_hash, element["frame"], layer_hash))
                output.append(struct.pack("<fffffff", *matrix))
    output.append(_hashes(hashes))
    return b"".join(output)


def _next_power_of_two(value: int) -> int:
    result = 64
    while result < value:
        result *= 2
    return result


def _apply_export_palette(image: Image.Image, config: dict[str, Any]) -> Image.Image:
    color = config.get("export_blue_recolor")
    if not color:
        return image
    image = image.convert("RGBA")
    red, green, blue = (int(value) for value in color)
    image.putdata([
        (red, green, blue, alpha) if b > r + 5 and g > r and alpha > 0 else (r, g, b, alpha)
        for r, g, b, alpha in image.getdata()
    ])
    return image


def _pack_atlases(project: Path, build: dict[str, Any]) -> tuple[list[Image.Image], list[dict[str, Any]]]:
    build = deepcopy(build)
    items = []
    for symbol_name, symbol in build["symbols"].items():
        for frame in symbol["frames"]:
            old_vertices = frame["vertices"]
            frame["vertices"] = []
            path = project / frame["image"]
            if not old_vertices or not path.is_file():
                continue
            image = Image.open(path).convert("RGBA")
            if not image.getchannel("A").getbbox():
                continue
            items.append({"frame": frame, "image": image, "old_vertices": old_vertices})
    items.sort(key=lambda item: (-item["image"].height, -item["image"].width))
    atlases = []
    for item in items:
        image = item["image"]
        if image.width + ATLAS_PADDING * 2 > ATLAS_SIZE or image.height + ATLAS_PADDING * 2 > ATLAS_SIZE:
            raise ValueError(f"Sprite exceeds {ATLAS_SIZE} atlas: {item['frame']['image']}")
        placed = None
        for atlas_index, atlas in enumerate(atlases):
            state = atlas["state"]
            x, y, shelf_height = state["x"], state["y"], state["shelf_height"]
            if x + image.width + ATLAS_PADDING * 2 > ATLAS_SIZE:
                x = ATLAS_PADDING
                y += shelf_height + ATLAS_PADDING
                shelf_height = 0
            if y + image.height + ATLAS_PADDING <= ATLAS_SIZE:
                placed = (atlas_index, x, y, shelf_height)
                break
        if placed is None:
            atlas = {"image": Image.new("RGBA", (ATLAS_SIZE, ATLAS_SIZE)),
                     "state": {"x": ATLAS_PADDING, "y": ATLAS_PADDING, "shelf_height": 0}}
            atlases.append(atlas)
            placed = (len(atlases) - 1, ATLAS_PADDING, ATLAS_PADDING, 0)
        atlas_index, x, y, shelf_height = placed
        atlas = atlases[atlas_index]
        atlas["image"].paste(image, (x, y), image)
        atlas["state"] = {
            "x": x + image.width + ATLAS_PADDING,
            "y": y,
            "shelf_height": max(shelf_height, image.height),
            "used_bottom": max(y + image.height + ATLAS_PADDING, atlas["state"].get("used_bottom", 0)),
        }
        frame = item["frame"]
        center_x, center_y, width, height = frame["bbox"]
        left, right = center_x - width / 2, center_x + width / 2
        top, bottom = center_y - height / 2, center_y + height / 2
        u0, u1 = x / ATLAS_SIZE, (x + image.width) / ATLAS_SIZE
        v0 = 1.0 - (y + image.height) / ATLAS_SIZE
        v1 = 1.0 - y / ATLAS_SIZE
        corners = [
            (left, top, u0, v1), (right, top, u1, v1), (left, bottom, u0, v0),
            (right, top, u1, v1), (right, bottom, u1, v0), (left, bottom, u0, v0),
        ]
        frame["atlas"] = atlas_index
        frame["vertices"] = [(px, py, 0.0, u, v, float(atlas_index)) for px, py, u, v in corners]
    images = []
    atlas_info = []
    for index, atlas in enumerate(atlases):
        height = _next_power_of_two(atlas["state"].get("used_bottom", ATLAS_PADDING))
        image = atlas["image"].crop((0, 0, ATLAS_SIZE, height))
        images.append(image)
        atlas_info.append({"name": f"atlas-{index}.tex", "width": image.width, "height": image.height})
        for symbol in build["symbols"].values():
            for frame in symbol["frames"]:
                if frame["atlas"] != index or not frame["vertices"]:
                    continue
                frame["vertices"] = [(
                    vertex[0], vertex[1], vertex[2], vertex[3],
                    1.0 - (1.0 - vertex[4]) * ATLAS_SIZE / height,
                    vertex[5],
                ) for vertex in frame["vertices"]]
    build["atlases"] = atlas_info
    return images, build


def _write_texture(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_ktex(image, swap_rb=True))


def _write_atlas_xml(path: Path, texture_name: str, element_name: str, size: tuple[int, int],
                     include_oval: bool = False) -> None:
    u = 0.5 / size[0]
    v = 0.5 / size[1]
    oval = (f'<Element name="{element_name.removesuffix(".tex")}_oval.tex" '
            f'u1="{u}" u2="{1 - u}" v1="{v}" v2="{1 - v}" />') if include_oval else ""
    path.write_text(
        f'<Atlas><Texture filename="{texture_name}" /><Elements><Element name="{element_name}" '
        f'u1="{u}" u2="{1 - u}" v1="{v}" v2="{1 - v}" />{oval}</Elements></Atlas>',
        encoding="utf-8",
    )


def _master_art(project: Path) -> Image.Image:
    config = json.loads((project / "project.json").read_text(encoding="utf-8"))
    path = project / config["master_views"]["front"]
    return _remove_edge_background(Image.open(path).convert("RGB"), 32)


def _portrait_art(project: Path) -> Image.Image:
    path = project / "portrait.png"
    if path.is_file():
        return _remove_edge_background(Image.open(path).convert("RGB"), 32)
    return _master_art(project)


def _head_art(project: Path) -> Image.Image:
    config = json.loads((project / "project.json").read_text(encoding="utf-8"))
    head_value = config.get("master_head_views", {}).get("front")
    path = project / head_value if head_value else project / "masters" / "head-front.png"
    if path.is_file():
        return _remove_edge_background(Image.open(path).convert("RGB"), 32)
    return _master_art(project)


def _fit(image: Image.Image, size: tuple[int, int], margin: int = 16) -> Image.Image:
    box = image.getchannel("A").getbbox()
    content = image.crop(box) if box else image
    content.thumbnail((size[0] - margin * 2, size[1] - margin * 2), Image.Resampling.LANCZOS)
    output = Image.new("RGBA", size)
    output.paste(content, ((size[0] - content.width) // 2, (size[1] - content.height) // 2), content)
    return output


def _name_image(name: str) -> Image.Image:
    output = Image.new("RGBA", (1024, 256))
    draw = ImageDraw.Draw(output)
    try:
        font = ImageFont.truetype("arialbd.ttf", 96)
    except OSError:
        font = ImageFont.load_default()
    text = name.replace("_", " ").upper()
    draw.text((512, 128), text, font=font, anchor="mm", fill=(232, 239, 241, 255),
              stroke_width=3, stroke_fill=(33, 42, 50, 255))
    return output


def _write_ui(output: Path, project: Path, name: str) -> None:
    full = _master_art(project)
    portrait = _portrait_art(project)
    head = _head_art(project)
    (output / "preview.png").write_bytes((project / json.loads((project / "project.json").read_text(encoding="utf-8"))["master_views"]["front"]).read_bytes())
    textures = [
        (output / "bigportraits" / f"{name}.tex", _fit(portrait, (1024, 1024)), f"{name}.tex"),
        (output / "bigportraits" / f"{name}_none.tex", _fit(portrait, (1024, 1024)), f"{name}_none.tex"),
        (output / "images" / "saveslot_portraits" / f"{name}.tex", _fit(full, (512, 512)), f"{name}.tex"),
        (output / "images" / "avatars" / f"avatar_{name}.tex", _fit(head, (256, 256), 4), f"avatar_{name}.tex"),
        (output / "images" / "avatars" / f"avatar_ghost_{name}.tex", _fit(head, (256, 256), 4), f"avatar_ghost_{name}.tex"),
        (output / "images" / "avatars" / f"self_inspect_{name}.tex", _fit(head, (256, 256), 4), f"self_inspect_{name}.tex"),
        (output / "images" / "map_icons" / f"{name}.tex", _fit(head, (256, 256), 4), f"{name}.tex"),
        (output / f"images" / f"names_{name}.tex", _name_image(name), f"{name}.tex"),
        (output / "modicon.tex", _fit(head, (256, 256), 4), "modicon.tex"),
    ]
    for texture_path, image, element_name in textures:
        _write_texture(texture_path, image)
        _write_atlas_xml(texture_path.with_suffix(".xml"), texture_path.name, element_name, image.size,
                         include_oval=texture_path.stem.endswith("_none"))


def _lua_string(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _write_lua(output: Path, name: str, config: dict[str, Any]) -> None:
    legacy = "display_name" not in config
    display_name = config.get("display_name", "凌波丽")
    mod_display_name = config.get("mod_display_name", f"{display_name} - EVA Q版" if legacy else display_name)
    description = config.get("mod_description", "凌波丽同人角色。EVA TV 赛璐璐画风，使用原生生存动作与自定义贴图。")
    title = config.get("character_title", "零号适格者" if legacy else "自定义角色")
    character_description = config.get(
        "character_description", "*安静而克制\\n*熟悉00号战斗服\\n*仍在寻找自己的情感")
    quote = config.get("character_quote", "……我会尽力。")
    stats = config.get("stats", {})
    health = int(stats.get("health", 150))
    hunger = int(stats.get("hunger", 150))
    sanity = int(stats.get("sanity", 200))
    (output / "modinfo.lua").write_text(f'''name = {_lua_string(mod_display_name)}
description = {_lua_string(description)}
author = {_lua_string(config.get("author", "Local DST Workflow"))}
version = {_lua_string(config.get("mod_version", "0.1.1"))}
api_version = 10
dst_compatible = true
dont_starve_compatible = false
all_clients_require_mod = true
icon_atlas = "modicon.xml"
icon = "modicon.tex"
server_filter_tags = {{"character"}}
''', encoding="utf-8")
    assets = [
        'Asset("ANIM", "anim/' + name + '.zip")',
        'Asset("ATLAS", "bigportraits/' + name + '.xml")',
        'Asset("ATLAS", "bigportraits/' + name + '_none.xml")',
        'Asset("ATLAS", "images/saveslot_portraits/' + name + '.xml")',
        'Asset("ATLAS", "images/avatars/avatar_' + name + '.xml")',
        'Asset("ATLAS", "images/avatars/avatar_ghost_' + name + '.xml")',
        'Asset("ATLAS", "images/avatars/self_inspect_' + name + '.xml")',
        'Asset("ATLAS", "images/names_' + name + '.xml")',
        'Asset("ATLAS", "images/map_icons/' + name + '.xml")',
    ]
    (output / "modmain.lua").write_text(f'''GLOBAL.setmetatable(env, {{ __index = function(t, k) return GLOBAL.rawget(GLOBAL, k) end }})
PrefabFiles = {{"{name}"}}
TUNING.{name.upper()}_HEALTH = {health}
TUNING.{name.upper()}_HUNGER = {hunger}
TUNING.{name.upper()}_SANITY = {sanity}
Assets = {{{", ".join(assets)}}}
AddMinimapAtlas("images/map_icons/{name}.xml")
if PREFAB_SKINS ~= nil then
    PREFAB_SKINS["{name}"] = {{"{name}"}}
end
STRINGS.CHARACTER_NAMES.{name} = {_lua_string(display_name)}
STRINGS.CHARACTER_TITLES.{name} = {_lua_string(title)}
STRINGS.CHARACTER_DESCRIPTIONS.{name} = {_lua_string(character_description)}
STRINGS.CHARACTER_QUOTES.{name} = {_lua_string(quote)}
STRINGS.NAMES.{name.upper()} = {_lua_string(display_name)}
STRINGS.SKIN_NAMES.{name} = {_lua_string(display_name)}
STRINGS.CHARACTERS.{name.upper()} = STRINGS.CHARACTERS.WENDY
AddModCharacter("{name}", "FEMALE")
''', encoding="utf-8")
    prefab = output / "scripts" / "prefabs" / f"{name}.lua"
    prefab.parent.mkdir(parents=True, exist_ok=True)
    prefab.write_text(f'''local MakePlayerCharacter = require("prefabs/player_common")
local assets = {{
    Asset("SCRIPT", "scripts/prefabs/player_common.lua"),
    Asset("ANIM", "anim/{name}.zip"),
}}
local prefabs = {{}}
local start_inv = {{}}
local function common_postinit(inst)
    inst:AddTag("{name}")
    inst.MiniMapEntity:SetIcon("{name}.tex")
    inst.AnimState:SetBank("{name}")
    inst.AnimState:SetBuild("{name}")
end
local function master_postinit(inst)
    inst.soundsname = {_lua_string(config.get("voice", "wendy"))}
    inst.AnimState:SetBank("{name}")
    inst.AnimState:SetBuild("{name}")
    inst.components.health:SetMaxHealth({health})
    inst.components.hunger:SetMax({hunger})
    inst.components.sanity:SetMax({sanity})
end
return MakePlayerCharacter("{name}", prefabs, assets, common_postinit, master_postinit, start_inv)
''', encoding="utf-8")


def _premultiplied(image: Image.Image) -> Image.Image:
    red, green, blue, alpha = image.convert("RGBA").split()
    return Image.merge("RGBA", tuple(ImageChops.multiply(channel, alpha) for channel in (red, green, blue)) + (alpha,))


def _validate_export(output: Path, name: str, project: Path) -> dict[str, Any]:
    source_build = json.loads((project / "build.json").read_text(encoding="utf-8"))
    config = json.loads((project / "project.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(output / "anim" / f"{name}.zip") as archive:
        build = parse_build(archive.read("build.bin"))
        animation = parse_anim(archive.read("anim.bin"))
        atlas_images = []
        for index in range(len(build["atlases"])):
            image, info = decode_ktex(archive.read(f"atlas-{index}.tex"))
            if info["compression"] not in (2, 4):
                raise ValueError("Exported atlas has an unsupported compression")
            atlas_images.append(image)
        if not animation["animations"]:
            raise ValueError("Exported animation bank is empty")
        if any(clip["root"] != name for clip in animation["animations"]):
            raise ValueError("Animation clips do not use the custom character bank")
    errors = 0.0
    checked = 0
    worst = (0.0, "")
    for symbol_name, symbol in build["symbols"].items():
        source_frames = {frame["frame"]: frame for frame in source_build["symbols"][symbol_name]["frames"]}
        for frame in symbol["frames"]:
            if not frame["vertices"]:
                continue
            source_path = project / source_frames[frame["frame"]]["image"]
            source = Image.open(source_path).convert("RGBA")
            source = _apply_export_palette(source, config)
            rendered = render_symbol_frame(frame, atlas_images)
            if rendered.size != source.size:
                raise ValueError(f"Roundtrip size mismatch: {symbol_name}/{frame['frame']}")
            difference = ImageChops.difference(_premultiplied(source), _premultiplied(rendered))
            mae = sum(ImageStat.Stat(difference).mean) / 4
            errors += mae
            checked += 1
            if mae > worst[0]:
                worst = (mae, f"{symbol_name}/{frame['frame']}")
    if not checked:
        raise ValueError("No exported sprites were roundtrip checked")
    mean_error = errors / checked
    if mean_error > 10 or worst[0] > 25:
        raise ValueError(f"Sprite roundtrip failed: mean={mean_error:.3f}, worst={worst}")
    textures = list(output.rglob("*.tex"))
    for path in textures:
        with path.open("rb") as source:
            decode_ktex(source.read())
    return {
        "symbols": len(build["symbols"]),
        "frames": sum(len(symbol["frames"]) for symbol in build["symbols"].values()),
        "atlases": [image.size for image in atlas_images],
        "animations": len(animation["animations"]),
        "ui_textures": len(textures),
        "roundtrip_frames": checked,
        "roundtrip_mean_mae": round(mean_error, 4),
        "roundtrip_worst": {"id": worst[1], "mae": round(worst[0], 4)},
    }


def export_mod(root: Path, name: str, output_root: Path, install_dir: Path | None = None,
               mod_id: str | None = None) -> dict[str, Any]:
    project = root / name
    name = mod_id or name
    output = output_root / name
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    config = json.loads((project / "project.json").read_text(encoding="utf-8"))
    if not config.get("master_views", {}).get("front"):
        raise ValueError("Character has no front master")
    build = json.loads((project / "build.json").read_text(encoding="utf-8"))
    used = referenced_frames(project)
    missing = []
    for symbol_name, frame_number in sorted(used):
        symbol = build["symbols"].get(symbol_name)
        if not symbol:
            continue
        frame = next((item for item in symbol["frames"] if item["frame"] == frame_number), None)
        if frame and not (project / frame["image"]).is_file():
            missing.append(f"{symbol_name}/{frame_number}")
    if missing:
        raise ValueError(f"Referenced sprites are missing: {missing[:20]}")
    atlases, packed_build = _pack_atlases(project, build)
    atlases = [_apply_export_palette(image, config) for image in atlases]
    if not atlases:
        raise ValueError("No drawable sprites to export")
    packs = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((project / "animations").glob("*.json"))]
    if not packs:
        raise ValueError("No animation JSON found")
    anim_dir = output / "anim"
    anim_dir.mkdir()
    with zipfile.ZipFile(anim_dir / f"{name}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("build.bin", _encode_build(packed_build, name))
        archive.writestr("anim.bin", _encode_anim(packs, name))
        for index, atlas in enumerate(atlases):
            archive.writestr(f"atlas-{index}.tex", encode_ktex(atlas, uncompressed=True, single_mip=True))
    _write_ui(output, project, name)
    _write_lua(output, name, config)
    report = _validate_export(output, name, project)
    report["name"] = name
    report["output"] = str(output)
    if install_dir is not None:
        target = install_dir / name
        if target.exists():
            backup = install_dir / f"{name}.backup"
            if backup.exists():
                shutil.rmtree(backup)
            shutil.move(str(target), str(backup))
        shutil.copytree(output, target)
        report["installed"] = str(target)
    (output / "export-manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    archive_path = output_root / f"{name}.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(output.rglob("*")):
            if path.is_file():
                archive.write(path, Path(name) / path.relative_to(output))
    report["archive"] = str(archive_path)
    return report
