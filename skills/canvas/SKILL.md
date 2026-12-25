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

**You write the content. `canvas build` writes every number.** Ids, sizes, positions,
card widths, the grid, z-order and media are not your problem, and nothing you put in
those fields survives a build. Spend your attention on understanding the system and
deciding what the diagram should say.

## The file you write

JSON Canvas with the geometry left out. A node needs a `type` and its content; `group`
names the zone it belongs to; edges reference node ids exactly.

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

```bash
canvas build docs/payments.canvas
```

`id` is optional - build derives a stable one from the content - but name your own,
because edges read better and your next edit knows what to point at. `layout` defaults
to `dagre`.

Every layout knob lives in the file next to `layout`: `direction`, `columns`, `axis`,
`center`, `iterations`. Set one with its flag and build records it, so the next build
reproduces the same geometry without being told again. `canvas build --help` for flags.

Build recomputes every coordinate from scratch and refuses to write on any error: run it
as often as you like, and a canvas that builds is one Obsidian will open intact.

## Reading a canvas

Build prints a map on success. `canvas print <file>` is that same map read back out of
the file, and never writes.

```
docs/payments.canvas  dagre TB

ZONES  id / nodes / label
  edge  1  "Edge"
  core  1  "Core Services"

FLOW  depth / id / zone / chars / first line, then what it points at
  d0  gateway  edge  50ch  "## API Gateway"
        -> auth  "JWT check"
  d1  auth     core  34ch  "## Auth"

2 nodes, 1 edges, 2 zones
```

**Start any change to a canvas that already exists here.** It answers what you would
otherwise open the file to ask: what is on it, what are the ids, which zone each node is
in, what each one says, what points at what.

Read it top to bottom and you are reading the flow. `d0`, `d1` are the layers the layout
put things in - `r0`, `r1` are radial's rings, and `grid` and `force` have no order to
report, so the column is not there. Two markers appear when they apply:

- `cut` on an edge - it closes a loop, so it is drawn but got no say in the ordering.
  Build sends it round the outside of the flow rather than back through it.
- `orphan` on a node - nothing points at it and it points at nothing.

A canvas with notes or declared types gets a section for each after the flow: `NOTES`
lists the cards that sit beside the diagram, `TYPES` every declared type, its carrier and
how many edges carry it.

There is no geometry in the map. Sizes and positions are build's, you cannot change them,
and a number you cannot act on is one more thing to read past.

- `canvas print <file> <id> <id>...` - the full text of the nodes you name.
- `canvas print <file> --all` - every card, for a question about the whole canvas:
  `canvas print x.canvas --all | grep -i replica`.

Ask the canvas what it says this way, never by reading the `.canvas` file: print answers
in the ids you are working in, the file answers in escaped JSON. Reading the file to
find the line an `Edit` will match is the other thing entirely, and is below.

## Changing a canvas

Two tools, split by one fact about the file: a card's text is stored JSON-escaped on a
single line, and everything else is short unescaped JSON.

**Text: `canvas set-text`.** It takes the new text on stdin, in exactly the form
`canvas print` showed it to you - real newlines, nothing to escape. Type newlines for
structure only; Obsidian does the wrapping, and a hand-wrapped line only makes the card
taller.

```bash
canvas set-text docs/payments.canvas auth <<'EOF'
## Auth

Issues and verifies JWTs. Owns refresh-token rotation and the device-trust list.
EOF
```

**Everything else: `Edit`.** An edge, a `group`, a `color`, a group's label, a whole
node's skeleton - each is one short line in the file, so `Edit` matches it exactly and
fails loudly when it does not.

`Edit` needs a string that is in the file, so the file is where you go to get it. Build
writes one key per line with `"id"` first, and an id is unique, which makes that line the
anchor for everything in its node:

```jsonc
    {
      "id": "billing",     // unique in the file - anchor on this line
      "type": "text",
      "group": "core",
```

Every structural change is the same move: match the `"id"` line and grow or shrink around
it. Add a node by putting a skeleton in front of its neighbour's id line, delete one by
matching its block and replacing it with nothing, move it between zones by changing
`"group"` with the id line carried along above it. When `Edit` says the string is not
unique, extend upwards until you reach an id line. `canvas print` already lists every id,
so one `grep -n '"id": "billing"'` is usually all the file you need to open.

To add a card, `Edit` in the skeleton and then fill it with `set-text`:

```json
{"id": "audit", "type": "text", "group": "core", "text": ""}
```

`Write` still rewrites the whole canvas, which is the right move when the change is most
of it.

Make every change first and build once at the end - `set-text` deliberately leaves the
geometry stale, because a build per edit is a build wasted.

## Workflow

```
- [ ] 1. Understand the system well enough to name every node
- [ ] 2. Write the canvas file
- [ ] 3. canvas build, and read the map
- [ ] 4. Revise with set-text and Edit, then build again
```

Step 1 is the one that costs real effort and the only one that decides whether the
diagram is any good; a node called "Service A" means it was skipped. In step 2, say what
each component *does*, not just its name - a card reading `## Auth` alone is a label,
not a diagram.

After the first successful build of a new canvas, print `canvas open <path>` once, on its
own line, for the user to copy. Do not run it, do not explain it, and do not repeat it on
later builds.

## Saying what travels on an edge

When the diagram is about what flows - a signal path, a data pipeline, a protocol - give
the edges types. The canvas declares its own vocabulary; nothing is built in.

```json
{
  "carriers": {"light": "2", "analog": "4", "digital": "5"},
  "dims":     {"n": "one per node"},
  "types": {
    "bit":   {"carrier": "digital", "doc": "0 or 1"},
    "level": {"carrier": "light",   "doc": "a non-negative real number"}
  },
  "nodes": [
    {"id": "ctl", "type": "text", "carrier": "digital", "text": "## Control\n\nHolds the state."},
    {"id": "mod", "type": "text", "carrier": "light", "text": "## Modulators\n\nGate the light."},
    {"id": "key", "type": "text", "role": "key"}
  ],
  "edges": [
    {"fromNode": "ctl", "toNode": "mod", "data": "mask", "type": "bit[n]", "when": "per slot"}
  ]
}
```

- **`carriers`** - what a value travels on, each with the colour that stands for it.
- **`types`** - what a value is. `doc` is one or two sentences; `carrier` is optional.
- **`dims`** - the symbols a shape may use.
- **An edge's `type`** is a declared name with an optional shape: `bit`, `bit[n]`,
  `level[2 x n]`. `data` names the thing and `when` qualifies it; both are optional.
- **A node's `carrier`** colours the card. A zone can carry one too.

Build writes the rest: the edge's label (`mask : bit[n], per slot`), its colour, the
card's colour. On a typed edge `label` and `color` are build's, like geometry - change
the declaration, not the edge. An undeclared type, carrier or shape symbol stops the
build.

A text node with `"role": "key"` is the legend. Leave its text out: build writes it from
the declarations, so a type is explained in one place - its `doc` - and the explanation
is on the canvas.

## Notes

`"role": "note"` marks a card that annotates the diagram instead of taking part in it: a
reference table, a list of rules, the key above. A note is kept out of the flow, fitted
to its own text and set in a column beside the diagram, so adding one moves nothing. It
cannot sit in a zone. An edge to or from a note is drawn but gets no say in the order.

A markdown table belongs in a note: its card is made wide enough for a row to stay on
one line.

A code fence does the same on any card: a fenced line never wraps, so the card is made
as wide as its longest one. Put a formula or a few lines of pseudocode in a fence, one
statement per line; two inline code spans on consecutive lines are joined into one
paragraph and break wherever the card ends.

## Choosing what goes on the canvas

**Zones** earn their place when the grouping is part of the architecture - a trust
boundary, a deployment unit, an ownership line. A zone that just says "the other four
things" costs a box and says nothing.

**Mermaid** goes in a text node as a fenced ` ```mermaid ` block and renders natively.
Reach for it when the relationship is a *process* - a sequence, a state machine, a
retry path. One mermaid node often replaces a dozen cards and edges, and it is the
right call when the ordering matters more than the components.

**Layouts:**

| The diagram is about | `layout` |
|---|---|
| Flow, hierarchy, request path, pipeline | `dagre` (`--direction TB\|BT\|LR\|RL`) |
| Relationships with no clear direction | `force` |
| One thing at the centre and what hangs off it | `radial` |
| Peers with no relationships worth drawing | `grid` |
| A sequence of steps | `linear` |

`dagre`, `force` and `radial` read your edges. With no edges they have nothing to work
with, so use `grid`. A flow runs top to bottom; `--direction BT` builds it upwards and
`LR` or `RL` sideways. A sideways flow widens each gap to fit the labels that cross it,
so it suits a short chain with long labels and gets very wide past six or seven steps.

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
| `has type 'x[n]', but 'x' is not declared in 'types'` | Declare it at the top level, or fix the name. The same goes for a carrier and for a shape symbol in `dims` |
| `has role 'x'` | Only `note` and `key` exist. Leave `role` out for a card in the flow |
| `note 'x' declares 'group'` | A note sits beside the diagram. Drop its `group` |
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
you could not get from `canvas print`.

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
