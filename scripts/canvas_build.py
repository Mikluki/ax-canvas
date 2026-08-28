#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow"]
# ///
"""canvas_build.py - turn an authored canvas into a laid-out one.

The .canvas file is the source. You write nodes, their text, which group each
belongs to and the edges between them; this fills in everything mechanical -
ids, sizes, positions, the grid, z-order, imported media - and writes the file
back. Run it again after an edit and it recomputes from scratch, so there is
nothing to accumulate and no undo to manage. Git is the history.

Geometry is derived, so it is safe to throw away. Semantics are not: a node's
"group" and the canvas's "layout" are yours, and every pass here preserves them.

Nothing is written unless both checks pass. A half-built canvas is worse than a
failed build, because Obsidian will happily open it.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import canvas_check
import canvas_geom as geom

DEFAULT_LAYOUT = "dagre"
# Where "src" media is copied to, beside the canvas. A relative path keeps the
# canvas readable on its own; Obsidian resolves file nodes against the vault
# root, so this only renders in-app when the canvas lives inside one.
ASSETS_DIRNAME = "assets"

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}


def load(path):
    """Parse a canvas. Raises ValueError with a readable message."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"no such canvas: {path}")
    except OSError as e:
        raise ValueError(f"cannot read {path}: {e}")
    if not text.strip():
        return {"nodes": [], "edges": []}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"{path} is not valid JSON: line {e.lineno} column {e.colno}: {e.msg}")
    if isinstance(data, dict):
        data.setdefault("nodes", [])
        data.setdefault("edges", [])
    return data


def slug(text, fallback):
    """A short, stable, readable id stem."""
    text = re.sub(r"```.*?```", " ", str(text or ""), flags=re.S)
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:32].strip("-") or fallback


def mint_ids(data):
    """Give every node and edge a deterministic id, in place.

    Ids are derived from content, never from a clock: the same source has to
    produce the same file every time or every rebuild is a spurious diff.
    """
    nodes = [n for n in data.get("nodes", []) if isinstance(n, dict)]
    taken = {n["id"] for n in nodes if isinstance(n.get("id"), str) and n["id"]}

    def unique(stem):
        if stem not in taken:
            taken.add(stem)
            return stem
        n = 2
        while f"{stem}-{n}" in taken:
            n += 1
        taken.add(f"{stem}-{n}")
        return f"{stem}-{n}"

    for i, node in enumerate(nodes):
        if isinstance(node.get("id"), str) and node["id"]:
            continue
        kind = node.get("type", "node")
        if kind == "group":
            stem = slug(node.get("label"), f"group-{i + 1}")
        elif kind == "file":
            stem = slug(Path(str(node.get("file") or node.get("src") or "")).stem, f"file-{i + 1}")
        elif kind == "link":
            stem = slug(str(node.get("url") or "").split("//")[-1], f"link-{i + 1}")
        else:
            stem = slug(node.get("text"), f"node-{i + 1}")
        node["id"] = unique(stem)

    edges = [e for e in data.get("edges", []) if isinstance(e, dict)]
    used = {e["id"] for e in edges if isinstance(e.get("id"), str) and e["id"]}
    for i, edge in enumerate(edges):
        if isinstance(edge.get("id"), str) and edge["id"]:
            continue
        stem = f"e-{edge.get('fromNode', 'x')}-{edge.get('toNode', 'y')}"
        if stem in used:
            n = 2
            while f"{stem}-{n}" in used:
                n += 1
            stem = f"{stem}-{n}"
        used.add(stem)
        edge["id"] = stem


def import_media(data, canvas_path):
    """Resolve every node's "src" into a copied-in "file". Returns errors.

    Deduplicates on content, not on size: two different images that happen to
    share a name and a byte count are different images.
    """
    errors = []
    assets = canvas_path.parent / ASSETS_DIRNAME
    for node in data.get("nodes", []):
        if not isinstance(node, dict) or not node.get("src"):
            continue
        src = Path(str(node["src"])).expanduser()
        if not src.is_absolute():
            src = (canvas_path.parent / src).resolve()
        if not src.is_file():
            errors.append(f"node '{node.get('id', '?')}' has src '{node['src']}', which is not a file")
            continue

        digest = hashlib.sha256(src.read_bytes()).hexdigest()[:8]
        dst = assets / f"{src.stem}-{digest}{src.suffix.lower()}"
        if not dst.exists():
            assets.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        node["type"] = "file"
        node["file"] = dst.relative_to(canvas_path.parent).as_posix()
        node.pop("src", None)
        if not node.get("width") or not node.get("height"):
            size = measure(dst)
            if size:
                node["width"], node["height"] = size
    return errors


def measure(path):
    """(width, height) scaled to fit a canvas card, or None when unreadable."""
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
    except Exception:
        return None
    if not w or not h:
        return None
    # Fit the long side to a card-sized box, preserving the real aspect ratio,
    # so a panorama and a portrait both arrive readable rather than square.
    longest = 420
    scale = longest / max(w, h)
    return geom.snap(max(w * scale, geom.GRID)), geom.snap(max(h * scale, geom.GRID))


def normalise_colours(data):
    """Coerce integer colors to the strings JSON Canvas specifies."""
    for item in list(data.get("nodes", [])) + list(data.get("edges", [])):
        if isinstance(item, dict) and isinstance(item.get("color"), int) \
                and not isinstance(item["color"], bool):
            item["color"] = str(item["color"])


def build(canvas_path, algorithm=None, opts=None, keep_positions=False, dry_run=False):
    """Build a canvas in place. Returns (report, errors, warnings)."""
    data = load(canvas_path)
    if not isinstance(data, dict):
        return None, ["the canvas root must be a JSON object"], []

    mint_ids(data)
    normalise_colours(data)

    errors, warnings = canvas_check.check_source(data)
    media_errors = import_media(data, canvas_path)
    if media_errors:
        errors = media_errors + errors
    if errors:
        return None, errors, warnings

    layout = algorithm or data.get("layout") or DEFAULT_LAYOUT
    if layout not in geom.ALGORITHMS:
        return None, [f"unknown layout '{layout}'; use one of "
                      f"{', '.join(geom.ALGORITHMS)}"], warnings
    data["layout"] = layout

    nodes = data["nodes"]
    placed = all(isinstance(n.get("x"), (int, float))
                 and isinstance(n.get("y"), (int, float)) for n in nodes)
    if keep_positions and placed:
        for node in nodes:
            node["width"], node["height"] = geom.size_for(node)
            node["x"], node["y"] = geom.snap(node["x"]), geom.snap(node["y"])
    else:
        problems = geom.arrange(nodes, data["edges"], layout,
                                {k: v for k, v in (opts or {}).items() if v is not None})
        if problems:
            return None, problems, warnings

    # Groups first: array order is render order, and a zone has to sit behind.
    data["nodes"] = ([n for n in nodes if n.get("type") == "group"]
                     + [n for n in nodes if n.get("type") != "group"])

    built_errors, built_warnings = canvas_check.check_built(data)
    if built_errors:
        return None, built_errors, warnings + built_warnings

    if not dry_run:
        canvas_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    zones = sum(1 for n in data["nodes"] if n.get("type") == "group")
    report = {
        "path": str(canvas_path),
        "nodes": len(data["nodes"]) - zones,
        "edges": len(data["edges"]),
        "zones": zones,
        "layout": layout,
        "dry_run": dry_run,
    }
    return report, [], warnings + built_warnings


def main():
    p = argparse.ArgumentParser(
        prog="canvas build",
        description="Size, position and validate a canvas, then write it back")
    p.add_argument("canvas", type=Path, help="path to the .canvas file")
    p.add_argument("--layout", choices=geom.ALGORITHMS,
                   help="override the canvas's own 'layout', and record it")
    p.add_argument("--direction", choices=geom.DIRECTIONS,
                   help="flow direction for dagre (default TB)")
    p.add_argument("--columns", type=int, help="columns for grid")
    p.add_argument("--axis", choices=["horizontal", "vertical"],
                   help="axis for linear (default horizontal)")
    p.add_argument("--center", help="centre node id for radial (default: most connected)")
    p.add_argument("--iterations", type=int, help="iterations for force (default 100)")
    p.add_argument("--keep-positions", action="store_true",
                   help="keep existing x/y instead of laying out")
    p.add_argument("--dry-run", action="store_true", help="report without writing")
    args = p.parse_args()

    opts = {
        "direction": args.direction, "columns": args.columns, "axis": args.axis,
        "center": args.center, "iterations": args.iterations,
    }

    try:
        report, errors, warnings = build(
            args.canvas, args.layout, opts, args.keep_positions, args.dry_run)
    except ValueError as e:
        print(f"canvas build: {e}", file=sys.stderr)
        sys.exit(1)

    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if errors:
        print(f"canvas build: {args.canvas} not written, "
              f"{len(errors)} problem{'s' if len(errors) != 1 else ''}:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(1)

    verb = "would build" if report["dry_run"] else "built"
    print(f"{verb} {report['path']}: {report['nodes']} nodes, {report['edges']} edges, "
          f"{report['zones']} zones, {report['layout']}")
    sys.exit(0)


if __name__ == "__main__":
    main()
