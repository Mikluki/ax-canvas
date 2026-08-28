# Obsidian Canvas JSON Specification

The JSON Canvas schema. You author these files directly, so this is the reference
for what a node may contain - but positions, sizes, ids, the 20px grid and z-order
are filled in by `canvas build`, so leave them out of what you write.

Canvas files are JSON with two top-level keys: `nodes` (array) and `edges` (array).
Obsidian reads and writes them as UTF-8 JSON files with `.canvas` extension.

## Contents

- The two fields this skill adds (`group`, `layout`)
- Coordinate system
- Node types: common fields, text, file, group (zone), link
- Edges
- **Color reference** - which of `"1"`-`"6"` is which color
- Undocumented behaviors
- Full example: architecture flow

Aligns with [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/).

## The two fields this skill adds

- **`group`** on a content node names the `id` of a group node it belongs to.
- **`layout`** at the top level names the algorithm build should use.

Neither is in the JSON Canvas spec, which is silent on unknown fields. Obsidian
1.13 preserves them: it captures every field it does not recognise into an
`unknownData` bag on load and spreads that back on save, at node, edge and
document level. So these survive a round-trip through the Obsidian UI. Other
JSON Canvas tools are not obliged to do the same.

Two things Obsidian does *not* preserve, both of which `canvas check` treats as
errors: a node whose `type` it does not recognise is never instantiated and is
gone on the next save, and an edge whose endpoints do not both exist is never
built and is gone the same way.

**ID format**: Use descriptive IDs with timestamps: `[type]-[content-slug]-[unix-timestamp]` (e.g., `img-cover-1744032823`). Obsidian also accepts 16-character lowercase hex IDs. Both are valid JSON Canvas.

---

## Coordinate System

- **Origin** (0, 0) is the center of the canvas viewport.
- **x increases rightward.** Negative x = left of center.
- **y increases downward.** Negative y = above center: `y: -2400` is *higher up* than `y: -1000`.
- Node `x` and `y` are the **top-left corner** of the node, not the center.
- Obsidian pans to fit all nodes on first open. No saved viewport state.
- **Grid snapping**: Obsidian snaps to ~20px increments. Align generated coordinates to multiples of 20.

---

## Node Types

### Common Fields (All Nodes)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `id` | string | yes | Unique within the canvas |
| `type` | string | yes | `"text"`, `"file"`, `"link"`, `"group"` |
| `x` | integer | yes | Top-left corner x (pixels) |
| `y` | integer | yes | Top-left corner y (pixels) |
| `width` | integer | yes | Width in pixels |
| `height` | integer | yes | Height in pixels |
| `color` | string | no | Preset `"1"`-`"6"` or hex `"#FF0000"` |

### Text Node

Renders Obsidian Flavored Markdown as a styled card: headings, emphasis, code blocks, tables, wikilinks, callouts, LaTeX, and **Mermaid diagrams**.

```json
{
  "id": "text-title-4821",
  "type": "text",
  "text": "# Heading\n\nParagraph with **bold** and `code`.",
  "x": -400, "y": -300, "width": 400, "height": 120, "color": "6"
}
```

- `text`: markdown string. Use `\n` for newlines.
- Minimum readable size: width >= 200, height >= 60.
- `color` is optional. Omit for default (no color).

### File Node

Renders an image, PDF, markdown note, or other vault file inline.

```json
{
  "id": "img-cover-7823",
  "type": "file",
  "file": "_attachments/images/example.png",
  "x": -900, "y": -100, "width": 420, "height": 236
}
```

- `file`: **vault-relative path** (not absolute, not `~/`).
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
  "id": "zone-branding-3391",
  "type": "group",
  "label": "Brand Identity",
  "x": -920, "y": -880, "width": 1060, "height": 290, "color": "6",
  "background": "_attachments/images/grid-bg.png",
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
  "id": "link-karpathy-2233",
  "type": "link",
  "url": "https://github.com/karpathy",
  "x": 200, "y": -300, "width": 400, "height": 120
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
| `fromSide` / `toSide` | `"top"` `"bottom"` `"left"` `"right"` | auto-calculated | Omit for better auto-routing |
| `fromEnd` | `"none"` `"arrow"` | `"none"` | End-cap on source side |
| `toEnd` | `"none"` `"arrow"` | `"arrow"` | End-cap on target side (asymmetric default!) |
| `label` | string | - | Text shown on the edge |
| `color` | `"1"`-`"6"` or hex | - | Edge color |

---

## Color Reference

| Code | Color | Hex (approx) | Use case |
|------|-------|-------------|----------|
| `"1"` | Red / Tomato | #e03e3e | Warnings, archive |
| `"2"` | Orange | #d09035 | Active work |
| `"3"` | Yellow / Gold | #d0a023 | WIP, notes |
| `"4"` | Green / Teal | #448361 | Content, sources |
| `"5"` | Blue / Cyan | #3ea7d3 | Navigation, info |
| `"6"` | Purple / Violet | #9063d2 | Title, identity |

Colors are strings, not integers: `"1"` not `1`. Specific RGB values are theme-dependent. These map to CSS variables (`--canvas-color-1` through `--canvas-color-6`).

Omit `color` entirely for the default (no border color, transparent label).

---

## Undocumented Behaviors

These are not in the JSON Canvas 1.0 spec but are confirmed Obsidian behaviors:

1. **Z-index = array order**: First node in `nodes` array renders at bottom, last on top. Selecting a card moves it to end of array.
2. **Group containment is spatial only**: No parent-child relationship in JSON. If node coordinates fall inside group bounds, it appears inside.
3. **Canvas links don't create backlinks**: Edges are visual-only and do not appear in Graph View.

---

## Full Example: Architecture Flow

Groups first (z-index), edges auto-routed, all coordinates on the 20px grid.

````json
{
  "nodes": [
    {
      "id": "zone-edge",
      "type": "group",
      "label": "Edge",
      "x": -640, "y": -360, "width": 1280, "height": 260, "color": "5"
    },
    {
      "id": "zone-core",
      "type": "group",
      "label": "Core Services",
      "x": -640, "y": -40, "width": 1280, "height": 300, "color": "6"
    },
    {
      "id": "text-gateway-1744032823",
      "type": "text",
      "text": "## API Gateway\n\nTLS termination, rate limiting, JWT validation.",
      "x": -600, "y": -280, "width": 360, "height": 140, "color": "5"
    },
    {
      "id": "text-router-1744032824",
      "type": "text",
      "text": "## Router\n\nPath-based dispatch to core services.",
      "x": -120, "y": -280, "width": 360, "height": 140, "color": "5"
    },
    {
      "id": "text-orders-1744032825",
      "type": "text",
      "text": "## Order Service\n\nWrites to Postgres, emits `order.created`.",
      "x": -600, "y": 40, "width": 360, "height": 160, "color": "6"
    },
    {
      "id": "text-billing-1744032826",
      "type": "text",
      "text": "## Billing Service\n\nConsumes `order.created`, calls Stripe.",
      "x": -120, "y": 40, "width": 360, "height": 160, "color": "6"
    },
    {
      "id": "text-flow-1744032827",
      "type": "text",
      "text": "```mermaid\nflowchart LR\n  C[Client] --> G[Gateway]\n  G --> R[Router]\n  R --> O[Orders]\n  O -->|order.created| B[Billing]\n```",
      "x": 360, "y": 40, "width": 600, "height": 500
    }
  ],
  "edges": [
    {"id": "e-gateway-router-1744032830", "fromNode": "text-gateway-1744032823", "toNode": "text-router-1744032824", "toEnd": "arrow"},
    {"id": "e-router-orders-1744032831", "fromNode": "text-router-1744032824", "toNode": "text-orders-1744032825", "toEnd": "arrow"},
    {"id": "e-orders-billing-1744032832", "fromNode": "text-orders-1744032825", "toNode": "text-billing-1744032826", "toEnd": "arrow", "label": "order.created", "color": "3"}
  ]
}
````
