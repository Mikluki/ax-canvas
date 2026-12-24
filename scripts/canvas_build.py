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

On success it prints the map - every id, the zone it is in, its first line, every
edge, and the boxes the layout produced. That is the return path of the loop: what
the agent would otherwise have to open the file to work out. `canvas print` is this
same map with the write skipped, and `canvas print <file> <id>...` gives the full text
of the nodes you name.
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
import canvas_types

DEFAULT_LAYOUT = "dagre"

# The knobs that shape a layout, and the algorithm each one belongs to. Every
# one of these lives in the canvas file, not on the command line: a flag sets it
# and is recorded, exactly as --layout is, so the next build reproduces the same
# geometry without being told again. A flag that only took effect for one run
# would write its result to disk and leave nothing behind saying why.
KNOBS = {
    "direction": "dagre",
    "columns": "grid",
    "axis": "linear",
    "center": "radial",
    "iterations": "force",
}

# What the engine does when a knob is unset. Shown in the map so the effective
# value is always visible, but never written to the file: materialising a
# default would pin it, and an auto-chosen column count is not a decision.
KNOB_DEFAULTS = {
    "direction": "TB", "columns": "auto", "axis": "horizontal",
    "center": "auto", "iterations": 100,
}
# What a canvas declares about the values on its edges - see canvas_types. Kept
# with the shape controls at the head of the file, because an edge's "type" is
# unreadable until you have seen what the names mean.
VOCABULARY = ("carriers", "dims", "types")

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
    def is_int(value):
        return isinstance(value, int) and not isinstance(value, bool)

    declared = [entry for key in ("carriers", "types") if isinstance(data.get(key), dict)
                for entry in data[key].values()]
    for item in list(data.get("nodes", [])) + list(data.get("edges", [])) + declared:
        if isinstance(item, dict) and is_int(item.get("color")):
            item["color"] = str(item["color"])
    # The short form of a carrier is its colour alone.
    if isinstance(data.get("carriers"), dict):
        for name, value in data["carriers"].items():
            if is_int(value):
                data["carriers"][name] = str(value)


def first_line(node):
    """The line that identifies a node in a list of them - the heading you wrote."""
    if node.get("type") == "group":
        line = node.get("label") or ""
    elif isinstance(node.get("text"), str):
        line = next((l.strip() for l in node["text"].splitlines() if l.strip()), "")
    else:
        line = str(node.get("file") or node.get("url") or "")
    return line[:57] + "..." if len(line) > 60 else line


def columns(rows):
    """Left-aligned columns, trailing space trimmed so an empty last field costs nothing."""
    if not rows:
        return []
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return ["  " + "  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip()
            for row in rows]


def flow(content, edges, layout, centre=None, notes=()):
    """The nodes in the order the layout puts them, each followed by what it points at.

    One section rather than a node list and an edge list, because the question
    an author actually has - what does this diagram say, and in what order - is
    answered by neither on its own. Reading it top to bottom is reading the flow.

    Depth and the cut set come from the engine rather than from the positions.
    A canvas is laid out from its edges, so the edges are where the answer is,
    and an author who has just written the file has no positions yet anyway.
    """
    ids = [str(n.get("id")) for n in content]
    pairs = [(str(e.get("fromNode")), str(e.get("toNode")))
             for e in edges if isinstance(e, dict)]
    rank, cut, tag = geom.structure(ids, pairs, layout, {"center": centre})

    index = {i: n for n, i in enumerate(ids)}
    order = sorted(ids, key=lambda i: (rank.get(i, 0), index[i])) if tag else ids
    linked = {i for pair in pairs for i in pair}

    outgoing = {}
    for edge in edges:
        if isinstance(edge, dict):
            outgoing.setdefault(str(edge.get("fromNode")), []).append(edge)

    legend = ("depth / " if tag else "") + "id / zone / chars / first line"
    if pairs:
        legend += ", then what it points at"
    head = ("FLOW" if pairs else "NODES") + "  " + legend

    node = {str(n.get("id")): n for n in content}
    rows = columns([
        (*((f"{tag}{rank.get(i, 0)}",) if tag else ()),
         i, str(node[i].get("group") or "-"),
         f'{len(node[i]["text"])}ch' if isinstance(node[i].get("text"), str) else "-",
         f'"{first_line(node[i])}"',
         "" if i in linked or not pairs else "orphan")
        for i in order])

    out = [head]
    for row, i in zip(rows, order):
        out.append(row)
        for edge in outgoing.get(i, []):
            label = f'  "{edge["label"]}"' if edge.get("label") else ""
            mark = "  cut" if (i, str(edge.get("toNode"))) in cut else ""
            out.append(f"        -> {edge.get('toNode')}{label}{mark}")
    if cut:
        out.append("  cut = drawn, but not layered (it closes a loop)")

    # An edge leaving a node that does not exist has nowhere to nest, and build
    # refuses to write one - but print reads whatever is on disk, so it says so
    # rather than dropping the edge and looking like the file is fine.
    known = set(node) | {str(n.get("id")) for n in notes}
    stray = [e for e in edges if isinstance(e, dict) and str(e.get("fromNode")) not in known]
    if stray:
        out.append("  from a node that does not exist:")
        out += [f"        {e.get('fromNode')} -> {e.get('toNode')}" for e in stray]
    return out


def describe(data, canvas_path, built=True):
    """The map: every node in layout order, what it says, and what it points at.

    This is the whole return path of the loop, and the reason there is nothing
    to go and fetch afterwards. It reports what the author decides and what the
    layout derived from it - never geometry, which is the engine's and which
    they cannot act on. `canvas export` draws the picture; this says the shape.

    Counts come last because they are the least of it: their job is to catch an
    edit that deleted more than it meant to.
    """
    nodes, edges = data.get("nodes", []), data.get("edges", [])
    zones = [n for n in nodes if n.get("type") == "group"]
    notes = [n for n in nodes if n.get("type") != "group" and geom.is_note(n)]
    content = [n for n in nodes if n.get("type") != "group" and not geom.is_note(n)]

    layout = data.get("layout", DEFAULT_LAYOUT)
    head = f"{canvas_path}  {layout}"
    knob = effective_knob(data, layout)
    if knob is not None:
        head += f" {knob}"
    if not built:
        head += "  no geometry yet - run canvas build"
    out = [head]

    if zones:
        members = {}
        for node in content:
            members[node.get("group")] = members.get(node.get("group"), 0) + 1
        out += ["", "ZONES  id / nodes / label"] + columns([
            (str(z.get("id")), str(members.get(z.get("id"), 0)), f'"{first_line(z)}"')
            for z in zones])

    if content:
        centre = data.get("center") if layout == "radial" else None
        out += [""] + flow(content, edges, layout, centre, notes)

    if notes:
        out += ["", "NOTES  id / role / chars / first line  (beside the flow, not in it)"]
        rows = columns([
            (str(n.get("id")), str(n.get("role")),
             f'{len(n["text"])}ch' if isinstance(n.get("text"), str) else "-",
             f'"{first_line(n)}"')
            for n in notes])
        for row, note in zip(rows, notes):
            out.append(row)
            for edge in edges:
                if isinstance(edge, dict) and str(edge.get("fromNode")) == str(note.get("id")):
                    label = f'  "{edge["label"]}"' if edge.get("label") else ""
                    out.append(f"        -> {edge.get('toNode')}{label}")

    declared = canvas_types.types(data)
    if declared:
        used = canvas_types.usage(data)
        out += ["", "TYPES  name / carrier / edges / what a value is"] + columns([
            (name, str(entry["carrier"] or "-"), str(used[name]),
             f'"{first_line({"text": entry["doc"] or ""})}"')
            for name, entry in declared.items()])

    counts = f"{len(content)} nodes, {len(edges)} edges, {len(zones)} zones"
    if notes:
        counts += f", {len(notes)} notes"
    out += ["", counts]
    return "\n".join(out)


def show_text(data, ids, raw=False):
    """The full text of named nodes - the other half of the map.

    The map says what a card is; this says what it says. Named rather than dumped
    whole because the ids come from the map you just read, and every card at once is
    more text than a decision needs.

    `raw` drops the headings and emits one node's text alone, so that
    `canvas print f id --raw | canvas set-text f id` is the identity.
    """
    by_id = {str(n.get("id")): n for n in data.get("nodes", []) if isinstance(n, dict)}
    shown, missing = [], []
    for ident in ids:
        node = by_id.get(ident)
        if node is None:
            missing.append(ident)
            continue
        body = node["text"] if isinstance(node.get("text"), str) else str(
            node.get("label") or node.get("file") or node.get("url") or "")
        shown.append(body if raw else
                     f"=== {ident}  {node.get('group') or '-'}  {len(body)}ch\n{body}")
    return ("\n" if raw else "\n\n").join(shown), missing


def is_built(data):
    """Whether every node carries the geometry a build puts there."""
    return all(isinstance(node.get(field), (int, float))
               for node in data.get("nodes", []) if isinstance(node, dict)
               for field in ("x", "y", "width", "height"))


def effective_knob(data, layout):
    """The knob that shapes this algorithm, and the value in force for it."""
    for knob, owner in KNOBS.items():
        if owner == layout:
            return data.get(knob, KNOB_DEFAULTS[knob])
    return None


def resolve_knobs(data, flags):
    """Flag beats file beats engine default. Only explicit values come back.

    An unset knob stays unset, so the engine keeps the right to choose. That is
    the same reason a derived width is not written back as if it were authored.
    """
    out = {}
    for knob in KNOBS:
        value = flags.get(knob)
        if value is None:
            value = data.get(knob)
        if value is not None:
            out[knob] = value
    return out


def order_keys(data):
    """Shape controls first, then the content.

    Put `layout` and its knobs where a reader looks for them rather than after a
    thousand lines of nodes, and keep the order fixed so a rebuild is not a diff.
    """
    out = {}
    for key in ["layout", *KNOBS, *VOCABULARY]:
        if key in data:
            out[key] = data[key]
    for key in ("nodes", "edges"):
        if key in data:
            out[key] = data[key]
    for key, value in data.items():
        out.setdefault(key, value)
    return out


def route_loops(data, layout, knobs):
    """Send every loop-closing edge round the flow instead of back through it.

    A cut edge runs against the flow, so the straight path between its ends lies
    along the forward edges and across their labels. Leaving and arriving on the
    side the flow does not use takes it round the outside. The sides are written
    as plain JSON Canvas, so every viewer draws the same route.

    "cut" is recorded with them, and it is the record of ownership: an edge that
    stops closing a loop gives its sides back, and an edge that never closed one
    keeps whatever sides its author wrote.
    """
    if layout == "dagre":
        side = "bottom" if knobs.get("direction") in ("LR", "RL") else "left"
    elif layout == "linear":
        side = "left" if knobs.get("axis") == "vertical" else "bottom"
    else:
        side = None

    cut = set()
    if side:
        ids = [n["id"] for n in data["nodes"]
               if n.get("type") != "group" and not geom.is_note(n)]
        pairs = [(e.get("fromNode"), e.get("toNode")) for e in data["edges"]]
        _, cut, _ = geom.structure(ids, pairs, layout)

    for edge in data["edges"]:
        if (edge.get("fromNode"), edge.get("toNode")) in cut:
            edge["fromSide"] = edge["toSide"] = side
            edge["cut"] = True
        elif edge.pop("cut", None):
            edge.pop("fromSide", None)
            edge.pop("toSide", None)


def build(canvas_path, algorithm=None, flags=None, keep_positions=False):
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

    # Before the layout: a typed edge's label is derived here, and a horizontal
    # flow sizes its channels from the labels.
    canvas_types.apply(data)

    layout = algorithm or data.get("layout") or DEFAULT_LAYOUT
    if layout not in geom.ALGORITHMS:
        return None, [f"unknown layout '{layout}'; use one of "
                      f"{', '.join(geom.ALGORITHMS)}"], warnings
    data["layout"] = layout
    knobs = resolve_knobs(data, flags or {})
    data.update(knobs)

    nodes = data["nodes"]
    placed = all(isinstance(n.get("x"), (int, float))
                 and isinstance(n.get("y"), (int, float)) for n in nodes)
    if keep_positions and placed:
        for node in nodes:
            # The stored width is the last build's fitted choice, and keeping
            # positions means keeping that with them: re-fitting would resize
            # every card under a layout that is no longer allowed to move.
            node["width"], node["height"] = geom.size_for(node, node.get("width"))
            node["x"], node["y"] = geom.snap(node["x"]), geom.snap(node["y"])
    else:
        problems = geom.arrange(nodes, data["edges"], layout, knobs)
        if problems:
            return None, problems, warnings
        route_loops(data, layout, knobs)

    # Groups first: array order is render order, and a zone has to sit behind.
    data["nodes"] = ([n for n in nodes if n.get("type") == "group"]
                     + [n for n in nodes if n.get("type") != "group"])

    built_errors, built_warnings = canvas_check.check_built(data)
    if built_errors:
        return None, built_errors, warnings + built_warnings

    data = order_keys(data)
    canvas_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return describe(data, canvas_path), [], warnings + built_warnings


def show(args):
    """`canvas print`: report what is in the file. Returns an exit code.

    A read, and only a read. This used to be a build with the write suppressed,
    which meant it re-ran the layout and reported geometry that was not in the
    file: printing an LR canvas with no flag answered in TB, and the extent it
    named belonged to a canvas nobody had. What the map says is now what
    Obsidian will open.
    """
    try:
        data = load(args.canvas)
    except ValueError as e:
        print(f"canvas print: {e}", file=sys.stderr)
        return 1

    ids = list(args.ids)
    if args.all:
        ids = [str(node.get("id")) for node in data.get("nodes", [])
               if isinstance(node, dict) and node.get("type") != "group"]
    if args.raw and len(ids) != 1:
        print("canvas print: --raw shows one node; name exactly one id", file=sys.stderr)
        return 1

    if not ids:
        print(describe(data, args.canvas, built=is_built(data)))
        return 0

    shown, missing = show_text(data, ids, raw=args.raw)
    if shown:
        print(shown)
    for ident in missing:
        print(f"canvas print: no node '{ident}' on this canvas", file=sys.stderr)
    return 1 if missing else 0


def main():
    # canvas.py dispatches both verbs here, so the parser introduces itself as
    # whichever one is running. An agent reading `canvas print --help` should
    # find print's flags, not build's.
    printing = "--dry-run" in sys.argv
    p = argparse.ArgumentParser(
        prog="canvas print" if printing else "canvas build",
        description=("Report what is on a canvas. Never lays out, never writes."
                     if printing else
                     "Size, position and validate a canvas, then write it back"))
    p.add_argument("canvas", type=Path, help="path to the .canvas file")

    if printing:
        p.add_argument("ids", nargs="*", help="node ids to show in full")
        p.add_argument("--all", action="store_true",
                       help="the full text of every node")
        p.add_argument("--raw", action="store_true",
                       help="one node's text alone, to pipe into canvas set-text")
        p.add_argument("--dry-run", action="store_true", help=argparse.SUPPRESS)
        sys.exit(show(p.parse_args()))

    p.add_argument("ids", nargs="*", help=argparse.SUPPRESS)
    p.add_argument("--layout", choices=geom.ALGORITHMS,
                   help="override the canvas's own 'layout', and record it")
    p.add_argument("--direction", choices=geom.DIRECTIONS,
                   help="flow direction for dagre, and record it (default TB); "
                        "LR and RL run sideways")
    p.add_argument("--columns", type=int, help="columns for grid, and record it")
    p.add_argument("--axis", choices=["horizontal", "vertical"],
                   help="axis for linear, and record it (default horizontal)")
    p.add_argument("--center", help="centre node id for radial, and record it")
    p.add_argument("--iterations", type=int,
                   help="iterations for force, and record it (default 100)")
    p.add_argument("--keep-positions", action="store_true",
                   help="keep existing x/y instead of laying out")
    args = p.parse_args()

    if args.ids:
        print("canvas build: node ids are for `canvas print`", file=sys.stderr)
        sys.exit(1)

    flags = {knob: getattr(args, knob) for knob in KNOBS}

    try:
        report, errors, warnings = build(
            args.canvas, args.layout, flags, args.keep_positions)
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

    print(report)
    sys.exit(0)


if __name__ == "__main__":
    main()
