from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from .artguard import allocate_output
from .extract import write_json


SCALE = 2
INK = (61, 55, 50)
HAIR = (105, 137, 125)
HAIR_DARK = (77, 109, 97)
SKIN = (235, 220, 198)
COAT = (104, 126, 105)
SHIRT = (232, 225, 205)
SHORTS = (71, 79, 70)
BOOT = (61, 64, 60)
EYE = (177, 126, 61)
TOMORI_PALETTE = {
    "hair": (157, 151, 165),
    "hair_dark": (116, 109, 129),
    "coat": (184, 183, 198),
    "shirt": (240, 235, 220),
    "lower": (57, 78, 61),
    "boot": (54, 59, 55),
    "eye": (185, 128, 137),
}


def _points(values):
    return [(round(x * SCALE), round(y * SCALE)) for x, y in values]


def _polygon(draw, values, fill, width=4):
    points = _points(values)
    draw.polygon(points, fill=fill)
    draw.line([*points, points[0]], fill=INK, width=width * SCALE, joint="curve")


def _ellipse(draw, values, fill, width=4):
    draw.ellipse(tuple(round(value * SCALE) for value in values), fill=fill,
                 outline=INK, width=width * SCALE)


def _line(draw, values, fill=INK, width=3):
    draw.line(_points(values), fill=fill, width=width * SCALE, joint="curve")


def _fist(draw, center_x, mirror=False):
    direction = -1 if mirror else 1
    _ellipse(draw, (center_x - 24, 1100, center_x + 24, 1170), SKIN)
    thumb_x = center_x + direction * 16
    _ellipse(draw, (thumb_x - 10, 1120, thumb_x + 10, 1148), SKIN, width=2)
    _line(draw, [(center_x - 14, 1132), (center_x - 4, 1128), (center_x + 7, 1132)], width=2)
    _line(draw, [(center_x - 13, 1145), (center_x - 3, 1141), (center_x + 6, 1145)], width=2)


def draw_front_mannequin(palette=None, skirt=False, long_sleeves=False) -> Image.Image:
    colors = {
        "hair": HAIR, "hair_dark": HAIR_DARK, "coat": COAT,
        "shirt": SHIRT, "lower": SHORTS, "boot": BOOT, "eye": EYE,
    }
    colors.update(palette or {})
    hair, hair_dark = colors["hair"], colors["hair_dark"]
    coat, shirt, lower = colors["coat"], colors["shirt"], colors["lower"]
    boot, eye = colors["boot"], colors["eye"]
    image = Image.new("RGB", (1024 * SCALE, 1536 * SCALE), "white")
    draw = ImageDraw.Draw(image)

    _polygon(draw, [(456, 1048), (487, 1048), (482, 1182), (458, 1182)], lower)
    _polygon(draw, [(537, 1048), (568, 1048), (566, 1182), (542, 1182)], lower)
    _polygon(draw, [(447, 1178), (491, 1178), (492, 1224), (482, 1230), (451, 1230), (446, 1210)], boot)
    _polygon(draw, [(533, 1178), (577, 1178), (578, 1210), (573, 1230), (542, 1230), (532, 1224)], boot)
    _line(draw, [(450, 1214), (487, 1214)], shirt, 2)
    _line(draw, [(537, 1214), (574, 1214)], shirt, 2)

    _polygon(draw, [(399, 878), (429, 890), (410, 1012), (382, 1012)], coat)
    _polygon(draw, [(625, 878), (595, 890), (614, 1012), (642, 1012)], coat)
    _polygon(draw, [(382, 1006), (410, 1006), (402, 1112), (378, 1112)], coat if long_sleeves else SKIN)
    _polygon(draw, [(642, 1006), (614, 1006), (622, 1112), (646, 1112)], coat if long_sleeves else SKIN)
    if long_sleeves:
        _polygon(draw, [(379, 1092), (404, 1092), (402, 1114), (377, 1114)], shirt, width=2)
        _polygon(draw, [(620, 1092), (645, 1092), (647, 1114), (622, 1114)], shirt, width=2)
    _fist(draw, 388)
    _fist(draw, 636, mirror=True)

    _polygon(draw, [(482, 808), (542, 808), (542, 874), (482, 874)], SKIN)
    _polygon(draw, [(420, 870), (460, 854), (564, 854), (604, 870),
                    (612, 1008), (588, 1052), (436, 1052), (412, 1008)], coat)
    _polygon(draw, [(476, 856), (548, 856), (558, 1048), (466, 1048)], shirt)
    if skirt:
        _polygon(draw, [(434, 1006), (590, 1006), (620, 1070), (404, 1070)], lower)
        for x in (446, 512, 578):
            _line(draw, [(x, 1014), (x - 8, 1064)], (122, 126, 85), 2)
        for x in (424, 480, 536, 600):
            _line(draw, [(x, 1020), (x - 4, 1068)], (92, 103, 70), 2)
        _line(draw, [(420, 1038), (604, 1038)], (122, 126, 85), 2)
        _line(draw, [(414, 1056), (612, 1056)], (122, 126, 85), 2)
    else:
        _polygon(draw, [(434, 1006), (590, 1006), (594, 1070), (430, 1070)], lower)
        _line(draw, [(512, 1020), (512, 1064)], INK, 2)
    _line(draw, [(468, 886), (512, 920), (556, 886)], INK, 3)
    _ellipse(draw, (500, 940, 524, 964), eye, width=2)

    _ellipse(draw, (212, 200, 812, 800), hair)
    _ellipse(draw, (272, 334, 752, 830), SKIN)
    _polygon(draw, [(222, 450), (266, 344), (330, 286), (430, 252),
                    (512, 246), (604, 260), (696, 310), (758, 408),
                    (794, 538), (786, 736), (732, 794), (714, 610),
                    (686, 510), (628, 438), (574, 384), (512, 360),
                    (448, 382), (382, 436), (330, 518), (302, 624),
                    (286, 794), (232, 734)], hair)
    _polygon(draw, [(258, 496), (302, 398), (376, 324), (450, 294),
                    (404, 402), (340, 494), (314, 610), (294, 722)], hair_dark, width=2)
    _polygon(draw, [(766, 496), (722, 398), (648, 324), (574, 294),
                    (620, 402), (684, 494), (710, 610), (730, 722)], hair_dark, width=2)
    _line(draw, [(346, 548), (398, 536), (442, 544)], INK, 4)
    _line(draw, [(582, 544), (626, 536), (678, 548)], INK, 4)
    _ellipse(draw, (378, 552, 414, 596), eye, width=2)
    _ellipse(draw, (610, 552, 646, 596), eye, width=2)
    _ellipse(draw, (390, 566, 402, 586), INK, width=0)
    _ellipse(draw, (622, 566, 634, 586), INK, width=0)
    _line(draw, [(500, 628), (512, 634), (524, 628)], INK, 2)
    _line(draw, [(478, 708), (512, 714), (546, 708)], INK, 3)

    return image.resize((1024, 1536), Image.Resampling.LANCZOS)


def generate_front_mannequin(project: Path, palette=None, skirt=False, long_sleeves=False) -> Path:
    output = allocate_output(project / "guides" / "front-mannequin.png")
    output.parent.mkdir(parents=True, exist_ok=True)
    draw_front_mannequin(palette, skirt, long_sleeves).save(output, optimize=True)
    write_json(project / "guides" / "front-mannequin.json", {
        "role": "generation_structure_only",
        "canvas": [1024, 1536],
        "content_box": [212, 200, 812, 1230],
        "visible_height": 1030,
        "head_height_ratio": round(630 / 1030, 4),
        "upper_arm_height_ratio": round(134 / 1030, 4),
        "lower_arm_height_ratio": round(106 / 1030, 4),
        "hand_height_ratio": round(70 / 1030, 4),
        "leg_height_ratio": round(134 / 1030, 4),
        "foot_height_ratio": round(52 / 1030, 4),
        "shoulder_to_fist_ratio": round(292 / 1030, 4),
        "notes": "细四肢、独立握拳、腕踝分界、双腿平行；只作新角色生成结构参考，不是局内美术母版",
    })
    return output
