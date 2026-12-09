"""Runtime appearance rules for reference mods.

Some workshop character mods keep their final look out of the build: they swap
symbols per facing and draw extra layers from a second animation bank.  A plain
"build + native animation" render therefore shows a fallback look.

This module reproduces the *default* state of such mods (no hat, no body
armour, not riding, not carrying heavy items) so restored renders match what
the game shows.  Only the "head layers + direction art" system shipped by the
Meruru reference mod is implemented; other runtime systems are not.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PIL import Image

from .klei import load_json
from .render import animation_variants, animations, render_frame


FACING_RIGHT, FACING_UP, FACING_LEFT, FACING_DOWN = 0, 1, 2, 3
FACING_UPRIGHT, FACING_UPLEFT, FACING_DOWNRIGHT, FACING_DOWNLEFT = 4, 5, 6, 7
FACING_BITS = {
    FACING_RIGHT: 1,
    FACING_UP: 2,
    FACING_LEFT: 4,
    FACING_DOWN: 8,
    FACING_UPRIGHT: 16,
    FACING_UPLEFT: 32,
    FACING_DOWNRIGHT: 64,
    FACING_DOWNLEFT: 128,
}
BIT_TO_FACING = {bit: facing for facing, bit in FACING_BITS.items()}
SIDE_FACINGS = frozenset({
    FACING_RIGHT, FACING_LEFT, FACING_UPRIGHT, FACING_UPLEFT,
    FACING_DOWNRIGHT, FACING_DOWNLEFT,
})
LEFT_FACINGS = frozenset({FACING_LEFT, FACING_UPLEFT, FACING_DOWNLEFT})
# Order used to pick one facing when an animation covers several facings.
FACING_PREFERENCE = (8, 2, 1, 4, 16, 32, 64, 128)

RUNTIME_FILE = "runtime.json"
RUNTIME_KIND = "head_layers"
LIMB_RUNTIME_KIND = "limb_swap"


def hash_name(name: str) -> int:
    """Klei's string hash (sdbm); matches symbol, animation and bank hashes."""
    value = 0
    for byte in name.encode("utf-8"):
        value = (byte + (value << 6) + (value << 16) - value) & 0xFFFFFFFF
    return value


def facing_constant(mask: int) -> int:
    """Facing constant used to render an animation whose facing byte is a mask."""
    for bit in FACING_PREFERENCE:
        if mask & bit:
            return BIT_TO_FACING[bit]
    return FACING_DOWN


def parse_headlayers(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Parse a generated head-layer track table.

    Returns `{bank_name: {animation_name: {"clip", "views", "hash", "hash_matches"}}}`.
    """
    banks: dict[int, dict[int, dict[str, Any]]] = {}
    current: dict[int, dict[str, Any]] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("={") and "name=" not in stripped:
            current = {}
            banks[int(stripped[1:stripped.index("]")])] = current
            continue
        match = re.match(r'\[(\d+)\]=\{name="([^"]+)",views=\{(.*)\}\},?$', stripped)
        if match and current is not None:
            views = {
                int(key): value
                for key, value in re.findall(r'\[(\d+)\]="([^"]*)"', match.group(3))
            }
            current[int(match.group(1))] = {"clip": match.group(2), "views": views}
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for records in banks.values():
        for animation_hash, record in records.items():
            bank_name, separator, animation_name = record["clip"].partition("__")
            if not separator or not animation_name:
                continue
            result.setdefault(bank_name, {})[animation_name] = {
                "clip": record["clip"],
                "views": record["views"],
                "hash": animation_hash,
                "hash_matches": hash_name(animation_name) == animation_hash,
            }
    return result


def parse_posemap(path: Path) -> dict[str, dict[str, dict[int, list[int]]]]:
    """Parse a generated head-plane mask table.

    Returns `{bank_name: {animation_name: {facing_bitmask: rle_track}}}`.
    """
    result: dict[str, dict[str, dict[int, list[int]]]] = {}
    current: dict[str, dict[int, list[int]]] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        bank = re.match(r'.*POSES\[hash\("([^"]+)"\)\] = BANK', stripped)
        if bank:
            current = {}
            result[bank.group(1)] = current
            continue
        record = re.match(r'BANK\[hash\("([^"]+)"\)\]=(\{.*\})$', stripped)
        if record and current is not None:
            tracks = {}
            for mask, values in re.findall(r"\[(\d+)\]=\{([\d,]+)\}", record.group(2)):
                tracks[int(mask)] = [int(value) for value in values.split(",") if value]
            current[record.group(1)] = tracks
    return result


def _has_bit(mask: int, value: int) -> bool:
    return (mask // value) % 2 == 1


def find_track(tracks: dict[int, list[int]], facing: int) -> list[int] | None:
    """Pick the run-length track that covers `facing` (mirrors the Lua lookup)."""
    bit = FACING_BITS.get(facing)
    if bit is None:
        return None
    if bit in tracks:
        return tracks[bit]
    selected: list[int] | None = None
    selected_count, selected_mask = 9, 256
    for mask, candidate in tracks.items():
        if not _has_bit(mask, bit):
            continue
        count = sum(1 for value in FACING_BITS.values() if _has_bit(mask, value))
        if count < selected_count or (count == selected_count and mask < selected_mask):
            selected, selected_count, selected_mask = candidate, count, mask
    if selected is not None:
        return selected
    if facing >= 4:
        if 5 in tracks:
            return tracks[5]
        return tracks.get(2 if facing in (FACING_UPRIGHT, FACING_UPLEFT) else 8)
    return None


def lookup_mask(
    poses: dict[str, dict[int, list[int]]], animation: str, facing: int, frame: int
) -> int | None:
    """Head-plane mask of one animation frame, or None when unrecorded."""
    tracks = poses.get(animation)
    if not tracks:
        return None
    track = find_track(tracks, facing)
    if track is None or frame < 0 or frame >= track[0]:
        return None
    for index in range(1, len(track), 2):
        if frame <= track[index]:
            return track[index + 1]
    return None


class HeadLayerRuntime:
    """Default-state symbol swaps and overlay layer for one restored mod."""

    def __init__(self, project: Path, spec: dict[str, Any]):
        self.project = project
        self.spec = spec
        self.bank = spec.get("bank", "wilson")
        self.tracks: dict[str, dict[str, Any]] = spec.get("tracks", {})
        self.poses: dict[str, dict[int, list[int]]] = {
            name: {int(mask): values for mask, values in tracks.items()}
            for name, tracks in spec.get("poses", {}).items()
        }
        self.overlay_bank = spec.get("overlay_bank", "")
        self.head_symbols = spec.get("head_symbols", {})
        self.side_symbols = spec.get("side_symbols", [])
        self.side_torso = spec.get("side_torso", {})
        self._overlay_index: dict[str, list[tuple[int, str, int]]] | None = None

    def _overlay_variants(self, clip: str) -> list[tuple[int, str, int]]:
        if self._overlay_index is None:
            index: dict[str, list[tuple[int, str, int]]] = {}
            for full_name, items in animation_variants(self.project).items():
                for animation in items:
                    if self.overlay_bank not in (animation.get("root"), animation.get("source")):
                        continue
                    index.setdefault(animation["name"], []).append(
                        (animation["facing"], full_name, len(animation["frames"]))
                    )
            self._overlay_index = index
        return self._overlay_index.get(clip, [])

    def _view(self, animation_name: str, facing: int, frame: int) -> str | None:
        record = self.tracks.get(animation_name)
        if not record:
            return None
        digits = record.get("views", {}).get(str(facing), record.get("views", {}).get(facing))
        if isinstance(digits, str) and frame < len(digits):
            return digits[frame]
        return None

    def overlay(self, animation: dict[str, Any], facing: int, frame: int) -> tuple[dict[str, Any] | None, bool]:
        """Return `(overlay, fallback_head)` for one animation frame."""
        name = animation["name"]
        view = self._view(name, facing, frame)
        if view == "2":
            return None, False
        if view not in ("1", "3"):
            return None, True
        record = self.tracks[name]
        bit = FACING_BITS[facing]
        variants = self._overlay_variants(record["clip"])
        exact = [item for item in variants if item[0] == bit]
        chosen = exact[0] if exact else min(
            (item for item in variants if item[0] & bit),
            key=lambda item: bin(item[0]).count("1"),
            default=None,
        )
        if chosen is None or chosen[2] != len(animation["frames"]):
            return None, True
        return {
            "clip": chosen[1],
            "frame": frame,
            "front": view == "3",
            "bank": self.overlay_bank,
        }, False

    def resolve(self, animation: dict[str, Any], frame: int) -> dict[str, Any]:
        """Symbol swaps and overlay layer for one animation frame."""
        name = animation["name"]
        facing = facing_constant(animation["facing"])
        overlay, fallback = self.overlay(animation, facing, frame)
        head = self.head_symbols
        wanted = head.get("fallback", "headbase") if fallback else head.get("base", "headbase")
        left = facing in LEFT_FACINGS
        side = facing in SIDE_FACINGS
        mask = lookup_mask(self.poses, name, facing, frame) or 0
        flipped = (mask // 2) % 2 == 1
        if (side and left != flipped) or (not side and left == flipped):
            wanted += head.get("plain_suffix", "_plain")
        overrides = {head.get("base", "headbase"): wanted}
        if side:
            for symbol in self.side_symbols:
                overrides[symbol] = f"{symbol}_side"
            if self.side_torso:
                overrides["torso"] = self.side_torso["left" if left else "right"]
        return {
            "overrides": overrides,
            "overlay": overlay,
            "facing": facing,
            "fallback_head": fallback,
            "head_plane_mask": mask,
        }


class LimbSwapRuntime:
    """Default-state symbol visibility for mods that hide native limbs.

    Such mods draw their own arms and legs from prefixed symbols and hide the
    native ones unless equipped clothing needs them.  With no clothing the
    native limb symbols stay hidden, so the render must drop them too.
    """

    def __init__(self, project: Path, spec: dict[str, Any]):
        self.project = project
        self.spec = spec
        self.bank = spec.get("bank", "")
        self.hide = frozenset(spec.get("hide", ()))
        self.tint = spec.get("tint")

    def resolve(self, animation: dict[str, Any], frame: int) -> dict[str, Any]:
        return {
            "overrides": {},
            "hide": self.hide,
            "overlay": None,
            "facing": facing_constant(animation["facing"]),
            "fallback_head": False,
            "tint": self.tint,
        }


def _apply_tint(image: Image.Image, tint: list[float]) -> Image.Image:
    """Multiply a rendered character by an AnimState mult colour."""
    factors = [float(value) for value in tint]
    if len(factors) != 4 or all(abs(value - 1.0) < 1e-6 for value in factors):
        return image
    channels = image.split()
    adjusted = [
        channel.point(lambda value, factor=factor: max(0, min(255, int(round(value * factor)))))
        for channel, factor in zip(channels, factors)
    ]
    return Image.merge("RGBA", adjusted)


def load_runtime(project: Path) -> HeadLayerRuntime | LimbSwapRuntime | None:
    path = project / RUNTIME_FILE
    if not path.is_file():
        return None
    spec = load_json(path)
    kind = spec.get("kind")
    if kind == RUNTIME_KIND:
        return HeadLayerRuntime(project, spec)
    if kind == LIMB_RUNTIME_KIND:
        return LimbSwapRuntime(project, spec)
    return None


def render_runtime_frame(
    project: Path,
    animation_name: str,
    frame_index: int = 0,
    canvas: tuple[int, int] = (600, 650),
    scale: float = 1.25,
    equipment: str = "unarmed",
    runtime: HeadLayerRuntime | LimbSwapRuntime | None = None,
    bank: str | None = None,
) -> Image.Image:
    """Render one frame, applying runtime swaps, hides, tint and overlay layers."""
    if bank is None and runtime is not None:
        bank = getattr(runtime, "bank", None) or None
    animation = animations(project, bank).get(animation_name)
    if animation is None:
        raise KeyError(f"Unknown animation: {animation_name}")
    frame = min(frame_index, len(animation["frames"]) - 1)
    if runtime is None:
        return render_frame(project, animation_name, frame, canvas, scale, equipment, bank=bank)
    plan = runtime.resolve(animation, frame)
    result = render_frame(
        project, animation_name, frame, canvas, scale, equipment,
        symbol_map=plan["overrides"], hide=plan.get("hide"), bank=bank,
    )
    overlay = plan["overlay"]
    if overlay is not None:
        layer = render_frame(project, overlay["clip"], overlay["frame"], canvas, scale, "unarmed",
                             bank=overlay.get("bank"))
        result = (Image.alpha_composite(result, layer) if overlay["front"]
                  else Image.alpha_composite(layer, result))
    tint = plan.get("tint")
    if tint:
        result = _apply_tint(result, tint)
    return result
