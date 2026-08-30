---
name: canvas
description: Build Obsidian Canvas diagrams - architecture, system flows, knowledge graphs, mind maps, boards.
argument-hint: "[what to diagram, or a path/to/file.canvas]"
disable-model-invocation: true
allowed-tools:
  - Write
  - Edit
  - Bash(canvas build *)
  - Bash(canvas print *)
  - Bash(canvas set-text *)
  - Bash(canvas export *)
---

# canvas

Build `.canvas` files that open natively in Obsidian.

**You write the canvas file. `canvas build` fills in the geometry.** That is the whole
mechanism. Spend your attention on understanding the system and deciding what the
diagram should say; ids, sizes, positions, card widths, the grid, z-order and media are
not your problem. Build owns every number in the file, including how wide the cards are
and how far apart the layers sit, and it recomputes all of them from your text on every
run.

## The file you write

JSON Canvas with the geometry left out. A node needs a `type` and its content; `group`
names the zone it belongs to; edges reference node ids exactly, because you chose them.

```json
{
  "layout": "dagre",
  "nodes": [
    {"id": "edge", "type": "group", "label": "Edge", "color": "5"},
    {"id": "core", "type": "group", "label": "Core Services", "color": "6"},

    {"id": "gateway", "type": "text", "group": "edge",
     "text": "## API Gateway\n\nRate limiting, routes to services."},
    {"id": "auth", "type": "text", "group": "core",
     "text": "## Auth\n\nIssues and verifies JWTs."}
  ],
  "edges": [
    {"fromNode": "gateway", "toNode": "auth", "label": "JWT check"}
  ]
}
```

Then:

```bash
canvas build docs/payments.canvas
```

`id` is optional - build derives a stable one from the content - but naming your own is
usually worth it, because edges read better and your next edit knows what to point at.
`layout` is optional and defaults to `dagre`.

Every layout knob lives in the file, next to `layout`: `direction`, `columns`, `axis`,
`center`, `iterations`. Set one with its flag and build records it, so the next build
reproduces the same geometry without being told again. You can also write it yourself.

Build is a formatter, not a one-way compiler. It recomputes every coordinate from
scratch, so run it as often as you like: the same file always produces the same result,
and there is nothing to accumulate, back up or undo. Git is the history.

## What build tells you

On success build prints the map: every id, the zone it is in, its first line and how
much text it carries, every edge, the box each zone came out as, and the whole extent.

```
docs/payments.canvas  dagre TB  extent 740x860

ZONES
  edge  x=0    y=0    400x260  1  "Edge"
  core  x=180  y=360  400x500  2  "Core Services"

NODES
  gateway  edge  300x120  50ch  "## API Gateway"
  auth     core  300x120  34ch  "## Auth"

EDGES
  gateway  ->  auth  "JWT check"

2 nodes, 1 edges, 2 zones
```

`canvas print <file>` is that same map, read back out of the file. **Start any change to
a canvas that already exists there.** It is faster than opening the file and it answers
the questions you would otherwise open it to answer: what is on this canvas, what are
the ids, which zone is each node in, what does each one say, what points at what. It
reads and never writes, so what it shows is what Obsidian will open.

`canvas print <file> <id> <id>...` gives the full text of the nodes you name. The map
tells you which cards matter; this tells you what they say. `--all` gives every card at
once, which is how you ask a question about the whole canvas: `canvas print x.canvas
--all | grep -i replica`. Between them there is nothing on a canvas you have to open the
file to find out.

The positions are there to tell you what the layout did. Read them for that and for
nothing else - they are recomputed on every build, and which zone a node belongs to is
its `group` field, printed beside it.

## Changing a canvas

Two tools, split by one fact about the file: a card's text is stored JSON-escaped on a
single line, and everything else is short unescaped JSON.

**Text: `canvas set-text`.** It takes the new text on stdin, in exactly the form
`canvas print` showed it to you - real newlines, nothing to escape.

```bash
canvas set-text docs/payments.canvas auth <<'EOF'
## Auth

Issues and verifies JWTs. Owns refresh-token rotation and the device-trust list.
EOF
```

**Everything else: `Edit`.** An edge, a `group`, a `color`, a group's label, a whole
node's skeleton - each is one short line in the file, so `Edit` matches it exactly and
fails loudly when it does not. To add a card, `Edit` the skeleton in beside its
neighbour and then fill it with `set-text`:

```json
{"id": "audit", "type": "text", "group": "core", "text": ""}
```

`Write` still rewrites the whole canvas, which is the right move when the change is most
of it.

The geometry sitting around your edit is derived: it is not in your way, and there is
nothing to strip out or reset before you start. Make every change first and build once
at the end - `set-text` deliberately leaves the geometry stale, because a build per edit
is a build wasted.

There is no add, no delete, no move: the file is the diagram.

## Workflow

```
- [ ] 1. Understand the system well enough to name every node
- [ ] 2. Write the canvas file
- [ ] 3. canvas build, and read the map
- [ ] 4. Revise with set-text and Edit, then build again
```

**1. Understand it first.** Read the code, the docs, the description. This is the step
that costs real effort and the only one that decides whether the diagram is any good.
A node called "Service A" means it was skipped.

**2. Write the file** with `Write`, in one pass, with the real content in it. Say what
each component *does*, not just its name - a card reading `## Auth` alone is a label,
not a diagram.

**3. Build, and read the map.** Build refuses to write on any error, so a canvas that
builds is a canvas Obsidian will open intact. The map it prints on success is what you
produced - you do not need to open the file to see it.

**4. Revise.** `canvas set-text` for a card's words, `Edit` for everything else, then
build. Check your work with `canvas print`, not with `grep` on the .canvas file: the map
and `--all` answer in the ids you are working in, and the file answers in escaped JSON.
`canvas export` renders a picture, but that is for the user, not for checking your own
work: a picture tells you nothing you can act on.

## Choosing what goes on the canvas

Everything below is judgement. For flags, ask the tool: `canvas build --help`.

**Zones** earn their place when the grouping is part of the architecture - a trust
boundary, a deployment unit, an ownership line. A zone that just says "the other four
things" costs a box and says nothing. Build lays each zone out internally and then
arranges the zones, so grouping genuinely changes the shape of the diagram.

**Mermaid** goes in a text node as a fenced ` ```mermaid ` block and renders natively.
Reach for it when the relationship is a *process* - a sequence, a state machine, a
retry path. One mermaid node often replaces a dozen cards and edges, and it is the
right call when the ordering matters more than the components.

**Layouts:**

| The diagram is about | `layout` |
|---|---|
| Flow, hierarchy, request path, pipeline | `dagre` (`--direction TB\|BT`) |
| Relationships with no clear direction | `force` |
| One thing at the centre and what hangs off it | `radial` |
| Peers with no relationships worth drawing | `grid` |
| A sequence of steps | `linear` |

`dagre`, `force` and `radial` read your edges. With no edges they have nothing to work
with, so use `grid`.

A flow runs top to bottom. `--direction BT` reads the same layering from the other end,
for a diagram that builds upwards; there is no left-to-right, because an edge label is
drawn horizontally however the edge runs, and only a vertical flow has room for it
without special pleading. A canvas whose flow really is a pipeline is usually better as
a mermaid node anyway.

Card width is build's and it follows the text: a card wordy enough to become a tall
column at the narrowest size gets a wider box until it reads as a card again. That is
about the card, not about the canvas - the whole diagram may still come out tall, which
is what a deep system looks like.

**Colour** is optional and means whatever you make it mean, as long as it is consistent
within one canvas. Omit it for no colour.

| | | | |
|---|---|---|---|
| `"1"` red | `"2"` orange | `"3"` yellow | `"4"` green |
| `"5"` blue | `"6"` purple | | |

Colours are strings, not integers: `"1"`, never `1`. A hex value like `"#e03e3e"` works
too. Colouring every zone differently is the common use; colouring an edge is worth it
when one path through the diagram matters more than the rest.

## When it goes wrong

| Build says | What to do |
|---|---|
| `points toNode at 'x', which is not a node` | Fix the id. Obsidian silently deletes dangling edges, so this is data loss, not a nit |
| `names group 'x', which is not a group node` | The `group` value must match a group node's `id` |
| `has type 'x'; Obsidian only knows...` | Only `text`, `file`, `link`, `group` exist. Anything else gets dropped on Obsidian's next save |
| `is not valid JSON: line N` | Fix the syntax at that line |
| `could not separate the nodes ... try grid` | `force`/`radial` could not untangle it; switch layout or split the canvas |
| `declares group 'x' but sits outside it` | Only from `--keep-positions`. Rebuild without it |
| `no node 'x' on this canvas` | From `set-text`. `canvas print <file>` lists the ids |
| `'direction' is 'sideways'` | A layout knob in the file has a value the layout does not take |
| `nodes is a lot to read on one canvas` | A warning, not an error. Consider splitting by subsystem |

## Adding an image

Write `"src"` and build copies the file in beside the canvas, measures it, and rewrites
the node:

```json
{"id": "topology", "type": "file", "src": "~/shots/topology.png"}
```

Obsidian resolves file nodes against a vault root, so an image only renders in-app when
the canvas lives inside a vault. The canvas itself is readable either way.

## Export

`canvas export docs/payments.canvas` renders a PNG for the user to look at. Run it when
they ask for one, and not otherwise - it writes an image file, and it tells you nothing
about the diagram you could not get by reading the canvas.

PNG needs `rsvg-convert`, `inkscape` or ImageMagick already installed. If none is
present, say so and stop; do not install one or render some other way.

## References

- [references/examples.md](references/examples.md) - a worked canvas for each shape:
  architecture, knowledge graph, mind map, board. Read one before writing your first.
- [references/mermaid-patterns.md](references/mermaid-patterns.md) - mermaid syntax and
  node sizing, for any mermaid node.
- [references/canvas-spec.md](references/canvas-spec.md) - the JSON Canvas schema: every
  field a node or edge may carry, and what Obsidian does with it. You need this only for
  a field this page does not cover, such as `subpath` on a file node or `fromSide` on an
  edge. Everything geometric is build's, so the schema has nothing to say about it.
