# ax-canvas

Obsidian Canvas diagrams, driven by an agent. `ax` for agent experience.

Describe a system, get a laid-out `.canvas` file that opens natively in
[Obsidian](https://obsidian.md/canvas).

## Design

An agent writes the canvas file; one command fills in the geometry. Everything else
here follows from that split, and the split follows from these.

**Attention is the scarce resource.**
Whatever an agent spends on operating a tool is not spent on the problem. The measure
of a tool is how little of it you have to hold in mind while doing the actual work.
Hence three commands, no DSL, and no flags on the common path.

**Script what an agent is bad at, not what it is slow at.**
Agents are good at JSON, text, naming and structure. They are bad at arithmetic over
many objects at once, at holding an invariant across a whole file, and at side effects
they cannot see. A wrapper around a JSON append automates the part that was never hard
and charges a round trip for it. So there is no `add-node` command, and there is a
layout engine.

**Author the whole file; do not mutate it piece by piece.**
An incremental API manufactures problems that otherwise do not exist: which node did
you mean, what order must things happen in, where does the next one go, and how do you
take the last one back. Writing the file in one pass has none of them, because you had
to hold the whole structure in mind to draw it anyway.

**Derived state is derived every time.**
Geometry is a function of content, so the build is a formatter rather than a one-way
compiler: same input, byte-identical output. That is what buys no add/move/delete
verbs, no backup files, no undo to manage, and an empty diff on a no-op rebuild. It is
also why ids come from content and layouts are seeded deterministically - anything
drawn from a clock or a random number generator would turn every rebuild into a
spurious diff.

**Semantics belong in the file, never reverse-engineered from output.**
Which zone a node belongs to is a decision, not a coordinate. It is written down and
honoured, so a layout can never quietly move a node into the wrong zone.

**Verify, do not forbid.**
Taking away the ability to write JSON does not prevent bad diagrams; it only prevents
fixing them. Write freely, then be told immediately and precisely what is wrong. The
build validates its input and its own output and writes nothing if either fails. On
success it prints the map: every node in the order the layout put it, the zone it is in,
its first line, and what it points at. "What is on this canvas" is a command, never a
file to open and pick apart. `canvas print` reads that same map back out of the file -
with node ids after it, the full text of the cards you name, and `--all` for every card
at once. It lays nothing out, so what it reports is what Obsidian will open.

The map reports the shape, never the geometry. Depth, a cut edge, an unconnected node -
those the author decides and cannot otherwise see. Coordinates and box sizes they cannot
change, so printing them only asks them to read past a number. `canvas export` draws the
picture; the map says the shape.

**Do not invent a language.**
Every custom syntax has to be learned by the agent and taught by the docs, which is
pure mechanism tax. The format here is JSON Canvas with the boring parts left out.

## How it works

The agent writes the canvas file. One command fills in the geometry.

```json
{
  "layout": "dagre",
  "nodes": [
    {"id": "core", "type": "group", "label": "Core Services", "color": "6"},
    {"id": "gateway", "type": "text", "group": "core",
     "text": "## API Gateway\n\nRate limiting, routes to services."},
    {"id": "auth", "type": "text", "group": "core",
     "text": "## Auth\n\nIssues and verifies JWTs."}
  ],
  "edges": [{"fromNode": "gateway", "toNode": "auth", "label": "JWT check"}]
}
```

```bash
canvas build docs/payments.canvas
```

Ids, sizes, positions, the 20px grid, z-order, group boxes and imported media are
filled in. Nothing else is.

## Build is a formatter

`canvas build` recomputes every coordinate from scratch. The same input always
produces a byte-identical file, so:

- there is no add, move or delete - you edit the file and build again
- a card's words change through `canvas set-text`, the one field `Edit` cannot reach
- there are no `.bak` files, because there is nothing to undo
- ids come from content, never from a clock, so a rebuild is an empty `git diff`
- a mistake is one edit away from fixed, instead of permanent

Semantics are yours and are never inferred back from geometry: a node's `group`, the
canvas's `layout` and that layout's knobs are read, honoured and preserved. Geometry is
never yours, and that now includes card width - build fits it to the text, because at
the narrowest size a card is 35 characters across and a wordy one becomes a column of
broken lines. It cannot do that if a stored width from the last run outranks it. Obsidian keeps them too - it
captures unrecognised fields into an `unknownData` bag on load and writes them back
on save, at node, edge and document level - so they survive a round trip through the
app.

## Nothing is written unless it is right

Build checks twice: once on what you wrote, once on what it produced. Any error and
the file is left alone.

The source checks catch what Obsidian silently destroys. A node whose `type` it does
not recognise is never instantiated, and an edge whose endpoints do not both exist is
never built - neither is written back, so both vanish on the next save. Those are
errors here, not warnings.

The output checks are build auditing itself: everything numeric and on the grid,
groups before content, no two cards overlapping, and every node that declares a group
actually inside it.

## Install

Requires [`uv`](https://docs.astral.sh/uv/). Every script declares its own
[PEP 723](https://peps.python.org/pep-0723/) metadata, so nothing is installed into a
system or user Python environment:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # if you don't have it
./deploy.sh
```

`deploy.sh` copies `skills/canvas/` and `scripts/` into `~/.claude/skills/canvas/` and
symlinks `~/.local/bin/canvas`. The shim points at the install, so what you deployed is
what runs. Re-run after editing anything here; it overwrites in place, then smoke-tests
the installed copy by building a canvas twice and checking the two are identical.

`~/.local/bin` must be on your `PATH`.

## Invoked on request only

The skill carries `disable-model-invocation: true`, so it runs when you type `/canvas`
and never on its own. Its description stays out of context until then, so it costs
nothing in a session where you do not ask for a canvas.

The corollary: "diagram this architecture" will not reach it. Type `/canvas`.

## Use

| You say | The agent does |
|---|---|
| `/canvas diagram the payments service` | Reads the code, writes a canvas whose cards say what each part does, builds it |
| `/canvas add redis to docs/payments.canvas` | Edits the file, builds again |
| `/canvas docs/payments.canvas as a knowledge graph` | Switches `layout`, rebuilds |
| `/canvas export docs/payments.canvas` | Renders a PNG |

## Commands

```bash
# write
canvas build    <file.canvas> [--layout ...]   size, position, validate, write
canvas set-text <file.canvas> <id>             replace one node's text, from stdin

# read
canvas print    <file.canvas> [id ...]         the map, or the text of named nodes

# view
canvas open     <file.canvas>                  in the browser: pan, zoom
canvas export   <file.canvas>                  render to PNG or SVG
```

A canvas is a path, not a name. There is no canvas directory, no vault detection and
nothing resolved by search - which is also why there is no `ls`: `ls *.canvas` already
works.

Layouts: `dagre` (`--direction TB|BT|LR|RL`), `force` (`--iterations`), `radial`
(`--center`), `grid` (`--columns`), `linear` (`--axis`). Every knob is recorded in the
canvas beside `layout`, so a flag is a decision that survives the session rather than
one run's geometry with nothing left saying why. Groups are laid out hierarchically - members are
arranged among themselves, the group becomes a box, and the boxes are arranged with
edges lifted to group level - so zones shape the diagram instead of being drawn around
it afterwards, and they never overlap.

A flow that runs sideways widens each gap to the longest label crossing it. An edge that
closes a loop is sent round the outside of the flow: build writes its `fromSide` and
`toSide`, and marks it `cut`.

A canvas can declare what its edges carry. `carriers`, `types` and `dims` at the top
level are the canvas's own vocabulary - nothing is built in - and an edge then names a
`type`, as in `bit[n]`. Build writes the edge's label and colour from the declaration
and refuses a name that was never declared. A node with `"role": "key"` is the legend,
written from the same declarations; `"role": "note"` is any other card that sits beside
the diagram rather than in its flow.

Every command answers `--help`.

## Open

`canvas open` shows a canvas in the browser. No vault, no editor. It serves the file over
a loopback HTTP server, opens the browser at it and holds until Ctrl-C: pan, zoom,
minimap, markdown in text nodes, system light/dark.

| flag | meaning |
| --- | --- |
| `--base DIR` | directory relative `file` node paths resolve against (default: the canvas file's directory) |
| `--port N` | fixed port, instead of a free one |
| `--no-browser` | print the URL, open nothing |

The canvas is re-read on every request, so a rebuild shows up on browser refresh - no
need to restart the server. The page does not follow rebuilds on its own: the viewer's
`load` fits the whole canvas again, which would throw away the pan and zoom you had.

Vim navigation. Motions take a count, so `12l` pans twelve steps right and `3o` zooms in
three.

| key | |
| --- | --- |
| `h` `j` `k` `l` | pan, 15% of the viewport |
| `H` `J` `K` `L` | pan, 45% |
| `Ctrl-d` `Ctrl-u` | half a screen down / up |
| `o` `i` | zoom in / out about the centre, 15% a press (`+` `-` too) |
| `O` `I` | zoom in / out, 50% a press |
| `0` | zoom back to 1:1 |
| `gg` or `r` | fit the whole canvas |
| `f` | fullscreen |
| `t` | light / dark |
| `Esc` | drop a half-typed count |

A bare `0` resets the zoom; a `0` after another digit is part of the count, as in vim.
Keys are ignored while a text field has focus.

Wheel zoom is `pointeract`'s, whose step is `1 - zoomFactor/20 * deltaY`. The stock
`zoomFactor` of `0.1` halves the scale on a single 100px notch, which is unusable;
`scripts/viewer/viewer.html` sets `0.02`, about 10% a notch. Lower it further there for
finer steps. Inertia is not adjustable: `InteractionHandler` overwrites any `lubricator`
option you pass, so glide-after-scroll would need a fork of the viewer.

The server binds `127.0.0.1` and serves GET only, so nothing on the network can reach it
and the canvas cannot be edited from the browser. The viewer is one vendored file with no
imports - see `scripts/viewer/README.md` - so it works offline.

## Export

`canvas export` renders to SVG with zero dependencies: no browser, no Playwright, no
network. Groups, cards, markdown headings, bullets, tables, edges, arrowheads and edge
labels all render; a note gets a dashed border. PNG shells out to whichever converter you already have (`rsvg-convert`,
`inkscape`, or ImageMagick). Mermaid nodes export as their source text, since rendering
Mermaid needs a JS engine.

It prints the output path on stdout and a one-line summary on stderr, so
`xdg-open $(canvas export docs/arch.canvas)` works.

## Requirements

- [`uv`](https://docs.astral.sh/uv/) - the only hard requirement
- Optional: [Obsidian](https://obsidian.md/) v1.1+ - `canvas open` views a canvas
  without it
- Optional: `rsvg-convert`, `inkscape`, or ImageMagick for PNG export

## File structure

```
deploy.sh                        Install to ~/.claude/skills/canvas + the canvas shim
skills/canvas/SKILL.md           The single skill, /canvas
skills/canvas/references/        examples, mermaid syntax, the JSON Canvas schema
scripts/canvas.py                The `canvas` entry point: build | set-text | print | open | export
scripts/canvas_geom.py           Pure: sizing, the five layouts, group nesting
scripts/canvas_check.py          Pure: the rules, split into errors and warnings
scripts/canvas_types.py          Pure: the declared vocabulary - carriers, types, the key
scripts/canvas_build.py          The only writer
scripts/canvas_export.py         SVG/PNG export (dependency-free)
scripts/canvas_open.py           The browser view: a read-only loopback server
scripts/viewer/                  Its page and the vendored viewer library
dev/test_canvas.py               The suite
dev/run_challenges.py            Sweep of real canvases against their goldens
```

`scripts/` is exactly what ships. Repo infrastructure lives in `dev/` and is never
installed, so `deploy.sh` needs no exclusion list.

## Development

```bash
uv run --script dev/test_canvas.py
```

The suite drives the scripts through `canvas.py`, the way the skill does, so a pass
means the tool works rather than that the modules import.

Beyond it there is a corpus of canvases taken from real projects, kept in a separate
repo alongside this one - a sibling `ax-canvas-challenges/`, or wherever
`$AX_CANVAS_CHALLENGES` points. Each challenge holds the input, the golden output and
a note on what it stresses:

```bash
uv run --script dev/run_challenges.py            # build each one, diff against its golden
uv run --script dev/run_challenges.py --render   # also write SVGs to look at
uv run --script dev/run_challenges.py --accept   # re-bless the goldens
```

Committed goldens are the point of a formatter: change a sizing constant, run with
`--accept`, and `git diff` in the corpus shows exactly what moved in every real
diagram. Unit tests say a rule still holds; the corpus says whether the diagrams got
better or worse.

MIT licensed.
