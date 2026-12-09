from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dst_workflow.extract import DEFAULT_GAME_DIR, write_json
from dst_workflow.modref import analyze_mod, extract_bigportrait


PARTS = (
    ("upper", ("arm_upper", "arm_upper_skin", "pw_appearance_arm_upper_skin")),
    ("lower", ("arm_lower", "pw_appearance_arm_lower")),
    ("hand", ("hand",)),
    ("leg", ("leg", "pw_appearance_leg")),
    ("foot", ("foot", "pw_appearance_foot")),
)


def mod_directories(root: Path) -> dict[str, Path]:
    workshop = DEFAULT_GAME_DIR.parent.parent / "workshop/content/322330"
    return {
        "lake": root / "work/references/character-mods/workshop-3337737173",
        "pinkwitch": root / "work/references/character-mods/workshop-3822763111",
        "meruru": root / "work/references/character-mods/workshop-3841317960",
        "shuoma": workshop / "2754469576",
        "riko": workshop / "3763793862",
        "hanna": workshop / "3811163578",
        "rien": workshop / "3842568456",
    }


def build_archive(name: str) -> str:
    return "anim/xxx_shuoma.zip" if name == "shuoma" else f"anim/{name}.zip"


def ensure_analysis(root: Path, name: str, mod_dir: Path) -> Path:
    project = root / "work/mod-analysis" / name
    if not (project / "build.json").is_file():
        analyze_mod(mod_dir, name, build_archive(name), root / "work/mod-analysis", DEFAULT_GAME_DIR)
    return project


def build_portraits(root: Path, mods: dict[str, Path], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGB", (1600, 1000), "#e8e2d6")
    draw = ImageDraw.Draw(sheet)
    for index, (name, mod_dir) in enumerate(mods.items()):
        project = ensure_analysis(root, name, mod_dir)
        extract_bigportrait(mod_dir, project, name)
        image = Image.open(project / "portrait.png").convert("RGBA")
        image.save(output / f"{name}.png", optimize=True)
        image.thumbnail((370, 410), Image.Resampling.LANCZOS)
        x = (index % 4) * 400 + (400 - image.width) // 2
        y = (index // 4) * 500 + 50 + (410 - image.height) // 2
        sheet.paste(image, (x, y), image)
        draw.text(((index % 4) * 400 + 15, (index // 4) * 500 + 15), name, fill="#24211f")
    sheet.save(output / "portrait-reference-sheet.png", optimize=True)


def visible_frame(project: Path, candidates: tuple[str, ...]) -> tuple[str, Path, Image.Image] | None:
    for symbol in candidates:
        path = project / "sprites" / symbol / "0000.png"
        if not path.is_file():
            continue
        image = Image.open(path).convert("RGBA")
        if image.getchannel("A").getbbox():
            return symbol, path, image
    return None


def build_limb_guides(root: Path, mods: dict[str, Path], output: Path) -> None:
    projects = {"wilson": root / "work/characters/wilson"}
    projects.update({name: ensure_analysis(root, name, mod_dir) for name, mod_dir in mods.items()})
    output.mkdir(parents=True, exist_ok=True)
    provenance: dict[str, dict[str, dict[str, str]]] = {}
    library = Image.new("RGB", (1200, 250 * len(projects)), "#e8e2d6")
    library_draw = ImageDraw.Draw(library)
    for row, (name, project) in enumerate(projects.items()):
        library_draw.text((10, row * 250 + 15), name, fill="#24211f")
        provenance[name] = {}
        for column, (part, candidates) in enumerate(PARTS):
            chosen = visible_frame(project, candidates)
            if not chosen:
                library_draw.text((column * 240 + 70, row * 250 + 110), "empty", fill="#6f665f")
                continue
            symbol, path, image = chosen
            provenance[name][part] = {"symbol": symbol, "path": str(path)}
            content = image.crop(image.getchannel("A").getbbox())
            content = content.resize((content.width * 2, content.height * 2), Image.Resampling.LANCZOS)
            content.thumbnail((210, 190), Image.Resampling.LANCZOS)
            x = column * 240 + (240 - content.width) // 2
            y = row * 250 + 45 + (190 - content.height) // 2
            library.paste(content, (x, y), content)
            library_draw.text((column * 240 + 10, row * 250 + 10), part, fill="#24211f")
    library.save(output / "mod-limb-library.png", optimize=True)
    write_json(output / "mod-limb-library.json", provenance)

    for part, _ in PARTS:
        guide = Image.new("RGB", (1000, 250), "#e8e2d6")
        draw = ImageDraw.Draw(guide)
        for column, name in enumerate(("wilson", "rien", "pinkwitch", "hanna")):
            item = provenance[name].get(part)
            if not item:
                continue
            image = Image.open(item["path"]).convert("RGBA")
            content = image.crop(image.getchannel("A").getbbox())
            content = content.resize((content.width * 2, content.height * 2), Image.Resampling.LANCZOS)
            content.thumbnail((220, 190), Image.Resampling.LANCZOS)
            x = column * 250 + (250 - content.width) // 2
            y = 40 + (190 - content.height) // 2
            guide.paste(content, (x, y), content)
            draw.text((column * 250 + 10, 10), name, fill="#24211f")
        guide.save(output / "limb-guides" / f"{part}.png", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="准备 DST 二次元 Mod 的部件与 bigportrait 参考库")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[4])
    args = parser.parse_args()
    root = args.root.resolve()
    mods = mod_directories(root)
    output = root / "work/style-lab/part-first"
    build_portraits(root, mods, output / "portraits")
    build_limb_guides(root, mods, output)
    print(f"参考库已写入: {output}")
    print("部件条只约束内部线条与材质；原生 bbox、alpha 和动画矩阵决定四肢几何。")


if __name__ == "__main__":
    main()
