from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from .extract import write_json
from .klei import load_json


SCALE = 2
SIZE = 1024
INK = "#403734"
HAIR = "#b8d5d6"
HAIR_SHADE = "#9fbfc2"
SKIN = "#eee4d2"
SKIN_SHADE = "#ddccb9"
GREY = "#718f91"
GREY_DARK = "#58777b"
WHITE = "#f4f0e4"
RED = "#7d3f45"
IRIS = "#873840"
PUPIL = "#3a252b"
SHOE = "#403936"


def point(value):
    return tuple(round(component * SCALE) for component in value)


def box(values):
    return tuple(round(value * SCALE) for value in values)


def polygon(draw, points, fill, outline=INK, width=5):
    draw.polygon([point(value) for value in points], fill=fill)
    if outline and width:
        draw.line([point(value) for value in [*points, points[0]]], fill=outline, width=width * SCALE, joint="curve")


def ellipse(draw, values, fill, outline=INK, width=5):
    draw.ellipse(box(values), fill=fill, outline=outline, width=width * SCALE if outline and width else 0)


def line(draw, points, fill=INK, width=5):
    draw.line([point(value) for value in points], fill=fill, width=width * SCALE, joint="curve")


def curve(draw, start, segments, fill, outline=INK, width=5):
    points = [start]
    for control1, control2, end in segments:
        x0, y0 = points[-1]
        x1, y1 = control1
        x2, y2 = control2
        x3, y3 = end
        for step in range(1, 25):
            t = step / 24
            u = 1 - t
            points.append((
                u ** 3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t ** 3 * x3,
                u ** 3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t ** 3 * y3,
            ))
    polygon(draw, points, fill, outline, width)


def fist(draw, center_x, center_y, mirror=False):
    direction = -1 if mirror else 1
    ellipse(draw, (center_x - 35, center_y - 30, center_x + 35, center_y + 32), SKIN, width=5)
    ellipse(draw, (center_x + direction * 12 - 13, center_y - 5, center_x + direction * 12 + 13, center_y + 23), SKIN_SHADE, width=3)
    line(draw, [(center_x - 20, center_y - 5), (center_x - 8, center_y - 10), (center_x + 3, center_y - 6)], width=3)
    line(draw, [(center_x - 19, center_y + 8), (center_x - 6, center_y + 3), (center_x + 5, center_y + 7)], width=3)


def front_body(draw):
    polygon(draw, [(447, 844), (489, 844), (486, 927), (450, 927)], WHITE)
    polygon(draw, [(535, 844), (577, 844), (574, 927), (538, 927)], WHITE)
    ellipse(draw, (426, 904, 495, 951), SHOE, width=5)
    ellipse(draw, (526, 904, 594, 951), SHOE, width=5)
    line(draw, [(438, 923), (483, 923)], WHITE, 3)
    line(draw, [(539, 923), (582, 923)], WHITE, 3)

    polygon(draw, [(375, 615), (420, 610), (385, 745), (337, 810), (306, 786), (338, 696)], WHITE)
    polygon(draw, [(649, 615), (604, 610), (639, 745), (687, 810), (718, 786), (686, 696)], WHITE)
    polygon(draw, [(337, 730), (371, 742), (345, 817), (315, 806)], SKIN)
    polygon(draw, [(687, 730), (653, 742), (679, 817), (709, 806)], SKIN)
    fist(draw, 319, 818)
    fist(draw, 705, 818, True)

    polygon(draw, [(471, 565), (553, 565), (552, 635), (472, 635)], SKIN)
    polygon(draw, [(393, 600), (461, 591), (563, 591), (631, 600), (614, 767), (410, 767)], WHITE)
    polygon(draw, [(424, 632), (471, 621), (553, 621), (600, 632), (590, 775), (434, 775)], GREY)
    polygon(draw, [(393, 600), (471, 594), (512, 638), (553, 594), (631, 600), (590, 660), (548, 632), (512, 674), (476, 632), (434, 660)], WHITE)
    polygon(draw, [(492, 653), (512, 646), (532, 653), (526, 669), (512, 664), (498, 669)], RED)
    polygon(draw, [(506, 665), (489, 714), (505, 700), (512, 671)], RED)
    polygon(draw, [(518, 665), (535, 714), (519, 700), (512, 671)], RED)
    polygon(draw, [(423, 744), (601, 744), (625, 879), (399, 879)], GREY)
    line(draw, [(418, 773), (606, 773)], GREY_DARK, 4)
    line(draw, [(445, 788), (433, 861)], GREY_DARK, 3)
    line(draw, [(512, 788), (512, 865)], GREY_DARK, 3)
    line(draw, [(579, 788), (591, 861)], GREY_DARK, 3)


def front_head(draw):
    curve(draw, (216, 342), [
        ((181, 199), (247, 77), (404, 60)),
        ((563, 21), (751, 92), (804, 268)),
        ((855, 414), (771, 576), (650, 610)),
        ((516, 654), (327, 627), (242, 526)),
        ((194, 468), (189, 393), (216, 342)),
    ], HAIR)
    ellipse(draw, (303, 248, 721, 608), SKIN, width=5)
    curve(draw, (305, 326), [
        ((330, 245), (378, 202), (429, 186)),
        ((475, 167), (501, 170), (512, 184)),
        ((480, 258), (455, 330), (434, 414)),
        ((405, 374), (366, 352), (305, 326)),
    ], HAIR)
    curve(draw, (428, 190), [
        ((479, 155), (522, 164), (544, 188)),
        ((559, 255), (548, 343), (520, 443)),
        ((495, 392), (466, 325), (428, 190)),
    ], HAIR)
    curve(draw, (544, 190), [
        ((596, 177), (650, 204), (688, 250)),
        ((705, 303), (703, 353), (682, 402)),
        ((646, 347), (599, 273), (544, 190)),
    ], HAIR)
    curve(draw, (307, 333), [
        ((287, 411), (303, 501), (352, 548)),
        ((319, 520), (286, 471), (274, 413)),
        ((267, 375), (282, 346), (307, 333)),
    ], HAIR_SHADE)
    curve(draw, (690, 335), [
        ((735, 402), (724, 492), (670, 548)),
        ((714, 522), (745, 463), (751, 407)),
        ((755, 368), (727, 342), (690, 335)),
    ], HAIR_SHADE)

    for x in (245, 709):
        polygon(draw, [(x, 245), (x + 36, 226), (x + 67, 249), (x + 61, 315), (x + 17, 327), (x, 298)], "#4c5050")
        line(draw, [(x + 17, 261), (x + 47, 251), (x + 49, 293), (x + 22, 301)], "#909b98", 4)

    line(draw, [(377, 390), (408, 382), (438, 386)], width=4)
    line(draw, [(586, 386), (616, 382), (647, 390)], width=4)
    ellipse(draw, (388, 404, 443, 471), IRIS, width=3)
    ellipse(draw, (581, 404, 636, 471), IRIS, width=3)
    ellipse(draw, (407, 418, 425, 458), PUPIL, width=0)
    ellipse(draw, (600, 418, 618, 458), PUPIL, width=0)
    line(draw, [(385, 400), (411, 393), (440, 399)], width=4)
    line(draw, [(584, 399), (613, 393), (639, 400)], width=4)
    line(draw, [(505, 445), (500, 469), (510, 474)], width=3)
    line(draw, [(482, 515), (512, 520), (542, 515)], width=3)
    line(draw, [(355, 483), (365, 487)], HAIR_SHADE, 3)
    line(draw, [(659, 487), (669, 483)], HAIR_SHADE, 3)


def side_body(draw):
    polygon(draw, [(472, 842), (510, 842), (522, 927), (487, 927)], WHITE)
    polygon(draw, [(524, 842), (562, 842), (574, 927), (539, 927)], WHITE)
    ellipse(draw, (466, 906, 536, 950), SHOE, width=5)
    ellipse(draw, (524, 906, 594, 950), SHOE, width=5)
    polygon(draw, [(430, 616), (485, 604), (563, 626), (593, 773), (455, 774), (423, 697)], WHITE)
    polygon(draw, [(462, 640), (519, 630), (567, 653), (581, 784), (461, 784)], GREY)
    polygon(draw, [(430, 616), (493, 601), (542, 621), (560, 656), (504, 643), (466, 666)], WHITE)
    polygon(draw, [(515, 654), (536, 661), (550, 681), (534, 684), (526, 671)], RED)
    polygon(draw, [(454, 749), (580, 749), (612, 879), (438, 879)], GREY)
    polygon(draw, [(439, 634), (471, 648), (466, 750), (438, 808), (407, 792), (421, 712)], WHITE)
    polygon(draw, [(438, 733), (466, 741), (459, 814), (428, 811)], SKIN)
    fist(draw, 441, 820)
    line(draw, [(470, 789), (491, 861)], GREY_DARK, 3)
    line(draw, [(551, 789), (578, 861)], GREY_DARK, 3)
    polygon(draw, [(491, 565), (541, 578), (550, 633), (505, 632)], SKIN)


def side_head(draw):
    curve(draw, (284, 316), [
        ((258, 173), (355, 72), (491, 66)),
        ((626, 47), (750, 128), (770, 281)),
        ((796, 407), (731, 559), (629, 599)),
        ((509, 644), (357, 601), (292, 496)),
        ((258, 437), (256, 364), (284, 316)),
    ], HAIR)
    curve(draw, (505, 264), [
        ((569, 220), (657, 241), (700, 320)),
        ((724, 366), (724, 397), (752, 430)),
        ((772, 452), (759, 468), (736, 473)),
        ((727, 536), (671, 580), (602, 574)),
        ((548, 551), (515, 505), (501, 445)),
        ((483, 375), (478, 309), (505, 264)),
    ], SKIN)
    curve(draw, (302, 300), [
        ((331, 225), (388, 184), (447, 174)),
        ((492, 173), (514, 188), (526, 212)),
        ((480, 255), (447, 330), (432, 410)),
        ((390, 367), (345, 338), (302, 300)),
    ], HAIR)
    curve(draw, (445, 178), [
        ((502, 151), (555, 168), (589, 206)),
        ((591, 274), (571, 349), (543, 425)),
        ((514, 359), (483, 273), (445, 178)),
    ], HAIR)
    curve(draw, (584, 209), [
        ((636, 208), (680, 239), (703, 284)),
        ((707, 333), (696, 372), (678, 403)),
        ((645, 346), (615, 278), (584, 209)),
    ], HAIR)
    polygon(draw, [(550, 237), (585, 221), (614, 245), (605, 309), (568, 320), (550, 291)], "#4c5050")
    line(draw, [(568, 253), (594, 248), (592, 288), (570, 297)], "#909b98", 4)
    line(draw, [(601, 390), (628, 382), (654, 389)], width=4)
    ellipse(draw, (610, 403, 655, 470), IRIS, width=3)
    ellipse(draw, (626, 418, 641, 457), PUPIL, width=0)
    line(draw, [(608, 399), (633, 393), (657, 400)], width=4)
    line(draw, [(686, 444), (702, 451), (692, 459)], width=3)
    line(draw, [(670, 507), (694, 510), (711, 504)], width=3)
    curve(draw, (303, 401), [
        ((294, 473), (324, 533), (373, 558)),
        ((330, 536), (294, 484), (282, 434)),
        ((276, 414), (285, 401), (303, 401)),
    ], HAIR_SHADE)


def back_body(draw):
    front_body(draw)
    polygon(draw, [(470, 635), (554, 635), (554, 724), (470, 724)], GREY, outline=None, width=0)
    polygon(draw, [(424, 604), (471, 594), (512, 628), (553, 594), (600, 604), (568, 653), (512, 634), (456, 653)], WHITE)
    line(draw, [(512, 649), (512, 755)], GREY_DARK, 3)


def back_head(draw):
    curve(draw, (216, 342), [
        ((181, 199), (247, 77), (404, 60)),
        ((563, 21), (751, 92), (804, 268)),
        ((855, 414), (771, 576), (650, 610)),
        ((516, 654), (327, 627), (242, 526)),
        ((194, 468), (189, 393), (216, 342)),
    ], HAIR)
    curve(draw, (290, 302), [
        ((340, 208), (425, 177), (512, 184)),
        ((605, 172), (683, 214), (729, 300)),
        ((685, 266), (633, 245), (590, 243)),
        ((558, 301), (534, 362), (512, 424)),
        ((476, 353), (441, 284), (403, 243)),
        ((358, 248), (322, 268), (290, 302)),
    ], HAIR_SHADE)
    curve(draw, (512, 184), [
        ((493, 279), (492, 352), (512, 424)),
        ((532, 353), (535, 278), (512, 184)),
    ], HAIR)
    for x in (245, 709):
        polygon(draw, [(x, 245), (x + 36, 226), (x + 67, 249), (x + 61, 315), (x + 17, 327), (x, 298)], "#4c5050")
        line(draw, [(x + 17, 261), (x + 47, 251), (x + 49, 293), (x + 22, 301)], "#909b98", 4)


def draw_master(direction: str) -> Image.Image:
    image = Image.new("RGB", (SIZE * SCALE, SIZE * SCALE), "white")
    draw = ImageDraw.Draw(image)
    if direction == "front":
        front_body(draw)
        front_head(draw)
    elif direction == "side":
        side_body(draw)
        side_head(draw)
    elif direction == "back":
        back_body(draw)
        back_head(draw)
    else:
        raise ValueError(f"Unknown vector direction: {direction}")
    return image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def generate_vector_masters(root: Path, name: str) -> dict[str, Path]:
    project = root / name
    config_path = project / "project.json"
    config = load_json(config_path)
    masters = project / "masters"
    masters.mkdir(exist_ok=True)
    outputs = {}
    for direction in ("front", "side", "back"):
        output = masters / f"vector-{direction}.png"
        draw_master(direction).save(output, optimize=True)
        outputs[direction] = output
    left = draw_master("side").transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    left_path = masters / "vector-left.png"
    left.save(left_path, optimize=True)
    config.update({
        "pipeline": "whole_master_split_v1",
        "master_source": "vector",
        "body_mode": "master",
        "head_mode": "master_head",
        "master_part_mask": "seeded",
        "master_views": {direction: path.relative_to(project).as_posix() for direction, path in outputs.items()},
        "master_left_view": left_path.relative_to(project).as_posix(),
    })
    config.setdefault("master_visual_approved", False)
    if not config["master_visual_approved"]:
        config["master_review_status"] = "vector_review_pending"
    write_json(config_path, config)
    return outputs
