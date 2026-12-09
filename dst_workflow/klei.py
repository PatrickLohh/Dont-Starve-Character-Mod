from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw
import texture2ddecoder


class KleiFormatError(ValueError):
    pass


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def read(self, size: int) -> bytes:
        if size < 0 or self.offset + size > len(self.data):
            raise KleiFormatError(f"Unexpected end of file at byte {self.offset}")
        result = self.data[self.offset:self.offset + size]
        self.offset += size
        return result

    def unpack(self, fmt: str) -> tuple[Any, ...]:
        return struct.unpack("<" + fmt, self.read(struct.calcsize("<" + fmt)))

    def string(self) -> str:
        length = self.unpack("i")[0]
        return self.read(length).decode("utf-8")


FACING_SUFFIXES = {
    1: "_right", 2: "_up", 3: "_side", 4: "_left", 8: "_down",
    15: "_90s", 16: "_upright", 32: "_upleft", 48: "_upside",
    64: "_downright", 128: "_downleft", 192: "_downside", 240: "_45s", 255: "",
}


def _hashes(reader: Reader) -> dict[int, str]:
    result = {}
    for _ in range(reader.unpack("I")[0]):
        hash_id, length = reader.unpack("Ii")
        result[hash_id] = reader.read(length).decode("utf-8")
    return result


def _name(hashes: dict[int, str], hash_id: int) -> str:
    return hashes.get(hash_id, f"#{hash_id}")


def parse_build(data: bytes) -> dict[str, Any]:
    reader = Reader(data)
    if reader.read(4) != b"BILD":
        raise KleiFormatError("Not a Klei build.bin file")
    version = reader.unpack("i")[0]
    if version != 6:
        raise KleiFormatError(f"Unsupported build version: {version}")

    symbol_count, _ = reader.unpack("II")
    name = reader.string()
    atlases = [{"name": reader.string()} for _ in range(reader.unpack("I")[0])]
    symbols = []
    for _ in range(symbol_count):
        hash_id, frame_count = reader.unpack("II")
        frames = []
        for _ in range(frame_count):
            frame_number, duration = reader.unpack("II")
            bbox = reader.unpack("ffff")
            start, vertex_count = reader.unpack("II")
            frames.append({
                "frame": frame_number,
                "duration": duration,
                "bbox": bbox,
                "start": start,
                "vertex_count": vertex_count,
            })
        symbols.append({"hash": hash_id, "frames": frames})

    vertex_count = reader.unpack("I")[0]
    if vertex_count % 6:
        raise KleiFormatError("Build vertex count is not divisible by 6")
    vertices = [reader.unpack("ffffff") for _ in range(vertex_count)]
    hashes = _hashes(reader)

    result_symbols = {}
    for symbol in symbols:
        frames = []
        for frame in symbol["frames"]:
            frame_vertices = vertices[frame["start"]:frame["start"] + frame["vertex_count"]]
            atlas = int(round(frame_vertices[0][5])) if frame_vertices else 0
            if atlas < 0 or atlas >= len(atlases):
                raise KleiFormatError(f"Invalid atlas index {atlas}")
            frames.append({
                "frame": frame["frame"],
                "duration": frame["duration"],
                "bbox": frame["bbox"],
                "atlas": atlas,
                "vertices": frame_vertices,
            })
        result_symbols[_name(hashes, symbol["hash"])] = {"hash": symbol["hash"], "frames": frames}
    return {"version": version, "name": name, "atlases": atlases, "symbols": result_symbols}


def parse_anim(data: bytes) -> dict[str, Any]:
    reader = Reader(data)
    if reader.read(4) != b"ANIM":
        raise KleiFormatError("Not a Klei anim.bin file")
    version = reader.unpack("i")[0]
    if version != 4:
        raise KleiFormatError(f"Unsupported animation version: {version}")
    reader.unpack("III")
    animations = []
    for _ in range(reader.unpack("I")[0]):
        name = reader.string()
        facing = reader.unpack("B")[0]
        root_hash, frame_rate, frame_count = reader.unpack("IfI")
        frames = []
        for _ in range(frame_count):
            bbox = reader.unpack("ffff")
            events = [reader.unpack("I")[0] for _ in range(reader.unpack("I")[0])]
            elements = []
            for order in range(reader.unpack("I")[0]):
                symbol_hash, build_frame, layer_hash = reader.unpack("III")
                matrix = reader.unpack("fffffff")
                elements.append({
                    "symbol_hash": symbol_hash,
                    "frame": build_frame,
                    "layer_hash": layer_hash,
                    "matrix": matrix[:6],
                    "z": matrix[6],
                    "order": order,
                })
            frames.append({"bbox": bbox, "events": events, "elements": elements})
        animations.append({
            "name": name,
            "facing": facing,
            "root_hash": root_hash,
            "frame_rate": frame_rate,
            "frames": frames,
        })
    hashes = _hashes(reader)
    for animation in animations:
        suffix = FACING_SUFFIXES.get(animation["facing"], f"_facing{animation['facing']}")
        animation["full_name"] = animation["name"] + suffix
        animation["root"] = _name(hashes, animation["root_hash"])
        for frame in animation["frames"]:
            frame["events"] = [_name(hashes, event) for event in frame["events"]]
            for element in frame["elements"]:
                element["symbol"] = _name(hashes, element["symbol_hash"])
                element["layer"] = _name(hashes, element["layer_hash"])
    return {"version": version, "animations": animations}


def _decode_bc2(pixels: bytes, width: int, height: int) -> bytes:
    expected = math.ceil(width / 4) * math.ceil(height / 4) * 16
    if len(pixels) != expected:
        raise KleiFormatError("Invalid DXT3 data size")
    output = bytearray(width * height * 4)
    for block_y in range(math.ceil(height / 4)):
        for block_x in range(math.ceil(width / 4)):
            block_index = (block_y * math.ceil(width / 4) + block_x) * 16
            alphas = int.from_bytes(pixels[block_index:block_index + 8], "little")
            color0, color1, indices = struct.unpack_from("<HHI", pixels, block_index + 8)

            def rgb565(color: int) -> tuple[int, int, int]:
                return (
                    ((color >> 11) & 31) * 255 // 31,
                    ((color >> 5) & 63) * 255 // 63,
                    (color & 31) * 255 // 31,
                )

            first, second = rgb565(color0), rgb565(color1)
            colors = [first, second]
            colors.append(tuple((2 * first[channel] + second[channel]) // 3 for channel in range(3)))
            colors.append(tuple((first[channel] + 2 * second[channel]) // 3 for channel in range(3)))
            for pixel in range(16):
                x, y = block_x * 4 + pixel % 4, block_y * 4 + pixel // 4
                if x >= width or y >= height:
                    continue
                color = colors[(indices >> (2 * pixel)) & 3]
                alpha = ((alphas >> (4 * pixel)) & 15) * 17
                offset = (y * width + x) * 4
                output[offset:offset + 4] = bytes((*color, alpha))
    return bytes(output)


def decode_ktex(data: bytes) -> tuple[Image.Image, dict[str, int]]:
    if data[:4] != b"KTEX":
        raise KleiFormatError("Not a Klei KTEX texture")
    header = struct.unpack_from("<I", data, 4)[0]
    compression = (header >> 4) & 0x1F
    mipmap_count = (header >> 13) & 0x1F
    if mipmap_count < 1:
        raise KleiFormatError("KTEX contains no mipmaps")

    offset = 8
    mipmaps = []
    for _ in range(mipmap_count):
        width, height, pitch, data_size = struct.unpack_from("<HHHI", data, offset)
        offset += 10
        mipmaps.append((width, height, pitch, data_size))
    width, height, pitch, data_size = mipmaps[0]
    if offset + data_size > len(data):
        raise KleiFormatError("KTEX pixel data is truncated")
    pixels = data[offset:offset + data_size]

    if compression == 0:
        rgba = texture2ddecoder.decode_bc1(pixels, width, height)
    elif compression == 1:
        rgba = _decode_bc2(pixels, width, height)
    elif compression == 2:
        rgba = texture2ddecoder.decode_bc3(pixels, width, height)
    elif compression == 4:
        if len(pixels) != width * height * 4:
            raise KleiFormatError("Invalid uncompressed RGBA data size")
        rgba = pixels
    elif compression == 5:
        if len(pixels) != width * height * 3:
            raise KleiFormatError("Invalid uncompressed RGB data size")
        rgba = Image.frombytes("RGB", (width, height), pixels).convert("RGBA").tobytes()
    else:
        raise KleiFormatError(f"Unsupported KTEX compression: {compression}")
    image = Image.frombytes("RGBA", (width, height), rgba).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return image, {"width": width, "height": height, "pitch": pitch, "compression": compression}


def render_symbol_frame(frame: dict[str, Any], atlases: list[Image.Image]) -> Image.Image:
    atlas = atlases[frame["atlas"]]
    vertices = frame["vertices"]
    if not vertices:
        return Image.new("RGBA", (1, 1))
    center_x, center_y, frame_width, frame_height = frame["bbox"]
    width = max(1, math.ceil(frame_width))
    height = max(1, math.ceil(frame_height))
    origin_x = center_x - frame_width / 2
    origin_y = center_y - frame_height / 2
    output = Image.new("RGBA", (width, height))
    for index in range(0, len(vertices), 3):
        triangle = vertices[index:index + 3]
        if len(triangle) != 3:
            continue
        points = [(vertex[0] - origin_x, vertex[1] - origin_y) for vertex in triangle]
        denominator = (
            points[0][0] * (points[1][1] - points[2][1])
            + points[1][0] * (points[2][1] - points[0][1])
            + points[2][0] * (points[0][1] - points[1][1])
        )
        if abs(denominator) < 1e-8:
            continue
        source = [(vertex[3] * atlas.width, (1.0 - vertex[4]) * atlas.height) for vertex in triangle]

        def coefficients(channel: int) -> tuple[float, float, float]:
            values = [point[channel] for point in source]
            return (
                (values[0] * (points[1][1] - points[2][1])
                 + values[1] * (points[2][1] - points[0][1])
                 + values[2] * (points[0][1] - points[1][1])) / denominator,
                (values[0] * (points[2][0] - points[1][0])
                 + values[1] * (points[0][0] - points[2][0])
                 + values[2] * (points[1][0] - points[0][0])) / denominator,
                (values[0] * (points[1][0] * points[2][1] - points[2][0] * points[1][1])
                 + values[1] * (points[2][0] * points[0][1] - points[0][0] * points[2][1])
                 + values[2] * (points[0][0] * points[1][1] - points[1][0] * points[0][1])) / denominator,
            )

        a, b, c = coefficients(0)
        d, e, f = coefficients(1)
        layer = atlas.transform(
            (width, height), Image.Transform.AFFINE, (a, b, c, d, e, f),
            resample=Image.Resampling.BICUBIC,
        )
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).polygon(points, fill=255)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        output = Image.alpha_composite(output, layer)
    return output


def load_json(path: Path) -> Any:
    import json
    return json.loads(path.read_text(encoding="utf-8"))
