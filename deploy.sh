#!/usr/bin/env bash
# ABOUTME: Install the canvas skill into ~/.claude/skills/canvas as a self-contained copy,
# and symlink ~/.local/bin/canvas. Re-run after editing any source here. Diagnostics ->
# stderr; stdout stays empty.
#
# Sources (tracked):  <repo>/skills/canvas/   SKILL.md + references/
#                     <repo>/scripts/         the tools - exactly what ships
# Dest (install):     ~/.claude/skills/canvas/  SKILL.md, references/, scripts/
#                     ~/.local/bin/canvas       symlink -> <install>/scripts/canvas.py
#
# The shim points at the INSTALL, not the repo: what you deployed is what the agent
# runs, and the smoke tests below drive that exact copy.
#
# Repo infrastructure lives in <repo>/dev/ and is never installed, which is why
# scripts/ needs no exclusions. From a checkout:
#     uv run --script dev/test_canvas.py
#     uv run --script dev/run_challenges.py
#
# Requires: rsync, uv.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_SRC="$REPO_DIR/skills/canvas"
DEST="$HOME/.claude/skills/canvas"
BIN_DIR="$HOME/.local/bin"
SHIM="$BIN_DIR/canvas"

command -v rsync >/dev/null || { echo "ERROR: rsync not found." >&2; exit 1; }
command -v uv    >/dev/null || { echo "ERROR: uv not found - see https://docs.astral.sh/uv/" >&2; exit 1; }
[ -f "$SKILL_SRC/SKILL.md" ]        || { echo "ERROR: $SKILL_SRC/SKILL.md missing - run from an ax-canvas checkout." >&2; exit 1; }
[ -f "$REPO_DIR/scripts/canvas.py" ] || { echo "ERROR: $REPO_DIR/scripts missing." >&2; exit 1; }

# Symlink safety: never write through a symlinked dest into some other tree.
[ -L "$DEST" ] && rm -f "$DEST"
mkdir -p "$DEST"
[ -L "$DEST/scripts" ] && rm -f "$DEST/scripts"

# 1. skill docs (SKILL.md, references/). --exclude protects scripts/, rsync'd below.
rsync -a --delete --exclude='scripts' --exclude='__pycache__/' --exclude='*.py[cod]' \
      "$SKILL_SRC/" "$DEST/"
# 2. the tools.
rsync -a --delete --delete-excluded --exclude='__pycache__/' --exclude='*.py[cod]' \
      "$REPO_DIR/scripts/" "$DEST/scripts/"

# 3. The PATH shim, before the smoke tests - they drive it the way the skill does.
mkdir -p "$BIN_DIR"
ln -sfn "$DEST/scripts/canvas.py" "$SHIM"

# 4. Smoke test the INSTALLED copy through the shim: dispatch works, the modules
#    import each other, and a real canvas builds end to end.
"$SHIM" --help >/dev/null \
    || { echo "ERROR: 'canvas --help' failed." >&2; exit 1; }
"$SHIM" build --help >/dev/null \
    || { echo "ERROR: 'canvas build' failed to start - do canvas_geom.py and canvas_check.py exist?" >&2; exit 1; }
"$SHIM" set-text --help >/dev/null \
    || { echo "ERROR: 'canvas set-text' failed to start." >&2; exit 1; }
"$SHIM" export --help >/dev/null \
    || { echo "ERROR: 'canvas export' failed to start." >&2; exit 1; }
"$SHIM" open --help >/dev/null \
    || { echo "ERROR: 'canvas open' failed to start." >&2; exit 1; }

SMOKE="$(mktemp -d)"
trap 'rm -rf "$SMOKE"' EXIT
cat > "$SMOKE/smoke.canvas" <<'JSON'
{"nodes":[{"id":"z","type":"group","label":"Z"},
          {"id":"a","type":"text","group":"z","text":"## A"},
          {"id":"b","type":"text","group":"z","text":"## B"}],
 "edges":[{"fromNode":"a","toNode":"b"}]}
JSON
"$SHIM" build "$SMOKE/smoke.canvas" >/dev/null \
    || { echo "ERROR: building a canvas failed on the installed copy." >&2; exit 1; }
cp "$SMOKE/smoke.canvas" "$SMOKE/once"
"$SHIM" build "$SMOKE/smoke.canvas" >/dev/null
cmp -s "$SMOKE/once" "$SMOKE/smoke.canvas" \
    || { echo "ERROR: rebuilding changed the file - the build is not idempotent." >&2; exit 1; }

# set-text is the write half of print, and the round trip has to be the identity:
# it is the only way an agent can change a card's words without hand-escaping JSON.
printf '## A\n\nrewritten by the smoke test\n' \
    | "$SHIM" set-text "$SMOKE/smoke.canvas" a >/dev/null \
    || { echo "ERROR: 'canvas set-text' failed on the installed copy." >&2; exit 1; }
"$SHIM" print "$SMOKE/smoke.canvas" a --raw \
    | "$SHIM" set-text "$SMOKE/smoke.canvas" a >/dev/null
"$SHIM" print "$SMOKE/smoke.canvas" a --raw | grep -q 'rewritten by the smoke test' \
    || { echo "ERROR: 'canvas print --raw | canvas set-text' did not round-trip." >&2; exit 1; }
"$SHIM" build "$SMOKE/smoke.canvas" >/dev/null \
    || { echo "ERROR: the canvas did not rebuild after set-text." >&2; exit 1; }

# scripts/ ships whole, so a test file put back there would install. dev/ is the place.
if compgen -G "$DEST/scripts/test_*.py" >/dev/null; then
    echo "ERROR: a test file installed from scripts/ - repo infra belongs in dev/." >&2
    exit 1
fi

[ -f "$DEST/references/canvas-spec.md" ] \
    || { echo "ERROR: references/canvas-spec.md did not install." >&2; exit 1; }
[ -f "$DEST/references/examples.md" ] \
    || { echo "ERROR: references/examples.md did not install." >&2; exit 1; }
# open serves these two at run time and --help reads neither, so the smoke test
# above passes without them.
for asset in chimp.js viewer.html; do
    [ -f "$DEST/scripts/viewer/$asset" ] \
        || { echo "ERROR: scripts/viewer/$asset did not install - 'canvas open' would serve nothing." >&2; exit 1; }
done
grep -q 'disable-model-invocation: true' "$DEST/SKILL.md" \
    || { echo "ERROR: SKILL.md lost disable-model-invocation - the skill would self-trigger." >&2; exit 1; }
# The skill authors the canvas file itself, so these two are load-bearing, not incidental.
for tool in Write Edit; do
    grep -q "^  - $tool\$" "$DEST/SKILL.md" \
        || { echo "ERROR: SKILL.md allowed-tools is missing $tool - it writes canvas files." >&2; exit 1; }
done
for sub in build print set-text export; do
    grep -q "Bash(canvas $sub \*)" "$DEST/SKILL.md" \
        || { echo "ERROR: SKILL.md allowed-tools is missing Bash(canvas $sub *)." >&2; exit 1; }
done
# Export is pre-approved, so this sentence is the only thing holding it to on-request
# use. The phrase is load-bearing: if you reword the Export section, reword it here too.
# Collapse whitespace first: the sentence wraps in the file, so a line-based grep
# would miss it and fail for the wrong reason.
tr -s '[:space:]' ' ' < "$DEST/SKILL.md" \
    | grep -q 'Run it when they ask for one, and not otherwise' \
    || { echo "ERROR: SKILL.md lost the on-request rule for 'canvas export'." >&2; exit 1; }

echo "  installed canvas skill -> $DEST" >&2
echo "  OK: builds, rebuilds identically, /canvas is user-invoked only" >&2
echo "  installed shim -> $SHIM (-> $DEST/scripts/canvas.py)" >&2
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "  NOTE: $BIN_DIR is not on \$PATH - the skill needs 'canvas' there." >&2 ;;
esac
