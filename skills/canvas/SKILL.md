---
name: canvas
description: Build Obsidian Canvas diagrams - architecture, system flows, knowledge graphs, mind maps, boards.
argument-hint: "[what to diagram, or a path/to/file.canvas]"
disable-model-invocation: true
allowed-tools:
  - Write
  - Edit
  - Bash(canvas build *)
  - Bash(canvas check *)
  - Bash(canvas export *)
---

# canvas

Build `.canvas` files that open natively in Obsidian.

**You write the canvas file. `canvas build` fills in the geometry.** That is the whole
mechanism. Spend your attention on understanding the system and deciding what the
diagram should say; ids, sizes, positions, the grid, z-order and media are not your
problem.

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
`layout` is optional and defaults to `dagre`; build records whichever it used.

Build is a formatter, not a one-way compiler. It recomputes every coordinate from
scratch, so run it as often as you like: the same file always produces the same result,
and there is nothing to accumulate, back up or undo. Git is the history.

To change anything - text, grouping, an edge, a whole subsystem - edit the file and
build again. There is no add, no delete, no move: the file is the diagram.

## Workflow

```
- [ ] 1. Understand the system well enough to name every node
- [ ] 2. Write the canvas file
- [ ] 3. canvas build
- [ ] 4. Read the result, revise, build again
```

**1. Understand it first.** Read the code, the docs, the description. This is the step
that costs real effort and the only one that decides whether the diagram is any good.
A node called "Service A" means it was skipped.

**2. Write the file** with `Write`, in one pass, with the real content in it. Say what
each component *does*, not just its name - a card reading `## Auth` alone is a label,
not a diagram.

**3. Build.** It reports one line on success and refuses to write on any error, so a
canvas that builds is a canvas Obsidian will open intact.

**4. Read it back** with `Read` if you need to see what you produced; `canvas export`
renders a picture, but that is for the user, not for checking your own work.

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
| Flow, hierarchy, request path, pipeline | `dagre` (`--direction TB\|LR\|BT\|RL`) |
| Relationships with no clear direction | `force` |
| One thing at the centre and what hangs off it | `radial` |
| Peers with no relationships worth drawing | `grid` |
| A sequence of steps | `linear` |

`dagre`, `force` and `radial` read your edges. With no edges they have nothing to work
with, so use `grid`.

## When it goes wrong

| Build says | What to do |
|---|---|
| `points toNode at 'x', which is not a node` | Fix the id. Obsidian silently deletes dangling edges, so this is data loss, not a nit |
| `names group 'x', which is not a group node` | The `group` value must match a group node's `id` |
| `has type 'x'; Obsidian only knows...` | Only `text`, `file`, `link`, `group` exist. Anything else gets dropped on Obsidian's next save |
| `is not valid JSON: line N` | Fix the syntax at that line |
| `could not separate the nodes ... try grid` | `force`/`radial` could not untangle it; switch layout or split the canvas |
| `declares group 'x' but sits outside it` | Only from `--keep-positions`. Rebuild without it |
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
- [references/canvas-spec.md](references/canvas-spec.md) - the JSON Canvas schema, the
  colour reference (which of `"1"`-`"6"` is which), and the coordinate system.
