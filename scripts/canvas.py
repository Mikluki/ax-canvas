#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""canvas - one entry point for the canvas tools.

Dispatches to a sibling script and hands the process over with execvp, so
stdout, stderr and the exit code pass through untouched.

    canvas build    <file.canvas> [--layout ...]   size, position, validate, write
    canvas set-text <file.canvas> <id>             replace one node's text, from stdin
    canvas print    <file.canvas> [id ...]         the map, or the text of named nodes
    canvas open     <file.canvas>                  in the browser: pan, zoom
    canvas export   <file.canvas>                  render to PNG or SVG

A canvas is a path, not a name: `canvas build docs/payments.canvas`. There is no
canvas directory to know about and nothing to resolve.

./deploy.sh symlinks this onto PATH as `canvas`.
"""

import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

# group -> subcommand -> (script, extra args, one-line summary). The groups are what
# a command does to the canvas, and are the order the usage text lists them in.
GROUPS = {
    "write": {
        "build":    ("canvas_build.py", [], "size, position and validate, then write"),
        "set-text": ("canvas_set_text.py", [], "replace one node's text, read from stdin"),
    },
    "read": {
        "print":    ("canvas_build.py", ["--dry-run"], "the map, or the text of named nodes"),
    },
    "view": {
        "open":     ("canvas_open.py", [], "in the browser: pan, zoom, shows a rebuild on refresh"),
        "export":   ("canvas_export.py", [], "to PNG or SVG"),
    },
}
COMMANDS = {name: spec for group in GROUPS.values() for name, spec in group.items()}


def usage():
    width = max(len(name) for name in COMMANDS)
    blocks = ["\n".join([f" {group}"] + [f"  {name:<{width}}  {summary}"
                                         for name, (_, _, summary) in commands.items()])
              for group, commands in GROUPS.items()]
    return ("usage: canvas <command> <file.canvas> [options]\n\n"
            + "\n\n".join(blocks)
            + "\n\nA canvas is a path, not a name."
              "\n`canvas <command> --help` shows that command's own options.\n")


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(usage())
        sys.exit(0)

    command, rest = args[0], args[1:]
    if command not in COMMANDS:
        print(f"canvas: unknown command {command!r}\n", file=sys.stderr)
        print(usage(), file=sys.stderr)
        sys.exit(1)

    script, extra, _ = COMMANDS[command]
    target = SCRIPT_DIR / script
    if not target.is_file():
        print(f"canvas: {target} is missing - re-run ./deploy.sh", file=sys.stderr)
        sys.exit(1)

    try:
        os.execvp("uv", ["uv", "run", "--script", str(target), *rest, *extra])
    except FileNotFoundError:
        print("canvas: uv not found - see https://docs.astral.sh/uv/", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
