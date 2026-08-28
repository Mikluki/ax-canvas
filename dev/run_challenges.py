#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""run_challenges.py - build every real canvas in the corpus and diff it against its golden.

Repo infrastructure, not part of the tool. The corpus is a separate repo holding
canvases taken from real projects:

    uv run --script dev/run_challenges.py            # sweep everything
    uv run --script dev/run_challenges.py some-slug  # just one
    uv run --script dev/run_challenges.py --accept   # re-bless the goldens
    uv run --script dev/run_challenges.py --render   # also write SVGs to look at

A challenge is any directory containing source.canvas:

    <slug>/source.canvas   the input, exactly as it came from the project
    <slug>/built.canvas    the golden - what build produced, committed
    <slug>/NOTES.md        where it came from and what it stresses

Nothing is built in place. Each challenge is copied into <corpus>/_out/<slug>/ and
built there, so a run never touches the corpus unless you pass --accept.

Because build is a formatter, the golden diff is the whole point: change a sizing
constant, run with --accept, and `git diff` in the corpus shows exactly what moved
in every real diagram. Read that diff - it is the report.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CANVAS = REPO / "scripts" / "canvas.py"
DEFAULT_CORPUS = Path(os.environ.get("AX_CANVAS_CHALLENGES") or REPO.parent / "ax-canvas-challenges")

GREEN, RED, YELLOW, DIM, OFF = "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[0m"
MAX_DIFF_LINES = 14


def canvas(*args, cwd=None):
    return subprocess.run(["uv", "run", "--script", str(CANVAS), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, timeout=300)


def discover(corpus):
    """Every directory holding a source.canvas, nested however deep you like."""
    for path in sorted(corpus.rglob("source.canvas")):
        rel = path.parent.relative_to(corpus)
        if any(part.startswith((".", "_")) for part in rel.parts):
            continue
        yield str(rel), path.parent


def by_id(items):
    return {item.get("id"): item for item in items if isinstance(item, dict) and item.get("id")}


def diff_lines(golden, current):
    """A readable diff of two canvases: what changed per node, not per byte."""
    lines = []
    try:
        a, b = json.loads(golden.read_text()), json.loads(current.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        return [f"could not compare: {exc}"]

    for key in sorted(set(a) | set(b)):
        if key in ("nodes", "edges"):
            continue
        if a.get(key) != b.get(key):
            lines.append(f"root: {key} {a.get(key)!r} -> {b.get(key)!r}")

    for kind in ("nodes", "edges"):
        old, new = by_id(a.get(kind, [])), by_id(b.get(kind, []))
        for ident in sorted(new.keys() - old.keys()):
            lines.append(f"+ {kind[:-1]} {ident}")
        for ident in sorted(old.keys() - new.keys()):
            lines.append(f"- {kind[:-1]} {ident}")
        for ident in sorted(old.keys() & new.keys()):
            changed = [f"{f} {old[ident].get(f)!r} -> {new[ident].get(f)!r}"
                       for f in sorted(set(old[ident]) | set(new[ident]))
                       if old[ident].get(f) != new[ident].get(f)]
            if changed:
                lines.append(f"  {ident}: " + ", ".join(changed))
    return lines or ["files differ but the parsed canvases match - whitespace?"]


def nodes_of(path):
    try:
        return json.loads(path.read_text()).get("nodes", [])
    except (json.JSONDecodeError, OSError):
        return []          # build reports a malformed file far better than this would


def external_media(source, challenge):
    """Nodes whose "src" points outside the challenge directory.

    Build copies media into <canvas>/assets/ beside the canvas it is building.
    Media from elsewhere would therefore land in _out/ and the golden would name a
    file the corpus has never seen - green here, broken for anyone else. Checked on
    the source, before the build, because afterwards the file always exists.
    """
    root = challenge.resolve()
    outside = []
    for node in nodes_of(source):
        if not isinstance(node, dict) or not node.get("src"):
            continue
        raw = str(node["src"])
        path = Path(raw).expanduser()
        path = path if path.is_absolute() else challenge / path
        try:
            path.resolve().relative_to(root)
        except ValueError:
            outside.append(f"{node.get('id', '?')} -> {raw}")
    return outside


def missing_media(golden, challenge):
    """Files the golden points at that the challenge no longer holds."""
    return [f"{node.get('id', '?')} -> {node['file']}"
            for node in nodes_of(golden)
            if isinstance(node, dict) and node.get("type") == "file" and node.get("file")
            and not (challenge / str(node["file"])).exists()]


def sync_assets(work, challenge):
    """Copy build-created media into the challenge so its golden resolves."""
    src = work / "assets"
    if not src.is_dir():
        return []
    copied = []
    for item in sorted(src.iterdir()):
        dst = challenge / "assets" / item.name
        if item.is_file() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst)
            copied.append(item.name)
    return copied


def run_one(slug, challenge, out_root, accept, render):
    """Returns (status, detail lines). Status is 'ok', 'new', 'updated' or a failure."""
    outside = external_media(challenge / "source.canvas", challenge)
    if outside:
        return "external media", ["source points at media outside the challenge:", *outside,
                                  "copy it in - the golden must resolve for anyone who clones this"]

    work = out_root / slug
    if work.exists():
        shutil.rmtree(work)
    work.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(challenge, work)
    (work / "built.canvas").unlink(missing_ok=True)
    source = work / "source.canvas"

    built = canvas("build", source)
    if built.returncode != 0:
        return "build failed", (built.stderr or built.stdout).strip().splitlines()[-8:]

    first = source.read_bytes()
    again = canvas("build", source)
    if again.returncode != 0:
        return "rebuild failed", (again.stderr or again.stdout).strip().splitlines()[-8:]
    if source.read_bytes() != first:
        return "not idempotent", ["building twice changed the file - geometry is not a pure function"]

    golden = challenge / "built.canvas"
    if not golden.exists():
        if not accept:
            return "no golden", ["no built.canvas yet - run with --accept to write one"]
        shutil.copy2(source, golden)
        detail = sync_assets(work, challenge)
        return "new", [f"wrote {golden.name}"] + ([f"copied {n}" for n in detail])

    if source.read_bytes() != golden.read_bytes():
        lines = diff_lines(golden, source)
        if accept:
            shutil.copy2(source, golden)
            sync_assets(work, challenge)
            return "updated", lines[:MAX_DIFF_LINES] + (
                [f"... {len(lines) - MAX_DIFF_LINES} more"] if len(lines) > MAX_DIFF_LINES else [])
        return "regression", lines[:MAX_DIFF_LINES] + (
            [f"... {len(lines) - MAX_DIFF_LINES} more"] if len(lines) > MAX_DIFF_LINES else [])

    missing = missing_media(golden, challenge)
    if missing:
        return "missing media", ["the golden references media the challenge does not hold:", *missing]

    checked = canvas("check", golden)
    if checked.returncode != 0:
        return "check failed", (checked.stderr or checked.stdout).strip().splitlines()[-8:]

    if render:
        svg = work / "render.svg"
        drawn = canvas("export", source, "--svg", "-o", svg)
        if drawn.returncode != 0:
            return "export failed", (drawn.stderr or drawn.stdout).strip().splitlines()[-8:]
    return "ok", []


def main():
    ap = argparse.ArgumentParser(
        description="Build every canvas in the corpus and diff it against its golden.",
        epilog="The corpus holds canvases from real projects. It is a separate repo, "
               "so `git diff` there is the regression report.")
    ap.add_argument("slugs", nargs="*", help="challenges to run (default: all)")
    ap.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS,
                    help=f"corpus directory (default: $AX_CANVAS_CHALLENGES or {DEFAULT_CORPUS})")
    ap.add_argument("--accept", action="store_true",
                    help="write the new output over each golden - then read `git diff` in the corpus")
    ap.add_argument("--render", action="store_true", help="also export an SVG into _out/ to look at")
    args = ap.parse_args()

    corpus = args.corpus.expanduser().resolve()
    if not corpus.is_dir():
        print(f"corpus not found: {corpus}", file=sys.stderr)
        return 2
    if not CANVAS.is_file():
        print(f"missing {CANVAS}", file=sys.stderr)
        return 2

    challenges = list(discover(corpus))
    if args.slugs:
        wanted = set(args.slugs)
        unknown = wanted - {slug for slug, _ in challenges}
        if unknown:
            print(f"no such challenge: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        challenges = [(slug, path) for slug, path in challenges if slug in wanted]
    if not challenges:
        print(f"no challenges in {corpus}\n"
              f"  a challenge is a directory holding source.canvas; add one and run again",
              file=sys.stderr)
        return 0

    out_root = corpus / "_out"
    width = max(len(slug) for slug, _ in challenges)
    tally = {}
    for slug, path in challenges:
        status, detail = run_one(slug, path, out_root, args.accept, args.render)
        colour = {"ok": GREEN, "new": YELLOW, "updated": YELLOW}.get(status, RED)
        print(f"  {slug:<{width}}  {colour}{status}{OFF}")
        for line in detail:
            print(f"  {'':<{width}}  {DIM}{line}{OFF}")
        tally[status] = tally.get(status, 0) + 1

    failed = sum(count for status, count in tally.items() if status not in ("ok", "new", "updated"))
    summary = ", ".join(f"{count} {status}" for status, count in sorted(tally.items()))
    print(f"\n{len(challenges)} challenge{'s' if len(challenges) != 1 else ''}: {summary}")
    if args.accept and (tally.get("updated") or tally.get("new")):
        print(f"{DIM}goldens rewritten - `git -C {corpus} diff` is the report{OFF}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
