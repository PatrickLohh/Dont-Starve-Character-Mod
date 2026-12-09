from __future__ import annotations

import functools
import http.server
import threading
import webbrowser
from pathlib import Path


def serve_character(character_dir: Path, viewer_dir: Path, port: int, open_browser: bool = True) -> None:
    if not (character_dir / "manifest.json").is_file():
        raise FileNotFoundError(f"Character is not extracted yet: {character_dir}")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path: str) -> str:
            clean = path.split("?", 1)[0].split("#", 1)[0]
            if clean == "/":
                return str(viewer_dir / "index.html")
            if clean in ("/viewer.js", "/viewer.css"):
                return str(viewer_dir / clean[1:])
            if clean.startswith("/data/"):
                relative = Path(*clean[6:].split("/"))
                if ".." in relative.parts:
                    return str(viewer_dir / "not-found")
                return str(character_dir / relative)
            return str(viewer_dir / "not-found")

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-cache")
            super().end_headers()

        def log_message(self, fmt: str, *args: object) -> None:
            print(f"[viewer] {fmt % args}")

    handler = functools.partial(Handler, directory=str(viewer_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"动画预览: {url}")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
