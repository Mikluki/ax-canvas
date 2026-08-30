#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""canvas_set_text.py - replace one node's text, read from stdin.

The write half of `canvas print`. Print hands you a card's text decoded, with
real newlines; the file holds that same string JSON-escaped on a single line.
That gap is the whole reason this exists. Everything else on a canvas - an
edge, a group, a colour, a node's skeleton - is already short unescaped JSON
that `Edit` matches exactly, so it needs no verb. Multi-line text is the one
thing `Edit` cannot reach, and this is that one thing.

    canvas print    docs/payments.canvas auth --raw | ...
    canvas set-text docs/payments.canvas auth <<'EOF'
    ## Auth
    Issues and verifies JWTs.
    EOF

It writes the text and nothing else. Geometry is stale until the next build,
which is the point: a card whose text changed is a card whose height changed,
and `canvas build` is the one place that gets decided. Several edits then one
build, not a build per edit.
"""

import argparse
import json
import sys
from pathlib import Path

import canvas_build


def main():
    p = argparse.ArgumentParser(
        prog="canvas set-text",
        description="Replace one node's text with what arrives on stdin")
    p.add_argument("canvas", type=Path, help="path to the .canvas file")
    p.add_argument("id", help="id of the node to rewrite, as `canvas print` names it")
    args = p.parse_args()

    # Read stdin before opening the canvas. `canvas print ... --raw | canvas
    # set-text ...` is a supported shape, and the shorter the gap between the
    # load and the write, the less there is to lose.
    body = sys.stdin.read().rstrip("\n")

    try:
        data = canvas_build.load(args.canvas)
    except ValueError as e:
        sys.exit(f"canvas set-text: {e}")
    if not isinstance(data, dict):
        sys.exit("canvas set-text: the canvas root must be a JSON object")

    # Build rejects duplicate ids, but it only runs afterwards, and by then the
    # card this overwrote is gone. An ambiguous id is not a node to write to.
    matches = [n for n in data.get("nodes", [])
               if isinstance(n, dict) and str(n.get("id")) == args.id]
    if len(matches) > 1:
        sys.exit(f"canvas set-text: {len(matches)} nodes on this canvas have the id "
                 f"'{args.id}', so there is no telling which one you mean - give one "
                 f"of them a different id with Edit first")
    node = matches[0] if matches else None
    if node is None:
        sys.exit(f"canvas set-text: no node '{args.id}' on this canvas; "
                 f"`canvas print {args.canvas}` lists the ids")
    if node.get("type") == "group":
        sys.exit(f"canvas set-text: '{args.id}' is a group, and a group carries a "
                 f"'label', not text - it is one short line, so change it with Edit")
    if node.get("type") != "text":
        sys.exit(f"canvas set-text: '{args.id}' is a {node.get('type')} node, which "
                 f"has no text - change its 'file' or 'url' with Edit")

    # A heredoc ends with a newline the author did not type. Dropping trailing
    # newlines is what makes `print --raw | set-text` the identity, and a
    # trailing blank line would otherwise be one more line of card height.
    before = len(node.get("text") or "")
    node["text"] = body

    args.canvas.write_text(
        json.dumps(canvas_build.order_keys(data), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")

    zone = node.get("group") or "-"
    print(f"{args.canvas}  {args.id}  {zone}  {before}ch -> {len(body)}ch"
          f"   (geometry is stale - run canvas build)")


if __name__ == "__main__":
    main()
