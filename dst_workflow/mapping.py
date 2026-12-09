from __future__ import annotations

import heapq
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .extract import write_json
from .klei import load_json
from .production import _remove_edge_background
from .render import animations as loaded_animations
from .render import proportion_metrics, referenced_frames, render_frame, visible


DIRECTION_ANIMATION = {
    "front": "idle_down",
    "side": "idle_facing5",
    "back": "idle_up",
}

HEAD_FRAMES = {"front": 0, "side": 1, "back": 2}
HEAD_SYMBOLS = ("headbase", "headbase_hat")

# Body parts are cut from the master and drawn by the native rig, so the frame
# numbers and matrices must come from the animation itself rather than a table.
BODY_SYMBOLS = (
    "torso", "torso_pelvis", "arm_upper", "arm_upper_skin",
    "arm_lower", "hand", "leg", "foot",
)
# The plugsuit sleeve covers the whole upper arm, so the bare-skin layer has to
# stay empty in every pose.
SUPPRESSED_BODY_SYMBOLS = ("arm_upper_skin",)
# The limb chain used to keep a limb attached to the limb above it. A part with
# no parent is the root: its matrix stays native and everything else follows it.
PART_PARENTS = {
    "torso": None,
    "torso_pelvis": "torso",
    "arm_upper": "torso",
    "arm_lower": "arm_upper",
    "hand": "arm_lower",
    "leg": "torso_pelvis",
    "foot": "leg",
}
# Parents always come before their children.
HIERARCHY = ("torso", "torso_pelvis", "arm_upper", "arm_lower", "hand", "leg", "foot")
# The head elements of one group share a transform, so the shape a group has in
# the native reference pose is read from one representative symbol.
HEAD_SHAPE_GROUPS = {
    "headbase": "headbase",
    "headbase_hat": "headbase",
    "head_expression": "headbase",
    "face": "headbase",
    "hair": "hair",
    "hair_hat": "hair",
    "hairfront": "hairfront",
}
# A head element the project draws on the head instead of where the native rig puts
# it. The expression layer is a whole head image, so it takes the headbase matrix.
HEAD_ATTACH_ALIAS = {"head_expression": "headbase", "face": "headbase"}
# When one build frame is drawn by several directions, this order decides which
# direction keeps the original frame number.
DEFAULT_FRAME_PRIORITY = ("front", "back", "side")
MAPPED_METHOD = "master_mapped"
MAX_CANVAS = 2048
# "isolated" cuts the master into one layer per part, so a limb that rotates only
# carries its own pixels. "bbox" keeps the whole native sprite rectangle, which
# drags the neighbouring body along with the limb, and "silhouette" masks that
# rectangle with the native limb shape.
# "seeded" grows every part from a seed inside its own art with ink lines as
# walls, so the layers follow the master outlines instead of the native frame
# rectangles. It needs per-part seeds in master_body_seeds; a null seed marks a
# part the master hides, and that part borrows its twin layer.
DEFAULT_PART_MASK = "isolated"
DEFAULT_MASK_DILATE = 3
# Master pixels of neck the root part keeps above the head cut, so a head that
# lifts or tilts in an animation does not open a gap above the body.
DEFAULT_NECK_STUB = 16

# Klei facing masks. A single mask value identifies one view; masks that cover
# several views (15, 240, 248, 255) cannot be split per direction and keep the
# original frame numbers.
FACING_DIRECTIONS = {
    8: "front",
    2: "back",
    1: "side", 3: "side", 4: "side", 5: "side",
    16: "side", 32: "side", 48: "side", 64: "side", 128: "side", 192: "side",
}


def master_content_box(image: Image.Image) -> list[int]:
    difference = ImageChops.difference(
        image.convert("RGB"), Image.new("RGB", image.size, "white")
    ).convert("L")
    box = difference.point(lambda value: 255 if value > 18 else 0).getbbox()
    if not box:
        raise ValueError("Master image has no visible character")
    return list(box)


def uniform_transform(content_box: list[int], world_box: list[float]) -> tuple[float, float, float]:
    """Return (scale, offset_x, offset_y) mapping master pixels to world units."""
    master_width = content_box[2] - content_box[0]
    master_height = content_box[3] - content_box[1]
    world_width = world_box[2] - world_box[0]
    world_height = world_box[3] - world_box[1]
    if master_width <= 0 or master_height <= 0:
        raise ValueError("Degenerate master content box")
    scale = world_height / master_height
    offset_x = world_box[0] + world_width / 2 - (content_box[0] + master_width / 2) * scale
    offset_y = world_box[3] - content_box[3] * scale
    return scale, offset_x, offset_y


def invert_affine(matrix: list[float], point: tuple[float, float]) -> tuple[float, float]:
    a, b, c, d, tx, ty = matrix
    determinant = a * d - b * c
    if abs(determinant) < 1e-9:
        raise ValueError("Singular part matrix")
    dx = point[0] - tx
    dy = point[1] - ty
    return ((d * dx - c * dy) / determinant, (-b * dx + a * dy) / determinant)


def _rect(points: list[tuple[float, float]]) -> list[float]:
    return [
        min(point[0] for point in points), min(point[1] for point in points),
        max(point[0] for point in points), max(point[1] for point in points),
    ]


def _world_quad(matrix: list[float], bbox: list[float]) -> list[tuple[float, float]]:
    """The four world corners of a sprite frame drawn under an element matrix."""
    a, b, c, d, tx, ty = matrix
    x, y, width, height = bbox
    return [
        (tx + a * px + c * py, ty + b * px + d * py)
        for px, py in (
            (x - width / 2, y - height / 2), (x + width / 2, y - height / 2),
            (x + width / 2, y + height / 2), (x - width / 2, y + height / 2),
        )
    ]


def _world_extent(frame: dict[str, Any], matrix: list[float]) -> list[float]:
    """Axis-aligned world extent of a part frame under its animation matrix."""
    return _rect(_world_quad(matrix, frame["bbox"]))


def _native_frame(rig_build: dict[str, Any], symbol: str, frame: int) -> dict[str, Any] | None:
    entry = rig_build["symbols"].get(symbol)
    if not entry:
        return None
    for candidate in entry["frames"]:
        if candidate["frame"] == frame:
            return candidate
    return None


def _element_matrix(
    rig_animations: dict[str, Any], animation: str, symbol: str
) -> list[float] | None:
    entry = rig_animations.get(animation)
    if not entry:
        return None
    for element in entry["frames"][0]["elements"]:
        if element["symbol"] == symbol:
            return element["matrix"]
    return None


def _body_elements(
    rig_animations: dict[str, Any], rig_build: dict[str, Any], animation: str
) -> list[dict[str, Any]]:
    """Every body element the animation really draws in the unarmed state.

    Elements sharing one build frame are ordered by draw depth so the same slot
    index means the same limb in every animation of that direction.
    """
    entry = rig_animations.get(animation)
    if not entry:
        raise KeyError(f"Unknown rig animation: {animation}")
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for element in entry["frames"][0]["elements"]:
        if not visible(element, "unarmed") or element["symbol"] not in BODY_SYMBOLS:
            continue
        native = _native_frame(rig_build, element["symbol"], element["frame"])
        if native is None:
            continue
        grouped.setdefault((element["symbol"], element["frame"]), []).append({
            "symbol": element["symbol"],
            "frame": element["frame"],
            "matrix": element["matrix"],
            "z": element["z"],
            "order": element["order"],
            "native": native,
            "quad": _world_quad(element["matrix"], native["bbox"]),
        })
    items: list[dict[str, Any]] = []
    for key in sorted(grouped):
        for slot, item in enumerate(sorted(grouped[key], key=lambda value: (value["z"], value["order"]))):
            item["slot"] = slot
            items.append(item)
    if not items:
        raise ValueError(f"No body elements in {animation}")
    return items


def _master_body_box(master: Image.Image, content: list[int], neck_y: int) -> list[int]:
    """Bounding box of the master body, measured below the head crop."""
    difference = ImageChops.difference(
        master.convert("RGB"), Image.new("RGB", master.size, "white")
    ).convert("L")
    mask = difference.point(lambda value: 255 if value > 18 else 0)
    neck_y = max(content[1], min(neck_y, content[3] - 1))
    box = mask.crop((content[0], neck_y, content[2], content[3])).getbbox()
    if not box:
        raise ValueError("Master has no body below the head crop")
    return [content[0] + box[0], neck_y + box[1], content[0] + box[2], neck_y + box[3]]


def _correspond(
    points: list[tuple[float, float]], native_box: list[float], master_box: list[int]
) -> list[tuple[float, float]]:
    """Map world points into master pixels through the body-box correspondence.

    The master body and the native body have different extents, so the native
    layout is stretched onto the master body box instead of being reused as-is.
    """
    nx0, ny0, nx1, ny1 = native_box
    mx0, my0, mx1, my1 = master_box
    width = (nx1 - nx0) or 1.0
    height = (ny1 - ny0) or 1.0
    return [
        (mx0 + (x - nx0) / width * (mx1 - mx0), my0 + (y - ny0) / height * (my1 - my0))
        for x, y in points
    ]


def _region_quad(region: Any) -> list[tuple[float, float]]:
    """Accept a master rectangle or an explicit four-point quad."""
    values = list(region)
    if len(values) == 4 and all(isinstance(value, (int, float)) for value in values):
        x0, y0, x1, y1 = (float(value) for value in values)
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if len(values) == 4 and all(len(point) == 2 for point in values):
        return [(float(point[0]), float(point[1])) for point in values]
    raise ValueError("A master region must be [x0, y0, x1, y1] or four points")


def _silhouette_mask(
    rig_root: Path, native: dict[str, Any], matrix: list[float], size: tuple[int, int],
    scale: float, offset_x: float, offset_y: float, dilate: int,
) -> Image.Image:
    """Native sprite silhouette placed in master pixels, so the mask follows the limb."""
    a, b, c, d, tx, ty = matrix
    determinant = a * d - b * c
    ia, ib, ic, id_ = d / determinant, -b / determinant, -c / determinant, a / determinant
    x, y, width, height = native["bbox"]
    coefficients = (
        ia * scale, ic * scale,
        ia * (offset_x - tx) + ic * (offset_y - ty) - (x - width / 2),
        ib * scale, id_ * scale,
        ib * (offset_x - tx) + id_ * (offset_y - ty) - (y - height / 2),
    )
    sprite = Image.open(rig_root / native["image"]).convert("RGBA")
    placed = sprite.transform(size, Image.Transform.AFFINE, coefficients,
                              resample=Image.Resampling.BILINEAR)
    mask = placed.getchannel("A")
    return mask.filter(ImageFilter.MaxFilter(2 * dilate + 1)) if dilate > 0 else mask


def _extend_colours(
    rgb: np.ndarray, owned: np.ndarray, hidden: np.ndarray, threshold: float = 70.0,
) -> np.ndarray:
    """Grow a part's own colours into the region another part covers in front of it.

    Near-black outline pixels are not used as a source, otherwise the hidden region
    fills with the outline instead of the limb surface.
    """
    luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    sources = owned & (luminance > threshold)
    if not sources.any():
        sources = owned
    out = rgb.copy()
    filled = sources.copy()
    remaining = hidden.copy()
    for _ in range(max(rgb.shape[:2])):
        if not remaining.any():
            break
        total = np.zeros_like(out)
        count = np.zeros(rgb.shape[:2], np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            source = np.roll(filled, (dy, dx), axis=(0, 1))
            total += np.roll(out, (dy, dx), axis=(0, 1)) * source[..., None]
            count += source
        grow = remaining & (count > 0)
        if not grow.any():
            break
        out[grow] = total[grow] / count[grow][:, None]
        filled |= grow
        remaining &= ~grow
    return out


def _layer_quad(layer: Image.Image) -> list[tuple[float, float]]:
    """The master rectangle that holds a part layer."""
    box = layer.getchannel("A").getbbox()
    if not box:
        return [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    return [
        (box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]),
    ]


def _isolate_layers(
    master: Image.Image, elements: list[dict[str, Any]],
    quads: list[list[tuple[float, float]]], body_box: list[int],
) -> list[Image.Image]:
    """Cut the master into one layer per body part.

    Every body pixel belongs to exactly one part: the front-most part whose region
    covers it, and whatever no region covers goes to the nearest part. A part also
    keeps the region another part covers in front of it, filled with its own
    colours, so a limb that swings out does not show a hole.
    """
    alpha = np.array(master.getchannel("A"))
    rgb = np.array(master.convert("RGB")).astype(np.float32)
    height, width = alpha.shape
    windows = []
    for quad in quads:
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).polygon([tuple(point) for point in quad], fill=255)
        windows.append(np.array(mask) > 0)
    owner = np.full(alpha.shape, -1, dtype=np.int32)
    for index in sorted(
        range(len(elements)), key=lambda value: (elements[value]["z"], elements[value]["order"])
    ):
        take = windows[index] & (owner < 0) & (alpha > 0)
        owner[take] = index
    body = np.zeros(alpha.shape, bool)
    body[max(0, body_box[1]):body_box[3], max(0, body_box[0]):body_box[2]] = True
    pending = (alpha > 0) & body & (owner < 0)
    while pending.any():
        grown = np.zeros_like(pending)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            shifted = np.roll(owner, (dy, dx), axis=(0, 1))
            take = pending & (shifted >= 0)
            owner[take] = shifted[take]
            grown |= take
        if not grown.any():
            break
        pending &= ~grown
    layers: list[Image.Image] = []
    for index, quad in enumerate(quads):
        owned = owner == index
        hidden = windows[index] & (alpha > 0) & (owner >= 0) & (owner != index)
        layer = np.zeros((height, width, 4), np.uint8)
        layer[..., :3] = rgb.astype(np.uint8)
        layer[..., 3] = np.where(owned | hidden, alpha, 0)
        if hidden.any() and owned.any():
            x0 = max(0, int(min(point[0] for point in quad)) - 2)
            y0 = max(0, int(min(point[1] for point in quad)) - 2)
            x1 = min(width, int(max(point[0] for point in quad)) + 3)
            y1 = min(height, int(max(point[1] for point in quad)) + 3)
            region = layer[y0:y1, x0:x1].astype(np.float32)
            region[..., :3] = _extend_colours(
                region[..., :3], owned[y0:y1, x0:x1], hidden[y0:y1, x0:x1])
            layer[y0:y1, x0:x1] = region.astype(np.uint8)
        layers.append(Image.fromarray(layer, "RGBA"))
    return layers


INK_LEVEL = 95
INK_LINE_WIDTH = 5
JOINT_BAND = 12
# Where two parts touch without an outline between them, the part in front
# starts this many pixels ahead of the part behind it.
SEED_Z_PENALTY = 6
# A part owning fewer pixels than this is not visible in the master at all, so
# it borrows the layer of its twin on the other side of the body.
MIN_OWNED_PIXELS = 120


def _distance_to(walls: np.ndarray, limit: int) -> np.ndarray:
    """4-neighbour distance in pixels from every pixel to the nearest wall pixel."""
    distance = np.where(walls, 0, limit).astype(np.int32)
    for step in range(1, limit):
        pending = distance == limit
        if not pending.any():
            break
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            shifted = np.roll(distance, (dy, dx), axis=(0, 1))
            take = pending & (shifted == step - 1)
            distance[take] = step
            pending &= ~take
    return distance


def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    """Grow a boolean mask by radius pixels in every direction."""
    grown = mask.copy()
    for _ in range(radius):
        step = grown.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            step |= np.roll(grown, (dy, dx), axis=(0, 1))
        grown = step
    return grown


def _quad_mask(quad: list[tuple[float, float]], size: tuple[int, int]) -> np.ndarray:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon([tuple(point) for point in quad], fill=255)
    return np.array(mask) > 0


def _art_corners(rig_root: Path, item: dict[str, Any]) -> list[tuple[float, float]]:
    """World corners of the art one element draws, without the frame padding."""
    native = item["native"]
    sprite = Image.open(rig_root / native["image"]).convert("RGBA")
    box = sprite.getchannel("A").getbbox() or (0, 0, 1, 1)
    cx, cy, width, height = native["bbox"]
    a, b, c, d, tx, ty = item["matrix"]
    corners = []
    for u, v in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])):
        lx, ly = u + cx - width / 2, v + cy - height / 2
        corners.append((tx + a * lx + c * ly, ty + b * lx + d * ly))
    return corners


def _art_extent(rig_root: Path, elements: list[dict[str, Any]]) -> list[float]:
    """World extent of the native body art, so frame padding cannot stretch the layout."""
    return _rect([point for item in elements for point in _art_corners(rig_root, item)])


def _art_quads(
    rig_root: Path, elements: list[dict[str, Any]], native_box: list[float], master_box: list[int],
) -> list[list[tuple[float, float]]]:
    """Every element's native art placed in master pixels."""
    return [_correspond(_art_corners(rig_root, item), native_box, master_box) for item in elements]


def _grow_region(free: np.ndarray, labels: np.ndarray, seed: tuple[int, int], radius: int) -> None:
    """Flood a part's own colour blocks from its seed.

    Growth stops at ink lines and at pixels another part already claimed, so a
    part never crosses its own outline.
    """
    height, width = free.shape
    y0, x0 = seed
    labels[y0, x0] = -2
    frontier = [(y0, x0)]
    for _ in range(radius):
        if not frontier:
            break
        following = []
        for y, x in frontier:
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < height and 0 <= nx < width and free[ny, nx] and labels[ny, nx] == -1:
                    labels[ny, nx] = -2
                    following.append((ny, nx))
        frontier = following


_AUTO_SEED = object()


def _snap_seed(
    free: np.ndarray, point: tuple[int, int], radius: int = 12,
) -> tuple[int, int] | None:
    """A hand placed seed, moved to the nearest free pixel when it lands on ink."""
    y, x = point
    height, width = free.shape
    if not (0 <= y < height and 0 <= x < width):
        return None
    if free[y, x]:
        return (y, x)
    top, left = max(0, y - radius), max(0, x - radius)
    window = free[top:y + radius + 1, left:x + radius + 1]
    if not window.any():
        return None
    ys, xs = np.nonzero(window)
    pick = int(np.argmin((ys - (y - top)) ** 2 + (xs - (x - left)) ** 2))
    return (top + int(ys[pick]), left + int(xs[pick]))


def _seeded_regions(
    master: Image.Image, elements: list[dict[str, Any]],
    shape_quads: list[list[tuple[float, float]]], body_box: list[int],
    seed_overrides: dict[str, list[float]],
) -> tuple[np.ndarray, dict[str, Any], dict[str, Any]]:
    """Split the master body into one region per body element.

    The master is one flat drawing, so the parts have to be told apart by their
    outlines. Ink lines become walls and every part grows from a seed inside its
    own art; where two parts touch without an outline between them the body is
    split by distance, with a small head start for the part in front. A seed
    defaults to the deepest point of the native shape placed on the master, can
    be given per part in master pixels, and a null seed marks a part the master
    does not show at all.
    """
    alpha = np.array(master.getchannel("A"))
    rgb = np.array(master.convert("RGB")).astype(np.float32)
    luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    height, width = alpha.shape
    body = np.zeros(alpha.shape, bool)
    y0, y1 = max(0, body_box[1]), body_box[3]
    x0, x1 = max(0, body_box[0]), body_box[2]
    body[y0:y1, x0:x1] = alpha[y0:y1, x0:x1] > 0
    dark = body & (luminance < INK_LEVEL)
    thin = dark & (_distance_to(body & ~dark, INK_LINE_WIDTH + 1) <= INK_LINE_WIDTH)
    free = body & ~thin
    depth = _distance_to(body & ~free, 80)
    shapes = [_quad_mask(quad, master.size) for quad in shape_quads]
    labels = np.full(alpha.shape, -1, np.int32)
    report: dict[str, Any] = {"seeds": {}, "unseeded": [], "hidden": []}
    order = sorted(range(len(elements)), key=lambda index: (elements[index]["z"], elements[index]["order"]))
    heap: list[tuple[int, int, int, int, int]] = []
    counter = 0
    for rank, index in enumerate(order):
        item = elements[index]
        if item["symbol"] in SUPPRESSED_BODY_SYMBOLS:
            continue
        key = f"{item['symbol']}/{item['frame']}#{item['slot']}"
        override = seed_overrides.get(key, _AUTO_SEED)
        if override is None:
            report["hidden"].append(key)
            continue
        if override is _AUTO_SEED:
            candidate = shapes[index] & free
            if not candidate.any():
                report["unseeded"].append(key)
                continue
            values = np.where(candidate, depth, -1)
            found = np.unravel_index(int(np.argmax(values)), values.shape)
            seed = (int(found[0]), int(found[1]))
        else:
            seed = _snap_seed(free, (int(round(override[1])), int(round(override[0]))))
            if seed is None:
                report["unseeded"].append(key)
                continue
        report["seeds"][key] = [seed[1], seed[0]]
        heapq.heappush(heap, (rank * SEED_Z_PENALTY, counter, index, seed[0], seed[1]))
        counter += 1
    while heap:
        cost, _, index, y, x = heapq.heappop(heap)
        if labels[y, x] >= 0:
            continue
        labels[y, x] = index
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < height and 0 <= nx < width and free[ny, nx] and labels[ny, nx] < 0:
                counter += 1
                heapq.heappush(heap, (cost + 1, counter, index, ny, nx))
    pending = body & (labels < 0)
    while pending.any():
        grown = np.zeros_like(pending)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            shifted = np.roll(labels, (dy, dx), axis=(0, 1))
            take = pending & (shifted >= 0) & ~grown
            labels[take] = shifted[take]
            grown |= take
        if not grown.any():
            break
        pending &= ~grown
    maps = {"alpha": alpha, "rgb": rgb, "body": body, "shapes": shapes}
    return labels, report, maps


def _dominant_colour(rgb: np.ndarray, owned: np.ndarray) -> np.ndarray:
    """The colour a part mostly wears, ignoring its ink outline."""
    luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    values = rgb[owned & (luminance > 70)]
    if not len(values):
        values = rgb[owned]
    if not len(values):
        return np.zeros(3, np.float32)
    return np.median(values, axis=0)


def _contact_joint(
    owned: np.ndarray, parent: np.ndarray, radius: int = 6,
) -> tuple[float, float] | None:
    """Where a part meets its parent in the master, in master pixels."""
    contact = owned & _dilate(parent, radius)
    if contact.any():
        ys, xs = np.nonzero(contact)
        return (float(xs.mean()), float(ys.mean()))
    if not owned.any() or not parent.any():
        return None
    ys, xs = np.nonzero(owned)
    py, px = np.nonzero(parent)
    pick = int(np.argmin((ys - py.mean()) ** 2 + (xs - px.mean()) ** 2))
    return (float(xs[pick]), float(ys[pick]))


def _region_layers(
    elements: list[dict[str, Any]], labels: np.ndarray, maps: dict[str, Any],
) -> tuple[list[Image.Image], list[np.ndarray]]:
    """One layer per element: its own region plus the part hidden behind a front part.

    The master cannot show what a part looks like behind another one, so the
    hidden area is filled with the colour the part mostly wears. The outline of
    the body is kept, so the filled area still reads as part of the character.
    """
    alpha, rgb, body = maps["alpha"], maps["rgb"], maps["body"]
    luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    edge = body & _dilate(~body, 4)
    z_values = np.array([item["z"] for item in elements], np.float32)
    label_z = np.where(labels >= 0, z_values[np.clip(labels, 0, None)], np.inf)
    layers: list[Image.Image] = []
    owned_masks: list[np.ndarray] = []
    for index, item in enumerate(elements):
        owned = labels == index
        front = body & (label_z < item["z"] - 1e-6)
        if PART_PARENTS.get(item["symbol"]) is None:
            # The root carries the body, so it keeps everything a limb in front
            # of it covers.
            hidden = front
        else:
            # A limb only needs the band its joint hides behind the limb above it.
            hidden = _dilate(owned, JOINT_BAND) & front
        layer = np.zeros((*owned.shape, 4), np.uint8)
        layer[..., :3] = rgb.astype(np.uint8)
        layer[..., 3] = np.where(owned | hidden, alpha, 0)
        if hidden.any() and owned.any():
            fill = _dominant_colour(rgb, owned)
            keep = hidden & edge & (luminance < INK_LEVEL)
            colours = layer[..., :3].astype(np.float32)
            colours[hidden & ~keep] = fill
            layer[..., :3] = colours.astype(np.uint8)
        layers.append(Image.fromarray(layer, "RGBA"))
        owned_masks.append(owned)
    return layers, owned_masks


def _fill_from_master(
    master: Image.Image, matrix: list[float], quad: list[tuple[float, float]],
    scale: float, offset_x: float, offset_y: float, padding: int = 2,
    mask_master: Image.Image | None = None, premasked: bool = False,
) -> tuple[Image.Image, list[float]]:
    """Build the sprite canvas by sampling the master through the element matrix.

    The engine draws this canvas with `matrix`, so every canvas pixel has to hold
    the master content that lands on its own world position. Cropping a master
    rectangle and pasting it would be rotated by the element and miss the master.
    """
    a, b, c, d, tx, ty = matrix
    local = [
        invert_affine(matrix, (px * scale + offset_x, py * scale + offset_y))
        for px, py in quad
    ]
    left, top, right, bottom = _rect(local)
    width = max(1, min(MAX_CANVAS, math.ceil(right - left) + 2 * padding))
    height = max(1, min(MAX_CANVAS, math.ceil(bottom - top) + 2 * padding))
    origin_x = left - padding
    origin_y = top - padding
    coefficients = (
        a / scale, c / scale, (a * origin_x + c * origin_y + tx - offset_x) / scale,
        b / scale, d / scale, (b * origin_x + d * origin_y + ty - offset_y) / scale,
    )
    canvas = master.transform((width, height), Image.Transform.AFFINE, coefficients,
                              resample=Image.Resampling.BICUBIC)
    if not premasked:
        mask = mask_master or Image.new("L", master.size, 0)
        if mask_master is None:
            ImageDraw.Draw(mask).polygon([tuple(point) for point in quad], fill=255)
        canvas.putalpha(ImageChops.multiply(
            canvas.getchannel("A"),
            mask.transform((width, height), Image.Transform.AFFINE, coefficients,
                           resample=Image.Resampling.BILINEAR),
        ))
    return canvas, [origin_x + width / 2, origin_y + height / 2, width, height]


def _fill_native_pivot(
    master: Image.Image, joint: list[float], scale: float, padding: int = 16,
) -> tuple[Image.Image, list[float]]:
    box = master.getchannel("A").getbbox()
    if not box:
        raise ValueError("Cannot place an empty part around a native pivot")
    content = master.crop(box)
    content = content.resize((
        max(1, round(content.width * scale)),
        max(1, round(content.height * scale)),
    ), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (content.width + 2 * padding, content.height + 2 * padding))
    canvas.paste(content, (padding, padding), content)
    pivot_x = padding + (joint[0] - box[0]) * scale
    pivot_y = padding + (joint[1] - box[1]) * scale
    return canvas, [
        canvas.width / 2 - pivot_x,
        canvas.height / 2 - pivot_y,
        canvas.width,
        canvas.height,
    ]


def _preserve_rig_alpha(canvas: Image.Image, rig_root: Path, native: dict[str, Any]) -> None:
    source = Image.open(rig_root / native["image"]).convert("RGBA").getchannel("A")
    alpha = Image.new("L", canvas.size)
    alpha.paste(source, ((canvas.width - source.width) // 2, (canvas.height - source.height) // 2))
    canvas.putalpha(alpha)


def _master_head_path(project: Path, direction: str) -> Path:
    config = load_json(project / "project.json")
    relative = config.get("master_head_views", {}).get(direction, f"masters/head-{direction}.png")
    return project / relative


def _neck_y(project: Path, direction: str, content: list[int]) -> int:
    config = load_json(project / "project.json")
    configured = config.get("master_neck_y", {}).get(direction)
    if configured is not None:
        return int(configured)
    head_path = _master_head_path(project, direction)
    if head_path.is_file():
        return content[1] + Image.open(head_path).height
    return content[1] + int((content[3] - content[1]) * 0.7)


def _head_master_layer(
    project: Path, direction: str, content: list[int], size: tuple[int, int],
    threshold: int,
) -> tuple[Image.Image, list[int]]:
    """The master head placed in master pixel space, so it can be sampled like a part."""
    head_path = _master_head_path(project, direction)
    head = _remove_edge_background(Image.open(head_path).convert("RGB"), threshold)
    box = head.getchannel("A").getbbox()
    if not box:
        raise ValueError(f"Master head has no visible art: {head_path}")
    layer = Image.new("RGBA", size, (255, 255, 255, 0))
    layer.paste(head, (content[0], content[1]), head)
    return layer, [
        content[0] + box[0], content[1] + box[1], content[0] + box[2], content[1] + box[3],
    ]


def _expression_directions(project: Path) -> dict[int, str]:
    """The view every head_expression frame was drawn for."""
    counts: dict[int, Counter] = defaultdict(Counter)
    backup = project / "masters" / "animation-sources"
    paths = (
        sorted(backup.glob("*.json")) if backup.is_dir()
        else sorted((project / "animations").glob("*.json"))
    )
    for path in paths:
        for animation in load_json(path)["animations"]:
            name = animation["full_name"]
            facing = (
                "down" if name.endswith("down") else "up" if name.endswith("up")
                else "facing5" if name.endswith("facing5") else "other"
            )
            for frame in animation["frames"]:
                for element in frame["elements"]:
                    if element["symbol"] in ("face", "head_expression"):
                        counts[element["frame"]][facing] += 1
    return {
        number: "side" if counter["facing5"] > counter["down"] else "front"
        for number, counter in counts.items()
    }


def _align_head(content: Image.Image, neutral: Image.Image) -> tuple[float, float, float, float]:
    """Scale and offset that put a re-rendered head on the neutral head silhouette.

    An expression head is redrawn at another resolution, so it is matched against
    the neutral outline instead of being trusted to share its frame.
    """
    step = 4
    width, height = neutral.size
    target_size = (max(1, width // step), max(1, height // step))
    target = np.asarray(
        neutral.getchannel("A").resize(target_size, Image.Resampling.BILINEAR)) > 127
    base = min(width / content.width, height / content.height)
    best = (0.0, base, (width - content.width * base) / 2, (height - content.height * base) / 2)
    for index in range(-6, 7):
        factor = base * (1 + 0.01 * index)
        size = (
            max(1, round(content.width * factor / step)),
            max(1, round(content.height * factor / step)),
        )
        mask = np.asarray(
            content.getchannel("A").resize(size, Image.Resampling.BILINEAR)) > 127
        left = (target_size[0] - size[0]) / 2
        top = (target_size[1] - size[1]) / 2
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                x0 = int(round(left)) + dx
                y0 = int(round(top)) + dy
                sx0, sy0 = max(0, -x0), max(0, -y0)
                sx1 = min(size[0], target_size[0] - x0)
                sy1 = min(size[1], target_size[1] - y0)
                if sx1 <= sx0 or sy1 <= sy0:
                    continue
                canvas = np.zeros(target.shape, bool)
                canvas[y0 + sy0:y0 + sy1, x0 + sx0:x0 + sx1] = mask[sy0:sy1, sx0:sx1]
                union = int((canvas | target).sum())
                if not union:
                    continue
                score = float((canvas & target).sum()) / union
                if score > best[0]:
                    best = (score, factor, x0 * step, y0 * step)
    return best


def _register_head(
    source: Path, neutral_layer: Image.Image, neutral_box: list[int],
    size: tuple[int, int], threshold: int,
) -> tuple[Image.Image, float]:
    """An expression head placed in master pixel space on top of the neutral head."""
    image = _remove_edge_background(Image.open(source).convert("RGB"), threshold)
    box = image.getchannel("A").getbbox()
    if not box:
        raise ValueError(f"Expression head has no visible art: {source}")
    content = image.crop(box)
    score, factor, dx, dy = _align_head(content, neutral_layer.crop(tuple(neutral_box)))
    resized = content.resize(
        (max(1, round(content.width * factor)), max(1, round(content.height * factor))),
        Image.Resampling.LANCZOS,
    )
    layer = Image.new("RGBA", size, (255, 255, 255, 0))
    layer.paste(resized, (round(neutral_box[0] + dx), round(neutral_box[1] + dy)), resized)
    return layer, score


def _add_neck_stub(
    layers: list[Image.Image], elements: list[dict[str, Any]], master: Image.Image,
    neck_y: int, stub: int,
) -> None:
    """Give the root part the neck column above the head cut.

    The head is its own sprite and lifts or tilts in the animations, so a cut at
    the neck line opens a gap. The stub copies the master pixels, which keeps
    the assembled idle equal to the master.
    """
    root = next(
        (index for index, item in enumerate(elements)
         if PART_PARENTS.get(item["symbol"]) is None), None)
    top = max(0, neck_y - stub)
    if root is None or stub <= 0 or top >= neck_y:
        return
    layer = np.array(layers[root])
    layer[top:neck_y, :, :3] = np.array(master.convert("RGB"))[top:neck_y]
    layer[top:neck_y, :, 3] = np.array(master.getchannel("A"))[top:neck_y]
    layers[root] = Image.fromarray(layer, "RGBA")


def _allocate_frames(
    targets: dict[tuple[str, int], list[dict[str, Any]]],
    build: dict[str, Any],
    priority: list[str],
) -> dict[str, dict[str, dict[str, int]]]:
    """Give every (direction, depth slot) group its own build frame.

    One build frame can only hold one texture, so a frame drawn by several
    directions or by several limbs of one direction needs one frame per group.
    """
    remap: dict[str, dict[str, dict[str, int]]] = {}
    for (symbol, frame), users in sorted(targets.items()):
        if symbol in SUPPRESSED_BODY_SYMBOLS:
            continue
        groups = {(user["direction"], user["slot"]) for user in users}
        if len(groups) < 2:
            continue
        entry = build["symbols"].get(symbol)
        if not entry:
            continue
        template = next((item for item in entry["frames"] if item["frame"] == frame), None)
        if template is None:
            continue
        next_number = max(item["frame"] for item in entry["frames"]) + 1
        ordered = sorted(groups, key=lambda key: (
            priority.index(key[0]) if key[0] in priority else len(priority), key[1],
        ))
        table: dict[str, int] = {}
        for index, key in enumerate(ordered):
            number = frame if index == 0 else next_number
            if index:
                next_number += 1
                created = dict(template)
                created["frame"] = number
                created["image"] = f"sprites/{symbol}/{number:04d}.png"
                entry["frames"].append(created)
            table[f"{key[0]}:{key[1]}"] = number
        entry["frames"].sort(key=lambda item: item["frame"])
        remap.setdefault(symbol, {})[str(frame)] = table
    return remap


def _materialize_remap_frames(
    build: dict[str, Any], remap: dict[str, dict[str, dict[str, int]]],
) -> list[str]:
    created: list[str] = []
    for symbol, frames in remap.items():
        entry = build["symbols"].get(symbol)
        if not entry:
            continue
        for source_text, table in frames.items():
            template = next(
                (item for item in entry["frames"] if item["frame"] == int(source_text)), None)
            if template is None:
                continue
            for number in set(table.values()):
                if any(item["frame"] == number for item in entry["frames"]):
                    continue
                target = dict(template)
                target["frame"] = number
                target["image"] = f"sprites/{symbol}/{number:04d}.png"
                entry["frames"].append(target)
                created.append(f"{symbol}/{number}")
        entry["frames"].sort(key=lambda item: item["frame"])
    return created


def _patch_animations(project: Path, remap: dict[str, dict[str, dict[str, int]]]) -> list[str]:
    """Point every direction-specific animation element at its own build frame."""
    patched: list[str] = []
    for path in sorted((project / "animations").glob("*.json")):
        data = load_json(path)
        changed = False
        for animation in data["animations"]:
            direction = FACING_DIRECTIONS.get(animation["facing"])
            if direction is None:
                continue
            for frame in animation["frames"]:
                grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
                for element in frame["elements"]:
                    grouped.setdefault((element["symbol"], element["frame"]), []).append(element)
                for (symbol, number), items in grouped.items():
                    table = remap.get(symbol, {}).get(str(number))
                    if not table:
                        continue
                    fallback = max(
                        (value for key, value in table.items() if key.startswith(direction + ":")),
                        default=None,
                    )
                    for slot, element in enumerate(sorted(items, key=lambda item: (item["z"], item["order"]))):
                        target = table.get(f"{direction}:{slot}", fallback)
                        if target is not None and target != element["frame"]:
                            element["frame"] = target
                            changed = True
        if changed:
            write_json(path, data)
            patched.append(path.name)
    return patched


def _frame_direction_counts(
    rig_animations: dict[str, Any],
) -> dict[tuple[str, int], Counter[str]]:
    """How often every native body frame is drawn by each direction.

    Animations without a single facing (masks 15, 240, 248, 255) cannot vote,
    so only direction-specific animations contribute.
    """
    counts: dict[tuple[str, int], Counter[str]] = defaultdict(Counter)
    for animation in rig_animations.values():
        direction = FACING_DIRECTIONS.get(animation["facing"])
        if direction is None:
            continue
        for frame in animation["frames"]:
            for element in frame["elements"]:
                if element["symbol"] in BODY_SYMBOLS:
                    counts[(element["symbol"], element["frame"])][direction] += 1
    return counts


def _vote_direction(
    rig_animation: dict[str, Any] | None,
    counts: dict[tuple[str, int], Counter[str]],
) -> str | None:
    """Guess which direction an all-facing animation was drawn for."""
    if rig_animation is None:
        return None
    keys = {
        (element["symbol"], element["frame"])
        for frame in rig_animation["frames"]
        for element in frame["elements"]
        if element["symbol"] in BODY_SYMBOLS
    }
    votes: Counter[str] = Counter()
    for key in keys:
        votes.update(counts.get(key, {}))
    if not votes:
        return None
    order = list(DEFAULT_FRAME_PRIORITY)
    return max(votes, key=lambda name: (
        votes[name], -(order.index(name) if name in order else len(order)),
    ))


def _quad_center(points: list[tuple[float, float]]) -> tuple[float, float]:
    return (
        sum(point[0] for point in points) / len(points),
        sum(point[1] for point in points) / len(points),
    )


def _animation_directions(project: Path, rig_animations: dict[str, Any]) -> dict[str, str]:
    """The direction every stored animation is drawn for.

    All-facing animations (masks 15, 240, 248, 255) cannot be split per direction,
    so they vote with the native frames they use.
    """
    counts = _frame_direction_counts(rig_animations)
    result: dict[str, str] = {}
    for path in sorted((project / "animations").glob("*.json")):
        for animation in load_json(path)["animations"]:
            direction = FACING_DIRECTIONS.get(animation["facing"])
            if direction is None:
                direction = _vote_direction(
                    rig_animations.get(animation["full_name"]), counts)
            if direction:
                result[animation["full_name"]] = direction
    return result


def _canonical_frames(
    targets: dict[tuple[str, int], list[dict[str, Any]]],
    remap: dict[str, dict[str, dict[str, int]]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """The mapped build frame of every (direction, symbol, limb), keyed by limb slot.

    Limb 0 is the front-most limb, which is the one the master actually shows.
    """
    canonical: dict[str, dict[str, dict[str, Any]]] = {}
    for (symbol, frame), users in targets.items():
        if symbol in SUPPRESSED_BODY_SYMBOLS:
            continue
        table = remap.get(symbol, {}).get(str(frame), {})
        for user in users:
            number = table.get(f"{user['direction']}:{user['slot']}", frame)
            entry = canonical.setdefault(user["direction"], {}).setdefault(
                symbol, {"frames": set(), "slot0": number, "slots": {}})
            entry["frames"].add(number)
            entry["slots"][user["limb"]] = number
            if user["limb"] == 0:
                entry["slot0"] = number
    return canonical


def _reference_limbs(
    elements: list[dict[str, Any]],
) -> dict[str, dict[int, tuple[float, float]]]:
    """Where every limb sits in its parent frame in the native reference pose."""
    table: dict[str, dict[int, tuple[float, float]]] = {}
    for symbol in HIERARCHY:
        parent = PART_PARENTS.get(symbol)
        if parent is None:
            continue
        parents = [item for item in elements if item["symbol"] == parent]
        if not parents:
            continue
        group = sorted(
            (item for item in elements if item["symbol"] == symbol),
            key=lambda item: (item["z"], item["order"]),
        )
        for slot, item in enumerate(group):
            anchor = min(parents, key=lambda other: math.dist(
                (other["matrix"][4], other["matrix"][5]),
                (item["matrix"][4], item["matrix"][5])))
            table.setdefault(symbol, {})[slot] = invert_affine(
                anchor["matrix"], (item["matrix"][4], item["matrix"][5]))
    return table


ARM_CHAIN_LAYERS = ("ARM_normal", "ARM_carry")


def _chain_of(item: dict[str, Any], slots: dict[int, int]) -> Any:
    """The limb chain an element belongs to inside one frame."""
    if item["symbol"] in ("arm_upper", "arm_lower", "hand"):
        return item["layer"] if item["layer"] in ARM_CHAIN_LAYERS else "near"
    return slots.get(item["order"], 0)


def _frame_slots(
    elements: list[dict[str, Any]],
    reference: dict[str, dict[int, tuple[float, float]]],
) -> dict[int, int]:
    """The limb slot every limb element of one frame draws.

    The arms keep their chain: the layers Klei switches when an item is held name
    the arm, while the draw depth changes from frame to frame. The legs have no
    such layer, and their depth order never flips in the native data.
    """
    slots: dict[int, int] = {}
    for item in elements:
        if item["symbol"] in ("arm_upper", "arm_lower", "hand"):
            slots[item["order"]] = 1 if item["layer"] in ARM_CHAIN_LAYERS else 0
        elif item["symbol"] not in ("leg", "foot"):
            slots[item["order"]] = 0
    for symbol in ("leg", "foot"):
        group = sorted(
            (item for item in elements if item["symbol"] == symbol),
            key=lambda item: (item["z"], item["order"]),
        )
        limit = max(reference.get(symbol, {0: (0.0, 0.0)}))
        for rank, item in enumerate(group):
            slots[item["order"]] = min(rank, limit)
    return slots


def _limb_distance(
    child: dict[str, Any], candidate: dict[str, Any],
    table: dict[int, tuple[float, float]],
) -> float:
    """How far a limb pivot sits from where the native pose puts it."""
    try:
        local = invert_affine(
            candidate["matrix"], (child["matrix"][4], child["matrix"][5]))
    except ValueError:
        return float("inf")
    return min(math.dist(local, value) for value in table.values())


def _native_matrices(
    rig_animations: dict[str, Any],
) -> dict[tuple[str, int, int], list[float]]:
    """The matrix the native animation gives every element, by animation, frame and order.

    The stored animations are retargeted, so their matrices move away from the native
    ones. Telling a limb from its twin has to read the native pose, or a second run of
    the mapping would pair differently from the first and move a few limbs again.
    """
    table: dict[tuple[str, int, int], list[float]] = {}
    for name, entry in rig_animations.items():
        for index, frame in enumerate(entry["frames"]):
            for element in frame["elements"]:
                table[(name, index, element["order"])] = element["matrix"]
    return table


def _native_elements(
    elements: list[dict[str, Any]], native: dict[tuple[str, int, int], list[float]],
    animation: str, index: int,
) -> list[dict[str, Any]]:
    """The elements of one stored frame carrying the matrices of the native animation."""
    view: list[dict[str, Any]] = []
    for element in elements:
        matrix = native.get((animation, index, element["order"]))
        if matrix is None:
            return elements
        view.append({**element, "matrix": matrix})
    return view


def _pair_limbs(
    elements: list[dict[str, Any]],
    reference: dict[str, dict[int, tuple[float, float]]],
) -> dict[int, tuple[int | None, int]]:
    """The parent and limb slot every limb element of one frame belongs to.

    One frame draws several limbs of the same symbol and their draw order changes
    from frame to frame, so a limb is told apart by the chain it belongs to and
    its parent is the element of that chain, never the one drawn next to it.
    """
    slots = _frame_slots(elements, reference)
    pairs: dict[int, tuple[int | None, int]] = {}
    for symbol in HIERARCHY:
        parent = PART_PARENTS.get(symbol)
        table = reference.get(symbol)
        if parent is None or not table:
            continue
        children = [item for item in elements if item["symbol"] == symbol]
        parents = [item for item in elements if item["symbol"] == parent]
        for child in children:
            slot = slots.get(child["order"], 0)
            if not parents:
                pairs[child["order"]] = (None, slot)
                continue
            chain = _chain_of(child, slots)
            own = [item for item in parents if _chain_of(item, slots) == chain]
            anchor = min(own or parents,
                         key=lambda item: _limb_distance(child, item, table))
            pairs[child["order"]] = (anchor["order"], slot)
    return pairs


def _unify_animation_frames(
    project: Path,
    directions: dict[str, str],
    canonical: dict[str, dict[str, dict[str, Any]]],
    references: dict[str, dict[str, dict[int, tuple[float, float]]]],
    native: dict[tuple[str, int, int], list[float]],
) -> dict[str, Any]:
    """Point every body element at the mapped frame of its own limb.

    Every limb owns a canvas built around its own joint, so a limb that borrows
    the layer of its twin must keep that twin frame: drawing the front limb canvas
    on the far limb shifts the art by the distance between the two joints.
    """
    report: dict[str, Any] = {
        "patched_animations": [], "rewritten_elements": 0, "directions": {},
        "unpaired_elements": 0,
    }
    for path in sorted((project / "animations").glob("*.json")):
        data = load_json(path)
        changed = False
        for animation in data["animations"]:
            direction = directions.get(animation["full_name"])
            table = canonical.get(direction, {}) if direction else {}
            reference = references.get(direction, {}) if direction else {}
            if not table or not reference:
                continue
            report["directions"][animation["full_name"]] = direction
            for index, frame in enumerate(animation["frames"]):
                pairs = _pair_limbs(_native_elements(
                    frame["elements"], native, animation["full_name"], index), reference)
                for element in frame["elements"]:
                    entry = table.get(element["symbol"])
                    if entry is None:
                        continue
                    slot = pairs.get(element["order"], (None, None))[1]
                    if slot is None:
                        report["unpaired_elements"] += 1
                        slot = 0
                    number = entry["slots"].get(slot, entry["slot0"])
                    if element["frame"] != number:
                        element["frame"] = number
                        changed = True
                        report["rewritten_elements"] += 1
        if changed:
            write_json(path, data)
            report["patched_animations"].append(path.name)
    return report


def _reference_linear(
    elements: list[dict[str, Any]],
) -> dict[str, dict[int, tuple[float, float, float, float]]]:
    """The linear part every limb has in the native reference pose."""
    table: dict[str, dict[int, tuple[float, float, float, float]]] = {}
    for symbol in {item["symbol"] for item in elements}:
        group = sorted(
            (item for item in elements if item["symbol"] == symbol),
            key=lambda item: (item["z"], item["order"]),
        )
        for slot, item in enumerate(group):
            a, b, c, d = item["matrix"][:4]
            table.setdefault(symbol, {})[slot] = (a, b, c, d)
    return table


def _reference_head_linear(
    rig_animations: dict[str, Any], animation: str
) -> dict[str, tuple[float, float, float, float]]:
    """The linear part every head group has in the native reference pose."""
    entry = rig_animations.get(animation)
    table: dict[str, tuple[float, float, float, float]] = {}
    if not entry:
        return table
    for element in entry["frames"][0]["elements"]:
        symbol = HEAD_SHAPE_GROUPS.get(element["symbol"])
        if symbol is None or symbol in table:
            continue
        a, b, c, d = element["matrix"][:4]
        table[symbol] = (a, b, c, d)
    return table


def _reference_shape(
    matrix: list[float], reference: tuple[float, float, float, float]
) -> list[float] | None:
    """The linear part that keeps the animated rotation but the reference shape.

    The native animation rescales and squashes the sprites of its own rig. The
    master art is drawn at the size the master shows, so only the rotation of the
    delta between the animated and the reference matrix is kept.
    """
    a, b, c, d = matrix[:4]
    ra, rb, rc, rd = reference
    determinant = ra * rd - rb * rc
    if abs(determinant) < 1e-9:
        return None
    p = (a * rd - c * rb) / determinant
    q = (c * ra - a * rc) / determinant
    r = (b * rd - d * rb) / determinant
    s = (d * ra - b * rc) / determinant
    if p * s - q * r >= 0:
        norm = math.hypot(p + s, q - r)
        if norm < 1e-9:
            return None
        ua, ub, uc, ud = (p + s) / norm, (r - q) / norm, (q - r) / norm, (p + s) / norm
    else:
        norm = math.hypot(p - s, q + r)
        if norm < 1e-9:
            return None
        ua, ub, uc, ud = (p - s) / norm, (r + q) / norm, (q + r) / norm, (s - p) / norm
    return [
        ua * ra + uc * rb,
        ub * ra + ud * rb,
        ua * rc + uc * rd,
        ub * rc + ud * rd,
    ]


def _retarget_animations(
    project: Path,
    directions: dict[str, str],
    retarget: dict[str, dict[str, dict[int, dict[str, Any]]]],
    references: dict[str, dict[str, dict[int, tuple[float, float]]]],
    shapes: dict[str, dict[str, dict[int, tuple[float, float, float, float]]]],
    head_shapes: dict[str, dict[str, tuple[float, float, float, float]]],
    native: dict[tuple[str, int, int], list[float]],
    preserve_native_shapes: bool = False,
) -> dict[str, Any]:
    """Keep every limb attached to the limb above it in every animation frame.

    The master has other proportions than the native rig, so a native pivot sits
    away from the master joint and rotating the limb swings it off the body.
    Moving the pivot onto the master joint and deriving the child translation from
    its own parent keeps the chain connected, and the linear part is reduced to
    the rotation the animation adds, so the master art keeps its own size. The
    head gets the same treatment: a head drawn far larger than the native one
    turns every native squash into a visible change of the master proportions.
    """
    report: dict[str, Any] = {
        "patched_animations": [], "rewritten_elements": 0, "unpaired_elements": 0,
        "rescaled_elements": 0, "rescaled_head_elements": 0,
        "reattached_head_elements": 0,
    }
    for path in sorted((project / "animations").glob("*.json")):
        data = load_json(path)
        changed = False
        for animation in data["animations"]:
            direction = directions.get(animation["full_name"], "")
            table = retarget.get(direction, {})
            reference = references.get(direction, {})
            shape_table = shapes.get(direction, {})
            head_table = head_shapes.get(direction, {})
            if not table or not reference:
                continue
            for index, frame in enumerate(animation["frames"]):
                native_frame = _native_elements(
                    frame["elements"], native, animation["full_name"], index)
                pairs = _pair_limbs(native_frame, reference)
                by_order = {element["order"]: element for element in frame["elements"]}
                for symbol in HIERARCHY:
                    for element in frame["elements"]:
                        if element["symbol"] != symbol:
                            continue
                        pair = pairs.get(element["order"])
                        slot = pair[1] if pair else 0
                        shape = shape_table.get(symbol, {}).get(slot)
                        if shape is not None and not preserve_native_shapes:
                            linear = _reference_shape(element["matrix"], shape)
                            if linear is not None:
                                element["matrix"] = [
                                    *linear, element["matrix"][4], element["matrix"][5]]
                                changed = True
                                report["rescaled_elements"] += 1
                        if PART_PARENTS.get(symbol) is None:
                            continue
                        if pair is None:
                            report["unpaired_elements"] += 1
                            continue
                        info = table.get(symbol, {}).get(slot)
                        anchor = by_order.get(pair[0]) if pair[0] is not None else None
                        if info is None or anchor is None or "parent_local" not in info:
                            continue
                        local = info["parent_local"]
                        pa, pb, pc, pd, ptx, pty = anchor["matrix"]
                        element["matrix"] = [
                            element["matrix"][0], element["matrix"][1],
                            element["matrix"][2], element["matrix"][3],
                            pa * local[0] + pc * local[1] + ptx,
                            pb * local[0] + pd * local[1] + pty,
                        ]
                        changed = True
                        report["rewritten_elements"] += 1
                for element in frame["elements"]:
                    shape = head_table.get(HEAD_SHAPE_GROUPS.get(element["symbol"], ""))
                    if shape is None or preserve_native_shapes:
                        continue
                    linear = _reference_shape(element["matrix"], shape)
                    if linear is None:
                        continue
                    element["matrix"] = [
                        *linear, element["matrix"][4], element["matrix"][5]]
                    changed = True
                    report["rescaled_head_elements"] += 1
                native_torso = next(
                    (item for item in native_frame if item["symbol"] == "torso"), None)
                torso = next(
                    (item for item in frame["elements"] if item["symbol"] == "torso"), None)
                if native_torso is not None and torso is not None:
                    ta, tb, tc, td, ttx, tty = torso["matrix"]
                    native_by_symbol = {item["symbol"]: item for item in native_frame}
                    for element in frame["elements"]:
                        if element["symbol"] not in HEAD_SHAPE_GROUPS:
                            continue
                        source = native_by_symbol.get(
                            HEAD_ATTACH_ALIAS.get(element["symbol"], element["symbol"]))
                        if source is None:
                            continue
                        try:
                            local = invert_affine(
                                native_torso["matrix"],
                                (source["matrix"][4], source["matrix"][5]))
                        except ValueError:
                            continue
                        element["matrix"] = [
                            element["matrix"][0], element["matrix"][1],
                            element["matrix"][2], element["matrix"][3],
                            ta * local[0] + tc * local[1] + ttx,
                            tb * local[0] + td * local[1] + tty,
                        ]
                        changed = True
                        report["reattached_head_elements"] += 1
        if changed:
            write_json(path, data)
            report["patched_animations"].append(path.name)
    return report


def _referenced_frames(project: Path) -> set[tuple[str, int]]:
    """Every (symbol, frame) any stored animation still draws."""
    return referenced_frames(project)


def _align_unused_frames(
    project: Path, build: dict[str, Any], used: set[tuple[str, int]],
) -> list[str]:
    """Make frames no animation draws match the sprite file they still hold.

    Mapping no longer writes them, so their canvas and their sprite can disagree;
    the validator compares the two.
    """
    realigned: list[str] = []
    for symbol in BODY_SYMBOLS:
        entry = build["symbols"].get(symbol)
        if not entry:
            continue
        for target in entry["frames"]:
            if (symbol, target["frame"]) in used:
                continue
            sprite = project / target["image"]
            if not sprite.is_file():
                continue
            with Image.open(sprite) as image:
                width, height = image.size
            if (round(target["bbox"][2]), round(target["bbox"][3])) == (width, height):
                continue
            target["bbox"] = [target["bbox"][0], target["bbox"][1], width, height]
            realigned.append(f"{symbol}/{target['frame']}")
    return realigned


def apply_master_mapping(
    project: Path,
    rig_root: Path,
    directions: list[str] | None = None,
    regions: dict[str, dict[str, Any]] | None = None,
    background_threshold: int = 8,
) -> dict[str, Any]:
    """Place body parts with one shared master-pixel to world-unit mapping.

    Default layers are sampled through their element matrices. Native-pivot
    layers instead crop each complete segmented part around its root reference
    or contact joint, then rebuild the canvas bbox around that pivot.
    """
    config = load_json(project / "project.json")
    build = load_json(project / "build.json")
    rig_build = load_json(rig_root / "build.json")
    rig_animations = loaded_animations(rig_root)
    native = _native_matrices(rig_animations)
    directions = directions or list(DIRECTION_ANIMATION)
    overrides = regions if regions is not None else config.get("master_body_regions", {})
    seed_overrides = config.get("master_body_seeds", {})
    priority = list(config.get("master_frame_priority", DEFAULT_FRAME_PRIORITY))
    part_mask = config.get("master_part_mask", DEFAULT_PART_MASK)
    mask_dilate = int(config.get("master_mask_dilate", DEFAULT_MASK_DILATE))
    neck_stub = int(config.get("master_neck_stub", DEFAULT_NECK_STUB))
    report: dict[str, Any] = {
        "method": "sprite canvases sampled from the master through each element matrix",
        "note": "frame numbers, matrices and regions come from the animation data; "
                "a master rectangle is never pasted and rotated by the element",
        "frame_priority": priority,
        "suppressed_symbols": list(SUPPRESSED_BODY_SYMBOLS),
        "directions": {},
    }

    contexts: dict[str, dict[str, Any]] = {}
    seed_reports: dict[str, Any] = {}
    targets: dict[tuple[str, int], list[dict[str, Any]]] = {}
    retarget: dict[str, dict[str, dict[int, dict[str, Any]]]] = {}
    references: dict[str, dict[str, dict[int, tuple[float, float]]]] = {}
    shapes: dict[str, dict[str, dict[int, tuple[float, float, float, float]]]] = {}
    head_shapes: dict[str, dict[str, tuple[float, float, float, float]]] = {}
    for direction in directions:
        animation = DIRECTION_ANIMATION[direction]
        master_path = project / config["master_views"][direction]
        if not master_path.is_file():
            raise FileNotFoundError(f"Master view missing: {master_path}")
        master = Image.open(master_path).convert("RGB")
        content = master_content_box(master)
        world_box = proportion_metrics(rig_root, animation)["full_box_native_units"]
        scale, offset_x, offset_y = uniform_transform(content, world_box)
        assembled_render = config.get("master_assembled_render")
        if assembled_render:
            render_scale = float(assembled_render["scale"])
            canvas_size = tuple(assembled_render["canvas"])
            probe = render_frame(rig_root, animation, canvas=canvas_size, scale=render_scale)
            probe_box = probe.getchannel("A").point(lambda value: 255 if value > 18 else 0).getbbox()
            if probe_box is None:
                raise ValueError(f"Assembled rig is invisible in {animation}")
            scale = ((probe_box[3] - probe_box[1]) / render_scale) / (content[3] - content[1])
            origin_x, origin_y = canvas_size[0] / 2, canvas_size[1] - 100
            offset_x = (probe_box[0] - origin_x) / render_scale - content[0] * scale
            offset_y = (probe_box[1] - origin_y) / render_scale - content[1] * scale
            world_box = [
                content[0] * scale + offset_x, content[1] * scale + offset_y,
                content[2] * scale + offset_x, content[3] * scale + offset_y,
            ]
        elements = _body_elements(rig_animations, rig_build, animation)
        references[direction] = _reference_limbs(elements)
        shapes[direction] = _reference_linear(elements)
        head_shapes[direction] = _reference_head_linear(rig_animations, animation)
        native_body_box = _rect([point for item in elements for point in item["quad"]])
        native_art_box = _art_extent(rig_root, elements)
        neck_y = _neck_y(project, direction, content)
        master_body_box = _master_body_box(master, content, neck_y)
        contexts[direction] = {
            "master": _remove_edge_background(master, background_threshold),
            "scale": scale,
            "offset": (offset_x, offset_y),
            "content": content,
        }
        direction_overrides = overrides.get(direction, {})
        parts: dict[str, Any] = {}
        direction_retarget: dict[str, dict[int, dict[str, Any]]] = {}
        quads: list[list[tuple[float, float]]] = []
        sources: list[str] = []
        for item in elements:
            override = direction_overrides.get(f"{item['symbol']}/{item['frame']}")
            if override is not None:
                quads.append(_region_quad(override))
                sources.append("override")
            elif assembled_render:
                quads.append([
                    ((x - offset_x) / scale, (y - offset_y) / scale)
                    for x, y in item["quad"]
                ])
                sources.append("assembled_rig")
            else:
                quads.append(_correspond(item["quad"], native_body_box, master_body_box))
                sources.append("correspondence")
        owned_masks: list[np.ndarray] = []
        shared: dict[int, int] = {}
        contexts[direction]["shared"] = shared
        if part_mask == "seeded":
            art_quads = [
                quads[index] if sources[index] == "override" else art
                for index, art in enumerate(_art_quads(rig_root, elements, native_art_box, master_body_box))
            ]
            labels, seed_report, maps = _seeded_regions(
                contexts[direction]["master"], elements, art_quads, master_body_box,
                seed_overrides.get(direction, {}))
            layers, owned_masks = _region_layers(elements, labels, maps)
            # A part the master hides behind the body owns nothing, so it borrows
            # the layer of its twin on the other side.
            for index, item in enumerate(elements):
                if int(owned_masks[index].sum()) >= MIN_OWNED_PIXELS:
                    continue
                twins = [
                    other for other, entry in enumerate(elements)
                    if entry["symbol"] == item["symbol"] and other != index
                    and int(owned_masks[other].sum()) >= MIN_OWNED_PIXELS
                ]
                if not twins:
                    continue
                twin = max(twins, key=lambda other: int(owned_masks[other].sum()))
                layers[index] = layers[twin]
                shared[index] = twin
            if shared:
                seed_report["shared"] = {
                    f"{elements[index]['symbol']}/{elements[index]['frame']}#{elements[index]['slot']}":
                    f"{elements[twin]['symbol']}/{elements[twin]['frame']}#{elements[twin]['slot']}"
                    for index, twin in shared.items()
                }
            contexts[direction]["layers"] = layers
            if config.get("master_native_pivot_layers"):
                for item in elements:
                    item["custom_layer"] = True
            seed_reports[direction] = seed_report
        elif assembled_render:
            layer_overrides = config.get("master_part_layers", {}).get(direction, {})
            layers = []
            for item in elements:
                key = f"{item['symbol']}/{item['frame']}#{item['slot']}"
                relative = layer_overrides.get(key, layer_overrides.get(f"{item['symbol']}/{item['frame']}"))
                item["custom_layer"] = relative is not None or key in layer_overrides
                item["custom_layer_hidden"] = relative is None and key in layer_overrides
                if relative is None and key in layer_overrides:
                    layers.append(Image.new("RGBA", contexts[direction]["master"].size, (255, 255, 255, 0)))
                elif relative is not None:
                    layer = Image.open(project / relative).convert("RGBA")
                    if layer.size != contexts[direction]["master"].size:
                        raise ValueError(f"Part layer size must match the master: {relative}")
                    layers.append(layer)
                else:
                    layers.append(contexts[direction]["master"])
            contexts[direction]["layers"] = layers
        else:
            contexts[direction]["layers"] = _isolate_layers(
                contexts[direction]["master"], elements, quads, master_body_box)
        _add_neck_stub(
            contexts[direction]["layers"], elements, contexts[direction]["master"],
            neck_y, neck_stub)
        # Limb order per symbol. `_body_elements` numbers slots per build frame, which
        # collapses to one slot when a direction draws each limb from its own frame,
        # so the retarget needs its own per-symbol order.
        limb_slots: dict[int, int] = {}
        for symbol in {item["symbol"] for item in elements}:
            group = sorted(
                (item for item in elements if item["symbol"] == symbol),
                key=lambda value: (value["z"], value["order"]),
            )
            for index, item in enumerate(group):
                limb_slots[id(item)] = index
        # Where a part meets its parent in the master is where its joint sits.
        joints: dict[int, tuple[float, float]] = {}
        for index, item in enumerate(elements):
            parent = PART_PARENTS.get(item["symbol"])
            if not parent or not owned_masks:
                continue
            candidates = [other for other, entry in enumerate(elements) if entry["symbol"] == parent]
            if not candidates:
                continue
            anchor = min(candidates, key=lambda other: math.dist(
                (elements[other]["matrix"][4], elements[other]["matrix"][5]),
                (item["matrix"][4], item["matrix"][5])))
            joint = _contact_joint(owned_masks[index], owned_masks[anchor])
            if joint is not None:
                joints[index] = joint
        for index, twin in shared.items():
            # A borrowed layer sits on the twin joint. The master hides the limb,
            # so the twin pixels are the only art it has, and binding them to the
            # twin joint keeps the limb attached when an animation moves it: a
            # canvas sampled around another joint would leave the art behind.
            if twin not in joints:
                continue
            joints[index] = joints[twin]
        for index, item in enumerate(elements):
            key = f"{item['symbol']}/{item['frame']}"
            quad = quads[index]
            source = sources[index]
            matrix = item["matrix"]
            pivot = (matrix[4], matrix[5])
            if not assembled_render and PART_PARENTS.get(item["symbol"], "") is not None:
                # The part has a parent: anchor the pivot on the master joint, which
                # sits where the master limb is, not where the native limb is.
                joint = joints.get(index)
                if joint is not None:
                    pivot = (joint[0] * scale + offset_x, joint[1] * scale + offset_y)
                else:
                    world_quad = [
                        (px * scale + offset_x, py * scale + offset_y) for px, py in quad
                    ]
                    native_center = _quad_center(item["quad"])
                    master_center = _quad_center(world_quad)
                    pivot = (
                        matrix[4] + master_center[0] - native_center[0],
                        matrix[5] + master_center[1] - native_center[1],
                    )
                matrix = [*matrix[:4], pivot[0], pivot[1]]
            targets.setdefault((item["symbol"], item["frame"]), []).append({
                "direction": direction,
                "slot": item["slot"],
                "limb": limb_slots[id(item)],
                "z": item["z"],
                "matrix": matrix,
                "native": item["native"],
                "quad": quad,
                "layer": index,
                "layer_quad": _layer_quad(contexts[direction]["layers"][index]),
                "custom_layer": item.get("custom_layer", False),
                "custom_layer_hidden": item.get("custom_layer_hidden", False),
                "master_joint": (
                    ((matrix[4] - offset_x) / scale, (matrix[5] - offset_y) / scale)
                    if config.get("master_native_pivot_layers")
                    and item["symbol"] in ("torso", "torso_pelvis")
                    else joints.get(index) if config.get("master_native_pivot_layers")
                    else config.get("master_part_joints", {}).get(direction, {}).get(
                        f"{key}#{item['slot']}",
                        config.get("master_part_joints", {}).get(direction, {}).get(key),
                    )
                ),
                "source": source,
            })
            direction_retarget.setdefault(item["symbol"], {})[limb_slots[id(item)]] = {
                "matrix": matrix,
                "pivot": pivot,
            }
            parts[f"{key}#{item['slot']}"] = {
                "frame": item["frame"],
                "slot": item["slot"],
                "z": item["z"],
                "pivot": [round(value, 2) for value in pivot],
                "region": [[round(value, 2) for value in point] for point in quad],
                "region_source": source,
                "joint": [round(value, 2) for value in joints[index]] if index in joints else None,
                "owned_pixels": int(owned_masks[index].sum()) if owned_masks else None,
            }
        for symbol, slots in direction_retarget.items():
            parent = PART_PARENTS.get(symbol)
            parent_slots = direction_retarget.get(parent, {}) if parent else {}
            if not parent_slots:
                continue
            for slot, info in slots.items():
                anchor = parent_slots[min(slot, max(parent_slots))]
                info["parent_local"] = invert_affine(anchor["matrix"], info["pivot"])
        retarget[direction] = direction_retarget
        report["directions"][direction] = {
            "animation": animation,
            "master": str(master_path.relative_to(project)),
            "master_content_box": content,
            "master_body_box": master_body_box,
            "native_body_box": [round(value, 3) for value in native_body_box],
            "native_world_box": world_box,
            "scale_world_per_master_pixel": round(scale, 6),
            "parts": parts,
            "seeds": seed_reports.get(direction),
        }

    remap = {} if assembled_render else config.get("master_frame_remap")
    if remap is None:
        remap = _allocate_frames(targets, build, priority)
        if remap:
            config["master_frame_remap"] = remap
            write_json(project / "project.json", config)
            report["patched_animations"] = _patch_animations(project, remap)
    report["frame_remap"] = remap
    materialized = _materialize_remap_frames(build, remap)
    if materialized:
        report["materialized_frames"] = materialized
    canonical = _canonical_frames(targets, remap)
    report["canonical_frames"] = {
        direction: {
            symbol: {
                "frames": sorted(entry["frames"]),
                "slot0": entry["slot0"],
                "slots": {str(slot): number for slot, number in sorted(entry["slots"].items())},
            }
            for symbol, entry in table.items()
        }
        for direction, table in canonical.items()
    }
    animation_directions = _animation_directions(project, rig_animations)
    if assembled_render:
        report["animation_frames"] = {"status": "preserved_native_frames"}
        report["retarget"] = {"status": "preserved_native_matrices"}
    else:
        report["animation_frames"] = _unify_animation_frames(
            project, animation_directions, canonical, references, native)
        report["retarget"] = _retarget_animations(
            project, animation_directions, retarget, references, shapes, head_shapes, native)
    report["realigned_unused_frames"] = _align_unused_frames(
        project, build, _referenced_frames(project))
    placements: dict[str, dict[str, Any]] = {}
    empty_seeded: list[str] = []
    for (symbol, frame), users in sorted(targets.items()):
        if symbol in SUPPRESSED_BODY_SYMBOLS:
            continue
        table = remap.get(symbol, {}).get(str(frame), {})
        for user in users:
            number = table.get(f"{user['direction']}:{user['slot']}", frame)
            context = contexts[user["direction"]]
            if part_mask in ("isolated", "seeded"):
                if user.get("custom_layer") and user.get("master_joint"):
                    canvas, bbox = _fill_native_pivot(
                        context["layers"][user["layer"]], user["master_joint"], context["scale"])
                else:
                    canvas, bbox = _fill_from_master(
                        context["layers"][user["layer"]], user["matrix"],
                        user["quad"] if assembled_render and not user.get("custom_layer") else user["layer_quad"],
                        context["scale"], *context["offset"], premasked=True,
                    )
                if assembled_render and config.get("master_preserve_native_alpha", True):
                    _preserve_rig_alpha(canvas, rig_root, user["native"])
                if canvas.getchannel("A").getbbox() is None:
                    if (part_mask == "seeded" and user["layer"] not in context["shared"]
                            and not user.get("custom_layer_hidden")):
                        empty_seeded.append(f"{user['direction']}:{symbol}/{number}")
                    canvas.putpixel(
                        (canvas.width // 2, canvas.height // 2), (0, 0, 0, 1))
            else:
                mask_master = None
                if part_mask == "silhouette":
                    mask_master = _silhouette_mask(
                        rig_root, user["native"], user["matrix"],
                        context["master"].size, context["scale"],
                        *context["offset"], mask_dilate,
                    )
                canvas, bbox = _fill_from_master(
                    context["master"], user["matrix"], user["quad"],
                    context["scale"], *context["offset"], mask_master=mask_master,
                )
            placements[f"{symbol}/{number}"] = {
                "image": canvas, "bbox": bbox, "direction": user["direction"],
            }
    if empty_seeded:
        raise ValueError(
            "Seeded master split produced empty visible parts: " + ", ".join(sorted(empty_seeded))
            + ". Adjust master_body_seeds or reject the master before writing sprites.")

    head_info: dict[str, dict[str, Any]] = {}
    for direction in directions:
        animation = DIRECTION_ANIMATION[direction]
        head_path = _master_head_path(project, direction)
        if not head_path.is_file():
            continue
        context = contexts[direction]
        head_frame = HEAD_FRAMES[direction]
        matrix = _element_matrix(rig_animations, animation, "headbase")
        native_head = _native_frame(rig_build, "headbase", head_frame)
        if matrix is None or native_head is None:
            continue
        if assembled_render and not config.get("master_head_full_layer", False):
            head_layer = context["master"]
            scale = context["scale"]
            offset_x, offset_y = context["offset"]
            quad = [
                ((x - offset_x) / scale, (y - offset_y) / scale)
                for x, y in _world_quad(matrix, native_head["bbox"])
            ]
            head_box = [
                min(point[0] for point in quad), min(point[1] for point in quad),
                max(point[0] for point in quad), max(point[1] for point in quad),
            ]
        else:
            head_layer, head_box = _head_master_layer(
                project, direction, context["content"], context["master"].size,
                background_threshold)
            quad = [
                (head_box[0], head_box[1]), (head_box[2], head_box[1]),
                (head_box[2], head_box[3]), (head_box[0], head_box[3]),
            ]
        canvas, bbox = _fill_from_master(
            head_layer, matrix, quad, context["scale"], *context["offset"],
            premasked=True)
        if assembled_render and config.get("master_preserve_native_alpha", True):
            _preserve_rig_alpha(canvas, rig_root, native_head)
        for symbol in HEAD_SYMBOLS:
            placements[f"{symbol}/{head_frame}"] = {"image": canvas, "bbox": bbox}
        head_info[direction] = {
            "matrix": matrix, "quad": quad, "layer": head_layer, "box": head_box,
        }
        scale = context["scale"]
        offset_x, offset_y = context["offset"]
        report["directions"][direction]["head"] = {
            "source": str(head_path.relative_to(project)),
            "master_box": head_box,
            "world_box": [
                round(head_box[0] * scale + offset_x, 2),
                round(head_box[1] * scale + offset_y, 2),
                round(head_box[2] * scale + offset_x, 2),
                round(head_box[3] * scale + offset_y, 2),
            ],
            "native_world_box": [
                round(value, 2) for value in _world_extent(native_head, matrix)],
            "canvas": list(canvas.size),
            "bbox": [round(value, 3) for value in bbox],
            "note": "the head is sampled from the master with the body transform; "
                    "fitting it into the native head extent made it smaller than the master",
        }

    expression_report: dict[str, Any] = {}
    head_expression = build["symbols"].get("head_expression")
    if head_expression:
        usage = _expression_directions(project)
        for expression in head_expression["frames"]:
            number = expression["frame"]
            # A frame no animation draws yet still needs the new geometry, or a
            # later animation would show the old head.
            direction = usage.get(number, "front")
            info = head_info.get(direction)
            if info is None:
                continue
            context = contexts[direction]
            generated = project / "heads_raw" / f"{direction}-face-{number:04d}.png"
            neutral = _master_head_path(project, direction)
            if generated.is_file():
                layer, score = _register_head(
                    generated, info["layer"], info["box"], context["master"].size,
                    background_threshold)
            else:
                layer, score = info["layer"], 1.0
            canvas, bbox = _fill_from_master(
                layer, info["matrix"], info["quad"], context["scale"],
                *context["offset"], premasked=True)
            placements[f"head_expression/{number}"] = {"image": canvas, "bbox": bbox}
            expression_report[f"head_expression/{number}"] = {
                "direction": direction,
                "source": str(
                    (generated if generated.is_file() else neutral).relative_to(project)),
                "silhouette_iou": round(score, 4),
            }
        report["head_expressions"] = expression_report

    applied: list[str] = []
    for part_id, placement in placements.items():
        symbol, frame_text = part_id.split("/")
        frame = int(frame_text)
        entry = build["symbols"].get(symbol)
        if not entry:
            continue
        target = next((item for item in entry["frames"] if item["frame"] == frame), None)
        if target is None:
            continue
        sprite = project / target["image"]
        sprite.parent.mkdir(parents=True, exist_ok=True)
        if "canvas" in placement:
            canvas = Image.new("RGBA", placement["canvas"], (255, 255, 255, 0))
            canvas.paste(placement["image"], placement["paste"], placement["image"])
        else:
            canvas = placement["image"]
        canvas.save(sprite, optimize=True)
        target["bbox"] = placement["bbox"]
        applied.append(part_id)

    suppressed: list[str] = []
    for symbol in SUPPRESSED_BODY_SYMBOLS:
        entry = build["symbols"].get(symbol)
        if not entry:
            continue
        for target in entry["frames"]:
            width = max(1, round(target["bbox"][2]))
            height = max(1, round(target["bbox"][3]))
            sprite = project / target["image"]
            sprite.parent.mkdir(parents=True, exist_ok=True)
            blank = Image.new("RGBA", (width, height), (255, 255, 255, 0))
            blank.putpixel((width // 2, height // 2), (0, 0, 0, 1))
            blank.save(sprite, optimize=True)
            suppressed.append(f"{symbol}/{target['frame']}")


    tasks_path = project / "parts.json"
    if tasks_path.is_file():
        tasks = load_json(tasks_path)
        by_id = {task["id"]: task for task in tasks["parts"]}
        for part_id in applied + suppressed:
            symbol, frame_text = part_id.split("/")
            target = next(
                (item for item in build["symbols"][symbol]["frames"]
                 if item["frame"] == int(frame_text)), None)
            if target is None:
                continue
            size = [round(target["bbox"][2]), round(target["bbox"][3])]
            task = by_id.get(part_id)
            if task is None:
                task = {
                    "id": part_id,
                    "symbol": symbol,
                    "frame": int(frame_text),
                    "role": "母版映射部件",
                    "target_image": target["image"],
                    "core": False,
                }
                tasks["parts"].append(task)
                by_id[part_id] = task
            if "source_image" not in task or "native_geometry" not in task:
                source_frame = next((
                    int(source) for source, table in remap.get(symbol, {}).items()
                    if int(frame_text) in table.values()
                ), None)
                source_task = by_id.get(f"{symbol}/{source_frame}")
                if source_task is not None:
                    task["source_image"] = source_task["source_image"]
                    task["native_geometry"] = dict(source_task["native_geometry"])
            task["status"] = "applied"
            task["production_method"] = MAPPED_METHOD
            task["source_masters"] = dict(config["master_views"])
            task["geometry_mode"] = "shared_master_scale"
            task["per_part_rescale"] = False
            task["target_size"] = size
            task["output_size"] = size
            task["content_box"] = [0, 0, size[0], size[1]]
            task.pop("derived_from", None)
        written = set(applied) | set(suppressed)
        for task in tasks["parts"]:
            # A frame mapping does not write keeps whatever sprite it already has,
            # so its recorded size has to follow the build instead of going stale.
            if task["id"] in written or "frame" not in task:
                continue
            entry = build["symbols"].get(task["symbol"])
            target = next(
                (item for item in entry["frames"] if item["frame"] == task["frame"]),
                None) if entry else None
            if target is None:
                continue
            size = [round(target["bbox"][2]), round(target["bbox"][3])]
            task["target_size"] = size
            task["output_size"] = size
            task["content_box"] = [0, 0, size[0], size[1]]
        if assembled_render:
            from .deform import bridge_task_joint

            write_json(project / "build.json", build)
            for part_id in applied:
                symbol = part_id.split("/")[0]
                if symbol in BODY_SYMBOLS and symbol not in SUPPRESSED_BODY_SYMBOLS:
                    bridge_task_joint(project, by_id[part_id])
                    frame_number = int(part_id.split("/")[1])
                    target = next(item for item in build["symbols"][symbol]["frames"]
                                  if item["frame"] == frame_number)
                    target["image"] = by_id[part_id]["target_image"]
        write_json(tasks_path, tasks)

    report["applied_parts"] = sorted(applied)
    report["suppressed_parts"] = sorted(suppressed)
    write_json(project / "build.json", build)
    write_json(project / "review" / "master-mapping.json", report)
    return report


def verify_master_mapping(project: Path, rig_root: Path) -> dict[str, Any]:
    """Compare the assembled character against the master it was cut from."""
    config = load_json(project / "project.json")
    results: dict[str, Any] = {"directions": {}}
    for direction, animation in DIRECTION_ANIMATION.items():
        master_path = project / config["master_views"][direction]
        if not master_path.is_file():
            continue
        master = Image.open(master_path).convert("RGB")
        assembled = render_frame(project, animation, canvas=(700, 850), scale=1.7)
        master_box = master_content_box(master)
        assembled_box = assembled.getchannel("A").getbbox()
        if not assembled_box:
            continue
        master_ratio = (master_box[2] - master_box[0]) / (master_box[3] - master_box[1])
        assembled_ratio = (assembled_box[2] - assembled_box[0]) / (assembled_box[3] - assembled_box[1])
        results["directions"][direction] = {
            "animation": animation,
            "master_aspect": round(master_ratio, 4),
            "assembled_aspect": round(assembled_ratio, 4),
            "aspect_delta": round(assembled_ratio - master_ratio, 4),
            "note": "aspect delta shows whether the assembled body still matches the master shape",
        }
    return results