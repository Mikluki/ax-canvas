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
import re
from itertools import combinations

# Obsidian snaps to a 20px grid in the editor. Off-grid nodes visibly jump the
# first time a human drags them, so everything here lands on a multiple of 20.
GRID = 20

# Minimum clear space between two nodes. Three grid cells reads as deliberate
# separation rather than a near-miss at the zoom levels canvases are viewed at.
GAP = 60

# Space between layers of a flow. Wider than GAP because edges - and their
# labels - live in this channel and need room to be legible. An edge label is
# drawn horizontally, and a vertical flow lets it spread sideways between the
# columns, so this is room enough. That is the whole reason the flow is vertical.
LAYER_GAP = 120

# Padding inside a group box, the same on all four sides. The label needs none
# of it: Obsidian and `canvas open` both draw it above the box, outside.
GROUP_PAD = 40

# Text sizing. These are estimates for Obsidian's default theme at default zoom:
# roughly 7.5px per character and 24px per rendered line, plus card padding.
# They are good enough to keep cards from clipping, not exact. A card that needs
# different proportions carries an explicit width; its height still follows from
# the text, so the card cannot end up smaller than what it holds.
CHAR_W = 7.5
LINE_H = 24
TEXT_PAD = 40
MIN_TEXT_H = 120

# What a card's text costs beyond its running lines. Blocks - a heading, a
# paragraph, a list, a code block - are set apart by a gap, whether or not the
# source has a blank line between them. A heading is set larger. A list item
# carries a little space of its own, and so does the list. A fence marker draws
# nothing, but the code block it opens or closes has padding, and a code line is
# set smaller than prose.
#
# These figures are the ones `canvas open` draws with (scripts/viewer), measured
# there, because it cuts off what does not fit. Obsidian sets a little more air
# between blocks and scrolls a card that comes out short, so nothing is lost
# there. A height is rounded up to the grid, never down, and the pad below the
# text is smaller than the one above it by about what that rounding adds.
BLOCK_GAP = 12
HEADING_PX = {1: 25, 2: 23, 3: 22, 4: 20, 5: 19, 6: 17}
BODY_PX = 16
LINE_RATIO = 1.5
LIST_PAD = 5
LIST_INDENT = 16
CODE_LINE_H = 21
CODE_PAD = 3
TEXT_PAD_X = 32
TEXT_PAD_V = 22

# Card width is chosen, not authored, and it is chosen for one reason: at 300px
# a card is 35 characters across, about half a comfortable reading measure, so a
# wordy card becomes a tall column of broken lines. The ladder stops at 640
# because that is 80 characters, the far end of comfortable.
DEFAULT_TEXT_W = 300
CARD_WIDTHS = (300, 360, 420, 480, 560, 640)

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

# A vertical flow lets an edge label spread sideways across the gap between
# columns, so it costs nothing to make legible. A horizontal one has to fit each
# label into the channel between two layers, so there the channel is widened to
# the longest label that crosses it - see _layout_dagre.
DIRECTIONS = ("TB", "BT", "LR", "RL")

# A node with one of these roles annotates the diagram rather than taking part
# in it: a reference table, a legend. It is sized on its own, kept out of the
# flow, and set down in a column beside it. "key" is the legend canvas_types
# writes; here it is a note like any other.
NOTE_ROLES = ("note", "key")

# A markdown table is drawn as a grid, not as wrapped prose. A row is taller
# than a text line because a cell carries its own padding, and a card holding a
# table may grow past the reading ladder: a table that wraps is not a table.
TABLE_ROW_H = 38
TABLE_CELL_PAD = 24
MAX_TABLE_W = 960

# A line inside a code fence is set in a fixed-width face and does not wrap, so
# like a table row it asks for a width instead of taking the one it is given.
# Fixed-width characters are wider than the prose average CHAR_W stands for, and
# the block they sit in has padding of its own on either side.
CODE_CHAR_W = 8.5
CODE_PAD_X = 12


def snap(value):
    """Round to the 20px grid."""
    return int(round(value / GRID) * GRID)


def _up(value):
    """Round up to the 20px grid: for a size that must not come out short."""
    return int(math.ceil(value / GRID) * GRID)


def is_note(node):
    """Whether a node annotates the diagram instead of flowing through it."""
    return node.get("role") in NOTE_ROLES


# ─────────────────────────────────────────── tables

_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def blocks(text):
    """Split markdown into runs of prose and tables, in order.

    Returns [("text", [line, ...]) | ("table", header cells, [row cells, ...])].
    A table is a row, then a rule of dashes, then rows: the same test a markdown
    renderer applies, so a stray line with pipes in it stays prose.
    """
    out, prose = [], []
    lines = (text or "").split("\n")
    i = 0
    while i < len(lines):
        if (_TABLE_ROW.match(lines[i]) and i + 1 < len(lines)
                and "-" in lines[i + 1] and _TABLE_RULE.match(lines[i + 1])):
            if prose:
                out.append(("text", prose))
                prose = []
            header, rows = _cells(lines[i]), []
            i += 2
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(("table", header, rows))
            continue
        prose.append(lines[i])
        i += 1
    if prose:
        out.append(("text", prose))
    return out


def column_chars(header, rows):
    """The widest cell in each column, in characters."""
    count = max([len(header)] + [len(row) for row in rows])
    widths = [1] * count
    for row in [header] + rows:
        for n, cell in enumerate(row):
            widths[n] = max(widths[n], len(cell.replace("**", "").replace("`", "")))
    return widths


def table_width(header, rows):
    """The card width a table needs to sit on one line per row."""
    return sum(chars * CHAR_W + TABLE_CELL_PAD for chars in column_chars(header, rows)) + TEXT_PAD


# ─────────────────────────────────────────── sizing


def size_for(node, card_width=None):
    """(width, height) for a node, from its content.

    Nothing here reads a stored width or height. Build writes its own output
    back into the file, so a stored size is almost always the last build's
    derived value rather than something anyone decided; honouring it would mean
    editing a card's text never resized the card, and the text would quietly
    clip. That breaks the one workflow the whole design rests on, since editing
    and rebuilding is how anything changes here.

    The single exception is a file node, whose size came from measuring the
    image. That is a fact about something outside the canvas, and it is not
    recoverable from anything in it.
    """
    kind = node.get("type")

    if kind == "text":
        text = node.get("text") or ""
        fence = mermaid_block(text)
        if fence is not None:
            return _mermaid_size(text, fence)
        width = max(snap(card_width or DEFAULT_TEXT_W), natural_width(text))
        return width, snap(text_height(text, width))

    if kind == "file":
        w, h = node.get("width"), node.get("height")
        dw, dh = PDF_SIZE if str(node.get("file", "")).lower().endswith(".pdf") else FILE_SIZE
        return snap(w or dw), snap(h or dh)
    if kind == "link":
        return LINK_SIZE
    if kind == "group":
        return EMPTY_GROUP_SIZE
    return DEFAULT_TEXT_W, MIN_TEXT_H


# A mermaid card is found by its fence, wherever the fence sits. Requiring the
# text to *start* with it made the branch unreachable in practice: a card
# normally leads with a heading, and every such card was sized as prose.
MERMAID_FENCE = re.compile(r"^[ \t]*```mermaid[ \t]*$\n(.*?)^[ \t]*```[ \t]*$",
                           re.S | re.M)


def mermaid_block(text):
    """The body of the first mermaid fence in `text`, or None."""
    match = MERMAID_FENCE.search(text or "")
    return match.group(1) if match else None


def _mermaid_size(text, fence):
    """A box for the diagram, plus room for whatever prose surrounds it."""
    body = [line for line in fence.split("\n") if line.strip()]
    dw, dh = MERMAID_LARGE if len(body) >= MERMAID_DENSE_LINES else MERMAID_SIZE
    longest = max((len(line) for line in body), default=0)
    width = max(dw, snap(longest * CHAR_W + TEXT_PAD))
    prose = MERMAID_FENCE.sub("", text or "").strip()
    extra = wrapped_lines(prose, width) * LINE_H if prose else 0
    return snap(width), snap(dh + extra)


def fit_width(nodes):
    """The card width for this canvas: the narrowest that is not a column.

    A card taller than it is wide is a column of text rather than a card, and at
    the narrowest rung that column is 35 characters across. So walk the ladder
    until a typical card is at least as wide as it is tall, and stop there - a
    canvas of one-line cards never wraps at all and keeps the smallest rung.

    The median, not the maximum: one unusually long card should not widen every
    other one. Nothing about the canvas as a whole is consulted, because nothing
    about it changes how a card reads.

    A note is not a typical card - it is a reference table or a legend, long by
    design - so it gets no vote here and is fitted on its own in arrange().
    """
    cards = [node.get("text") or "" for node in nodes
             if node.get("type") == "text" and not is_note(node)
             and mermaid_block(node.get("text") or "") is None]
    return _fit(cards)


def _fit(cards):
    """The narrowest rung at which the median of these texts is not a column."""
    if not cards:
        return DEFAULT_TEXT_W
    for width in CARD_WIDTHS:
        heights = sorted(text_height(text, width) for text in cards)
        if heights[len(heights) // 2] <= width:
            return width
    return CARD_WIDTHS[-1]


_FENCE = re.compile(r"^[ \t]*```")


def wrapped_lines(text, width):
    """How many rendered lines a markdown string takes at this width."""
    per_line = max(int((width - TEXT_PAD) / CHAR_W), 12)
    return sum(max(1, -(-len(raw) // per_line)) for raw in (text or "").split("\n"))


_HEADING = re.compile(r"^(#{1,6})\s")
_BULLET = re.compile(r"^([-*+]|\d+[.)])\s")


def _folds(text, room, char_w):
    """How many lines `text` takes in `room` pixels, breaking between words.

    Words are packed greedily, as a browser packs them. Dividing the length by
    the line's capacity instead counts a line that ends a few characters short
    as full, and comes out one line over on about one paragraph in ten.
    """
    per_line = max(int(room / char_w), 8)
    lines, used = 1, 0
    for word in text.replace("**", "").replace("`", "").split():
        need = len(word) + (1 if used else 0)
        if used and used + need > per_line:
            lines += 1
            used = len(word)
        else:
            used += need
        while used > per_line:          # a word longer than the line is cut
            lines += 1
            used -= per_line
    return lines


def prose_height(lines, width):
    """Height of a run of markdown lines: each line costed for what it is."""
    room = width - TEXT_PAD_X
    height, fenced, before = 0.0, False, None
    for raw in lines:
        line = raw.strip()
        if _FENCE.match(raw):
            fenced = not fenced
            kind = "code" if fenced else "fence-end"
        elif fenced:
            kind = "code"
        elif not line:
            before = "blank" if before else None
            continue
        elif _HEADING.match(line):
            kind = "heading"
        elif _BULLET.match(line):
            kind = "bullet"
        else:
            kind = "text"

        # A new block starts after a blank line, at a heading, after one, where
        # a list or a code block begins, and after a code block ends.
        opens = (before == "blank" or kind == "heading" or before == "heading"
                 or (kind in ("bullet", "code") and before != kind)
                 or before == "fence-end")
        if before and opens:
            height += BLOCK_GAP
        if kind == "bullet" and before != "bullet":
            height += LIST_PAD

        if _FENCE.match(raw):
            height += CODE_PAD
        elif kind == "code":
            height += CODE_LINE_H
        elif kind == "heading":
            marks, body = line.split(None, 1) if " " in line else (line, "")
            px = HEADING_PX[len(marks)]
            # A heading is bold as well as large; bold runs about a tenth wider.
            folds = _folds(body, room, CHAR_W * px / BODY_PX * 1.1)
            height += folds * math.ceil(px * LINE_RATIO)
        elif kind == "bullet":
            body = _BULLET.sub("", line, count=1)
            height += _folds(body, room - LIST_INDENT, CHAR_W) * LINE_H + LIST_PAD
        else:
            height += _folds(line, room, CHAR_W) * LINE_H
        before = kind
    return height


def code_lines(text):
    """The lines that sit inside code fences."""
    out, inside = [], False
    for line in (text or "").split("\n"):
        if _FENCE.match(line):
            inside = not inside
        elif inside:
            out.append(line)
    return out


def natural_width(text):
    """The least width this text can be shown at, on the grid: its widest table
    or its longest fenced line, whichever asks for more.

    Zero for prose, which wraps to whatever it is given. Capped, because past
    MAX_TABLE_W a wide table is better wrapped than followed off the screen, and
    a fenced line that long is better cut than allowed to set the card's width.
    """
    widest = max((table_width(block[1], block[2])
                  for block in blocks(text) if block[0] == "table"), default=0)
    code = max((len(line.rstrip()) for line in code_lines(text)), default=0)
    if code:
        widest = max(widest, code * CODE_CHAR_W + 2 * CODE_PAD_X + TEXT_PAD)
    return int(math.ceil(min(widest, MAX_TABLE_W) / GRID) * GRID)


def text_height(text, width):
    """Height of a markdown card: its prose wrapped and its tables row by row,
    with a gap wherever one gives way to the other."""
    parts = []
    for block in blocks(text):
        if block[0] == "text":
            if any(line.strip() for line in block[1]):
                parts.append(prose_height(block[1], width))
        else:
            # A table wider than the card wraps inside its cells; count the
            # lines that costs rather than pretend the rows stay one line tall.
            folds = max(1, math.ceil(table_width(block[1], block[2]) / width))
            parts.append((1 + len(block[2])) * TABLE_ROW_H * folds)
    height = sum(parts) + BLOCK_GAP * max(len(parts) - 1, 0)
    return max(_up(height + TEXT_PAD_V), MIN_TEXT_H)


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
    """Longest-path layering over the DAG left once back edges are removed.

    Returns (layer, back). The cut set comes back with the layering because it
    is the other half of the same answer: which edges got a say in the order,
    and which were only drawn. Nothing can recover it afterwards from the
    positions alone.

    Relaxing until nothing changes is only meaningful on a DAG. A feedback loop
    is normal in an architecture diagram, and on a cycle the old bound - one
    pass per node - let depth run up with the number of passes rather than the
    number of nodes: five boxes in a loop came out as twenty-six layers. Cutting
    the back edges first makes depth mean what it says, and a cut edge is still
    drawn, it just does not get a say in what comes before what.
    """
    idset = set(ids)
    out = {i: [] for i in ids}
    for a, b in edges:
        if a in idset and b in idset and a != b:
            out[a].append(b)

    # Iterative DFS in input order, so the same graph always loses the same
    # edges. An edge into a node still on the stack closes a cycle.
    WHITE, GREY, BLACK = 0, 1, 2
    state = dict.fromkeys(ids, WHITE)
    back = set()
    for root in ids:
        if state[root] != WHITE:
            continue
        state[root] = GREY
        stack = [(root, iter(out[root]))]
        while stack:
            node, children = stack[-1]
            nxt = next(children, None)
            if nxt is None:
                state[node] = BLACK
                stack.pop()
            elif state[nxt] == GREY:
                back.add((node, nxt))
            elif state[nxt] == WHITE:
                state[nxt] = GREY
                stack.append((nxt, iter(out[nxt])))

    forward = [(a, b) for a, b in edges
               if a in idset and b in idset and a != b and (a, b) not in back]
    layer = dict.fromkeys(ids, 0)
    for _ in range(len(ids)):
        changed = False
        for a, b in forward:
            if layer[b] < layer[a] + 1:
                layer[b] = layer[a] + 1
                changed = True
        if not changed:
            break
    return layer, back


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

    layer, _ = _layers(ids, edges)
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

    # Depth offsets: each layer clears the tallest (or widest) node in the one
    # before, plus the channel its edges and their labels live in. In a
    # horizontal flow a label lies along the channel rather than across it, so
    # the channel has to be as wide as the longest label that crosses it.
    labels = {} if vertical else (opts.get("labels") or {})
    offsets, run = {}, 0.0
    depths = sorted(by_layer)
    for n, depth in enumerate(depths):
        offsets[depth] = run
        run += max(along(i) for i in by_layer[depth])
        if n + 1 < len(depths):
            crossing = [px for (a, b), px in labels.items()
                        if a in layer and b in layer
                        and {layer[a], layer[b]} == {depth, depths[n + 1]}]
            run += max([LAYER_GAP] + [px + GAP for px in crossing])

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
        layer, _ = _layers(ids, edges)
        index = {i: n for n, i in enumerate(ids)}
        ids = sorted(ids, key=lambda i: (layer[i], index[i]))
    horizontal = opts.get("axis", "horizontal") == "horizontal"
    pos, cursor = {}, 0.0
    for i in ids:
        w, h = box[i]
        pos[i] = (cursor, 0.0) if horizontal else (0.0, cursor)
        cursor += (w if horizontal else h) + GAP
    return pos


def _rings(ids, edges, centre=None):
    """Ring number per node, by graph distance from a centre. Returns (rings, centre)."""
    idset = set(ids)
    adjacent = {i: set() for i in ids}
    for a, b in edges:
        if a in idset and b in idset and a != b:
            adjacent[a].add(b)
            adjacent[b].add(a)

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
    # Anything unreachable from the centre goes one ring past the outermost real
    # one. `depth` has already run past the last populated ring by the time the
    # frontier empties, so it is the wrong number to count from.
    outer = max(rings.values(), default=0)
    for i in ids:
        rings.setdefault(i, outer + 1)
    return rings, centre


def _layout_radial(items, edges, opts):
    """Rings around one centre, by graph distance."""
    ids = _order(items)
    if not ids:
        return {}
    box = _boxes(items)
    rings, centre = _rings(ids, edges, opts.get("center"))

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


def structure(ids, edges, algorithm, opts=None):
    """What the layout decided about order, for reporting. Returns (rank, cut, tag).

    The build already works this out and then throws it away, which leaves the
    map describing a canvas by its pixels - the one thing an author does not
    control - and silent about the thing they do: what ends up before what. So
    it is computed the same way here and printed instead.

    grid and force have no order to report, and neither does any layout on a
    canvas with no edges, so those return nothing rather than a column of
    zeroes pretending to mean something.
    """
    opts = dict(opts or {})
    pairs = [(a, b) for a, b in edges]
    if not pairs:
        return {}, set(), None
    if algorithm in ("dagre", "linear"):
        rank, cut = _layers(ids, pairs)
        return rank, cut, "d"
    if algorithm == "radial":
        rings, _ = _rings(ids, pairs, opts.get("center"))
        return rings, set(), "r"
    return {}, set(), None


def arrange(nodes, edges, algorithm, opts=None):
    """Size and position every node in place. Returns a list of problems.

    Membership comes from each node's declared "group", never from where the
    node happens to sit. Geometry follows the declaration; the declaration is
    never inferred back from geometry.

    Card width is chosen here rather than authored, and it is settled before
    anything is placed: how a card reads is a property of its text, not of where
    the layout ends up putting it.
    """
    opts = dict(opts or {})
    problems = []
    card_width = fit_width(nodes)

    groups = [n for n in nodes if n.get("type") == "group"]
    notes = [n for n in nodes if n.get("type") != "group" and is_note(n)]
    content = [n for n in nodes if n.get("type") != "group" and not is_note(n)]

    for node in content:
        node["width"], node["height"] = size_for(node, card_width)
    for node in notes:
        own = _fit([node.get("text") or ""]) if node.get("type") == "text" else None
        node["width"], node["height"] = size_for(node, own)

    group_ids = {g["id"] for g in groups}
    members = {g["id"]: [] for g in groups}
    loose = []
    for node in content:
        gid = node.get("group")
        if gid in group_ids:
            members[gid].append(node)
        else:
            loose.append(node)

    # An edge that touches a note is drawn, but a note is not in the flow, so
    # the edge gets no say in it.
    flowing = {n["id"] for n in content}
    wired = [e for e in edges if isinstance(e, dict)
             and e.get("fromNode") in flowing and e.get("toNode") in flowing]
    pairs = [(e.get("fromNode"), e.get("toNode")) for e in wired]

    # Which edges close a loop is decided once, on the cards in the order they
    # were written - the call the map and the loop routing make too. Stage 2
    # below sees zones as boxes, listed before the loose cards; left to find
    # the loop again in that order it can break it at a different edge, and the
    # card the map calls d0 ends up last.
    _, cut, _ = structure([n["id"] for n in content], pairs, algorithm, opts)
    pairs = [p for p in pairs if p not in cut]
    label_px = {(e.get("fromNode"), e.get("toNode")): len(str(e["label"])) * CHAR_W + GRID
                for e in wired if e.get("label")}

    # 1. Lay out each group's members among themselves, then size the group box.
    local = {}
    for group in groups:
        mine = members[group["id"]]
        if not mine:
            group["width"], group["height"] = size_for(group)
            continue
        ids = {m["id"] for m in mine}
        inner = [(a, b) for a, b in pairs if a in ids and b in ids]
        pos, ok = _run(algorithm, mine, inner, {**opts, "labels": label_px})
        if not ok:
            problems.append(
                f"could not separate the nodes in group '{group['id']}' with "
                f"'{algorithm}' - try grid, or split the group")
        pos, _, _ = _normalise(pos)
        local[group["id"]] = pos
        right, bottom = _extent(pos, mine)
        group["width"] = snap(right + GROUP_PAD * 2)
        group["height"] = snap(bottom + GROUP_PAD * 2)

    # 2. Treat each group as one box and arrange those alongside the loose nodes,
    #    with every edge lifted to the level of the box that contains its ends.
    lift = {}
    for node in content:
        gid = node.get("group")
        lift[node["id"]] = gid if gid in group_ids else node["id"]
    supers = [{"id": g["id"], "width": g["width"], "height": g["height"]} for g in groups]
    supers += [{"id": n["id"], "width": n["width"], "height": n["height"]} for n in loose]

    seen, super_edges, super_px = set(), [], {}
    for a, b in pairs:
        la, lb = lift.get(a, a), lift.get(b, b)
        if la == lb:
            continue
        super_px[(la, lb)] = max(super_px.get((la, lb), 0), label_px.get((a, b), 0))
        if (la, lb) in seen:
            continue
        seen.add((la, lb))
        super_edges.append((la, lb))

    top, ok = _run(algorithm, supers, super_edges, {**opts, "labels": super_px})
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
        placed = _shift(inner, group["x"] + GROUP_PAD, group["y"] + GROUP_PAD)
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
        group["width"] = max(group["width"], _up(right - group["x"]))
        group["height"] = max(group["height"], _up(bottom - group["y"]))

    # 5. Notes go in a column beside the diagram, in the order they were written.
    #    Beside rather than below: a flow grows downwards as it is extended, and
    #    a reference card should not move every time a step is added.
    placed = groups + content
    x = snap(max(n["x"] + n["width"] for n in placed) + LAYER_GAP) if placed else 0
    y = min((n["y"] for n in placed), default=0)
    for note in notes:
        note["x"], note["y"] = x, snap(y)
        y += note["height"] + GAP

    return problems
