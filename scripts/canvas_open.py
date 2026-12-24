#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""canvas open - open a .canvas file in the browser.

    canvas open path/to/thing.canvas

Serves the file, plus a vendored copy of json-canvas-viewer, over a loopback
HTTP server and points the browser at it. Pan, zoom, minimap, markdown in text
nodes, system light/dark. Holds until Ctrl-C.

No vault, no editor, no network: the viewer is a single vendored file under
viewer/, and nothing but localhost is ever contacted. The server is read-only,
so the canvas cannot be edited from the page.

A canvas is a path, not a name. Relative `file` node paths resolve against the
base directory, which defaults to the canvas file's own directory; point --base
at the tree root when the canvas references attachments from further up.
"""

import argparse
import functools
import http.server
import json
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path

PROG = "canvas open"
VIEWER_DIR = Path(__file__).resolve().parent / "viewer"
VIEWER = VIEWER_DIR / "viewer.html"
CHIMP = VIEWER_DIR / "chimp.js"

# Prefix for the viewer's own assets, kept improbable so it cannot collide with
# a real file in the served tree.
MOUNT = "/__canvas_open__"


class Handler(http.server.SimpleHTTPRequestHandler):
    """Serves the base directory, with the viewer and the canvas mounted on top."""

    canvas_path: Path
    title: str

    def do_GET(self):
        route = self.path.split("?", 1)[0].split("#", 1)[0]
        if route == "/":
            return self.send_bytes(self.page(), "text/html; charset=utf-8")
        if route == f"{MOUNT}/chimp.js":
            return self.send_bytes(CHIMP.read_bytes(), "text/javascript; charset=utf-8")
        if route == f"{MOUNT}/canvas.json":
            # Re-read per request, so a rebuild shows up on refresh.
            return self.send_bytes(
                self.canvas_path.read_bytes(), "application/json; charset=utf-8"
            )
        return super().do_GET()

    def page(self) -> bytes:
        html = VIEWER.read_text()
        html = html.replace("__TITLE__", self.title).replace("__MOUNT__", MOUNT)
        return html.encode()

    def send_bytes(self, body: bytes, content_type: str):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # the browser's own console is the place for request noise


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    ap = argparse.ArgumentParser(
        prog=PROG, description="Open a .canvas file in the browser."
    )
    ap.add_argument("canvas", type=Path, help="path to the .canvas file")
    ap.add_argument(
        "--base",
        type=Path,
        metavar="DIR",
        help="directory relative `file` node paths resolve against "
        "(default: the canvas file's directory)",
    )
    ap.add_argument("--port", type=int, default=0, help="port (default: pick a free one)")
    ap.add_argument("--no-browser", action="store_true", help="print the URL, open nothing")
    args = ap.parse_args()

    canvas = args.canvas.resolve()
    if not canvas.is_file():
        print(f"{PROG}: not a file: {canvas}", file=sys.stderr)
        return 1

    try:
        data = json.loads(canvas.read_text())
    except json.JSONDecodeError as e:
        print(f"{PROG}: {canvas} is not valid JSON: {e}", file=sys.stderr)
        return 1

    base = (args.base.resolve() if args.base else canvas.parent)
    if not base.is_dir():
        print(f"{PROG}: not a directory: {base}", file=sys.stderr)
        return 1

    bound = type("BoundHandler", (Handler,), {"canvas_path": canvas, "title": canvas.name})
    handler = functools.partial(bound, directory=str(base))

    with Server(("127.0.0.1", args.port), handler) as httpd:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        nodes, edges = len(data.get("nodes", [])), len(data.get("edges", []))
        print(f"{canvas.name}: {nodes} nodes, {edges} edges")
        print(f"serving {base}")
        print(f"{url}   (Ctrl-C to stop)", flush=True)
        if not args.no_browser:
            threading.Timer(0.2, webbrowser.open, [url]).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
