from __future__ import annotations

import base64
import binascii
import functools
import http.server
import io
import json
import mimetypes
import shutil
import threading
import traceback
import urllib.parse
import uuid
import webbrowser
from pathlib import Path
from typing import Any

from PIL import Image

from .artguard import allocate_output, assert_output_available, is_deprecated
from .atelier import _prepare_master_head, _produce_whole_master, generate_masters
from .cloudvision import DEFAULT_VISION_SECRET, analyze_master, vision_available
from .extract import safe_name, write_json
from .hunyuan import DEFAULT_SECRET
from .klei import load_json
from .modpack import export_mod
from .production import init_character


ROOT = Path(__file__).resolve().parent.parent
DIRECTIONS = ("front", "side", "back")
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_REQUEST_BYTES = 40 * 1024 * 1024


class DemoWorkflow:
    def __init__(self, characters_root: Path, mods_root: Path, work_root: Path,
                 vision_secret: Path = DEFAULT_VISION_SECRET, sample: str = "rei_ayanami_cute"):
        self.characters_root = characters_root
        self.mods_root = mods_root
        self.work_root = work_root
        self.vision_secret = vision_secret
        self.sample = sample
        self.template = load_json(ROOT / "style" / "guided_demo_v1.json")
        self.active_character = sample
        self.lock = threading.RLock()

    def project(self, name: str) -> Path:
        if safe_name(name) != name or not name:
            raise ValueError("角色标识只能包含英文字母、数字、点、下划线和连字符")
        project = self.characters_root / name
        if not (project / "project.json").is_file():
            raise FileNotFoundError(f"找不到角色项目: {name}")
        return project

    def config(self, name: str) -> dict[str, Any]:
        return load_json(self.project(name) / "project.json")

    def editable_config(self, name: str) -> tuple[Path, dict[str, Any]]:
        project = self.project(name)
        config = load_json(project / "project.json")
        if not config.get("demo_created"):
            raise ValueError("示例项目为只读，请先创建自己的角色")
        return project, config

    def state(self) -> dict[str, Any]:
        sample_exists = (self.characters_root / self.sample / "project.json").is_file()
        return {
            "sample": self.sample if sample_exists else None,
            "template": self.template,
            "vision_available": vision_available(self.vision_secret),
        }

    def project_state(self, name: str) -> dict[str, Any]:
        project = self.project(name)
        config = load_json(project / "project.json")
        views = {}
        for direction in DIRECTIONS:
            relative = config.get("master_views", {}).get(direction)
            path = project / relative if relative else None
            exists = bool(path and path.is_file())
            size = None
            if exists:
                with Image.open(path) as image:
                    size = list(image.size)
            saved_seeds = config.get("master_body_seeds", {}).get(direction)
            views[direction] = {
                "url": f"/assets/{name}/{relative}" if exists else None,
                "size": size,
                "deprecated": is_deprecated(path) if exists else False,
                "seeds": saved_seeds or self.template["seeds"][direction],
                "seed_source": "saved" if saved_seeds else "template",
            }
        geometry_path = project / "review" / "geometry-audit.json"
        geometry = load_json(geometry_path) if geometry_path.is_file() else None
        archive = self.mods_root / f"{name}.zip"
        return {
            "name": name,
            "display_name": config.get("display_name", name),
            "concept": config.get("concept", ""),
            "editable": bool(config.get("demo_created")),
            "approved": bool(config.get("master_visual_approved")),
            "template": self.template,
            "vision_available": vision_available(self.vision_secret),
            "views": views,
            "head_crop_ratio": config.get("master_head_crop_ratio", self.template["master_head_crop_ratio"]),
            "keypoint_source": config.get("demo_keypoint_source", "template"),
            "review": {
                "animation": f"/assets/{name}/review/animation-review.png"
                    if (project / "review" / "animation-review.png").is_file() else None,
                "comparison": f"/assets/{name}/review/master-comparison.png"
                    if (project / "review" / "master-comparison.png").is_file() else None,
                "geometry_status": geometry.get("status") if geometry else None,
            },
            "download_url": f"/download/{name}.zip" if archive.is_file() else None,
        }

    def plan(self, concept: str, gameplay: str) -> dict[str, Any]:
        if not concept.strip():
            raise ValueError("请先描述角色的外观和性格")
        preset = self.template["gameplay_presets"].get(gameplay)
        if not preset:
            raise ValueError("请选择角色玩法倾向")
        return {
            "template": self.template["label"],
            "style_profile": self.template["style_profile"],
            "rules": self.template["safe_rules"],
            "gameplay": preset,
            "steps": ["生成三向完整形象", "标定拆件关键点", "检查原生动作", "导出基础角色 Mod"],
        }

    def _decode_upload(self, upload: dict[str, Any], destination_dir: Path, stem: str) -> Path:
        encoded = upload.get("data", "")
        if "," in encoded and encoded.split(",", 1)[0].startswith("data:"):
            encoded = encoded.split(",", 1)[1]
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("图片数据无法读取") from error
        if not data or len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("单张图片需小于 12 MB")
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                width, height = image.size
        except (OSError, ValueError) as error:
            raise ValueError("请选择有效的 PNG 或 JPEG 图片") from error
        if image_format not in ("PNG", "JPEG"):
            raise ValueError("仅支持 PNG 或 JPEG 图片")
        if not (64 <= width <= 4096 and 64 <= height <= 4096):
            raise ValueError("图片宽高需在 64 到 4096 像素之间")
        destination_dir.mkdir(parents=True, exist_ok=True)
        suffix = ".png" if image_format == "PNG" else ".jpg"
        path = destination_dir / f"{stem}{suffix}"
        path.write_bytes(data)
        return path

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        requested = payload.get("name", "my_character")
        if safe_name(requested) != requested or not requested:
            raise ValueError("角色标识只能包含英文字母、数字、点、下划线和连字符")
        concept = str(payload.get("concept", "")).strip()
        gameplay = str(payload.get("gameplay", "balanced"))
        self.plan(concept, gameplay)
        name = requested
        for number in range(2, 1000):
            if not (self.characters_root / name).exists():
                break
            name = f"{requested}_{number:02d}"
        else:
            raise ValueError("无法分配新的角色目录，请更换角色标识")
        upload_root = self.work_root / "uploads" / uuid.uuid4().hex
        references = []
        try:
            for index, upload in enumerate(payload.get("references", [])[:3]):
                references.append(self._decode_upload(upload, upload_root, f"reference-{index + 1:02d}"))
            base = self.characters_root / "wilson"
            project = init_character(name, base, self.characters_root, references, concept)
            config = load_json(project / "project.json")
            preset = self.template["gameplay_presets"][gameplay]
            config.update({
                "display_name": str(payload.get("display_name", "")).strip() or name,
                "style_profile": self.template["style_profile"],
                "pipeline": "whole_master_split_v1",
                "head_mode": "master_head",
                "body_mode": "master",
                "master_part_mask": self.template["master_part_mask"],
                "master_native_pivot_layers": True,
                "motion_derive_method": "tps",
                "offline_portrait": True,
                "master_frame_remap": self.template["master_frame_remap"],
                "master_head_crop_ratio": self.template["master_head_crop_ratio"],
                "master_visual_approved": False,
                "master_identity_references": config["references"],
                "master_prompt_extra": "；".join(self.template["safe_rules"]),
                "demo_created": True,
                "demo_template": self.template["id"],
                "gameplay_preset": gameplay,
                "stats": {key: preset[key] for key in ("health", "hunger", "sanity")},
                "mod_description": concept,
                "character_title": preset["label"] + "角色",
                "character_description": "*由角色工坊创建\n*复用原生生存动作",
                "character_quote": "……准备好了吗？",
            })
            write_json(project / "project.json", config)
        finally:
            shutil.rmtree(upload_root, ignore_errors=True)
        return self.project_state(name)

    def generate(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = payload["name"]
        self.editable_config(name)
        dry_run = bool(payload.get("dry_run"))
        if not dry_run and not payload.get("confirmed"):
            raise ValueError("云端生成会产生 API 费用，需要明确确认")
        views = payload.get("views") or None
        if views and (len(set(views)) != len(views) or any(view not in DIRECTIONS for view in views)):
            raise ValueError("无效的母版朝向")
        generate_masters(
            self.characters_root,
            name,
            DEFAULT_SECRET,
            dry_run=dry_run,
            force=bool(payload.get("force")),
            views=views,
        )
        return self.project_state(name)

    def import_master(self, payload: dict[str, Any]) -> dict[str, Any]:
        name, direction = payload["name"], payload.get("direction")
        if direction not in DIRECTIONS:
            raise ValueError("无效的母版朝向")
        project, config = self.editable_config(name)
        upload_root = self.work_root / "uploads" / uuid.uuid4().hex
        try:
            source = self._decode_upload(payload.get("upload", {}), upload_root, direction)
            requested = project / "masters" / f"imported-{direction}{source.suffix}"
            output = allocate_output(requested)
            assert_output_available(output)
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, output)
            config.setdefault("master_views", {})[direction] = output.relative_to(project).as_posix()
            config["master_visual_approved"] = False
            write_json(project / "project.json", config)
            style = load_json(ROOT / "style" / f"{config['style_profile']}.json")
            _prepare_master_head(project, config, direction, style)
        finally:
            shutil.rmtree(upload_root, ignore_errors=True)
        return self.project_state(name)

    def save_keypoints(self, name: str, direction: str, seeds: dict[str, Any], ratio: float,
                       source: str) -> dict[str, Any]:
        if direction not in DIRECTIONS:
            raise ValueError("无效的母版朝向")
        project, config = self.editable_config(name)
        relative = config.get("master_views", {}).get(direction)
        if not relative or not (project / relative).is_file():
            raise FileNotFoundError("请先准备当前朝向的母版")
        with Image.open(project / relative) as image:
            width, height = image.size
        expected = self.template["seeds"][direction]
        if set(seeds) != set(expected):
            raise ValueError("关键点列表不完整")
        converted = {}
        for key, value in seeds.items():
            if value is None:
                converted[key] = None
                continue
            if (not isinstance(value, list) or len(value) != 2
                    or any(not isinstance(number, (int, float)) or not 0 <= number <= 1 for number in value)):
                raise ValueError(f"关键点坐标无效: {key}")
            converted[key] = [round(value[0] * width), round(value[1] * height)]
        if not isinstance(ratio, (int, float)) or not 0.4 <= ratio <= 0.85:
            raise ValueError("颈线比例需在 0.4 到 0.85 之间")
        config.setdefault("master_body_seeds", {})[direction] = converted
        config["master_head_crop_ratio"] = ratio
        config["demo_keypoint_source"] = source
        write_json(project / "project.json", config)
        return self.project_state(name)

    def analyze(self, payload: dict[str, Any]) -> dict[str, Any]:
        name, direction = payload["name"], payload.get("direction")
        project, config = self.editable_config(name)
        relative = config.get("master_views", {}).get(direction)
        if not relative or not (project / relative).is_file():
            raise FileNotFoundError("请先准备当前朝向的母版")
        result = analyze_master(
            project / relative,
            direction,
            self.template["seeds"][direction],
            self.vision_secret,
            dry_run=bool(payload.get("dry_run")),
        )
        if payload.get("dry_run"):
            return result
        return self.save_keypoints(name, direction, result["seeds"], result["head_crop_ratio"], "cloud")

    def approve(self, name: str) -> dict[str, Any]:
        project, config = self.editable_config(name)
        for direction in DIRECTIONS:
            relative = config.get("master_views", {}).get(direction)
            if not relative or not (project / relative).is_file():
                raise FileNotFoundError(f"还缺少{direction}母版")
            if is_deprecated(project / relative):
                raise ValueError(f"{direction}母版已永久弃用，不能继续生产")
        config["master_visual_approved"] = True
        write_json(project / "project.json", config)
        return self.project_state(name)

    def build(self, name: str) -> dict[str, Any]:
        self.editable_config(name)
        output = _produce_whole_master(self.characters_root, name)
        result = self.project_state(name)
        result["review"]["output"] = str(output)
        return result

    def export(self, name: str) -> dict[str, Any]:
        project, _ = self.editable_config(name)
        geometry_path = project / "review" / "geometry-audit.json"
        if not geometry_path.is_file():
            raise ValueError("请先生成动作预览并完成几何审计")
        if load_json(geometry_path).get("status") == "fail":
            raise ValueError("几何审计未通过，请先修正拆件")
        report = export_mod(self.characters_root, name, self.mods_root)
        return {"report": report, "project": self.project_state(name)}


class DemoServer(http.server.ThreadingHTTPServer):
    workflow: DemoWorkflow


class DemoHandler(http.server.BaseHTTPRequestHandler):
    server: DemoServer

    @property
    def workflow(self) -> DemoWorkflow:
        return self.server.workflow

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[demo] {fmt % args}")

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _json(self, data: Any, status: int = 200) -> None:
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("请求为空或超过大小限制")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求格式无效")
        return data

    def _file(self, path: Path, download_name: str | None = None) -> None:
        if not path.is_file():
            self._json({"error": "文件不存在"}, 404)
            return
        data = path.read_bytes()
        self.send_response(200)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or path.suffix in (".js", ".json"):
            content_type += "; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def _asset(self, name: str, relative: str) -> None:
        project = self.workflow.project(name).resolve()
        candidate = (project / relative).resolve()
        if project != candidate and project not in candidate.parents:
            self._json({"error": "无效资源路径"}, 400)
            return
        self._file(candidate)

    def do_GET(self) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if path == "/api/state":
                self._json(self.workflow.state())
            elif path == "/api/project":
                self._json(self.workflow.project_state(query.get("name", [""])[0]))
            elif path in ("/", "/index.html"):
                self._file(ROOT / "demo" / "index.html")
            elif path in ("/demo.js", "/demo.css"):
                self._file(ROOT / "demo" / path[1:])
            elif path in ("/view", "/view/", "/view/index.html"):
                name = query.get("character", [self.workflow.sample])[0]
                self.workflow.project(name)
                self.workflow.active_character = name
                self._file(ROOT / "viewer" / "index.html")
            elif path in ("/viewer.js", "/viewer.css"):
                self._file(ROOT / "viewer" / path[1:])
            elif path.startswith("/assets/"):
                parts = path[len("/assets/"):].split("/", 1)
                if len(parts) != 2:
                    self._json({"error": "无效资源路径"}, 400)
                else:
                    self._asset(parts[0], parts[1])
            elif path.startswith("/data/"):
                self._asset(self.workflow.active_character, path[len("/data/"):])
            elif path.startswith("/download/"):
                filename = path[len("/download/"):]
                if not filename.endswith(".zip") or safe_name(filename[:-4]) != filename[:-4]:
                    self._json({"error": "无效下载路径"}, 400)
                else:
                    self._file(self.workflow.mods_root / filename, filename)
            else:
                self._json({"error": "页面不存在"}, 404)
        except Exception as error:
            self._error(error)

    def do_POST(self) -> None:
        try:
            path = urllib.parse.urlparse(self.path).path
            payload = self._body()
            with self.workflow.lock:
                if path == "/api/plan":
                    result = self.workflow.plan(str(payload.get("concept", "")), str(payload.get("gameplay", "balanced")))
                elif path == "/api/create":
                    result = self.workflow.create(payload)
                elif path == "/api/generate":
                    result = self.workflow.generate(payload)
                elif path == "/api/import":
                    result = self.workflow.import_master(payload)
                elif path == "/api/keypoints":
                    result = self.workflow.save_keypoints(
                        str(payload.get("name", "")), str(payload.get("direction", "")),
                        payload.get("seeds", {}), payload.get("head_crop_ratio"), "manual",
                    )
                elif path == "/api/analyze":
                    result = self.workflow.analyze(payload)
                elif path == "/api/approve":
                    result = self.workflow.approve(str(payload.get("name", "")))
                elif path == "/api/build":
                    result = self.workflow.build(str(payload.get("name", "")))
                elif path == "/api/export":
                    result = self.workflow.export(str(payload.get("name", "")))
                else:
                    self._json({"error": "操作不存在"}, 404)
                    return
            self._json({"ok": True, "result": result})
        except Exception as error:
            self._error(error)

    def _error(self, error: Exception) -> None:
        detail = str(error)
        friendly_rules = (
            ("Seeded master split produced empty visible parts", "有些部件没有拆出有效内容，请检查关键点是否落在对应部件内部"),
            ("Geometry audit failed", "动作检查发现关节或部件问题，请查看预览并调整拆件定位"),
            ("Visually approve all master views first", "请先完成三向母版目视验收"),
            ("Character has no front master", "请先准备正面母版"),
            ("secrets/hunyuan.local.json", "尚未配置混元云端生图服务，可以先上传母版体验"),
            ("Master image has no visible character", "没有识别到完整角色，请使用白底、单一角色且包含全身的图片"),
        )
        message = next((friendly for marker, friendly in friendly_rules if marker in detail), detail)
        if isinstance(error, KeyError):
            message = "请求缺少必要信息，请刷新页面后重试"
        if not message or any(marker in message for marker in ("Traceback", "HTTPError", "URLError")):
            message = "操作未完成，请查看终端中的技术详情"
        status = 400 if isinstance(error, (ValueError, FileNotFoundError, KeyError, RuntimeError, json.JSONDecodeError)) else 500
        if status == 500:
            message = "操作未完成，请查看终端中的技术详情"
        print(f"[demo:error] {error}")
        if status == 500:
            traceback.print_exc()
        try:
            self._json({"error": message}, status)
        except (BrokenPipeError, ConnectionResetError):
            pass


def serve_demo(characters_root: Path, mods_root: Path, work_root: Path, port: int,
               open_browser: bool = True, vision_secret: Path = DEFAULT_VISION_SECRET,
               sample: str = "rei_ayanami_cute") -> None:
    workflow = DemoWorkflow(characters_root, mods_root, work_root, vision_secret, sample)
    handler = functools.partial(DemoHandler)
    server = DemoServer(("127.0.0.1", port), handler)
    server.workflow = workflow
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"角色工坊 Demo: {url}")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
