"""canvas_types.py - what travels along an edge, declared by the canvas itself.

Pure, like canvas_check: parsed data in, problems or derived fields out. Never
reads a file, never writes one, never prints.

Nothing here knows a domain. A canvas declares its own vocabulary at the top
level, and the tool only holds it to what it declared:

    "carriers": {"light": "2", "digital": {"color": "5", "doc": "bits in logic"}},
    "dims":     {"n": "one per node"},
    "types":    {"bit":   {"carrier": "digital", "doc": "0 or 1"},
                 "level": {"carrier": "light",   "doc": "a non-negative real"}}

An edge then says what it carries, and a node may say what it is made of:

    {"fromNode": "ctl", "toNode": "mod", "data": "mask", "type": "bit[n]", "when": "per slot"}
    {"id": "mod", "type": "text", "carrier": "light", "text": "## Modulators"}

From that, build writes the edge's `label` and `color` and the node's `color`.
They are derived, like geometry: the declaration is the one place a colour is
decided, so a colour can never disagree with the type it stands for, and every
viewer shows the result because `label` and `color` are plain JSON Canvas.

A type expression is a declared name with an optional shape, `bit[n]` or
`level[2 x n]`. The shape is carried and displayed, and its symbols must be
declared in `dims`; nothing is computed from it.

A text node with "role": "key" is the legend: build writes its text from the
declarations, so the explanation of a type has one home and is on the canvas.
"""

import re

KEY_ROLE = "key"

PRESET_COLOURS = {"1": "red", "2": "orange", "3": "yellow",
                  "4": "green", "5": "blue", "6": "purple"}

# name, then an optional [shape]. The name may hold anything but brackets, so a
# canvas about HTTP can call a type "Order event" without asking permission.
TYPE_EXPR = re.compile(r"^\s*([^\[\]]+?)\s*(?:\[([^\[\]]*)\])?\s*$")


def parse(expr):
    """(name, shape tokens) for a type expression, or None when it is not one."""
    if not isinstance(expr, str):
        return None
    match = TYPE_EXPR.match(expr)
    if not match:
        return None
    shape = match.group(2)
    tokens = [] if shape is None else [
        t for t in re.split(r"[\s,×*]+", shape) if t and t != "x"]
    return match.group(1), tokens


def _valid_colour(colour):
    return isinstance(colour, str) and (colour.startswith("#") or colour in PRESET_COLOURS)


def _entries(table):
    """A declaration table with every value opened out into a dict.

    The short form is the common one - a carrier is usually just its colour and
    a type just its sentence - so both are accepted and read the same way.
    """
    return table if isinstance(table, dict) else {}


def carriers(data):
    """{name: {"color", "doc"}} with the short form (a bare colour) opened out."""
    out = {}
    for name, value in _entries(data.get("carriers")).items():
        if isinstance(value, dict):
            out[name] = {"color": value.get("color"), "doc": value.get("doc")}
        else:
            out[name] = {"color": value, "doc": None}
    return out


def types(data):
    """{name: {"carrier", "color", "doc"}} with the short form (a bare doc) opened out."""
    out = {}
    for name, value in _entries(data.get("types")).items():
        if isinstance(value, dict):
            out[name] = {"carrier": value.get("carrier"), "color": value.get("color"),
                         "doc": value.get("doc")}
        else:
            out[name] = {"carrier": None, "color": None, "doc": value}
    return out


def colour_of_type(data, name):
    """The colour a type is drawn in: its own, else its carrier's, else none."""
    entry = types(data).get(name)
    if not entry:
        return None
    if entry["color"]:
        return entry["color"]
    return (carriers(data).get(entry["carrier"]) or {}).get("color")


def label_for(edge):
    """`data : type, when` - the one spelling of a typed edge's label."""
    label = str(edge["type"]).strip()
    if edge.get("data"):
        label = f'{str(edge["data"]).strip()} : {label}'
    if edge.get("when"):
        label += f', {str(edge["when"]).strip()}'
    return label


def _known(names):
    return ", ".join(names) or "none declared"


def check(data):
    """Hold the canvas to the vocabulary it declared. Returns (errors, warnings)."""
    errors, warnings = [], []

    for key in ("carriers", "dims", "types"):
        if key in data and not isinstance(data[key], dict):
            errors.append(f"'{key}' must be an object of name: declaration")
    if errors:
        return errors, warnings

    known_carriers = carriers(data)
    for name, entry in known_carriers.items():
        if not _valid_colour(entry["color"]):
            errors.append(f"carrier '{name}' has color {entry['color']!r}; "
                          f'use "1"-"6" or a #hex value')
        if entry["doc"] is not None and not isinstance(entry["doc"], str):
            errors.append(f"carrier '{name}' has a 'doc' that is not a string")

    dims = _entries(data.get("dims"))
    for name, doc in dims.items():
        if not isinstance(doc, str):
            errors.append(f"dim '{name}' must be a sentence saying what it counts")

    known_types = types(data)
    for name, entry in known_types.items():
        if (parse(name) or ("",))[0] != name:
            errors.append(f"type '{name}' cannot be named with brackets; "
                          f"a shape goes on the edge, as in '{name.split('[')[0]}[n]'")
        if entry["carrier"] is not None and entry["carrier"] not in known_carriers:
            errors.append(f"type '{name}' names carrier '{entry['carrier']}', which is "
                          f"not declared (carriers: {_known(known_carriers)})")
        if entry["color"] is not None and not _valid_colour(entry["color"]):
            errors.append(f"type '{name}' has color {entry['color']!r}; "
                          f'use "1"-"6" or a #hex value')
        if entry["doc"] is not None and not isinstance(entry["doc"], str):
            errors.append(f"type '{name}' has a 'doc' that is not a string")

    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        nid = node.get("id", "?")
        carrier = node.get("carrier")
        if carrier is not None and carrier not in known_carriers:
            errors.append(f"node '{nid}' names carrier '{carrier}', which is not "
                          f"declared (carriers: {_known(known_carriers)})")
        if node.get("role") == KEY_ROLE and not known_types:
            warnings.append(f"node '{nid}' is a key, but the canvas declares no 'types'")

    for edge in data.get("edges", []):
        if not isinstance(edge, dict):
            continue
        eid = edge.get("id", "?")
        if "type" not in edge:
            for field in ("data", "when"):
                if field in edge:
                    warnings.append(f"edge '{eid}' has '{field}' but no 'type', "
                                    f"so nothing is derived from it")
            continue
        for field in ("data", "when"):
            if field in edge and not isinstance(edge[field], str):
                errors.append(f"edge '{eid}' has a '{field}' that is not a string")
        parsed = parse(edge["type"])
        if parsed is None:
            errors.append(f"edge '{eid}' has type {edge['type']!r}; write a declared "
                          f"name with an optional shape, as in 'bit[n]'")
            continue
        name, shape = parsed
        if name not in known_types:
            errors.append(f"edge '{eid}' has type '{edge['type']}', but '{name}' is not "
                          f"declared in 'types' (types: {_known(known_types)})")
        for token in shape:
            if not token.isdigit() and token not in dims:
                errors.append(f"edge '{eid}' has type '{edge['type']}', but '{token}' is "
                              f"not declared in 'dims' (dims: {_known(dims)})")

    return errors, warnings


def key_text(data):
    """The legend, written from the declarations: carriers, their types, the dims."""
    known_carriers, known_types = carriers(data), types(data)
    dims = _entries(data.get("dims"))

    def line(name, doc):
        return f"- **{name}** - {doc}" if doc else f"- **{name}**"

    out = ["## Types"]
    grouped = {name: [] for name in known_carriers}
    loose = []
    for name, entry in known_types.items():
        grouped.get(entry["carrier"], loose).append((name, entry))

    for carrier, members in grouped.items():
        entry = known_carriers[carrier]
        colour = PRESET_COLOURS.get(str(entry["color"]), str(entry["color"]))
        head = f"### {carrier} ({colour})"
        if entry["doc"]:
            head += f" - {entry['doc']}"
        out += ["", head]
        out += [line(name, e["doc"]) for name, e in members]
    if loose:
        out += ([""] + (["### no carrier"] if known_carriers else [])
                + [line(name, e["doc"]) for name, e in loose])
    if dims:
        out += ["", "### Shapes"] + [line(f"[{name}]", doc) for name, doc in dims.items()]
    return "\n".join(out)


def apply(data):
    """Write everything the declarations decide, in place.

    A typed edge's label and colour, a node's colour from its carrier, and the
    text of the key. Run on a canvas that passed check(), so every name resolves.
    """
    known_carriers = carriers(data)
    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if node.get("carrier") in known_carriers:
            node["color"] = known_carriers[node["carrier"]]["color"]
        if node.get("role") == KEY_ROLE:
            node["text"] = key_text(data)

    for edge in data.get("edges", []):
        if not isinstance(edge, dict) or "type" not in edge:
            continue
        edge["label"] = label_for(edge)
        colour = colour_of_type(data, (parse(edge["type"]) or ("",))[0])
        if colour:
            edge["color"] = colour
        else:
            edge.pop("color", None)


def usage(data):
    """How many edges carry each declared type, for the map."""
    count = dict.fromkeys(types(data), 0)
    for edge in data.get("edges", []):
        parsed = parse(edge.get("type")) if isinstance(edge, dict) else None
        if parsed and parsed[0] in count:
            count[parsed[0]] += 1
    return count
