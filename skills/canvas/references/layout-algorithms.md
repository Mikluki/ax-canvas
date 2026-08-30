# Layout algorithms

What each algorithm does, for when a canvas comes out wrong. The choice of
algorithm is in SKILL.md; the flags are in `canvas build --help`.

## Contents

- How groups are handled (applies to every algorithm)
- dagre, force, radial, grid, linear
- Sizing
- Why a rebuild never moves anything

## Groups come first

Every algorithm runs twice. Each group's members are laid out among themselves
using only the edges *between those members*; the group then becomes a single box
sized around them; finally the boxes and any ungrouped nodes are laid out
together, with every edge lifted to the level of the box containing its endpoint.

So an edge from a node in `edge` to a node in `core` becomes an edge from the
`edge` box to the `core` box at the top level. Two edges between the same pair of
boxes count once.

This is why grouping changes the shape of a diagram rather than just drawing a
rectangle on it. It is also why zones never overlap: they are positioned as boxes,
not fitted around scattered members after the fact.

## dagre

Layered flow. Nodes with no incoming edge start at layer 0; every edge pushes its
target one layer deeper. Back edges are cut before layering - found by a depth-first
walk in input order, so the same graph always loses the same ones - which is what
lets "longest path" mean anything on a graph with a feedback loop in it. A cut edge
is still drawn; it just gets no say in what comes before what.

Within a layer, nodes are ordered by the average position of their predecessors
(two passes) to reduce crossings, then packed along the cross axis and centred.
Layers clear the tallest node in the layer before them.

`--direction TB|BT` picks which end the flow starts from; `BT` is the same layering
read upwards. The axis is always vertical. A horizontal flow has to fit every edge
label into the channel between two layers, where a vertical one lets the same label
spread sideways across the gap between columns for nothing.

## force

Spring embedding: every pair repels, every edge attracts, cooling over
`--iterations` (default 100).

Seeded deterministically - starting positions come from each node's index, not
from a random number generator - so the same file always produces the same layout.
That matters because build rewrites coordinates on every run; a seedless force
layout would make every rebuild a spurious diff.

Force can leave nodes overlapping, so a separation pass runs afterwards. If it
cannot untangle them, build fails rather than writing an unreadable canvas.

## radial

Rings by graph distance from a centre. `--center <id>` names the middle; otherwise
it is the most-connected node, ties broken by file order.

Each ring's radius is the larger of "clears the ring inside it" and "long enough
that the ring's own circumference fits its members side by side", so a wide ring
pushes outward instead of overlapping itself. Nodes unreachable from the centre go
one ring beyond everything else.

## grid

Rows and columns; edges ignored. Columns default to the square root of the node
count, clamped to 6. `--columns N` overrides - worth setting for a board, where
one column per zone is the point.

Cells are sized to the largest node and each node is centred in its cell, so mixed
sizes still read as a grid.

## linear

One row (`--axis horizontal`, the default) or column. With edges, nodes are
ordered by flow depth; without, by file order.

## Sizing

Text height is estimated from the content: characters per line at roughly 7.5px
each, 24px per wrapped line, plus card padding, floored at 120px. These are
estimates for Obsidian's default theme - close enough that cards do not clip, not
exact.

Width is a layout choice and an explicit `width` is honoured. Height is not: a
card's height is recomputed from its text on every build, so editing the text
resizes the card and it can never end up smaller than what it holds. Setting a
`height` on a text node has no effect - it is overwritten.

That asymmetry exists because build writes its output back into the same file.
A stored height is almost always the previous build's derived value rather than
an author's decision, and honouring it would mean an edited card silently
clipped its own text.

Two kinds keep a stored height, because it cannot be recovered from the text:
an image, whose height came from measuring the file, and a mermaid node, whose
box is a judgement the line-count heuristic cannot make for you. Both accept an
explicit `width` and `height`.

Mermaid nodes get a fixed box, larger once the diagram passes seven non-blank
lines. Images are measured and scaled to fit a 420px long side, preserving the
real aspect ratio.

## Why a rebuild never moves anything

Every algorithm is a pure function of the node set, the edges and the flags. Ids
are derived from content rather than from a clock. So building a file that has
already been built produces a byte-identical file, and `git diff` after a rebuild
is empty unless you actually changed something.
