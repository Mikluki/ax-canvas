"""canvas_geom.py - geometry for JSON Canvas.

Pure. No file I/O, no paths, no argparse, no printing. Everything here is a
function of the canvas content, which is what lets `canvas build` recompute the
whole layout from scratch on every run and get the same answer for the same
input. That idempotence is the point: the .canvas file is the source, and the
build is a formatter, so there is nothing to accumulate and nothing to undo.

Groups are laid out hierarchically. Each group's members are arranged among
themselves using only the edges between them, the group becomes a single box,
and then the boxes are arranged with the edges lifted to group level. A flat
layout followed by "draw a rectangle around the members" produces overlapping
zones as soon as two members land far apart; this does not.
"""

import math
from itertools import combinations

# Obsidian snaps to a 20px grid in the editor. Off-grid nodes visibly jump the
# first time a human drags them, so everything here lands on a multiple of 20.
GRID = 20

# Minimum clear space between two nodes. Three grid cells reads as deliberate
# separation rather than a near-miss at the zoom levels canvases are viewed at.
GAP = 60

# Space between layers of a flow. Wider than GAP because edges - and their
# labels - live in this channel and need room to be legible.
LAYER_GAP = 120

# Padding inside a group box, and the extra top margin its label occupies.
GROUP_PAD = 40
GROUP_LABEL_H = 40

# Text sizing. These are estimates for Obsidian's default theme at default zoom:
# roughly 7.5px per character and 24px per rendered line, plus card padding.
# They are good enough to keep cards from clipping, not exact. A card that needs
# different proportions carries an explicit width; its height still follows from
# the text, so the card cannot end up smaller than what it holds.
CHAR_W = 7.5
LINE_H = 24
TEXT_PAD = 40
MIN_TEXT_H = 120

DEFAULT_TEXT_W = 300
MERMAID_SIZE = (500, 400)
MERMAID_LARGE = (640, 520)
# A mermaid diagram past this many non-blank lines needs the larger box; below
# it the small box leaves the diagram legible without wasting canvas.
MERMAID_DENSE_LINES = 7
FILE_SIZE = (300, 100)
PDF_SIZE = (400, 520)
LINK_SIZE = (400, 120)
EMPTY_GROUP_SIZE = (400, 240)

ALGORITHMS = ("dagre", "grid", "radial", "linear", "force")
DIRECTIONS = ("TB", "LR", "BT", "RL")


def snap(value):
    """Round to the 20px grid."""
    return int(round(value / GRID) * GRID)


# ─────────────────────────────────────────── sizing


def size_for(node):
    """(width, height) for a node, from its content.

    Width is a layout choice, so an explicit one is honoured and the rest is
    derived from it. The height of a markdown card is not a choice: it is a
    function of the text at that width, and it is recomputed on every build.

    That asymmetry is deliberate. Build writes its own output back into the
    file, so a stored height is almost always the last build's derived value
    rather than something an author decided. Honouring it would mean editing a
    card's text never resized the card, and the text would quietly clip - which
    breaks the one workflow the whole design rests on, since editing and
    rebuilding is how anything changes here.

    Two kinds keep a stored height, because it is not recoverable from the
    text: an image's height came from measuring the image, and a mermaid box is
    a judgement the line-count heuristic cannot make for you.
    """
    kind = node.get("type")
    w = node.get("width")
    h = node.get("height")

    if kind == "text":
        text = node.get("text") or ""
        if text.lstrip().startswith("```mermaid"):
            body = [ln for ln in text.split("\n") if ln.strip()]
            dw, dh = MERMAID_LARGE if len(body) >= MERMAID_DENSE_LINES else MERMAID_SIZE
            return snap(w or dw), snap(h or dh)
        width = snap(w or DEFAULT_TEXT_W)
        return width, snap(text_height(text, width))
    if kind == "file":
        dw, dh = PDF_SIZE if str(node.get("file", "")).lower().endswith(".pdf") else FILE_SIZE
    elif kind == "link":
        dw, dh = LINK_SIZE
    elif kind == "group":
        dw, dh = EMPTY_GROUP_SIZE
    else:
        dw, dh = DEFAULT_TEXT_W, MIN_TEXT_H

    return snap(w or dw), snap(h or dh)


def text_height(text, width):
    """Height of a markdown card: wrapped lines x line height, plus padding."""
    per_line = max(int((width - TEXT_PAD) / CHAR_W), 12)
    lines = 0
    for raw in (text or "").split("\n"):
        lines += max(1, -(-len(raw) // per_line))
    return max(snap(lines * LINE_H + TEXT_PAD), MIN_TEXT_H)


# ─────────────────────────────────────────── layout primitives
#
# Every algorithm takes `items` - dicts with id, width, height - plus a list of
# (from_id, to_id) pairs, and returns {id: (x, y)} with the top-left of each box.
# None of them read or write the caller's nodes.


def _boxes(items):
    return {it["id"]: (it["width"], it["height"]) for it in items}


def _order(items):
    """Deterministic base ordering. Input order, which the author controls."""
    return [it["id"] for it in items]


def _layout_grid(items, _edges, opts):
    """Rows and columns, edges ignored."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    columns = opts.get("columns") or max(1, min(6, math.ceil(math.sqrt(len(ids)))))
    cell_w = max(box[i][0] for i in ids) + GAP
    cell_h = max(box[i][1] for i in ids) + GAP
    pos = {}
    for n, i in enumerate(ids):
        col, row = n % columns, n // columns
        w, h = box[i]
        # Centre each node in its cell so mixed sizes still read as a grid.
        pos[i] = (col * cell_w + (cell_w - GAP - w) / 2,
                  row * cell_h + (cell_h - GAP - h) / 2)
    return pos


def _layers(ids, edges):
    """Longest-path layering. Back edges in a cycle are relaxed, not followed."""
    incoming = {i: 0 for i in ids}
    idset = set(ids)
    clean = [(a, b) for a, b in edges if a in idset and b in idset and a != b]
    for _, b in clean:
        incoming[b] += 1
    layer = {i: 0 for i in ids}
    # Bounded relaxation: a DAG settles in at most len(ids) passes, and a cycle
    # stops there instead of spinning.
    for _ in range(len(ids)):
        changed = False
        for a, b in clean:
            if layer[b] < layer[a] + 1:
                layer[b] = layer[a] + 1
                changed = True
        if not changed:
            break
    return layer


def _layout_dagre(items, edges, opts):
    """Layered flow. Layer axis follows `direction`; nodes pack along the cross axis."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    direction = opts.get("direction", "TB")
    if direction not in DIRECTIONS:
        direction = "TB"
    vertical = direction in ("TB", "BT")

    layer = _layers(ids, edges)
    by_layer = {}
    for i in ids:
        by_layer.setdefault(layer[i], []).append(i)

    # Order within each layer by the mean position of its predecessors, so
    # edges cross less. Two passes is enough to settle typical architectures.
    idset = set(ids)
    preds = {i: [] for i in ids}
    for a, b in edges:
        if a in idset and b in idset and a != b:
            preds[b].append(a)
    index = {i: n for n, i in enumerate(ids)}
    for _ in range(2):
        for depth in sorted(by_layer):
            row = by_layer[depth]
            row.sort(key=lambda i: (
                sum(index[p] for p in preds[i]) / len(preds[i]) if preds[i] else index[i],
                index[i],
            ))
            for n, i in enumerate(row):
                index[i] = n

    def along(i):
        return box[i][1] if vertical else box[i][0]

    def across(i):
        return box[i][0] if vertical else box[i][1]

    # Depth offsets: each layer clears the tallest (or widest) node in the one before.
    offsets, run = {}, 0.0
    for depth in sorted(by_layer):
        offsets[depth] = run
        run += max(along(i) for i in by_layer[depth]) + LAYER_GAP

    pos = {}
    for depth, row in by_layer.items():
        span = sum(across(i) for i in row) + GAP * (len(row) - 1)
        cursor = -span / 2
        for i in row:
            a = offsets[depth]
            if direction in ("BT", "RL"):
                a = run - a - along(i)
            pos[i] = (cursor, a) if vertical else (a, cursor)
            cursor += across(i) + GAP
    return pos


def _layout_linear(items, edges, opts):
    """One row or column, in flow order when there are edges, else input order."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    if edges:
        layer = _layers(ids, edges)
        index = {i: n for n, i in enumerate(ids)}
        ids = sorted(ids, key=lambda i: (layer[i], index[i]))
    horizontal = opts.get("axis", "horizontal") == "horizontal"
    pos, cursor = {}, 0.0
    for i in ids:
        w, h = box[i]
        pos[i] = (cursor, 0.0) if horizontal else (0.0, cursor)
        cursor += (w if horizontal else h) + GAP
    return pos


def _layout_radial(items, edges, opts):
    """Rings around one centre, by graph distance."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    idset = set(ids)
    adjacent = {i: set() for i in ids}
    for a, b in edges:
        if a in idset and b in idset and a != b:
            adjacent[a].add(b)
            adjacent[b].add(a)

    centre = opts.get("center")
    if centre not in idset:
        # Most-connected node, ties broken by input order for determinism.
        index = {i: n for n, i in enumerate(ids)}
        centre = min(ids, key=lambda i: (-len(adjacent[i]), index[i]))

    rings, seen, frontier = {centre: 0}, {centre}, [centre]
    depth = 0
    while frontier:
        depth += 1
        nxt = []
        for node in frontier:
            for other in sorted(adjacent[node]):
                if other not in seen:
                    seen.add(other)
                    rings[other] = depth
                    nxt.append(other)
        frontier = nxt
    # Anything unreachable from the centre goes on one ring past the rest.
    for i in ids:
        rings.setdefault(i, depth + 1)

    by_ring = {}
    for i in ids:
        by_ring.setdefault(rings[i], []).append(i)

    pos = {centre: (0.0, 0.0)}
    radius = 0.0
    prev_extent = max(box[centre]) / 2
    for ring in sorted(k for k in by_ring if k > 0):
        members = by_ring[ring]
        extent = max(max(box[i]) for i in members) / 2
        # Grow the radius enough that the ring's own circumference fits its
        # members side by side, as well as clearing the ring inside it.
        needed = (sum(max(box[i]) for i in members) + GAP * len(members)) / (2 * math.pi)
        radius = max(radius + prev_extent + extent + GAP, needed)
        for n, i in enumerate(members):
            angle = 2 * math.pi * n / len(members) - math.pi / 2
            w, h = box[i]
            pos[i] = (radius * math.cos(angle) - w / 2, radius * math.sin(angle) - h / 2)
        prev_extent = extent
    return pos


def _layout_force(items, edges, opts):
    """Spring embedding, seeded deterministically - no RNG, so rebuilds are stable."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    n = len(ids)
    idset = set(ids)
    links = [(a, b) for a, b in edges if a in idset and b in idset and a != b]

    # Seed on a circle by input index rather than at random. A seeded RNG would
    # work too, but this needs no state and gives the same answer everywhere.
    scale = max(max(w, h) for w, h in box.values()) + GAP
    start_r = scale * max(1.0, n / (2 * math.pi))
    pt = {}
    for k, i in enumerate(ids):
        angle = 2 * math.pi * k / n
        pt[i] = [start_r * math.cos(angle), start_r * math.sin(angle)]

    iterations = int(opts.get("iterations", 100))
    ideal = scale
    temp = ideal
    cooling = temp / max(iterations, 1)
    for _ in range(iterations):
        disp = {i: [0.0, 0.0] for i in ids}
        for a, b in combinations(ids, 2):
            dx = pt[a][0] - pt[b][0]
            dy = pt[a][1] - pt[b][1]
            d2 = dx * dx + dy * dy
            if d2 < 1e-6:
                # Coincident points get a deterministic nudge apart.
                dx, dy, d2 = 1.0, 0.0, 1.0
            d = math.sqrt(d2)
            f = ideal * ideal / d
            disp[a][0] += dx / d * f
            disp[a][1] += dy / d * f
            disp[b][0] -= dx / d * f
            disp[b][1] -= dy / d * f
        for a, b in links:
            dx = pt[a][0] - pt[b][0]
            dy = pt[a][1] - pt[b][1]
            d = math.sqrt(dx * dx + dy * dy) or 1.0
            f = d * d / ideal
            disp[a][0] -= dx / d * f
            disp[a][1] -= dy / d * f
            disp[b][0] += dx / d * f
            disp[b][1] += dy / d * f
        for i in ids:
            dx, dy = disp[i]
            d = math.sqrt(dx * dx + dy * dy) or 1.0
            step = min(d, temp)
            pt[i][0] += dx / d * step
            pt[i][1] += dy / d * step
        temp = max(temp - cooling, ideal / 100)

    return {i: (pt[i][0] - box[i][0] / 2, pt[i][1] - box[i][1] / 2) for i in ids}


_ALGORITHMS = {
    "grid": _layout_grid,
    "dagre": _layout_dagre,
    "linear": _layout_linear,
    "radial": _layout_radial,
    "force": _layout_force,
}


def _separate(pos, items):
    """Push overlapping boxes apart until every pair clears GAP.

    grid, dagre and linear are non-overlapping by construction; radial and force
    are not, and a canvas with overlapping cards is unreadable. Iteration order
    is sorted so the result does not depend on dict ordering. Returns True when
    everything cleared - the caller reports failure rather than writing a canvas
    it knows is wrong.
    """
    box = _boxes(items)
    ids = sorted(pos)
    place = {i: [pos[i][0], pos[i][1]] for i in ids}
    for _ in range(400):
        moved = False
        for a, b in combinations(ids, 2):
            ax, ay = place[a]
            bx, by = place[b]
            aw, ah = box[a]
            bw, bh = box[b]
            ox = min(ax + aw, bx + bw) - max(ax, bx) + GAP
            oy = min(ay + ah, by + bh) - max(ay, by) + GAP
            if ox <= 0 or oy <= 0:
                continue
            moved = True
            # Push along whichever axis needs the least movement.
            if ox < oy:
                shift = ox / 2
                if ax <= bx:
                    place[a][0] -= shift
                    place[b][0] += shift
                else:
                    place[a][0] += shift
                    place[b][0] -= shift
            else:
                shift = oy / 2
                if ay <= by:
                    place[a][1] -= shift
                    place[b][1] += shift
                else:
                    place[a][1] += shift
                    place[b][1] -= shift
        if not moved:
            return {i: tuple(place[i]) for i in ids}, True
    return {i: tuple(place[i]) for i in ids}, False


def _run(algorithm, items, edges, opts):
    pos = _ALGORITHMS[algorithm](items, edges, opts)
    if algorithm in ("radial", "force") and len(items) > 1:
        return _separate(pos, items)
    return pos, True


def _shift(pos, dx, dy):
    return {i: (x + dx, y + dy) for i, (x, y) in pos.items()}


def _normalise(pos):
    """Move a placement so its top-left corner sits at the origin."""
    if not pos:
        return pos, 0.0, 0.0
    min_x = min(x for x, _ in pos.values())
    min_y = min(y for _, y in pos.values())
    return _shift(pos, -min_x, -min_y), min_x, min_y


def _extent(pos, items):
    box = _boxes(items)
    if not pos:
        return 0.0, 0.0
    right = max(pos[i][0] + box[i][0] for i in pos)
    bottom = max(pos[i][1] + box[i][1] for i in pos)
    return right, bottom


# ─────────────────────────────────────────── the driver


def arrange(nodes, edges, algorithm, opts=None):
    """Size and position every node in place. Returns a list of problems.

    Membership comes from each node's declared "group", never from where the
    node happens to sit. Geometry follows the declaration; the declaration is
    never inferred back from geometry.
    """
    opts = dict(opts or {})
    problems = []

    groups = [n for n in nodes if n.get("type") == "group"]
    content = [n for n in nodes if n.get("type") != "group"]

    for node in content:
        node["width"], node["height"] = size_for(node)

    group_ids = {g["id"] for g in groups}
    members = {g["id"]: [] for g in groups}
    loose = []
    for node in content:
        gid = node.get("group")
        if gid in group_ids:
            members[gid].append(node)
        else:
            loose.append(node)

    pairs = [(e.get("fromNode"), e.get("toNode")) for e in edges]

    # 1. Lay out each group's members among themselves, then size the group box.
    local = {}
    for group in groups:
        mine = members[group["id"]]
        if not mine:
            group["width"], group["height"] = size_for(group)
            continue
        ids = {m["id"] for m in mine}
        inner = [(a, b) for a, b in pairs if a in ids and b in ids]
        pos, ok = _run(algorithm, mine, inner, opts)
        if not ok:
            problems.append(
                f"could not separate the nodes in group '{group['id']}' with "
                f"'{algorithm}' - try grid, or split the group")
        pos, _, _ = _normalise(pos)
        local[group["id"]] = pos
        right, bottom = _extent(pos, mine)
        group["width"] = snap(right + GROUP_PAD * 2)
        group["height"] = snap(bottom + GROUP_PAD * 2 + GROUP_LABEL_H)

    # 2. Treat each group as one box and arrange those alongside the loose nodes,
    #    with every edge lifted to the level of the box that contains its ends.
    lift = {}
    for node in content:
        gid = node.get("group")
        lift[node["id"]] = gid if gid in group_ids else node["id"]
    supers = [{"id": g["id"], "width": g["width"], "height": g["height"]} for g in groups]
    supers += [{"id": n["id"], "width": n["width"], "height": n["height"]} for n in loose]

    seen, super_edges = set(), []
    for a, b in pairs:
        la, lb = lift.get(a, a), lift.get(b, b)
        if la == lb or (la, lb) in seen:
            continue
        seen.add((la, lb))
        super_edges.append((la, lb))

    top, ok = _run(algorithm, supers, super_edges, opts)
    if not ok:
        problems.append(
            f"could not separate the top-level boxes with '{algorithm}' - try grid")
    top, _, _ = _normalise(top)

    # 3. Commit: groups take their box position, members ride along inside it.
    for group in groups:
        gx, gy = top.get(group["id"], (0.0, 0.0))
        group["x"], group["y"] = snap(gx), snap(gy)
        inner = local.get(group["id"])
        if not inner:
            continue
        placed = _shift(inner, group["x"] + GROUP_PAD,
                        group["y"] + GROUP_PAD + GROUP_LABEL_H)
        for node in members[group["id"]]:
            x, y = placed[node["id"]]
            node["x"], node["y"] = snap(x), snap(y)

    for node in loose:
        x, y = top.get(node["id"], (0.0, 0.0))
        node["x"], node["y"] = snap(x), snap(y)

    # 4. Snapping can push a member a grid cell past its group's edge. Grow the
    #    group rather than move the member, so membership stays true by
    #    construction and post-check has nothing to find.
    for group in groups:
        mine = members[group["id"]]
        if not mine:
            continue
        right = max(n["x"] + n["width"] for n in mine) + GROUP_PAD
        bottom = max(n["y"] + n["height"] for n in mine) + GROUP_PAD
        group["width"] = snap(max(group["width"], right - group["x"] + GRID))
        group["height"] = snap(max(group["height"], bottom - group["y"] + GRID))

    return problems
