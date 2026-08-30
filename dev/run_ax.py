#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""run_ax.py - run the canvas skill against a task in a clean room, and keep the transcript.

Repo infrastructure, not part of the tool. Where run_challenges.py measures the build,
this measures the agent: given a task and the skill, how much attention does the tool
cost before a diagram exists?

    uv run --script dev/run_ax.py                     # every task, once
    uv run --script dev/run_ax.py pimi-native -n 5    # one task, five times
    uv run --script dev/run_ax.py pimi-native --tmux  # watch each run in tmux session `ax`
    uv run --script dev/run_ax.py --model opus        # does the skill survive a bigger/smaller model
    uv run --script dev/run_ax.py --deployed          # test ~/.claude, not the working tree
    uv run --script dev/run_ax.py --trace <run-dir>   # re-render trace.md, no agent, no cost

A task is any directory in the corpus holding TASK.md:

    <slug>/TASK.md          the prompt, sent verbatim. Nothing is prepended
    <slug>/NOTES.md         what a good answer looks like. Never sent to the agent
    <slug>/fixture/         what the agent diagrams, copied into its working dir. Optional
    <slug>/skills/          more skills for the room, beside canvas. Optional
    <slug>/runs/<id>/       transcript.jsonl, result.canvas, trace.md, VERDICT.md

Read trace.md. transcript.jsonl is the evidence behind it and is kept so a metric can be
recomputed later without paying for the run again.

The clean room
--------------
The agent must not read this tool's own repo. README.md there explains the design the
skill is supposed to teach on its own, so a run that finds it measures nothing.

Prevention is bwrap: the repo's parent, the corpus and the real ~/.claude are replaced
by empty tmpfs, so they do not exist in the run's namespace. That is what makes
--dangerously-skip-permissions the right setting rather than a shortcut - there is
nothing left to reach, and the agent meets no approval gate that a real user's would
not. HOME is a scratch tree holding a copy of the skill and nothing else: no global
CLAUDE.md, no settings, no other skills, no plugins.

Permissions are not the boundary and cannot be. Claude Code confines Bash to the
working directory but does not confine Read - measured, not assumed - so an allowlist
leaks exactly the file that matters most.

The scratch tree lives under /tmp/ax rather than beside the corpus, because the working
directory is a string the agent is handed in its prompt: a path with the project's name
in it is itself a leak.

Verify, do not forbid. Every transcript is scanned afterwards for a tool call naming a
masked path. A run that touched one is reported contaminated rather than scored.
"""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL_SRC = REPO / "skills" / "canvas"
SCRIPTS_SRC = REPO / "scripts"
DEFAULT_CORPUS = Path(os.environ.get("AX_CANVAS_CHALLENGES") or REPO.parent / "ax-canvas-challenges")
SCRATCH_ROOT = Path("/tmp/ax")
UV_CACHE = SCRATCH_ROOT / "uv-cache"
TMUX_SESSION = "ax"
IGNORE = shutil.ignore_patterns("__pycache__", "*.py[cod]")

GREEN, RED, YELLOW, BLUE, DIM, OFF = (
    "\033[92m", "\033[91m", "\033[93m", "\033[94m", "\033[2m", "\033[0m")


# --------------------------------------------------------------------------- staging

def skill_sha(deployed):
    """Fingerprint of exactly what the agent will be handed, so a run names its subject.

    Covers the scripts as well as the prose: an error message is part of the teaching.
    """
    roots = ([Path.home() / ".claude" / "skills" / "canvas"] if deployed
             else [SKILL_SRC, SCRIPTS_SRC])
    h = hashlib.sha256()
    for root in roots:
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            h.update(path.relative_to(root).as_posix().encode())
            h.update(path.read_bytes())
    return h.hexdigest()[:8]


def masked_paths(corpus):
    """Directories that must not exist inside the run."""
    wanted = [REPO.parent, corpus, Path.home() / ".claude"]
    out = []
    for path in sorted({p.resolve() for p in wanted if p.exists()}, key=lambda p: len(p.parts)):
        if not any(str(path).startswith(str(seen) + os.sep) for seen in out):
            out.append(path)
    return out


def stage(task, run_id, deployed):
    """A scratch HOME holding the skill and nothing else, plus the agent's working dir."""
    root = SCRATCH_ROOT / run_id
    shutil.rmtree(root, ignore_errors=True)
    home, work, binx = root / "home", root / "work", root / "bin"
    (home / ".claude" / "skills").mkdir(parents=True)
    work.mkdir()
    binx.mkdir()

    skill = home / ".claude" / "skills" / "canvas"
    if deployed:
        shutil.copytree(Path.home() / ".claude" / "skills" / "canvas", skill, ignore=IGNORE)
    else:                       # the working tree, laid out the way deploy.sh lays it out
        shutil.copytree(SKILL_SRC, skill, ignore=IGNORE)
        shutil.copytree(SCRIPTS_SRC, skill / "scripts", ignore=IGNORE)

    # A copy, not a symlink: the real ~/.claude is a tmpfs inside the sandbox, so a link
    # into it would dangle. Refresh writes to the copy and is discarded with the run.
    creds = Path.home() / ".claude" / ".credentials.json"
    if creds.exists():
        shutil.copy2(creds, home / ".claude" / ".credentials.json")
        os.chmod(home / ".claude" / ".credentials.json", 0o600)

    (binx / "canvas").symlink_to(skill / "scripts" / "canvas.py")
    uv = shutil.which("uv")
    if uv:
        (binx / "uv").symlink_to(uv)

    # A task may bring more skills into the room - an arm that pairs canvas with another
    # skill is a claim about what SKILL.md should say, tested before it is written down.
    extra = task / "skills"
    if extra.is_dir():
        for item in sorted(extra.iterdir()):
            if item.is_dir() or item.is_symlink():
                shutil.copytree(item, skill.parent / item.name, ignore=IGNORE,
                                symlinks=False, dirs_exist_ok=True)

    fixture = task / "fixture"
    if fixture.is_dir():
        for item in sorted(fixture.iterdir()):
            dst = work / item.name
            shutil.copytree(item, dst, ignore=IGNORE) if item.is_dir() else shutil.copy2(item, dst)
    return root, home, work, binx


def command(prompt, model, home, work, binx, masked):
    claude = shutil.which("claude")
    if not claude:
        sys.exit("claude is not on PATH")
    cmd = ["bwrap", "--dev-bind", "/", "/"]
    for path in masked:
        cmd += ["--tmpfs", str(path)]
    cmd += ["--chdir", str(work),
            "--setenv", "HOME", str(home),
            "--setenv", "PATH", f"{binx}:/usr/bin:/bin:/usr/local/bin",
            "--setenv", "UV_CACHE_DIR", str(UV_CACHE),
            os.path.realpath(claude),
            "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            "--model", model,
            "--dangerously-skip-permissions"]
    return cmd


# --------------------------------------------------------------------------- reading

def events(transcript):
    """(seconds, kind, name, detail) per interesting thing the agent did."""
    out, start = [], None
    for line in transcript.read_text(errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        stamp = rec.get("timestamp")
        when = None
        if stamp:
            try:
                when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError:
                when = None
            if when and start is None:
                start = when
        offset = (when - start).total_seconds() if (when and start) else None

        if rec.get("type") == "result":
            out.append((offset, "result", "", rec))
            continue
        # Thinking blocks are persisted with the text removed and only a signature left, so
        # deliberation can be weighed but not read. These events carry the running estimate.
        if rec.get("subtype") == "thinking_tokens":
            out.append((offset, "think_tokens", "", rec.get("estimated_tokens") or 0))
            continue
        message = rec.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "tool_use":
                out.append((offset, "call", block.get("name", "?"),
                            block.get("input") if isinstance(block.get("input"), dict) else {}))
            elif kind == "tool_result":
                out.append((offset, "result_of", "", block))
            elif kind == "thinking":
                out.append((offset, "think", "", block.get("thinking", "")))
            elif kind == "text" and rec.get("type") == "assistant":
                out.append((offset, "say", "", block.get("text", "")))
    return out


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    return "" if content is None else json.dumps(content)


def summarise(name, args):
    """One line naming what a call actually did, not its whole payload."""
    if name == "Bash":
        return str(args.get("command", "")).replace("\n", " ")[:90]
    for key in ("file_path", "path", "pattern", "url"):
        if args.get(key):
            return Path(str(args[key])).name if key == "file_path" else str(args[key])[:90]
    return json.dumps(args)[:90]


def canvas_stats(path):
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    zones = sum(1 for n in doc.get("nodes", []) if n.get("type") == "group")
    return (f"{len(doc.get('nodes', []))} nodes, {len(doc.get('edges', []))} edges, "
            f"{zones} zones, {doc.get('layout', '?')}")


def contamination(evs, masked):
    """Tool calls naming a path the sandbox was supposed to have removed."""
    names = [str(p) for p in masked]
    hits = []
    for _, kind, name, args in evs:
        if kind != "call":
            continue
        blob = json.dumps(args)
        for path in names:
            if path in blob:
                hits.append(f"{name}: {summarise(name, args)}")
                break
    return hits


def paired(evs):
    """(offset, tool, args, result) in call order - a call and the result it got."""
    out, open_call = [], None
    for offset, kind, name, args in evs:
        if kind == "call":
            if open_call:
                out.append(open_call)
            open_call = [offset, name, args, None]
        elif kind == "result_of" and open_call:
            open_call[3] = args
            out.append(open_call)
            open_call = None
    if open_call:
        out.append(open_call)
    return [tuple(c) for c in out]


def measure(evs, run_dir):
    """The numbers worth comparing between runs: attention spent, not output produced."""
    calls = paired(evs)
    def ran(call, verb):
        cmd = str(call[2].get("command", ""))
        return call[1] == "Bash" and f"canvas {verb}" in cmd and "--help" not in cmd

    builds = [c for c in calls if ran(c, "build") and "--dry-run" not in str(c[2].get("command"))]
    maps = [c for c in calls if ran(c, "print") or "--dry-run" in str(c[2].get("command", ""))]
    failed = [c for c in builds if c[3] and c[3].get("is_error")]
    # Only what the canvas tool said. A failing grep or a python typo is the agent's
    # own business; counting it as feedback from the tool reads the trace wrong.
    errors = [text_of(c[3].get("content")).strip().splitlines()[0]
              for c in calls
              if c[3] and c[3].get("is_error") and "canvas " in str(c[2].get("command", ""))
              and "canvas_" not in str(c[2].get("command", ""))
              and text_of(c[3].get("content")).strip()]
    # Counted across every tool, not just Read: an agent that greps a reference has still
    # consulted it, and how many tries it took to find the answer is the thing worth seeing.
    refs = {}
    for call in calls:
        blob = str(call[2].get("file_path", "")) + " " + str(call[2].get("command", ""))
        for name in ("examples.md", "canvas-spec.md", "mermaid-patterns.md",
                     "layout-algorithms.md"):
            if name in blob:
                refs[name] = refs.get(name, 0) + 1
    refs = [f"{name} x{n}" if n > 1 else name for name, n in sorted(refs.items())]
    result = next((a for _, kind, _, a in evs if kind == "result"), {}) or {}
    canvases = sorted(run_dir.glob("*.canvas"))
    return {
        "turns": result.get("num_turns"),
        "cost": result.get("total_cost_usd"),
        "seconds": (result.get("duration_ms") or 0) / 1000,
        "calls": len(calls),
        "builds": len(builds),
        "maps": len(maps),
        "build_failures": len(failed),
        "errors": errors,
        "refs": refs,
        "help_calls": sum(1 for c in calls
                          if c[1] == "Bash" and "--help" in str(c[2].get("command", ""))),
        "to_first_write": next((c[0] for c in calls if c[1] in ("Write", "Edit")), None),
        "canvas": canvas_stats(canvases[0]) if canvases else None,
        "thinking_tokens": max([a for _, kind, _, a in evs if kind == "think_tokens"] or [0]),
    }


def render(run_dir, masked):
    """Write trace.md: the header is the measurement, the table is the evidence behind it."""
    transcript = run_dir / "transcript.jsonl"
    if not transcript.exists():
        return None
    evs = events(transcript)
    m = measure(evs, run_dir)
    dirty = contamination(evs, masked)

    first = f"{m['to_first_write']:.0f}s" if m["to_first_write"] is not None else "never"

    out = [f"# {run_dir.parent.parent.name}  ({run_dir.name})", ""]
    if dirty:
        out += ["> **CONTAMINATED** - this run named a masked path, so it is not scored.", ""]
        out += [f"> - `{hit}`" for hit in dirty] + [""]
    out += ["```",
            f"turns       {m['turns']}   calls {m['calls']}   {m['seconds']:.0f}s",
            f"build       {m['builds']} attempt(s), {m['build_failures']} failed",
            f"map read    {m['maps']}",
            f"references  {', '.join(m['refs']) or 'none read'}",
            f"--help      {m['help_calls']}",
            f"first write {first}",
            f"thinking    ~{m['thinking_tokens']} tokens",
            f"result      {m['canvas'] or 'no canvas produced'}",
            "```", ""]
    if m["errors"]:
        out += ["What the tool told it:", ""] + [f"- `{e[:160]}`" for e in m["errors"]] + [""]

    out += ["| # | t | tool | what | result |", "|---|---|---|---|---|"]
    for n, (offset, name, args, res) in enumerate(paired(evs), 1):
        when = f"{offset:.0f}s" if offset is not None else ""
        body = text_of(res.get("content")).strip().replace("\n", " ")[:100] if res else ""
        mark = "**ERR** " if res and res.get("is_error") else ""
        out.append(f"| {n} | {when} | `{name}` | `{summarise(name, args)}` | {mark}{body} |")
    out.append("")
    (run_dir / "trace.md").write_text("\n".join(out))
    return m, dirty


# --------------------------------------------------------------------------- running

def follow():
    """Pretty-print a stream-json feed on stdin. Used to make a tmux pane readable."""
    n = 0
    for line in sys.stdin:
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = rec.get("message")
        for block in (message.get("content") if isinstance(message, dict) else None) or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                n += 1
                args = block.get("input") if isinstance(block.get("input"), dict) else {}
                print(f"{BLUE}{n:3} {block.get('name'):7}{OFF} {summarise(block.get('name'), args)}",
                      flush=True)
            elif block.get("type") == "tool_result":
                body = text_of(block.get("content")).strip().replace("\n", " ")[:100]
                colour = RED if block.get("is_error") else DIM
                print(f"    {colour}-> {body}{OFF}", flush=True)
            elif block.get("type") == "text" and rec.get("type") == "assistant":
                said = block.get("text", "").strip().replace("\n", " ")[:160]
                if said:
                    print(f"    {said}", flush=True)
        if rec.get("type") == "result":
            print(f"{GREEN}[done] turns={rec.get('num_turns')} "
                  f"cost=${rec.get('total_cost_usd', 0):.4f} "
                  f"{rec.get('duration_ms', 0) / 1000:.0f}s{OFF}", flush=True)


def harvest(work, run_dir):
    for path in sorted(work.rglob("*.canvas")):
        shutil.copy2(path, run_dir / path.name)
    for path in sorted(work.rglob("*.png")) + sorted(work.rglob("*.svg")):
        shutil.copy2(path, run_dir / path.name)


def run_one(slug, task, corpus, run_id, model, deployed, use_tmux, timeout):
    run_dir = task / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    prompt = (task / "TASK.md").read_text().strip()
    (run_dir / "prompt.txt").write_text(prompt + "\n")
    masked = masked_paths(corpus)
    root, home, work, binx = stage(task, run_id, deployed)
    cmd = command(prompt, model, home, work, binx, masked)
    transcript = run_dir / "transcript.jsonl"

    if use_tmux:
        window = f"{slug}:{run_id.split('--')[0][-6:]}"[:40]
        piped = (" ".join(shlex.quote(c) for c in cmd)
                 + f" | tee {shlex.quote(str(transcript))}"
                 + f" | {shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} --follow")
        subprocess.run(["tmux", "new-session", "-d", "-s", TMUX_SESSION, "-n", "home"],
                       capture_output=True)
        subprocess.run(["tmux", "new-window", "-t", TMUX_SESSION, "-n", window,
                        "bash", "-c", piped], check=True)
        subprocess.run(["tmux", "set-window-option", "-t", f"{TMUX_SESSION}:{window}",
                        "remain-on-exit", "on"], capture_output=True)
        deadline = time.time() + timeout
        while time.time() < deadline:
            alive = subprocess.run(["tmux", "list-panes", "-t", f"{TMUX_SESSION}:{window}",
                                    "-F", "#{pane_dead}"], capture_output=True, text=True)
            if alive.returncode != 0 or "0" not in alive.stdout:
                break
            time.sleep(2)
    else:
        with open(transcript, "wb") as sink:
            try:
                subprocess.run(cmd, stdout=sink, stderr=subprocess.DEVNULL, timeout=timeout)
            except subprocess.TimeoutExpired:
                pass

    harvest(work, run_dir)
    rendered = render(run_dir, masked)
    shutil.rmtree(root, ignore_errors=True)
    if not rendered:
        return "no transcript", None, []
    m, dirty = rendered
    if dirty:
        return "contaminated", m, dirty
    if not m["canvas"]:
        return "no canvas", m, []
    return "ok", m, []


# --------------------------------------------------------------------------- entry

def discover(corpus):
    for path in sorted(corpus.rglob("TASK.md")):
        rel = path.parent.relative_to(corpus)
        if any(part.startswith((".", "_")) or part == "runs" for part in rel.parts):
            continue
        yield str(rel), path.parent


def main():
    ap = argparse.ArgumentParser(
        description="Run the canvas skill against a task in a clean room and keep the transcript.",
        epilog="A task is a directory holding TASK.md. Read the trace.md each run writes.")
    ap.add_argument("slugs", nargs="*", help="tasks to run (default: all)")
    ap.add_argument("-n", "--runs", type=int, default=1, help="repeats per task (default 1)")
    ap.add_argument("--model", default="sonnet", help="model for the run (default sonnet)")
    ap.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--tmux", action="store_true",
                    help=f"run each one in a window of tmux session `{TMUX_SESSION}` and watch it")
    ap.add_argument("--deployed", action="store_true",
                    help="test ~/.claude/skills/canvas instead of this working tree")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds per run (default 1800)")
    ap.add_argument("--trace", type=Path, help="re-render trace.md for one run directory and exit")
    ap.add_argument("--follow", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.follow:
        return follow() or 0
    if args.trace:
        rendered = render(args.trace.resolve(), masked_paths(args.corpus.expanduser().resolve()))
        print("no transcript" if not rendered else args.trace / "trace.md")
        return 0 if rendered else 1

    corpus = args.corpus.expanduser().resolve()
    if not corpus.is_dir():
        print(f"corpus not found: {corpus}", file=sys.stderr)
        return 2
    if not shutil.which("bwrap"):
        print("bwrap is not installed - it is the clean room, so runs are refused without it",
              file=sys.stderr)
        return 2

    tasks = list(discover(corpus))
    if args.slugs:
        unknown = set(args.slugs) - {slug for slug, _ in tasks}
        if unknown:
            print(f"no such task: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        tasks = [(slug, path) for slug, path in tasks if slug in set(args.slugs)]
    if not tasks:
        print(f"no tasks in {corpus}\n  a task is a directory holding TASK.md", file=sys.stderr)
        return 0

    sha = skill_sha(args.deployed)
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    UV_CACHE.mkdir(parents=True, exist_ok=True)
    if args.tmux:
        print(f"{DIM}watch: tmux attach -t {TMUX_SESSION}{OFF}")

    failed = 0
    for slug, task in tasks:
        for i in range(args.runs):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            run_id = f"{stamp}--{sha}--{args.model}"
            status, m, dirty = run_one(slug, task, corpus, run_id, args.model,
                                       args.deployed, args.tmux, args.timeout)
            colour = {"ok": GREEN}.get(status, RED)
            tail = ""
            if m:
                tail = (f"{DIM}{m['turns']} turns, {m['calls']} calls, "
                        f"{m['builds']} build(s), {m['build_failures']} failed{OFF}")
            print(f"  {slug} [{i + 1}/{args.runs}]  {colour}{status}{OFF}  {tail}")
            for line in dirty:
                print(f"    {RED}touched: {line}{OFF}")
            if m and m["canvas"]:
                print(f"    {DIM}{m['canvas']}{OFF}")
            print(f"    {DIM}{task / 'runs' / run_id / 'trace.md'}{OFF}")
            failed += status != "ok"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
