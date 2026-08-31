# Mermaid Patterns for Canvas Text Nodes

Mermaid renders natively in Obsidian canvas text nodes. Wrap the code in a fenced block
inside a text node's `text` field.

```json
{
  "id": "request-flow",
  "type": "text",
  "text": "```mermaid\ngraph TD\n    A[Start] --> B[Process]\n    B --> C[End]\n```",
  "color": "5"
}
```

The box is build's: it sizes a mermaid node from the fence, widening for a long line and
growing once the diagram passes seven lines. Write the diagram, not its dimensions.

Two things worth doing anyway:

- Keep a diagram under 30 elements - it re-renders on every zoom and pan.
- Colour `"5"` reads well for a diagram node against text cards.

## Diagram Types

### Flowchart (graph)

```mermaid
graph TD
    A[Input] --> B{Decision}
    B -->|Yes| C[Process A]
    B -->|No| D[Process B]
    C --> E[Output]
    D --> E
```

### Sequence

```mermaid
sequenceDiagram
    participant U as User
    participant S as Server
    participant D as Database
    U->>S: Request
    S->>D: Query
    D-->>S: Results
    S-->>U: Response
```

### State

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Review
    Review --> Approved
    Review --> Draft : Revisions
    Approved --> Published
    Published --> [*]
```

### Entity-Relationship

```mermaid
erDiagram
    USER ||--o{ ORDER : places
    ORDER ||--|{ LINE_ITEM : contains
    PRODUCT ||--o{ LINE_ITEM : "is in"
    USER {
        string name
        string email
    }
    ORDER {
        int id
        date created
    }
```
