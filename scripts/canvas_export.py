#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""canvas_export.py - Render an Obsidian Canvas to a PNG (or SVG).

Mechanical, dependency-free renderer: reads the .canvas JSON and draws groups,
text/file/link nodes and edges directly as SVG. Nothing is installed, nothing
is downloaded, no browser is launched.

PNG output shells out to whichever converter is already on the system
(rsvg-convert, inkscape, or ImageMagick).

Usage:
    canvas export docs/arch.canvas            -> docs/arch.png
    canvas export docs/arch.canvas -d --open  dark, then hand it to the viewer
    canvas export docs/arch.canvas --svg      SVG instead of PNG
    canvas export docs/arch.canvas -s 4       force a scale factor

A canvas is a path. Nothing is searched for and no directory is assumed.

Scale defaults to fit: 2400px on the longest side, clamped to 1-3x, so small
canvases are enlarged and large ones hold at 1:1 - until a canvas is so big that
1:1 would exceed 8000px, where it shrinks to fit that ceiling.

Output:
    stdout  the output path, one line, pipeable: xdg-open $(canvas export docs/arch.canvas)
    stderr  a one-line summary
    --json  today's machine-readable object on stdout instead

Exit codes:
    0 = success
    1 = error
    2 = file not found / no PNG converter available
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

PAD = 40
CANVAS_COLORS = {
    "1": "#e03e3e",
    "2": "#d09035",
    "3": "#d0a023",
    "4": "#448361",
    "5": "#3ea7d3",
    "6": "#9063d2",
}
THEMES = {
    "light": {
        "bg": "#ffffff",
        "card": "#fbfbfa",
        "card_stroke": "#d6d6d4",
        "text": "#1f1f1f",
        "muted": "#6b6b6b",
        "edge": "#8a8a8a",
        "group_stroke": "#b9b9b7",
    },
    "dark": {
        "bg": "#1e1e1e",
        "card": "#262626",
        "card_stroke": "#3d3d3d",
        "text": "#e8e8e8",
        "muted": "#9a9a9a",
        "edge": "#7a7a7a",
        "group_stroke": "#4a4a4a",
    },
}

BODY_SIZE = 13
LINE_H = 18
CHAR_W = 0.55  # rough advance width per char, relative to font size
PADDING = 12


def color_of(node, fallback):
    """Resolve a canvas color code (or raw hex) to a hex string."""
    c = node.get("color")
    if not c:
        return fallback
    c = str(c)
    if c.startswith("#"):
        return c
    return CANVAS_COLORS.get(c, fallback)


def wrap(text, width_px, size):
    """Greedy wrap into lines that fit width_px at the given font size."""
    max_chars = max(8, int(width_px / (size * CHAR_W)))
    out = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        line = ""
        for word in para.split():
            candidate = f"{line} {word}".strip()
            if len(candidate) <= max_chars:
                line = candidate
            else:
                if line:
                    out.append(line)
                # a single word longer than the line: hard-split it
                while len(word) > max_chars:
                    out.append(word[:max_chars])
                    word = word[max_chars:]
                line = word
        if line:
            out.append(line)
    return out


def markdown_lines(text, width_px):
    """Flatten light markdown into (text, font_size, weight, family) rows."""
    rows = []
    in_code = False
    for raw in text.split("\n"):
        stripped = raw.strip()

        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            rows.append((raw.rstrip(), 11, "normal", "monospace"))
            continue

        if stripped.startswith("### "):
            size, weight, body = 14, "bold", stripped[4:]
        elif stripped.startswith("## "):
            size, weight, body = 16, "bold", stripped[3:]
        elif stripped.startswith("# "):
            size, weight, body = 18, "bold", stripped[2:]
        elif stripped.startswith(("- ", "* ")):
            size, weight, body = BODY_SIZE, "normal", "• " + stripped[2:]
        else:
            size, weight, body = BODY_SIZE, "normal", stripped

        body = body.replace("**", "").replace("`", "")
        if not body:
            rows.append(("", size, weight, "sans-serif"))
            continue
        for line in wrap(body, width_px, size):
            rows.append((line, size, weight, "sans-serif"))
    return rows


def anchor(node, other):
    """Pick a point on node's border facing `other`, plus the outward normal."""
    cx, cy = node["x"] + node["width"] / 2, node["y"] + node["height"] / 2
    ox, oy = other["x"] + other["width"] / 2, other["y"] + other["height"] / 2
    dx, dy = ox - cx, oy - cy

    if abs(dx) * node["height"] > abs(dy) * node["width"]:
        # exits through a vertical side
        sx = node["width"] / 2 if dx > 0 else -node["width"] / 2
        return (cx + sx, cy, 1 if dx > 0 else -1, 0)
    sy = node["height"] / 2 if dy > 0 else -node["height"] / 2
    return (cx, cy + sy, 0, 1 if dy > 0 else -1)


def render(canvas, theme):
    nodes = canvas.get("nodes") or []
    edges = canvas.get("edges") or []
    t = THEMES[theme]

    if not nodes:
        raise ValueError("canvas has no nodes to export")

    min_x = min(n["x"] for n in nodes) - PAD
    min_y = min(n["y"] for n in nodes) - PAD
    max_x = max(n["x"] + n["width"] for n in nodes) + PAD
    max_y = max(n["y"] + n["height"] for n in nodes) + PAD
    w, h = int(max_x - min_x), int(max_y - min_y)

    by_id = {n["id"]: n for n in nodes if "id" in n}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{min_x:.0f} {min_y:.0f} {w} {h}" width="{w}" height="{h}">',
        f'<rect x="{min_x:.0f}" y="{min_y:.0f}" width="{w}" height="{h}" fill="{t["bg"]}"/>',
        "<defs>",
        f'<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
        f'markerHeight="6" orient="auto-start-reverse">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{t["edge"]}"/></marker>',
        "</defs>",
    ]

    # Groups first - array order is z-order, and groups sit behind content.
    for n in nodes:
        if n.get("type") != "group":
            continue
        stroke = color_of(n, t["group_stroke"])
        parts.append(
            f'<rect x="{n["x"]}" y="{n["y"]}" width="{n["width"]}" height="{n["height"]}" '
            f'rx="8" fill="{stroke}" fill-opacity="0.06" stroke="{stroke}" '
            f'stroke-width="2" stroke-opacity="0.55"/>'
        )
        if n.get("label"):
            parts.append(
                f'<text x="{n["x"] + 12}" y="{n["y"] - 8}" font-family="sans-serif" '
                f'font-size="14" font-weight="bold" fill="{stroke}">'
                f"{escape(str(n['label']))}</text>"
            )

    # Edges under content so arrowheads tuck behind cards.
    for e in edges:
        src, dst = by_id.get(e.get("fromNode")), by_id.get(e.get("toNode"))
        if not src or not dst:
            continue
        x1, y1, nx1, ny1 = anchor(src, dst)
        x2, y2, nx2, ny2 = anchor(dst, src)
        k = max(40, min(140, (abs(x2 - x1) + abs(y2 - y1)) / 3))
        c1x, c1y = x1 + nx1 * k, y1 + ny1 * k
        c2x, c2y = x2 + nx2 * k, y2 + ny2 * k
        stroke = color_of(e, t["edge"])
        end = "" if e.get("toEnd") == "none" else ' marker-end="url(#arrow)"'
        start = ' marker-start="url(#arrow)"' if e.get("fromEnd") == "arrow" else ""
        parts.append(
            f'<path d="M {x1:.0f} {y1:.0f} C {c1x:.0f} {c1y:.0f}, {c2x:.0f} {c2y:.0f}, '
            f'{x2:.0f} {y2:.0f}" fill="none" stroke="{stroke}" stroke-width="2"'
            f"{start}{end}/>"
        )
        if e.get("label"):
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
            label = escape(str(e["label"]))
            half = len(label) * 3.4 + 6
            parts.append(
                f'<rect x="{lx - half:.0f}" y="{ly - 10:.0f}" width="{half * 2:.0f}" '
                f'height="18" rx="4" fill="{t["bg"]}" stroke="{stroke}" stroke-opacity="0.4"/>'
                f'<text x="{lx:.0f}" y="{ly + 3:.0f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="11" fill="{t["muted"]}">{label}</text>'
            )

    # Content nodes, in array order.
    for n in nodes:
        kind = n.get("type")
        if kind == "group":
            continue
        stroke = color_of(n, t["card_stroke"])
        parts.append(
            f'<rect x="{n["x"]}" y="{n["y"]}" width="{n["width"]}" height="{n["height"]}" '
            f'rx="6" fill="{t["card"]}" stroke="{stroke}" stroke-width="2"/>'
        )

        inner = n["width"] - 2 * PADDING
        if kind == "text":
            rows = markdown_lines(n.get("text", ""), inner)
        elif kind == "file":
            rows = [(Path(str(n.get("file", ""))).name, BODY_SIZE, "bold", "sans-serif")]
            rows += [(str(n.get("file", "")), 10, "normal", "monospace")]
        elif kind == "link":
            rows = [(str(n.get("url", "")), 11, "normal", "monospace")]
        else:
            rows = [(f"[{kind}]", BODY_SIZE, "normal", "sans-serif")]

        y = n["y"] + PADDING + 4
        limit = n["y"] + n["height"] - 4
        for text, size, weight, family in rows:
            y += size + 4 if size > BODY_SIZE else LINE_H
            if y > limit:
                parts.append(
                    f'<text x="{n["x"] + PADDING}" y="{limit - 2}" font-family="sans-serif" '
                    f'font-size="11" fill="{t["muted"]}">...</text>'
                )
                break
            if not text:
                continue
            fill = t["text"] if family != "monospace" else t["muted"]
            parts.append(
                f'<text x="{n["x"] + PADDING}" y="{y:.0f}" font-family="{family}" '
                f'font-size="{size}" font-weight="{weight}" fill="{fill}">'
                f"{escape(text)}</text>"
            )

    parts.append("</svg>")
    return "\n".join(parts), w, h


PROG = "canvas export"
FIT_TARGET = 2400
MAX_PX = 8000


def resolve(arg):
    """The path given, checked. Raises FileNotFoundError with a readable message."""
    path = Path(arg)
    if not path.is_file():
        raise FileNotFoundError(f"no such canvas: {path}")
    return path


def fit_scale(w, h):
    """Enlarge small canvases; hold large ones at 1:1 until MAX_PX forces a shrink."""
    longest = max(w, h, 1)
    return max(min(3.0, FIT_TARGET / longest), min(1.0, MAX_PX / longest))


def open_file(path):
    for tool in ("xdg-open", "open"):
        if shutil.which(tool):
            subprocess.Popen([tool, str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def fail(msg, as_json, code=1, **extra):
    if as_json:
        print(json.dumps({"success": False, "error": msg, **extra}, indent=2))
    else:
        print(f"{PROG}: {msg}", file=sys.stderr)
    return code


def to_png(svg_path, png_path, scale):
    """Convert with whatever renderer the system already has."""
    w = None
    for tool, cmd in (
        ("rsvg-convert", ["rsvg-convert", "-z", str(scale), "-o", str(png_path), str(svg_path)]),
        ("inkscape", ["inkscape", str(svg_path), f"--export-filename={png_path}", f"--export-dpi={96 * scale}"]),
        ("magick", ["magick", "-density", str(96 * scale), str(svg_path), str(png_path)]),
        ("convert", ["convert", "-density", str(96 * scale), str(svg_path), str(png_path)]),
    ):
        if not shutil.which(tool):
            continue
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and png_path.exists():
            return tool
        w = proc.stderr.strip() or w
    raise RuntimeError(
        "No SVG->PNG converter found. Install one of: librsvg (rsvg-convert), "
        f"inkscape, imagemagick. Last error: {w or 'none'}"
    )


def main():
    ap = argparse.ArgumentParser(
        prog=PROG,
        description="Render an Obsidian Canvas to a PNG (or SVG).",
    )
    ap.add_argument("canvas", help="path to the .canvas file")
    ap.add_argument("-o", "--output", help="output path (default: alongside the canvas)")
    ap.add_argument("--svg", action="store_true", help="write SVG instead of PNG")
    ap.add_argument("-d", "--dark", action="store_true", help="dark palette")
    ap.add_argument("-s", "--scale", type=float, default=None,
                    help="PNG scale factor (default: fit, 1-3x)")
    ap.add_argument("--open", dest="open_", action="store_true",
                    help="open the result in the default viewer")
    ap.add_argument("--json", action="store_true", help="machine-readable output on stdout")
    args = ap.parse_args()

    fmt = "svg" if args.svg else "png"
    theme = "dark" if args.dark else "light"

    try:
        src = resolve(args.canvas)
    except FileNotFoundError as exc:
        return fail(str(exc), args.json, 2)

    try:
        canvas = json.loads(src.read_text(encoding="utf-8"))
        svg, w, h = render(canvas, theme)
    except (json.JSONDecodeError, ValueError, KeyError) as exc:
        return fail(f"{type(exc).__name__}: {exc}", args.json)

    out = Path(args.output) if args.output else src.with_suffix(f".{fmt}")
    out.parent.mkdir(parents=True, exist_ok=True)

    result = {
        "success": True,
        "format": fmt,
        "source": str(src),
        "width": w,
        "height": h,
        "nodes": len(canvas.get("nodes") or []),
        "edges": len(canvas.get("edges") or []),
    }

    if fmt == "svg":
        out.write_text(svg, encoding="utf-8")
    else:
        scale = args.scale if args.scale else fit_scale(w, h)
        tmp = out.with_suffix(".svg")
        keep = tmp.exists()
        tmp.write_text(svg, encoding="utf-8")
        try:
            result["converter"] = to_png(tmp, out, scale)
        except RuntimeError as exc:
            return fail(str(exc), args.json, 2, svg=str(tmp))
        finally:
            if not keep and tmp.exists():
                tmp.unlink()
        result["scale"] = round(scale, 2)
        result["width"] = int(w * scale)
        result["height"] = int(h * scale)

    result["output"] = str(out)
    if args.open_:
        result["opened"] = open_file(out)

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print(out, flush=True)                              # stdout: payload, pipeable
    bits = [f'{result["width"]}x{result["height"]}',
            f'{result["nodes"]} nodes, {result["edges"]} edges']
    if fmt == "png":
        bits.append(f'{result["scale"]}x via {result["converter"]}')
    if args.open_ and not result["opened"]:
        bits.append("no viewer found")
    print("  " + ", ".join(bits), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
