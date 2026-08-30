# Worked canvases

Four shapes, each a complete file you could build as-is. Geometry is omitted
everywhere - `canvas build` fills it in. Copy the shape, replace the content.

## Contents

- Architecture with zones (`dagre`)
- Knowledge graph (`force`)
- Mind map (`radial`)
- Board (`grid`)
- A mermaid node inside any of them

---

## Architecture with zones - `dagre`

Zones for trust and deployment boundaries; flow top to bottom. Each zone is laid
out internally and then the zones are arranged, so the grouping shapes the diagram
rather than just drawing a box round it.

```json
{
  "layout": "dagre",
  "nodes": [
    {"id": "edge",  "type": "group", "label": "Public edge",   "color": "5"},
    {"id": "core",  "type": "group", "label": "Core services", "color": "6"},
    {"id": "data",  "type": "group", "label": "Data",          "color": "4"},

    {"id": "cdn",     "type": "text", "group": "edge",
     "text": "## CDN\n\nStatic assets and TLS termination."},
    {"id": "gateway", "type": "text", "group": "edge",
     "text": "## API Gateway\n\nRate limiting, request routing."},

    {"id": "auth",    "type": "text", "group": "core",
     "text": "## Auth\n\nIssues and verifies JWTs. Owns the session model."},
    {"id": "orders",  "type": "text", "group": "core",
     "text": "## Orders\n\nCart, checkout, order lifecycle."},

    {"id": "pg",    "type": "text", "group": "data",
     "text": "## Postgres\n\nOrders and invoices. Single writer."},
    {"id": "redis", "type": "text", "group": "data",
     "text": "## Redis\n\nSessions and rate-limit counters. Ephemeral."}
  ],
  "edges": [
    {"fromNode": "cdn",     "toNode": "gateway"},
    {"fromNode": "gateway", "toNode": "auth",   "label": "JWT check"},
    {"fromNode": "gateway", "toNode": "orders"},
    {"fromNode": "orders",  "toNode": "pg"},
    {"fromNode": "auth",    "toNode": "redis"}
  ]
}
```

The flow runs top to bottom. `--direction BT` is the same layering read from the
other end, for a diagram that builds upwards from its foundations.

---

## Knowledge graph - `force`

No hierarchy, so no zones and no direction. Edges carry the relationship; let the
layout find the clusters. Label the edges - an unlabelled relationship graph is
just a hairball.

```json
{
  "layout": "force",
  "nodes": [
    {"id": "parser",   "type": "text", "text": "## Parser\n\nSource to AST."},
    {"id": "resolver", "type": "text", "text": "## Resolver\n\nNames to definitions."},
    {"id": "types",    "type": "text", "text": "## Type checker\n\nAST plus symbols to typed IR."},
    {"id": "codegen",  "type": "text", "text": "## Codegen\n\nTyped IR to bytecode."},
    {"id": "symbols",  "type": "text", "text": "## Symbol table\n\nShared by resolver and checker."}
  ],
  "edges": [
    {"fromNode": "parser",   "toNode": "resolver", "label": "AST"},
    {"fromNode": "resolver", "toNode": "symbols",  "label": "populates"},
    {"fromNode": "types",    "toNode": "symbols",  "label": "reads"},
    {"fromNode": "types",    "toNode": "codegen",  "label": "typed IR"},
    {"fromNode": "resolver", "toNode": "types"}
  ]
}
```

---

## Mind map - `radial`

One centre, branches around it. `--center <id>` pins the middle; without it build
picks the most-connected node.

```json
{
  "layout": "radial",
  "nodes": [
    {"id": "obs",     "type": "text", "color": "6", "text": "# Observability"},
    {"id": "logs",    "type": "text", "text": "## Logs\n\nStructured, one line per request."},
    {"id": "metrics", "type": "text", "text": "## Metrics\n\nRED: rate, errors, duration."},
    {"id": "traces",  "type": "text", "text": "## Traces\n\nSpans across service hops."},
    {"id": "alerts",  "type": "text", "text": "## Alerts\n\nSymptom-based, page-worthy only."}
  ],
  "edges": [
    {"fromNode": "obs", "toNode": "logs"},
    {"fromNode": "obs", "toNode": "metrics"},
    {"fromNode": "obs", "toNode": "traces"},
    {"fromNode": "metrics", "toNode": "alerts", "label": "thresholds"}
  ]
}
```

---

## Board - `grid`

Columns are zones, cards are members, no edges. Colours are conventional here:
`"1"` red, `"2"` orange, `"4"` green.

```json
{
  "layout": "grid",
  "nodes": [
    {"id": "todo",  "type": "group", "label": "Todo",  "color": "1"},
    {"id": "doing", "type": "group", "label": "Doing", "color": "2"},
    {"id": "done",  "type": "group", "label": "Done",  "color": "4"},

    {"id": "retries", "type": "text", "group": "todo",
     "text": "## Retry budget\n\nCap retries per request chain."},
    {"id": "idem",    "type": "text", "group": "doing",
     "text": "## Idempotency keys\n\nCheckout endpoint first."},
    {"id": "tracing", "type": "text", "group": "done",
     "text": "## Trace ids\n\nPropagated through the gateway."}
  ],
  "edges": []
}
```

With one column per zone, pass `--columns 3` so the zones sit side by side rather
than wrapping.

---

## A mermaid node

Any text node whose content is a fenced mermaid block renders as a diagram.
Reach for it when the point is a *process*, not a set of components - build sizes
the node larger automatically once the diagram passes a few lines.

```json
{"id": "checkout-flow", "type": "text", "group": "core",
 "text": "```mermaid\nsequenceDiagram\n  Client->>Gateway: POST /checkout\n  Gateway->>Auth: verify JWT\n  Auth-->>Gateway: ok\n  Gateway->>Orders: create order\n  Orders->>Postgres: INSERT\n  Orders-->>Client: 201\n```"}
```

See [mermaid-patterns.md](mermaid-patterns.md) for syntax and sizing.
