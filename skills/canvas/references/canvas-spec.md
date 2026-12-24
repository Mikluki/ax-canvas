# Obsidian Canvas JSON Specification

The JSON Canvas schema: what a node or an edge may carry, and what Obsidian does
with it. Reach for it when you need a field SKILL.md does not cover.

Nothing geometric is here, because nothing geometric is yours. Positions, widths,
heights, ids, the 20px grid and array order are all computed by `canvas build` from
your text on every run, and a value you write into any of them is overwritten. The
fields below are the ones you author.

Canvas files are JSON with two top-level keys: `nodes` (array) and `edges` (array).
Obsidian reads and writes them as UTF-8 JSON files with `.canvas` extension.

## Contents

- The fields this skill adds (`group`, `layout` and its knobs)
- Node types: common fields, text, file, group (zone), link
- Edges
- Undocumented behaviors
- Full example: architecture flow

The colour codes are in SKILL.md, next to the advice on using them.

Aligns with [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/).

## The fields this skill adds

- **`group`** on a content node names the `id` of a group node it belongs to.
- **`layout`** at the top level names the algorithm build should use.
- **`direction`, `columns`, `axis`, `center`, `iterations`** at the top level are that
  algorithm's knobs. Build reads them from here and records whichever the flags set,
  so a layout decision survives into the next session.

- **`carriers`, `dims`, `types`** at the top level are the canvas's own vocabulary for
  what its edges carry. A carrier is a colour (`"2"`) or `{"color", "doc"}`; a type is a
  sentence or `{"carrier", "color", "doc"}`; a dim is a sentence.
- **`type`, `data`, `when`** on an edge say what it carries. `type` is a declared name
  with an optional shape, `bit[n]`. Build writes the edge's `label` and `color` from
  them and overwrites whatever was there.
- **`carrier`** on a node names a declared carrier; build writes the node's `color`.
- **`role`** on a content node is `"note"` or `"key"`. Either keeps the node out of the
  layout's flow and beside the diagram; a key's `text` is written by build from `types`.
- **`cut`** on an edge is build's record that the edge closes a loop and that the
  `fromSide` and `toSide` beside it are build's. Do not write it.

None are in the JSON Canvas spec, which is silent on unknown fields. Obsidian
1.13 preserves them: it captures every field it does not recognise into an
`unknownData` bag on load and spreads that back on save, at node, edge and
document level. So these survive a round-trip through the Obsidian UI. Other
JSON Canvas tools are not obliged to do the same.

Two things Obsidian does *not* preserve, both of which the build treats as
errors: a node whose `type` it does not recognise is never instantiated and is
gone on the next save, and an edge whose endpoints do not both exist is never
built and is gone the same way.

---

## Node Types

### Common Fields (All Nodes)

| Field | Type | Yours? | Notes |
|-------|------|--------|-------|
| `id` | string | optional | Unique within the canvas. Build mints one from the content if you leave it out |
| `type` | string | **yes** | `"text"`, `"file"`, `"link"`, `"group"` |
| `color` | string | optional | Preset `"1"`-`"6"` or hex `"#FF0000"`. See SKILL.md |
| `x`, `y`, `width`, `height` | integer | no | Build's. Required in the built file, computed there, overwritten on every run |

### Text Node

Renders Obsidian Flavored Markdown as a styled card: headings, emphasis, code blocks, tables, wikilinks, callouts, LaTeX, and **Mermaid diagrams**.

```json
{
  "id": "gateway",
  "type": "text",
  "text": "# Heading\n\nParagraph with **bold** and `code`.",
  "color": "6"
}
```

- `text`: markdown string, `\n` for newlines. Change it with `canvas set-text`, which
  takes it decoded on stdin; in the file it is escaped onto one line.
- `color` is optional. Omit for default (no color).

### File Node

Renders an image, PDF, markdown note, or other vault file inline.

```json
{
  "id": "cover",
  "type": "file",
  "file": "assets/example.png"
}
```

- `file`: **vault-relative path** (not absolute, not `~/`). Write `src` instead and build
  copies the image in, measures it and fills `file` for you.
- A file node's width and height are the one geometry build keeps, because they came from
  measuring the image and are not recoverable from anything on the canvas.
- `subpath` (optional): heading or block reference, starts with `#`.
- Supported inline rendering: `.png` `.jpg` `.webp` `.svg` `.pdf` `.md` `.canvas` (and `.gif`/video/audio, rarely useful for diagrams).
- SVG renders as an `<img>` tag - no interactivity, no hover effects. Must include `viewBox` for proper scaling.
- Images use `object-fit: contain`. Not upscaled beyond native resolution.
- No `color` field for file nodes: color is ignored.

### Group Node (Zone)

A labeled rectangular region. It does not clip or own its nodes: containment is bounding
box overlap and nothing more. Moving a group in Obsidian moves everything inside it.

```json
{
  "id": "branding",
  "type": "group",
  "label": "Brand Identity",
  "color": "6",
  "background": "assets/grid-bg.png",
  "backgroundStyle": "cover"
}
```

- `label`: shown at the top of the group box.
- `color`: colors the group border and label.
- `background` (optional): vault-relative path to background image.
- `backgroundStyle` (optional): `"cover"` (fill, crop) | `"ratio"` (fit, preserve) | `"repeat"` (tile).

### Link Node

Renders a web URL as an embedded preview card with Open Graph data.

```json
{
  "id": "karpathy",
  "type": "link",
  "url": "https://github.com/karpathy"
}
```

- `url`: must be a valid `https://` URL.

---

## Edges

Connections between nodes. Rendered as Bezier curves by default.

```json
{
  "id": "e-hub-cidx",
  "fromNode": "hub",
  "toNode": "c-idx",
  "fromSide": "right",
  "fromEnd": "none",
  "toSide": "left",
  "toEnd": "arrow",
  "label": "concepts",
  "color": "5"
}
```

**Required**: `id`, `fromNode`, `toNode`. Everything else is optional.

| Field | Values | Default | Notes |
|-------|--------|---------|-------|
| `fromSide` / `toSide` | `"top"` `"bottom"` `"left"` `"right"` | auto-calculated | Omit for better auto-routing. Build sets both on an edge that closes a loop, to send it round the flow; `canvas export` honours them |
| `fromEnd` | `"none"` `"arrow"` | `"none"` | End-cap on source side |
| `toEnd` | `"none"` `"arrow"` | `"arrow"` | End-cap on target side (asymmetric default!) |
| `label` | string | - | Text shown on the edge. Build's on an edge with a `type` |
| `color` | `"1"`-`"6"` or hex | - | Edge color. Build's on an edge with a `type` |

---

## Colors

The six codes and what they are for are in SKILL.md. Colors are strings, not
integers: `"1"` not `1`. A `#hex` value works too. Omit `color` for the default.
The presets map to CSS variables (`--canvas-color-1` .. `-6`), so the exact RGB is
theme-dependent.

---

## Undocumented Behaviors

These are not in the JSON Canvas 1.0 spec but are confirmed Obsidian behaviors:

1. **Z-index = array order**: the first node in `nodes` renders at the bottom, the last on top, and selecting a card in Obsidian moves it to the end. Build sorts groups to the front for you, so a zone never paints over its own members. The order you write nodes in does not matter.
2. **Group containment is spatial only**: there is no parent-child relationship in the JSON. A node is inside a group when its coordinates fall within the group's box. Build works the other way round - it reads your `group` field and *places* the node to match - so membership is what you declared, never what the geometry implies.
3. **Canvas links don't create backlinks**: edges are visual-only and do not appear in Graph View.

---

## Full Example: Architecture Flow

What you write. Build fills in every coordinate and both group boxes.

````json
{
  "layout": "dagre",
  "direction": "TB",
  "nodes": [
    {"id": "edge-zone", "type": "group", "label": "Edge", "color": "5"},
    {"id": "core", "type": "group", "label": "Core Services", "color": "6"},

    {"id": "gateway", "type": "text", "group": "edge-zone", "color": "5",
     "text": "## API Gateway\n\nTLS termination, rate limiting, JWT validation."},
    {"id": "router", "type": "text", "group": "edge-zone", "color": "5",
     "text": "## Router\n\nPath-based dispatch to core services."},

    {"id": "orders", "type": "text", "group": "core", "color": "6",
     "text": "## Order Service\n\nWrites to Postgres, emits `order.created`."},
    {"id": "billing", "type": "text", "group": "core", "color": "6",
     "text": "## Billing Service\n\nConsumes `order.created`, calls Stripe."},

    {"id": "flow", "type": "text",
     "text": "```mermaid\nflowchart LR\n  C[Client] --> G[Gateway]\n  G --> R[Router]\n  R --> O[Orders]\n  O -->|order.created| B[Billing]\n```"}
  ],
  "edges": [
    {"fromNode": "gateway", "toNode": "router"},
    {"fromNode": "router", "toNode": "orders"},
    {"fromNode": "orders", "toNode": "billing", "label": "order.created", "color": "3"}
  ]
}
````
