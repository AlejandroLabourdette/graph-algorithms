"""Karp-Miller coverability tree and graph of a Petri net.

The coverability tree is a finite abstraction of the (possibly infinite) reachability set of a
Petri net. Places that can grow without bound are marked with omega (`OMEGA`), which stands for
"arbitrarily many tokens". From the tree we derive the coverability graph, its strongly
connected components, the boundedness of every place, and whether the net is live and reversible.
"""

import math
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property

from graph_algorithms.graph import DirectedGraph
from graph_algorithms.petri import PetriNet
from graph_algorithms.simplex import maximize
from graph_algorithms.tarjan import strongly_connected_components

# Omega behaves like an infinite number of tokens: omega >= n, omega - n = omega, omega + n = omega.
OMEGA = math.inf

type Tokens = int | float
type OmegaMarking = tuple[Tokens, ...]


def format_tokens(tokens: Tokens) -> str:
    return "ω" if tokens == OMEGA else str(tokens)


def format_marking(marking: OmegaMarking) -> str:
    return "(" + ", ".join(map(format_tokens, marking)) + ")"


def covers(marking: OmegaMarking, other: OmegaMarking) -> bool:
    """`marking` covers `other`: at least as many tokens in every place (ω covers any count)."""
    return all(tokens >= others for tokens, others in zip(marking, other, strict=True))


@dataclass(frozen=True)
class Acceleration:
    """Places turned into omega because a new marking strictly covers an ancestor's marking."""

    ancestor: int
    places: tuple[int, ...]


@dataclass(frozen=True)
class TreeNode:
    """A node of the coverability tree.

    `parent` and `transition` describe the arc that created the node (both None for the root).
    A node whose marking already appears in an earlier node has `duplicate_of` set to that
    node's id and is a leaf: it is not expanded.
    """

    id: int
    marking: OmegaMarking
    parent: int | None
    transition: str | None
    duplicate_of: int | None
    accelerations: tuple[Acceleration, ...]

    @property
    def is_duplicate(self) -> bool:
        return self.duplicate_of is not None


@dataclass(frozen=True)
class CoverabilityTree:
    """Karp-Miller coverability tree; node ids are creation order."""

    places: tuple[str, ...]
    transitions: tuple[str, ...]
    nodes: tuple[TreeNode, ...]

    @cached_property
    def _children_by_parent(self) -> dict[int, list[TreeNode]]:
        index: dict[int, list[TreeNode]] = {}
        for node in self.nodes:
            if node.parent is not None:
                index.setdefault(node.parent, []).append(node)
        return index

    def children(self, node_id: int) -> list[TreeNode]:
        """Children of `node_id` in creation order (the index is built once per tree)."""
        return list(self._children_by_parent.get(node_id, ()))

    def path_to(self, node_id: int) -> list[TreeNode]:
        """Nodes from the root to `node_id`, both included."""
        path: list[TreeNode] = []
        current: int | None = node_id
        while current is not None:
            node = self.nodes[current]
            path.append(node)
            current = node.parent
        path.reverse()
        return path


def accelerate(
    marking: OmegaMarking, ancestors: list[TreeNode]
) -> tuple[OmegaMarking, list[Acceleration]]:
    """Replace by omega every place in which `marking` grows over an ancestor.

    `ancestors` is the path from the root, root first. `marking` is compared with each of them,
    nearest first, so the ancestor that gets reported is the closest one that is covered. When
    `marking` covers an ancestor's marking (>= in every place) and differs from it, the places
    where it is strictly greater can be pumped as often as we like, so they become omega.
    Turning places into omega can make `marking` cover further ancestors, so the comparison
    repeats until nothing changes.
    """
    accelerations: list[Acceleration] = []
    changed = True
    while changed:
        changed = False
        for ancestor in reversed(ancestors):
            old = ancestor.marking
            if marking == old or not covers(marking, old):
                continue
            pumped = tuple(
                p
                for p, (new, before) in enumerate(zip(marking, old, strict=True))
                if new > before and new != OMEGA
            )
            if pumped:
                marking = tuple(OMEGA if p in pumped else n for p, n in enumerate(marking))
                accelerations.append(Acceleration(ancestor.id, pumped))
                changed = True
    return marking, accelerations


class TreeBuilder:
    """Grows the coverability tree of a net one node at a time.

    The root holds the initial marking. `add_child` fires a transition from a node and appends
    the result; it is used both by `build_coverability_tree` (breadth first, every enabled
    transition) and by the interactive mode (the transition the user picks).
    """

    def __init__(self, net: PetriNet) -> None:
        self.net = net
        root = TreeNode(0, net.initial_marking, None, None, None, ())
        self.nodes: list[TreeNode] = [root]
        self._first_with_marking: dict[OmegaMarking, int] = {root.marking: root.id}
        self._child_by_transition: dict[tuple[int, str], TreeNode] = {}

    @property
    def root(self) -> TreeNode:
        return self.nodes[0]

    def child(self, parent: TreeNode, transition: str) -> TreeNode | None:
        """The child already created by firing `transition` from `parent`, if any."""
        return self._child_by_transition.get((parent.id, transition))

    def add_child(self, parent: TreeNode, transition: str) -> TreeNode:
        """Fire `transition` from `parent` and append the resulting node.

        The new marking is compared with the path from the root to introduce omegas
        (`accelerate`). If it already appears in a node created earlier the child is a
        duplicate; otherwise it becomes the node that later markings are compared against.
        """
        marking = self.net.fire(parent.marking, transition)
        marking, accelerations = accelerate(marking, self._path(parent))
        duplicate_of = self._first_with_marking.get(marking)
        child = TreeNode(
            len(self.nodes), marking, parent.id, transition, duplicate_of, tuple(accelerations)
        )
        self.nodes.append(child)
        self._child_by_transition[(parent.id, transition)] = child
        if duplicate_of is None:
            self._first_with_marking[marking] = child.id
        return child

    def tree(self) -> CoverabilityTree:
        return CoverabilityTree(self.net.places, self.net.transitions, tuple(self.nodes))

    def _path(self, node: TreeNode) -> list[TreeNode]:
        path = [node]
        while path[-1].parent is not None:
            path.append(self.nodes[path[-1].parent])
        path.reverse()
        return path


def build_coverability_tree(net: PetriNet) -> CoverabilityTree:
    """Build the Karp-Miller coverability tree of `net`, breadth first.

    Every enabled transition of an expanded node creates a child. A child whose marking
    already appears in a node created earlier is a duplicate: it is kept in the tree as a leaf
    and is not expanded.
    """
    builder = TreeBuilder(net)
    queue = deque([builder.root])

    while queue:
        node = queue.popleft()
        for transition in net.transitions:
            if not net.is_enabled(node.marking, transition):
                continue
            child = builder.add_child(node, transition)
            if not child.is_duplicate:
                queue.append(child)

    return builder.tree()


def vertex_name(vertex: int) -> str:
    return f"M{vertex}"


@dataclass(frozen=True)
class CoverabilityGraph:
    """Coverability graph: the tree with equal markings merged.

    Vertices are the tree nodes that are not duplicates (named after their node id) and
    `edges` are `(source, transition, target)` triples between those ids.
    """

    places: tuple[str, ...]
    transitions: tuple[str, ...]
    markings: dict[int, OmegaMarking]
    edges: tuple[tuple[int, str, int], ...]
    initial: int = 0

    @cached_property
    def _successors_by_vertex(self) -> dict[int, list[int]]:
        index: dict[int, list[int]] = {vertex: [] for vertex in self.markings}
        for source, _, target in self.edges:
            index[source].append(target)
        return index

    @cached_property
    def _predecessors_by_vertex(self) -> dict[int, list[int]]:
        index: dict[int, list[int]] = {vertex: [] for vertex in self.markings}
        for source, _, target in self.edges:
            index[target].append(source)
        return index

    @cached_property
    def is_bounded(self) -> bool:
        """Bounded when no marking has an omega; the graph is then the reachability graph."""
        return all(OMEGA not in marking for marking in self.markings.values())

    @cached_property
    def self_loops(self) -> frozenset[int]:
        """Vertices with an arc to themselves."""
        return frozenset(source for source, _, target in self.edges if source == target)

    def successors(self, vertex: int) -> list[int]:
        """Targets of the arcs leaving `vertex` (the index is built once per graph)."""
        return list(self._successors_by_vertex[vertex])

    def predecessors(self, vertex: int) -> list[int]:
        """Sources of the arcs entering `vertex` (the index is built once per graph)."""
        return list(self._predecessors_by_vertex[vertex])

    def to_directed_graph(self) -> DirectedGraph:
        graph = DirectedGraph()
        for vertex in self.markings:
            graph.add_vertex(vertex_name(vertex))
        for source, _, target in self.edges:
            graph.add_edge(vertex_name(source), vertex_name(target))
        return graph


def build_coverability_graph(tree: CoverabilityTree) -> CoverabilityGraph:
    """Merge the nodes of `tree` that share a marking into a graph."""
    markings = {node.id: node.marking for node in tree.nodes if not node.is_duplicate}
    edges = tuple(
        (node.parent, node.transition, node.duplicate_of if node.is_duplicate else node.id)
        for node in tree.nodes
        if node.parent is not None and node.transition is not None
    )
    return CoverabilityGraph(tree.places, tree.transitions, markings, edges)


def coverability_components(graph: CoverabilityGraph) -> list[list[int]]:
    """Strongly connected components of the coverability graph (Tarjan), as vertex ids.

    The components are in topological order: every arc between two components goes from an
    earlier one to a later one. Every marking is reachable from the initial marking, so the
    first component is the one that contains it and the terminal components come last.
    Tarjan's algorithm emits them in the opposite order, so the list is reversed.
    """
    ids = {vertex_name(vertex): vertex for vertex in graph.markings}
    components = strongly_connected_components(graph.to_directed_graph())
    components.reverse()
    return [[ids[name] for name in component] for component in components]


def is_cyclic_component(graph: CoverabilityGraph, component: list[int]) -> bool:
    """A component is cyclic when it has several vertices or a vertex with a self-loop."""
    return len(component) > 1 or component[0] in graph.self_loops


def terminal_components(graph: CoverabilityGraph, components: list[list[int]]) -> list[list[int]]:
    """Components with no arc leaving them: once reached, the net never leaves them."""
    component_of = {vertex: i for i, component in enumerate(components) for vertex in component}
    with_exit = {
        component_of[source]
        for source, _, target in graph.edges
        if component_of[source] != component_of[target]
    }
    return [component for i, component in enumerate(components) if i not in with_exit]


def dead_markings(graph: CoverabilityGraph) -> list[int]:
    """Vertices without outgoing arcs: markings in which no transition is enabled."""
    with_successors = {source for source, _, _ in graph.edges}
    return [vertex for vertex in graph.markings if vertex not in with_successors]


def place_bounds(graph: CoverabilityGraph) -> dict[str, int | None]:
    """Bound of every place: the most tokens it ever holds, or None when it is unbounded.

    A place is unbounded exactly when omega appears in it in some marking of the graph.
    """
    bounds: dict[str, int | None] = {}
    for p, place in enumerate(graph.places):
        highest = max(marking[p] for marking in graph.markings.values())
        bounds[place] = None if highest == OMEGA else int(highest)
    return bounds


def is_bounded(bounds: dict[str, int | None]) -> bool:
    """A net is bounded when none of its places is unbounded."""
    return all(bound is not None for bound in bounds.values())


def net_bound(bounds: dict[str, int | None]) -> int | None:
    """Smallest k such that the net is k-bounded (no place ever holds more than k tokens).

    None when the net is unbounded.
    """
    if not is_bounded(bounds):
        return None
    return max((bound for bound in bounds.values() if bound is not None), default=0)


# The analyses below rely on two properties of the coverability graph, valid for every net:
# every vertex covers some reachable marking, and every firing sequence from a reachable marking
# is a path from any vertex that covers it, each vertex on the way covering the marking reached.
# So what cannot happen from a vertex cannot happen from the marking it covers, and a negative
# answer is always sound. A positive one is exact when the net is bounded, since the graph is
# then the reachability graph. When it is unbounded the graph over-approximates the reachable
# markings (an omega never runs out) and a positive answer is the one the graph gives.


def dead_transitions(graph: CoverabilityGraph) -> list[str]:
    """Transitions that label no arc: they are never enabled in any reachable marking."""
    fired = {transition for _, transition, _ in graph.edges}
    return [transition for transition in graph.transitions if transition not in fired]


def non_live_transitions(
    graph: CoverabilityGraph, components: list[list[int]]
) -> dict[str, list[int]]:
    """Transitions that are not live, each with the indices of the terminal components without it.

    A transition is live when, from every reachable marking, some continuation fires it. The net
    never leaves a terminal component once it enters it, so a transition that labels no arc
    inside a terminal component can never fire again after reaching it.
    """
    missing: dict[str, list[int]] = {}
    terminal = {tuple(component) for component in terminal_components(graph, components)}
    for i, component in enumerate(components):
        if tuple(component) not in terminal:
            continue
        inside = set(component)
        fired = {
            transition
            for source, transition, target in graph.edges
            if source in inside and target in inside
        }
        for transition in graph.transitions:
            if transition not in fired:
                missing.setdefault(transition, []).append(i)
    return {t: missing[t] for t in graph.transitions if t in missing}


def is_live(graph: CoverabilityGraph, components: list[list[int]]) -> bool:
    """The net is live when every transition is live (see `non_live_transitions`).

    Exact for a bounded net; for an unbounded one a positive answer comes from the graph.
    """
    return not non_live_transitions(graph, components)


def exceeds_growing_token_sum(net: PetriNet, marking: OmegaMarking, initial: OmegaMarking) -> bool:
    """Whether `marking` is above `initial` in some weighted token sum that never decreases.

    The sum is `y . M` with weights `y >= 0` such that firing any transition `t` never lowers it:
    `y . (Post[:, t] - Pre[:, t]) >= 0`. Once a reachable marking is above the initial marking in
    such a sum, the initial marking is never reached again. The weights are searched with linear
    programming, scaled to at most 1. An omega place holds as many tokens as needed, so a
    positive weight on it is enough; otherwise the finite places have to make the sum larger.
    """
    places = range(len(net.places))
    rows = [
        [Fraction(net.pre[p][t] - net.post[p][t]) for p in places]
        for t in range(len(net.transitions))
    ]
    rows += [[Fraction(int(p == q)) for q in places] for p in places]
    limits = [Fraction(0)] * len(net.transitions) + [Fraction(1)] * len(net.places)
    omega = [marking[p] == OMEGA for p in places]
    if any(omega) and maximize([Fraction(int(o)) for o in omega], rows, limits) > 0:
        return True
    # No admissible weights touch an omega place here, so those places do not count.
    growth = [Fraction(0) if o else Fraction(marking[p] - initial[p]) for p, o in enumerate(omega)]
    return maximize(growth, rows, limits) > 0


def vertices_not_returning(graph: CoverabilityGraph, net: PetriNet) -> list[int]:
    """Vertices that cover reachable markings from which the initial marking is not reachable.

    Two reasons are sound for any net. A vertex from which no path reaches a vertex that covers
    the initial marking (found by searching backwards from those vertices). Or a vertex above the
    initial marking in a weighted token sum that never decreases (`exceeds_growing_token_sum`).
    The second reason matters for unbounded nets, where an omega covers the initial marking.
    """
    initial = graph.markings[graph.initial]
    returning = {vertex for vertex, marking in graph.markings.items() if covers(marking, initial)}
    queue = deque(returning)
    while queue:
        for source in graph.predecessors(queue.popleft()):
            if source not in returning:
                returning.add(source)
                queue.append(source)
    return [
        vertex
        for vertex, marking in graph.markings.items()
        if vertex not in returning or exceeds_growing_token_sum(net, marking, initial)
    ]


def is_reversible(graph: CoverabilityGraph, net: PetriNet) -> bool:
    """The net is reversible when the initial marking is reachable from every reachable marking.

    In a bounded net this means that the coverability graph is strongly connected. Exact for a
    bounded net; for an unbounded one a positive answer comes from the graph.
    """
    return not vertices_not_returning(graph, net)
