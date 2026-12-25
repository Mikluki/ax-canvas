#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow"]
# ///
"""test_canvas.py - the suite for ax-canvas.

Repo infrastructure, not part of the tool: it lives in dev/, so scripts/ is exactly
what ships. Run from a checkout:

    uv run --script dev/test_canvas.py

Every test drives the real scripts the way the skill does, through canvas.py, so a
pass means the installed tool works and not merely that the modules import.
"""

import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
CANVAS = SCRIPTS / "canvas.py"

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"
results = {"pass": 0, "fail": 0}


def check(name, condition, detail=""):
    if condition:
        results["pass"] += 1
        print(f"  [{PASS}] {name}")
    else:
        results["fail"] += 1
        print(f"  [{FAIL}] {name}" + (f"\n         {detail}" if detail else ""))


def run(*args, stdin=None):
    proc = subprocess.run(["uv", "run", "--script", str(CANVAS), *map(str, args)],
                          input=stdin, capture_output=True, text=True, timeout=180)
    return proc.returncode, proc.stdout, proc.stderr


def write(path, data):
    path.write_text(json.dumps(data, indent=2))
    return path


def content(data):
    return [n for n in data["nodes"] if n["type"] != "group"]


def overlapping(data):
    items = content(data)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if (a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"]
                    and a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"]):
                return (a["id"], b["id"])
    return None


def sample(layout, zones=True):
    nodes = []
    if zones:
        nodes += [{"id": "z1", "type": "group", "label": "One"},
                  {"id": "z2", "type": "group", "label": "Two"}]
    for i, name in enumerate("abcdef"):
        node = {"id": name, "type": "text", "text": f"## {name.upper()}\n\nDoes a thing."}
        if zones:
            node["group"] = "z1" if i < 3 else "z2"
        nodes.append(node)
    edges = [{"fromNode": x, "toNode": y} for x, y in
             (("a", "b"), ("b", "c"), ("a", "d"), ("d", "e"), ("e", "f"), ("c", "f"))]
    return {"layout": layout, "nodes": nodes, "edges": edges}


def test_flow(tmp):
    section("FLOW")
    path = write(tmp / "flow.canvas", sample("dagre", zones=False))
    run("build", path)
    code, out, _ = run("print", path)
    body = [l for l in out.split("\n") if l.startswith("  d")]
    check("every node carries its depth", len(body) == 6, out.strip()[:200])
    check("the flow is ordered by depth",
          [l.split()[0] for l in body] == sorted(l.split()[0] for l in body),
          " ".join(l.split()[0] for l in body))
    rows = out.split("\n")
    first = next(n for n, l in enumerate(rows) if l.startswith("  d0  a "))
    check("a node's edges are nested under it",
          rows[first + 1].startswith("        -> ") and rows[first + 2].startswith("        -> "),
          "\n".join(rows[first:first + 3]))
    check("depth follows the edges", "  d2  c " in out and "  d3  f " in out, out.strip()[:200])

    # A feedback loop: the cut edge is still drawn, and the map says which one.
    data = sample("dagre", zones=False)
    data["edges"].append({"fromNode": "f", "toNode": "a", "label": "retry"})
    path = write(tmp / "cycle.canvas", data)
    code, out, _ = run("build", path)
    check("a cycle builds", code == 0, out.strip()[:120])
    check("the cut edge is marked", "-> a  \"retry\"  cut" in out, out.strip()[:300])
    check("the cut marker is explained", "closes a loop" in out, out.strip()[:120])

    # A node nothing points at, which no other output would mention.
    data = sample("dagre", zones=False)
    data["nodes"].append({"id": "lonely", "type": "text", "text": "## Lonely"})
    path = write(tmp / "stray.canvas", data)
    code, out, _ = run("build", path)
    check("an unconnected node is marked", "lonely" in out and "orphan" in out,
          out.strip()[:300])
    check("connected nodes are not", out.count("orphan") == 1, out.strip()[:300])

    # grid has no layering to report, so it must not invent one.
    path = write(tmp / "grid.canvas", sample("grid", zones=False))
    run("build", path)
    code, out, _ = run("print", path)
    check("grid reports no depth", "depth" not in out and "NODES" not in out.split("\n")[0],
          out.strip()[:200])
    check("grid still lists the edges", "-> " in out, out.strip()[:200])

    # radial reports rings instead.
    path = write(tmp / "radial.canvas", sample("radial", zones=False))
    run("build", path, "--center", "a")
    code, out, _ = run("print", path)
    check("radial reports rings", "  r0  a " in out, out.strip()[:200])


def section(title):
    print(f"\n=== {title} ===")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="canvas-tests-"))
    try:
        test_layouts(tmp)
        test_idempotence(tmp)
        test_resizing(tmp)
        test_semantics(tmp)
        test_flow(tmp)
        test_errors(tmp)
        test_media(tmp)
        test_flags(tmp)
        test_knobs(tmp)
        test_set_text(tmp)
        test_shape(tmp)
        test_cycles(tmp)
        test_horizontal(tmp)
        test_types(tmp)
        test_notes(tmp)
        test_tables(tmp)
        test_open(tmp)
        test_examples(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = results["pass"] + results["fail"]
    print("\n" + "=" * 60)
    print(f"Results: {results['pass']} passed, {results['fail']} failed")
    print(f"Score: {round(results['pass'] / max(total, 1) * 100)}% ({results['pass']}/{total})")
    return 1 if results["fail"] else 0


def test_layouts(tmp):
    section("LAYOUTS")
    for layout in ("dagre", "grid", "radial", "linear", "force"):
        for zones in (True, False):
            label = f"{layout}{' with zones' if zones else ''}"
            path = write(tmp / f"{layout}-{zones}.canvas", sample(layout, zones))
            code, out, err = run("build", path)
            if code != 0:
                check(label, False, err.strip())
                continue
            data = json.loads(path.read_text())
            bad = overlapping(data)
            off = [n["id"] for n in data["nodes"]
                   if any(n[f] % 20 for f in ("x", "y", "width", "height"))]
            check(f"{label}: builds", True)
            check(f"{label}: no overlaps", bad is None, f"{bad} overlap")
            check(f"{label}: on the 20px grid", not off, f"off-grid: {off}")


def test_idempotence(tmp):
    section("IDEMPOTENCE AND DETERMINISM")
    for layout in ("dagre", "grid", "radial", "linear", "force"):
        path = write(tmp / f"idem-{layout}.canvas", sample(layout))
        run("build", path)
        once = path.read_text()
        run("build", path)
        check(f"{layout}: rebuild is byte-identical", once == path.read_text())

    a = write(tmp / "det-a.canvas", sample("force"))
    b = write(tmp / "det-b.canvas", sample("force"))
    run("build", a)
    run("build", b)
    check("force is deterministic across files",
          json.loads(a.read_text())["nodes"] == json.loads(b.read_text())["nodes"])

    path = write(tmp / "noid.canvas", {"nodes": [
        {"type": "text", "text": "## Order Service\n\nHolds the cart."},
        {"type": "text", "text": "## Billing"}], "edges": []})
    run("build", path)
    ids = [n["id"] for n in json.loads(path.read_text())["nodes"]]
    check("minted ids are readable, not timestamps", ids == ["order-service-holds-the-cart", "billing"],
          f"got {ids}")


def test_resizing(tmp):
    section("EDITING TEXT RESIZES THE CARD")
    # Build writes its output back into the same file, so a stored height is the
    # last build's derived value. Honouring it would mean an edited card clipped
    # its own text - the failure this pins down.
    short = "## Auth\n\nIssues JWTs."
    long = ("## Auth\n\nIssues and verifies JWTs. Owns the session model, the "
            "refresh-token rotation policy, and the device-trust list. Talks to "
            "Redis for revocation on every request, and to Postgres for the "
            "durable user record.")

    path = write(tmp / "resize.canvas", {"nodes": [
        {"id": "auth", "type": "text", "text": short}], "edges": []})
    run("build", path)
    first = json.loads(path.read_text())["nodes"][0]["height"]

    data = json.loads(path.read_text())
    data["nodes"][0]["text"] = long
    write(path, data)
    run("build", path)
    grown = json.loads(path.read_text())["nodes"][0]
    check("a longer text grows the card", grown["height"] > first,
          f"{first} -> {grown['height']}")
    check("the card is tall enough for its text",
          grown["height"] >= 24 * (len(long) // 34), f'height {grown["height"]}')

    data = json.loads(path.read_text())
    data["nodes"][0]["text"] = short
    write(path, data)
    run("build", path)
    check("a shorter text shrinks it back",
          json.loads(path.read_text())["nodes"][0]["height"] == first)

    # Width is the engine's, not the author's. Build writes its own width back
    # into the file, so honouring a stored one means honouring the last build's
    # output - and it costs the engine its only lever on the shape of a canvas.
    data = json.loads(path.read_text())
    data["nodes"][0]["width"] = 600
    data["nodes"][0]["text"] = long
    write(path, data)
    run("build", path)
    wide = json.loads(path.read_text())["nodes"][0]
    check("a stored width is re-derived, not honoured", wide["width"] == 300,
          f'{wide["width"]}')
    check("the re-derived card still fits its text",
          wide["height"] == grown["height"],
          f'{wide["height"]} vs {grown["height"]}')

    # An image's height came from measuring the file, so it is not re-derived.
    from PIL import Image
    img = tmp / "wide.png"
    Image.new("RGB", (1200, 400), (10, 10, 10)).save(img)
    path = write(tmp / "img.canvas", {"nodes": [
        {"id": "i", "type": "file", "src": str(img)}], "edges": []})
    run("build", path)
    measured = json.loads(path.read_text())["nodes"][0]
    run("build", path)
    again = json.loads(path.read_text())["nodes"][0]
    check("a measured image keeps its size across rebuilds",
          (measured["width"], measured["height"]) == (again["width"], again["height"]),
          f'{measured["width"]}x{measured["height"]} -> {again["width"]}x{again["height"]}')

    # A mermaid card is found by its fence wherever the fence sits. Requiring
    # the text to *start* with it made the branch unreachable in practice: a card
    # leads with a heading, and every such card was sized as prose in a column.
    fence = "```mermaid\nflowchart LR\n  A[One] --> B[Two]\n  B --> C[Three]\n```"
    path = write(tmp / "mer.canvas", {"nodes": [
        {"id": "bare", "type": "text", "text": fence},
        {"id": "titled", "type": "text", "text": f"## The loop\n\n{fence}"}],
        "edges": []})
    run("build", path)
    box = {n["id"]: n for n in json.loads(path.read_text())["nodes"]}
    check("a bare mermaid card gets a diagram box", box["bare"]["width"] >= 500,
          f'{box["bare"]["width"]}')
    check("a heading above the fence does not turn it back into prose",
          box["titled"]["width"] == box["bare"]["width"],
          f'{box["titled"]["width"]} vs {box["bare"]["width"]}')
    check("prose around the fence adds height",
          box["titled"]["height"] > box["bare"]["height"],
          f'{box["titled"]["height"]} vs {box["bare"]["height"]}')


def test_semantics(tmp):
    section("SEMANTICS SURVIVE THE BUILD")
    path = write(tmp / "sem.canvas", sample("dagre"))
    run("build", path)
    data = json.loads(path.read_text())

    check("top-level 'layout' preserved", data.get("layout") == "dagre")
    check("'group' preserved on every member",
          all("group" in n for n in content(data)))
    check("groups come first in the array",
          [n["type"] for n in data["nodes"]][:2] == ["group", "group"])

    groups = {g["id"]: g for g in data["nodes"] if g["type"] == "group"}
    outside = []
    for node in content(data):
        box = groups[node["group"]]
        cx, cy = node["x"] + node["width"] / 2, node["y"] + node["height"] / 2
        if not (box["x"] <= cx <= box["x"] + box["width"]
                and box["y"] <= cy <= box["y"] + box["height"]):
            outside.append(node["id"])
    check("every member sits inside its declared group", not outside, f"outside: {outside}")

    boxes = list(groups.values())
    clash = [(a["id"], b["id"]) for i, a in enumerate(boxes) for b in boxes[i + 1:]
             if a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"]
             and a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"]]
    check("group boxes do not overlap each other", not clash, f"{clash}")

    # An unknown key the author added must survive, the way Obsidian preserves it.
    path = write(tmp / "extra.canvas", {"nodes": [
        {"id": "a", "type": "text", "text": "## A", "owner": "platform-team"}], "edges": []})
    run("build", path)
    check("unrecognised keys are preserved",
          json.loads(path.read_text())["nodes"][0].get("owner") == "platform-team")


def test_errors(tmp):
    section("ERRORS REFUSE THE WRITE")
    cases = {
        "dangling edge": ({"nodes": [{"id": "a", "type": "text", "text": "A"}],
                           "edges": [{"id": "e", "fromNode": "a", "toNode": "ghost"}]},
                          "not a node"),
        "group typo": ({"nodes": [{"id": "g", "type": "group", "label": "G"},
                                  {"id": "a", "type": "text", "text": "A", "group": "core"}],
                        "edges": []}, "not a group node"),
        "unknown type": ({"nodes": [{"id": "a", "type": "sticky", "text": "A"}],
                          "edges": []}, "silently drops"),
        "duplicate id": ({"nodes": [{"id": "a", "type": "text", "text": "A"},
                                    {"id": "a", "type": "text", "text": "B"}],
                          "edges": []}, "duplicate node id"),
        "nested group": ({"nodes": [{"id": "g", "type": "group", "label": "G"},
                                    {"id": "h", "type": "group", "label": "H", "group": "g"}],
                          "edges": []}, "nested groups"),
        "self edge": ({"nodes": [{"id": "a", "type": "text", "text": "A"}],
                       "edges": [{"id": "e", "fromNode": "a", "toNode": "a"}]},
                      "starts and ends"),
        "absolute file path": ({"nodes": [{"id": "a", "type": "file", "file": "/etc/passwd"}],
                                "edges": []}, "absolute path"),
        "missing src": ({"nodes": [{"id": "a", "type": "file", "src": "nope.png"}],
                         "edges": []}, "not a file"),
        "bad layout": ({"layout": "spiral", "nodes": [{"id": "a", "type": "text", "text": "A"}],
                        "edges": []}, "unknown layout"),
    }
    for name, (data, expect) in cases.items():
        path = write(tmp / "err.canvas", data)
        before = path.read_text()
        code, out, err = run("build", path)
        check(f"{name}: rejected", code != 0, f"exit {code}")
        check(f"{name}: says why", expect in err, err.strip()[:120])
        check(f"{name}: file untouched", path.read_text() == before)

    path = tmp / "broken.canvas"
    path.write_text('{"nodes":[{"id":"a",}]}')
    code, out, err = run("build", path)
    check("malformed JSON: rejected with a line number", code != 0 and "line 1" in err, err.strip())

    code, out, err = run("build", tmp / "nope.canvas")
    check("missing file: rejected", code != 0 and "no such canvas" in err, err.strip())


def test_media(tmp):
    section("MEDIA")
    from PIL import Image
    a, b = tmp / "one", tmp / "two"
    a.mkdir(); b.mkdir()
    # Same name, same byte count, different pixels - the case a size-based
    # dedupe silently collapses into one image.
    Image.new("RGB", (1200, 400), (200, 30, 30)).save(a / "logo.png")
    Image.new("RGB", (1200, 400), (30, 30, 200)).save(b / "logo.png")
    check("fixture: identical size, different content",
          (a / "logo.png").stat().st_size == (b / "logo.png").stat().st_size
          and (a / "logo.png").read_bytes() != (b / "logo.png").read_bytes())

    path = write(tmp / "media.canvas", {"layout": "grid", "nodes": [
        {"id": "a", "type": "file", "src": str(a / "logo.png")},
        {"id": "b", "type": "file", "src": str(b / "logo.png")}], "edges": []})
    code, out, err = run("build", path)
    check("media canvas builds", code == 0, err.strip())
    if code != 0:
        return
    data = json.loads(path.read_text())
    files = [n["file"] for n in data["nodes"]]
    check("different images get different files", files[0] != files[1], f"{files}")
    check("'src' is consumed", all("src" not in n for n in data["nodes"]))
    check("aspect ratio is preserved (3:1)",
          data["nodes"][0]["width"] == 3 * data["nodes"][0]["height"],
          f'{data["nodes"][0]["width"]}x{data["nodes"][0]["height"]}')
    check("assets land beside the canvas",
          all((tmp / f).is_file() for f in files), f"{files}")


def test_flags(tmp):
    section("FLAGS")
    path = write(tmp / "flags.canvas", sample("dagre", zones=False))
    run("build", path)
    before = path.read_text()
    code, out, err = run("print", path)
    check("print reports without writing", code == 0 and path.read_text() == before, err.strip())
    check("the map names the effective direction", out.split("\n")[0].endswith(" dagre TB"),
          out.split("\n")[0])
    ids = [n["id"] for n in json.loads(before)["nodes"] if n["type"] != "group"]
    check("the map names every node", all(f"  {i} " in out for i in ids), out.strip()[:200])
    check("the map lists the edges", "FLOW" in out and "-> " in out, out.strip()[:200])

    node = json.loads(before)["nodes"][0]
    code, out, err = run("print", path, node["id"])
    check("print <id> gives the whole text", code == 0 and node["text"] in out, out.strip()[:120])
    check("print <id> heads it with the id", out.startswith(f"=== {node['id']}"), out.strip()[:80])
    code, out, err = run("print", path, "no-such-node")
    check("print names an id that is not there", code != 0 and "no node" in err, err.strip()[:120])
    code, out, err = run("build", path, node["id"])
    check("build refuses node ids", code != 0 and "canvas print" in err, err.strip()[:120])

    code, out, err = run("build", path, "--layout", "grid")
    check("--layout overrides and is recorded",
          code == 0 and json.loads(path.read_text())["layout"] == "grid", err.strip())

    for direction in ("TB", "BT", "LR", "RL"):
        path = write(tmp / f"dir-{direction}.canvas", sample("dagre", zones=False))
        code, out, err = run("build", path, "--direction", direction)
        check(f"--direction {direction}", code == 0 and not overlapping(json.loads(path.read_text())),
              err.strip())

    path = write(tmp / "cols.canvas", sample("grid", zones=False))
    code, out, err = run("build", path, "--columns", "2")
    xs = {n["x"] for n in content(json.loads(path.read_text()))}
    check("--columns 2 makes two columns", code == 0 and len(xs) == 2, f"{len(xs)} columns")

    path = write(tmp / "keep.canvas", sample("dagre", zones=False))
    run("build", path)
    data = json.loads(path.read_text())
    data["nodes"][0]["x"] = 4000
    write(path, data)
    code, out, err = run("build", path, "--keep-positions")
    check("--keep-positions keeps a hand-moved node",
          code == 0 and json.loads(path.read_text())["nodes"][0]["x"] == 4000, err.strip())

    path = write(tmp / "empty.canvas", {"nodes": [], "edges": []})
    code, out, err = run("build", path)
    check("an empty canvas is not an error", code == 0, err.strip())


def test_knobs(tmp):
    section("LAYOUT KNOBS LIVE IN THE FILE")
    # A knob is recorded exactly as --layout is. A flag that only took effect for
    # one run would write its geometry to disk and leave nothing behind saying
    # why, and the next build would quietly undo it.
    path = write(tmp / "knob.canvas", sample("dagre", zones=False))
    run("build", path, "--direction", "BT")
    check("--direction is recorded in the file",
          json.loads(path.read_text()).get("direction") == "BT")
    before = path.read_text()
    run("build", path)
    check("a rebuild with no flag keeps the recorded direction",
          path.read_text() == before)
    run("build", path, "--direction", "TB")
    check("a later flag overrides and is recorded",
          json.loads(path.read_text()).get("direction") == "TB")
    keys = list(json.loads(path.read_text()))
    check("an unset knob is not materialised", "columns" not in keys, str(keys))
    check("the shape controls sit above the content",
          keys[:2] == ["layout", "direction"], str(keys))

    code, out, err = run("build", path, "--direction", "sideways")
    check("an unknown direction is refused at the flag", code != 0, out.strip()[:80])
    data = json.loads(path.read_text())
    data["direction"] = "sideways"
    write(path, data)
    code, out, err = run("build", path)
    check("an unknown direction in the file is an error",
          code != 0 and "direction" in err, err.strip()[:120])

    # print is a read. It used to be a build with the write suppressed, so it
    # re-ran the layout and answered in TB whatever the file was built with.
    path = write(tmp / "readback.canvas", sample("dagre", zones=False))
    run("build", path, "--direction", "BT")
    code, out, err = run("print", path)
    check("the map carries no geometry",
          not re.search(r"x=|extent |\b\d{3}x\d{2,3}\b", out), out.strip()[:200])
    check("print reports the recorded direction", " dagre BT" in out,
          out.split("\n")[0])

    path = write(tmp / "unbuilt.canvas", sample("dagre", zones=False))
    code, out, err = run("print", path)
    check("print says so when there is no geometry yet",
          code == 0 and "no geometry yet" in out, out.split("\n")[0])


def test_set_text(tmp):
    section("SET-TEXT")
    # print hands a card's text over decoded; the file holds that same string
    # JSON-escaped on one line. That gap is the whole reason this verb exists -
    # text is the only field on a canvas that Edit cannot match - and the round
    # trip below is the property that says the two halves agree.
    body = ('## Auth\n\nIssues and verifies JWTs.\n\n'
            'Quotes: "rotate", a backslash \\, and a `code span`.\n- one\n- two\n')
    path = write(tmp / "set.canvas", {"nodes": [
        {"id": "z", "type": "group", "label": "Core"},
        {"id": "auth", "type": "text", "group": "z", "text": "## Auth"},
        {"id": "db", "type": "text", "group": "z", "text": "## Postgres"}],
        "edges": []})
    run("build", path)

    code, out, err = run("set-text", path, "auth", stdin=body)
    check("set-text writes the node", code == 0, err.strip()[:140])
    check("set-text names the size change", "->" in out and "ch" in out, out.strip())
    check("set-text says the geometry is stale", "canvas build" in out, out.strip())
    stored = json.loads(path.read_text())["nodes"]
    auth = [n for n in stored if n["id"] == "auth"][0]
    check("the text arrives exactly, trailing newline dropped",
          auth["text"] == body.rstrip("\n"), repr(auth["text"][-40:]))
    check("set-text leaves the other cards alone",
          [n for n in stored if n["id"] == "db"][0]["text"] == "## Postgres")

    code, raw, err = run("print", path, "auth", "--raw")
    check("print --raw gives the text alone", raw.rstrip("\n") == auth["text"],
          repr(raw[:60]))
    run("set-text", path, "auth", stdin=raw)
    check("print --raw | set-text is the identity",
          json.loads(path.read_text())["nodes"] == stored)

    run("build", path)
    rebuilt = [n for n in json.loads(path.read_text())["nodes"] if n["id"] == "auth"][0]
    check("the next build resizes the card", rebuilt["height"] > 120,
          f'{rebuilt["height"]}')

    code, out, err = run("set-text", path, "nope", stdin="x")
    check("set-text names an id that is not there",
          code != 0 and "no node" in err, err.strip()[:140])
    code, out, err = run("set-text", path, "z", stdin="x")
    check("set-text refuses a group and points at Edit",
          code != 0 and "Edit" in err, err.strip()[:160])

    # Build rejects a duplicate id, but only after set-text has already written
    # over one of the two cards that share it.
    data = json.loads(path.read_text())
    data["nodes"].append(dict(data["nodes"][-1], text="## Also db"))
    write(path, data)
    code, out, err = run("set-text", path, "db", stdin="clobbered")
    check("set-text refuses an ambiguous id",
          code != 0 and "id 'db'" in err, err.strip()[:160])
    check("set-text wrote nothing when it refused",
          "clobbered" not in path.read_text())
    data = json.loads(path.read_text())
    data["nodes"] = [n for n in data["nodes"] if n.get("text") != "## Also db"]
    write(path, data)

    code, out, err = run("print", path, "--all")
    check("print --all gives every card's text",
          code == 0 and "## Postgres" in out and "Issues and verifies" in out,
          out.strip()[:140])


def test_shape(tmp):
    section("CARD WIDTH FOLLOWS THE TEXT")
    # At the narrowest rung a card is 35 characters across, so a wordy one turns
    # into a tall column of broken lines. The ladder is walked until a typical
    # card is at least as wide as it is tall, and no further.
    para = ("This component owns a slice of the system and explains itself at "
            "some length, because a card that carries only a name is a label "
            "and not a diagram. It keeps going for a few more clauses, the way "
            "a real architecture card does when it says what a thing is for, "
            "what it owns, and what it hands on to whatever comes next.")
    path = write(tmp / "wordy.canvas", {"layout": "dagre", "nodes": [
        {"id": f"n{i}", "type": "text", "text": f"## Step {i}\n\n{para}"}
        for i in range(8)],
        "edges": [{"fromNode": f"n{i}", "toNode": f"n{i + 1}"} for i in range(7)]})
    run("build", path)
    data = json.loads(path.read_text())
    card = data["nodes"][0]
    check("a wordy card is widened past the narrowest rung", card["width"] > 300,
          f'{card["width"]}')
    check("and it stops being a column", card["height"] <= card["width"],
          f'{card["width"]}x{card["height"]}')
    check("the width stays inside a readable measure", card["width"] <= 640,
          f'{card["width"]}')
    check("every card on a canvas shares one width",
          len({n["width"] for n in data["nodes"]}) == 1)

    # A fitted width is a placement decision, so it stays with the placement.
    width = card["width"]
    run("build", path, "--keep-positions")
    kept = json.loads(path.read_text())
    check("--keep-positions keeps the fitted width",
          kept["nodes"][0]["width"] == width, f'{kept["nodes"][0]["width"]}')

    # A one-line card never wraps, so widening it would buy nothing.
    path = write(tmp / "short.canvas", {"layout": "grid", "nodes": [
        {"id": f"g{i}", "type": "text", "text": f"## {i}\n\nShort."}
        for i in range(9)], "edges": []})
    run("build", path)
    data = json.loads(path.read_text())
    check("a canvas of short cards keeps the narrowest width",
          data["nodes"][0]["width"] == 300, f'{data["nodes"][0]["width"]}')
    before = path.read_text()
    run("build", path)
    check("fitting is idempotent", path.read_text() == before)


def test_cycles(tmp):
    section("CYCLES")
    # Longest-path layering only means something on a DAG. The old bound was one
    # pass per node, so on a cycle depth grew with the passes rather than with
    # the nodes: five boxes in a loop came out as twenty-six layers.
    path = write(tmp / "ring.canvas", {"layout": "dagre", "nodes": [
        {"id": f"r{i}", "type": "text", "text": f"## R{i}\n\nA step."}
        for i in range(5)],
        "edges": [{"fromNode": f"r{i}", "toNode": f"r{(i + 1) % 5}"}
                  for i in range(5)]})
    code, out, err = run("build", path)
    check("a canvas with a feedback loop builds", code == 0, err.strip()[:140])
    data = json.loads(path.read_text())
    check("five boxes in a loop make at most five rows",
          len({n["y"] for n in data["nodes"]}) <= 5,
          f'{len({n["y"] for n in data["nodes"]})} rows')
    check("a cycle does not overlap", overlapping(data) is None)

    # A loop that starts on a loose card and passes through a zone. Zones are
    # laid out as boxes ahead of the loose cards; finding the loop again in that
    # order broke it at start -> zone, and the card the map called d0 came last.
    path = write(tmp / "zoned.canvas", {"layout": "dagre", "nodes": [
        {"id": "z", "type": "group", "label": "Zone"},
        {"id": "start", "type": "text", "text": "## Start\n\nThe first step."},
        {"id": "mid", "type": "text", "group": "z", "text": "## Mid\n\nIn the zone."},
        {"id": "end", "type": "text", "text": "## End\n\nThe last step."}],
        "edges": [{"fromNode": "start", "toNode": "mid"},
                  {"fromNode": "mid", "toNode": "end"},
                  {"fromNode": "end", "toNode": "start"}]})
    code, out, err = run("build", path)
    y = {n["id"]: n["y"] for n in json.loads(path.read_text())["nodes"]}
    check("the map breaks the loop at the edge back to the first card",
          '-> start  cut' in out, out.strip()[:300])
    check("the layout breaks it at the same edge",
          code == 0 and y["start"] < y["mid"] < y["end"], str(y))


def typed():
    """A three-step loop with a declared vocabulary, a key and a reference note."""
    return {
        "layout": "dagre",
        "carriers": {"light": "2", "analog": 4, "digital": {"color": "5", "doc": "bits"}},
        "dims": {"n": "one per node"},
        "types": {"bit": {"carrier": "digital", "doc": "0 or 1"},
                  "level": {"carrier": "light", "doc": "a non-negative real"},
                  "real": {"carrier": "analog", "doc": "a signed real"},
                  "plain": "a type with no carrier"},
        "nodes": [
            {"id": "ctl", "type": "text", "carrier": "digital", "text": "## Control\n\nHolds the state."},
            {"id": "mod", "type": "text", "carrier": "light", "text": "## Modulators\n\nGate the light."},
            {"id": "det", "type": "text", "carrier": "analog", "text": "## Detectors\n\nSum the light."},
            {"id": "key", "type": "text", "role": "key"},
            {"id": "ref", "type": "text", "role": "note",
             "text": "## Moves\n\n| Move | Types | Done by |\n|---|---|---|\n"
                     "| gate | bit x level -> level | modulator |\n"
                     "| detect | level -> real | photodiode |"}],
        "edges": [
            {"fromNode": "ctl", "toNode": "mod", "data": "mask", "type": "bit[n]", "when": "per slot"},
            {"fromNode": "mod", "toNode": "det", "data": "beams", "type": "level[2 x n]"},
            {"fromNode": "det", "toNode": "ctl", "type": "real[n]"}]}


def test_horizontal(tmp):
    section("HORIZONTAL FLOW")
    data = typed()
    data["direction"] = "LR"
    path = write(tmp / "lr.canvas", data)
    code, out, err = run("build", path)
    built = json.loads(path.read_text())
    node = {n["id"]: n for n in built["nodes"]}
    check("an LR flow builds", code == 0 and overlapping(built) is None, err.strip()[:160])
    check("it runs left to right",
          node["ctl"]["x"] < node["mod"]["x"] < node["det"]["x"]
          and node["ctl"]["y"] == node["mod"]["y"] == node["det"]["y"])
    gap = node["mod"]["x"] - (node["ctl"]["x"] + node["ctl"]["width"])
    label = "mask : bit[n], per slot"
    check("the channel is wide enough for the label that crosses it",
          gap >= len(label) * 7.5, f"{gap}px for {len(label)} characters")
    before = path.read_text()
    run("build", path)
    check("an LR build is idempotent", path.read_text() == before)

    edge = [e for e in built["edges"] if e["fromNode"] == "det"][0]
    check("the loop-closing edge is sent round the bottom of an LR flow",
          edge.get("fromSide") == edge.get("toSide") == "bottom" and edge.get("cut") is True,
          str(edge))
    run("build", path, "--direction", "TB")
    edge = [e for e in json.loads(path.read_text())["edges"] if e["fromNode"] == "det"][0]
    check("and round the left of a TB one",
          edge.get("fromSide") == edge.get("toSide") == "left", str(edge))

    # An edge that stops closing a loop gives its sides back; one that never
    # closed a loop keeps the sides its author wrote.
    data = json.loads(path.read_text())
    data["edges"] = [e for e in data["edges"] if e["fromNode"] != "mod"]
    data["edges"][0]["fromSide"] = "right"
    write(path, data)
    run("build", path)
    edges = {e["fromNode"]: e for e in json.loads(path.read_text())["edges"]}
    check("an edge that no longer closes a loop gives its sides back",
          "fromSide" not in edges["det"] and "cut" not in edges["det"], str(edges["det"]))
    check("an authored side on an ordinary edge is kept",
          edges["ctl"].get("fromSide") == "right", str(edges["ctl"]))

    code, out, err = run("export", path, "--svg", "-o", tmp / "lr.svg")
    check("a canvas with routed edges exports", code == 0, err.strip()[:160])


def test_types(tmp):
    section("TYPES")
    path = write(tmp / "typed.canvas", typed())
    code, out, err = run("build", path)
    check("a typed canvas builds", code == 0, err.strip()[:200])
    built = json.loads(path.read_text())
    edges = {e["fromNode"]: e for e in built["edges"]}
    node = {n["id"]: n for n in built["nodes"]}
    check("an edge's label is written from data, type and when",
          edges["ctl"]["label"] == "mask : bit[n], per slot", edges["ctl"].get("label"))
    check("a type with no data is its own label", edges["det"]["label"] == "real[n]")
    check("an edge takes its carrier's colour",
          (edges["ctl"]["color"], edges["mod"]["color"], edges["det"]["color"]) == ("5", "2", "4"),
          str([e.get("color") for e in built["edges"]]))
    check("an integer colour in a declaration is coerced", built["carriers"]["analog"] == "4")
    check("a node takes its carrier's colour", node["mod"]["color"] == "2")
    check("the vocabulary sits at the head of the file",
          list(built)[:4] == ["layout", "carriers", "dims", "types"], str(list(built)))
    check("the map lists the types and how many edges carry each",
          "TYPES" in out and re.search(r"bit\s+digital\s+1", out) is not None, out[-400:])
    check("the map shows the derived label", '"mask : bit[n], per slot"' in out)

    key = node["key"]["text"]
    check("the key is written from the declarations",
          "**bit** - 0 or 1" in key and "### light (orange)" in key
          and "**[n]** - one per node" in key, key)
    check("a carrier's own doc heads its section", "### digital (blue) - bits" in key, key)
    check("a type with no carrier is still in the key", "**plain**" in key, key)

    before = path.read_text()
    run("build", path)
    check("a typed build is idempotent", path.read_text() == before)

    # The declaration is the only place a colour is decided.
    data = json.loads(before)
    data["edges"][0]["color"] = "1"
    data["edges"][0]["label"] = "hand-written"
    data["carriers"]["digital"] = "6"
    write(path, data)
    run("build", path)
    edge = json.loads(path.read_text())["edges"][0]
    check("a typed edge's label and colour are build's, not the author's",
          (edge["label"], edge["color"]) == ("mask : bit[n], per slot", "6"), str(edge))

    def refused(name, mutate, needle):
        data = typed()
        mutate(data)
        path = write(tmp / "bad-type.canvas", data)
        code, out, err = run("build", path)
        check(name, code != 0 and needle in err, err.strip()[:200])

    refused("an undeclared type is an error",
            lambda d: d["edges"][0].update(type="photon[n]"), "'photon' is not declared")
    refused("an undeclared shape symbol is an error",
            lambda d: d["edges"][0].update(type="bit[m]"), "'m' is not declared in 'dims'")
    refused("an undeclared carrier on a type is an error",
            lambda d: d["types"]["bit"].update(carrier="sound"), "carrier 'sound'")
    refused("an undeclared carrier on a node is an error",
            lambda d: d["nodes"][0].update(carrier="sound"), "carrier 'sound'")
    refused("a carrier needs a real colour",
            lambda d: d["carriers"].update(light="orange"), "carrier 'light'")
    refused("an unknown role is an error",
            lambda d: d["nodes"][0].update(role="legend"), "role 'legend'")
    refused("a note cannot sit in a zone",
            lambda d: (d["nodes"].insert(0, {"id": "z", "type": "group", "label": "Z"}),
                       d["nodes"][-1].update(group="z")), "outside every zone")

    # An untyped canvas is untouched by any of this.
    path = write(tmp / "untyped.canvas", sample("dagre"))
    code, out, err = run("build", path)
    check("a canvas that declares nothing has no TYPES or NOTES section",
          code == 0 and "TYPES" not in out and "NOTES" not in out, out[-200:])
    check("and its count line is unchanged", out.strip().endswith("6 nodes, 6 edges, 2 zones"),
          out.strip()[-60:])


def test_notes(tmp):
    section("NOTES")
    path = write(tmp / "notes.canvas", typed())
    code, out, err = run("build", path)
    built = json.loads(path.read_text())
    node = {n["id"]: n for n in built["nodes"]}
    flowing = [node[i] for i in ("ctl", "mod", "det")]
    right = max(n["x"] + n["width"] for n in flowing)
    check("notes sit beside the flow", node["key"]["x"] > right and node["ref"]["x"] > right,
          f'{node["key"]["x"]} vs {right}')
    check("and stack in the order written", node["key"]["y"] < node["ref"]["y"])
    check("a note does not overlap anything", overlapping(built) is None, str(overlapping(built)))
    check("the map lists notes apart from the flow",
          "NOTES" in out and "orphan" not in out and "3 nodes, 3 edges, 0 zones, 2 notes" in out,
          out[-300:])

    # A note changes nothing about the flow it annotates.
    bare = typed()
    bare["nodes"] = [n for n in bare["nodes"] if "role" not in n]
    other = write(tmp / "bare.canvas", bare)
    run("build", other)
    plain = {n["id"]: n for n in json.loads(other.read_text())["nodes"]}
    check("adding notes moves no card in the flow",
          all((plain[i]["x"], plain[i]["y"], plain[i]["width"]) ==
              (node[i]["x"], node[i]["y"], node[i]["width"]) for i in ("ctl", "mod", "det")))

    data = typed()
    data["edges"].append({"fromNode": "ref", "toNode": "mod", "label": "explains"})
    path = write(tmp / "note-edge.canvas", data)
    code, out, err = run("build", path)
    again = {n["id"]: n for n in json.loads(path.read_text())["nodes"]}
    check("an edge from a note is drawn but gets no say in the flow",
          code == 0 and again["mod"]["y"] == node["mod"]["y"] and '-> mod  "explains"' in out,
          err.strip()[:160] or out[-300:])


def test_tables(tmp):
    section("TABLES")
    path = write(tmp / "table.canvas", typed())
    run("build", path)
    node = {n["id"]: n for n in json.loads(path.read_text())["nodes"]}
    widest = len("bit x level -> level") + len("detect") + len("photodiode")
    check("a card holding a table is wide enough for a row on one line",
          node["ref"]["width"] >= widest * 7.5, f'{node["ref"]["width"]}')
    code, out, err = run("export", path, "--svg", "-o", tmp / "table.svg")
    svg = (tmp / "table.svg").read_text() if code == 0 else ""
    check("export draws the table as cells, not as pipes",
          code == 0 and ">photodiode<" in svg and "|" not in svg, err.strip()[:160])
    check("export draws a note with a dashed border", "stroke-dasharray" in svg)
    check("export gives a coloured edge an arrowhead of its own colour",
          svg.count("<marker ") == 3, f'{svg.count("<marker ")} markers')

    prose = {"layout": "grid", "nodes": [
        {"id": "p", "type": "text", "text": "## Not a table\n\na | b | c\nplain words"}], "edges": []}
    path = write(tmp / "pipes.canvas", prose)
    code, out, err = run("build", path)
    check("a line with pipes and no rule under it stays prose",
          code == 0 and json.loads(path.read_text())["nodes"][0]["width"] == 300, err.strip()[:120])

    # A fenced line does not wrap, so the card has to be as wide as the line.
    line = "total[i] = sum over j of weight[i,j] * signal[j]"
    fenced = {"layout": "grid", "nodes": [
        {"id": "f", "type": "text", "text": f"## Sum\n\n```\n{line}\n```"},
        {"id": "g", "type": "text", "text": f"## Sum\n\n{line}"}], "edges": []}
    path = write(tmp / "fenced.canvas", fenced)
    code, out, err = run("build", path)
    node = {n["id"]: n for n in json.loads(path.read_text())["nodes"]} if code == 0 else {}
    check("a card is wide enough for its longest fenced line",
          code == 0 and node["f"]["width"] >= len(line) * 8.5, f'{node.get("f", {}).get("width")}')
    check("the same line as prose wraps and asks for nothing",
          code == 0 and node["g"]["width"] == 300, f'{node.get("g", {}).get("width")}')


def test_open(tmp):
    section("OPEN")
    code, out, _ = run("--help")
    check("canvas --help lists open",
          code == 0 and re.search(r"^  open\s", out, re.M) is not None, out.strip()[:300])

    path = write(tmp / "open.canvas", sample("dagre"))
    run("build", path)

    # A free port is one the kernel just handed out and got back.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    # open holds until it is stopped, so run() would never return. It gets its own
    # session because canvas.py execs uv, which runs the server as a child: a signal
    # to the group reaches the server whatever stands between it and this process.
    errors = tmp / "open.stderr"
    with errors.open("w") as sink:
        proc = subprocess.Popen(
            ["uv", "run", "--script", str(CANVAS), "open", str(path),
             "--no-browser", "--port", str(port)],
            stdout=subprocess.PIPE, stderr=sink, text=True, start_new_session=True)
    try:
        # A pipe has no read timeout, so a thread does the reading and the wait is
        # on the queue. None marks the end of the stream: the server died early.
        lines = queue.Queue()

        def pump():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        url, seen = None, []
        while url is None:
            try:
                line = lines.get(timeout=60)
            except queue.Empty:
                break
            if line is None:
                break
            seen.append(line)
            found = re.search(r"http://127\.0\.0\.1:\d+/", line)
            url = found.group() if found else None
        check("open prints the URL it serves", url == f"http://127.0.0.1:{port}/",
              ("".join(seen) + errors.read_text()).strip()[:300])
        if url is None:
            return

        # No proxy: a loopback URL handed to http_proxy never arrives.
        fetch = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

        def get(route):
            try:
                with fetch(url.rstrip("/") + route, timeout=10) as reply:
                    return reply.status, reply.read()
            except urllib.error.HTTPError as exc:
                return exc.code, b""
            except OSError as exc:
                return None, str(exc).encode()

        status, body = get("/")
        page = body.decode(errors="replace")
        check("GET / is the page, titled with the canvas file's name",
              status == 200 and "<html" in page and path.name in page,
              f"{status}: {page[:160]}")
        status, body = get("/__canvas_open__/canvas.json")
        check("the canvas is served byte for byte",
              status == 200 and body == path.read_bytes(), f"{status}: {len(body)} bytes")
        status, body = get("/__canvas_open__/chimp.js")
        check("the vendored viewer is served", status == 200 and len(body) > 0,
              f"{status}: {len(body)} bytes")

        # The page does not follow a rebuild, so a refresh has to: the file is read
        # per request, never held from startup.
        run("build", path, "--direction", "LR")
        status, body = get("/__canvas_open__/canvas.json")
        check("a rebuild is served on the next request, with no restart",
              status == 200 and body == path.read_bytes() and b'"direction": "LR"' in body,
              f"{status}: {len(body)} bytes")
    finally:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    # --svg, so that the only thing left to fail on is the flag and not a missing
    # PNG converter.
    code, out, err = run("export", path, "--svg", "--open")
    check("export --open is gone", code != 0, f"exit {code}: {err.strip()[:120]}")


def test_examples(tmp):
    section("REFERENCE EXAMPLES BUILD")
    import re
    doc = REPO / "skills" / "canvas" / "references" / "examples.md"
    if not doc.is_file():
        check("examples.md exists", False, str(doc))
        return
    blocks = re.findall(r"```json\n(.*?)\n```", doc.read_text(), re.S)
    check("examples.md has worked canvases", len(blocks) >= 4, f"{len(blocks)} blocks")
    whole = 0
    for i, block in enumerate(blocks):
        try:
            data = json.loads(block)
        except json.JSONDecodeError as e:
            check(f"example {i} is valid JSON", False, str(e))
            continue
        if "nodes" not in data:
            continue  # a fragment, exercised inside the architecture example below
        whole += 1
        path = write(tmp / f"ex{i}.canvas", data)
        code, out, err = run("build", path)
        check(f"example {i} ({data.get('layout', 'dagre')}) builds", code == 0, err.strip())
    check("every whole example was built", whole >= 4, f"{whole} whole examples")

    # The mermaid fragment belongs inside the architecture example.
    arch = json.loads(blocks[0])
    frag = json.loads(blocks[-1])
    arch["nodes"].append(frag)
    arch["edges"].append({"fromNode": "gateway", "toNode": frag["id"]})
    path = write(tmp / "mermaid.canvas", arch)
    code, out, err = run("build", path)
    check("the mermaid fragment builds in context", code == 0, err.strip())
    if code == 0:
        node = [n for n in json.loads(path.read_text())["nodes"] if n["id"] == frag["id"]][0]
        check("a dense mermaid node gets the larger box",
              (node["width"], node["height"]) == (640, 520),
              f'{node["width"]}x{node["height"]}')


if __name__ == "__main__":
    sys.exit(main())
