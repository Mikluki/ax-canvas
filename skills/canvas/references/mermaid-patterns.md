# Mermaid Patterns for Canvas Text Nodes

Mermaid renders natively in Obsidian canvas text nodes. Wrap the code in a fenced block
inside a text node's `text` field.

```json
{
  "id": "text-diagram-1744032823",
  "type": "text",
  "text": "```mermaid\ngraph LR\n    A[Start] --> B[Process]\n    B --> C[End]\n```",
  "x": 0, "y": 0,
  "width": 500, "height": 400,
  "color": "5"
}
```

## Sizing

Mermaid renders inside the node bounds and Obsidian does not auto-resize. Undersize the
node and the diagram clips.

- Minimum 500x400.
- 7+ nodes: 600-700 wide, 500-600 tall.
- Add 40-60px of height for any heading text above the block.
- Keep diagrams under 30 elements - they re-render on every zoom and pan.
- Use color `"5"` to distinguish diagram nodes from text cards.

## Diagram Types

### Flowchart (graph) - 500x400

```mermaid
graph TD
    A[Input] --> B{Decision}
    B -->|Yes| C[Process A]
    B -->|No| D[Process B]
    C --> E[Output]
    D --> E
```

### Sequence - 500x350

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

### State - 500x350

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Review
    Review --> Approved
    Review --> Draft : Revisions
    Approved --> Published
    Published --> [*]
```

### Entity-Relationship - 600x400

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
