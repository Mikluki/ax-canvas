"""canvas_check.py - the rules a canvas has to satisfy.

Pure. Takes parsed data, returns problems. Never reads a file, never writes one,
never prints. `canvas build` runs these twice - once on what was authored, once
on what it produced - and writes nothing if either pass finds an error.

Errors mean the canvas is wrong and Obsidian will mangle or reject it. Warnings
mean it will open fine but read badly. The split matters: an error stops a build,
a warning is advice.
"""

import canvas_types
from canvas_geom import DIRECTIONS, GRID, NOTE_ROLES

VALID_TYPES = {"text", "file", "link", "group"}
VALID_COLORS = {"1", "2", "3", "4", "5", "6"}
VALID_SIDES = {"top", "bottom", "left", "right"}
VALID_ENDS = {"none", "arrow"}

# Obsidian renders every node on the canvas at once. Past roughly this many the
# canvas gets unwieldy to read and to pan, well before it gets slow. Advice, not
# a limit - a big canvas is a judgement call, not a malformed file.
BUSY_NODES = 100


def _positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


# The layout knobs live in the canvas rather than on the command line, so the
# file is where a wrong one has to be caught. Each is (is it valid, what to do).
KNOB_RULES = {
    "direction": (lambda v: v in DIRECTIONS, f"use one of {', '.join(DIRECTIONS)}"),
    "columns": (_positive_int, "use a whole number of columns above zero"),
    "axis": (lambda v: v in ("horizontal", "vertical"),
             'use "horizontal" or "vertical"'),
    "center": (lambda v: isinstance(v, str) and bool(v), "name a node id"),
    "iterations": (_positive_int, "use a whole number of iterations above zero"),
}


def check_source(data):
    """Rules for an authored canvas, before geometry. Returns (errors, warnings)."""
    errors, warnings = [], []

    if not isinstance(data, dict):
        return ["the canvas root must be a JSON object"], []
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    if not isinstance(nodes, list):
        return ["'nodes' must be an array"], []
    if not isinstance(edges, list):
        return ["'edges' must be an array"], []

    layout = data.get("layout")
    if layout is not None and not isinstance(layout, str):
        errors.append("'layout' must be a string")
    for knob, (valid, remedy) in KNOB_RULES.items():
        if knob in data and not valid(data[knob]):
            errors.append(f"'{knob}' is {data[knob]!r}; {remedy}")

    ids, group_ids = set(), set()
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"node {i} is not an object")
            continue
        nid = node.get("id")
        if not nid or not isinstance(nid, str):
            errors.append(f"node {i} has no usable 'id'")
        elif nid in ids:
            errors.append(f"duplicate node id '{nid}'")
        else:
            ids.add(nid)
        if node.get("type") == "group":
            group_ids.add(nid)

    centre = data.get("center")
    if isinstance(centre, str) and centre and centre not in ids:
        warnings.append(f"'center' names '{centre}', which is not a node on this "
                        f"canvas; radial will use the most-connected one instead")

    for node in nodes:
        if not isinstance(node, dict):
            continue
        nid = node.get("id", "?")
        kind = node.get("type")

        if not kind:
            errors.append(f"node '{nid}' has no 'type'")
            continue
        if kind not in VALID_TYPES:
            # Obsidian skips a node whose type it does not know, and a skipped
            # node is not written back - the node is deleted on the next save.
            errors.append(
                f"node '{nid}' has type '{kind}'; Obsidian only knows "
                f"{', '.join(sorted(VALID_TYPES))} and silently drops the rest")
            continue

        role = node.get("role")
        if role is not None:
            if role not in NOTE_ROLES:
                errors.append(f"node '{nid}' has role {role!r}; "
                              f"use one of {', '.join(NOTE_ROLES)}, or leave it out")
            elif kind == "group":
                errors.append(f"group '{nid}' declares a 'role'; a zone cannot be a note")
            elif role == canvas_types.KEY_ROLE and kind != "text":
                errors.append(f"node '{nid}' is a key, and a key is a text node: "
                              f"build writes its text from 'types'")
            elif node.get("group") is not None:
                errors.append(f"note '{nid}' declares 'group'; a note sits beside "
                              f"the diagram, outside every zone")

        # A key's text is build's to write, so there is nothing to ask of it here.
        if kind == "text" and role != canvas_types.KEY_ROLE:
            if "text" not in node:
                errors.append(f"text node '{nid}' has no 'text'")
            elif not str(node.get("text") or "").strip():
                warnings.append(f"text node '{nid}' is empty")
        elif kind == "file":
            if not node.get("file") and not node.get("src"):
                errors.append(f"file node '{nid}' has neither 'file' nor 'src'")
            path = str(node.get("file") or "")
            if path.startswith("/") or path.startswith("~"):
                errors.append(
                    f"file node '{nid}' has the absolute path '{path}'; "
                    f"Obsidian resolves file nodes relative to the vault")
        elif kind == "link":
            url = str(node.get("url") or "")
            if not url:
                errors.append(f"link node '{nid}' has no 'url'")
            elif not url.startswith(("http://", "https://")):
                warnings.append(f"link node '{nid}' url is not http(s): '{url}'")
        elif kind == "group":
            if not str(node.get("label") or "").strip():
                warnings.append(f"group '{nid}' has no label")

        member_of = node.get("group")
        if member_of is not None:
            if kind == "group":
                errors.append(
                    f"group '{nid}' declares 'group'; nested groups are not supported")
            elif member_of not in group_ids:
                known = ", ".join(sorted(group_ids)) or "none defined"
                errors.append(
                    f"node '{nid}' names group '{member_of}', which is not a "
                    f"group node (groups: {known})")

        errors.extend(_colour_problems(nid, node.get("color")))

    seen_edges = set()
    for i, edge in enumerate(edges):
        if not isinstance(edge, dict):
            errors.append(f"edge {i} is not an object")
            continue
        eid = edge.get("id")
        if not eid or not isinstance(eid, str):
            errors.append(f"edge {i} has no usable 'id'")
        elif eid in seen_edges:
            errors.append(f"duplicate edge id '{eid}'")
        else:
            seen_edges.add(eid)

        for field in ("fromNode", "toNode"):
            ref = edge.get(field)
            if not ref:
                errors.append(f"edge '{eid}' has no '{field}'")
            elif ref not in ids:
                # Obsidian only builds an edge when both ends exist, and only
                # writes back the edges it built - a dangling edge is deleted.
                errors.append(
                    f"edge '{eid}' points {field} at '{ref}', which is not a "
                    f"node; Obsidian deletes such edges on its next save")
        if edge.get("fromNode") and edge.get("fromNode") == edge.get("toNode"):
            errors.append(f"edge '{eid}' starts and ends on '{edge.get('fromNode')}'")

        for field in ("fromSide", "toSide"):
            value = edge.get(field)
            if value is not None and value not in VALID_SIDES:
                warnings.append(f"edge '{eid}' has {field}='{value}'")
        for field in ("fromEnd", "toEnd"):
            value = edge.get(field)
            if value is not None and value not in VALID_ENDS:
                warnings.append(f"edge '{eid}' has {field}='{value}'")
        errors.extend(_colour_problems(f"edge {eid}", edge.get("color")))

    type_errors, type_warnings = canvas_types.check(data)
    errors.extend(type_errors)
    warnings.extend(type_warnings)

    content = [n for n in nodes if isinstance(n, dict) and n.get("type") != "group"]
    if len(content) > BUSY_NODES:
        warnings.append(
            f"{len(content)} nodes is a lot to read on one canvas; consider "
            f"splitting it by subsystem and linking the parts")

    return errors, warnings


def check_built(data):
    """Rules for a canvas after geometry. Returns (errors, warnings)."""
    errors, warnings = [], []
    nodes = data.get("nodes", [])

    for node in nodes:
        nid = node.get("id", "?")
        for field in ("x", "y", "width", "height"):
            value = node.get(field)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                errors.append(f"node '{nid}' has no numeric '{field}'")
            elif value % GRID:
                errors.append(f"node '{nid}' {field}={value} is off the {GRID}px grid")
            elif field in ("width", "height") and value <= 0:
                errors.append(f"node '{nid}' has {field}={value}")

    if errors:
        return errors, warnings

    # Groups must come first in the array: array order is render order, and a
    # group written after a node paints over it.
    first_content = next((i for i, n in enumerate(nodes)
                          if n.get("type") != "group"), None)
    last_group = next((i for i in range(len(nodes) - 1, -1, -1)
                       if nodes[i].get("type") == "group"), None)
    if first_content is not None and last_group is not None and last_group > first_content:
        errors.append("group nodes must come before content nodes in 'nodes'")

    content = [n for n in nodes if n.get("type") != "group"]
    for i in range(len(content)):
        for j in range(i + 1, len(content)):
            a, b = content[i], content[j]
            if (a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"]
                    and a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"]):
                errors.append(f"nodes '{a['id']}' and '{b['id']}' overlap")

    groups = {n["id"]: n for n in nodes if n.get("type") == "group"}
    for node in content:
        gid = node.get("group")
        box = groups.get(gid)
        if not box:
            continue
        cx = node["x"] + node["width"] / 2
        cy = node["y"] + node["height"] / 2
        if not (box["x"] <= cx <= box["x"] + box["width"]
                and box["y"] <= cy <= box["y"] + box["height"]):
            errors.append(
                f"node '{node['id']}' declares group '{gid}' but sits outside it; "
                f"move it back, change its 'group', or rebuild without --keep-positions")

    return errors, warnings


def _colour_problems(owner, colour):
    if colour is None:
        return []
    if isinstance(colour, int) and not isinstance(colour, bool):
        return [f"{owner} has the integer color {colour}; canvas colors are "
                f'strings, so write "{colour}"']
    if not isinstance(colour, str):
        return [f"{owner} has a non-string color"]
    if colour.startswith("#") or colour in VALID_COLORS:
        return []
    return [f"{owner} has color '{colour}'; use \"1\"-\"6\" or a #hex value"]
