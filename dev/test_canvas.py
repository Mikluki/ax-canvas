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
import shutil
import subprocess
import sys
import tempfile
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


def run(*args):
    proc = subprocess.run(["uv", "run", "--script", str(CANVAS), *map(str, args)],
                          capture_output=True, text=True, timeout=180)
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


def section(title):
    print(f"\n=== {title} ===")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="canvas-tests-"))
    try:
        test_layouts(tmp)
        test_idempotence(tmp)
        test_resizing(tmp)
        test_semantics(tmp)
        test_errors(tmp)
        test_media(tmp)
        test_flags(tmp)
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

    # Width is a layout choice and survives; height follows from it.
    data = json.loads(path.read_text())
    data["nodes"][0]["width"] = 600
    data["nodes"][0]["text"] = long
    write(path, data)
    run("build", path)
    wide = json.loads(path.read_text())["nodes"][0]
    check("an explicit width is honoured", wide["width"] == 600, f'{wide["width"]}')
    check("a wider card needs less height", wide["height"] < grown["height"],
          f'{wide["height"]} vs {grown["height"]} at width 300')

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

    # A mermaid box is a judgement the heuristic cannot make, so it is kept.
    path = write(tmp / "mer.canvas", {"nodes": [
        {"id": "m", "type": "text", "width": 800, "height": 700,
         "text": "```mermaid\ngraph LR\n  A --> B\n```"}], "edges": []})
    run("build", path)
    mer = json.loads(path.read_text())["nodes"][0]
    check("an explicit mermaid box is kept",
          (mer["width"], mer["height"]) == (800, 700), f'{mer["width"]}x{mer["height"]}')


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
    code, out, err = run("check", path)
    check("check reports without writing", code == 0 and path.read_text() == before, err.strip())
    check("check says it would build", "would build" in out, out.strip())

    code, out, err = run("build", path, "--layout", "grid")
    check("--layout overrides and is recorded",
          code == 0 and json.loads(path.read_text())["layout"] == "grid", err.strip())

    for direction in ("TB", "LR", "BT", "RL"):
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
