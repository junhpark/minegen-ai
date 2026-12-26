"""Edge-disjoint path counts on a capacity graph.

Shared by the MineNetwork surface-path redundancy (rule 70) and the
capability graph's EMERGENCY_EGRESS route count: both ask, for every
underground node, how many edge-disjoint paths lead to a super-node joined to
every surface node — the VALUE of a maximum flow, nothing else.

The value of a maximum flow is unique, so how it is computed is a cost
choice, never a result choice. Both callers used to run
``nx.maximum_flow`` once per node: a fresh residual network, a full
preflow-push including the phase that turns the preflow into a flow, and a
flow dictionary that was discarded — 483 times for the default mine, and
that was all of the network stage and all of the capability stage (measured:
6.7 s and 5.5 s). Here the residual network is built ONCE and reused (the
algorithm resets it at the start of every call), only the value is asked
for, and augmenting paths replace preflow-push: the counts are small
integers (a mine has one or two ways out), so a handful of breadth-first
searches settle each node.
"""

from __future__ import annotations

from collections.abc import Iterable

import networkx as nx
from networkx.algorithms.flow import build_residual_network, edmonds_karp

CAPACITY = "capacity"


def edge_disjoint_path_counts(
    capacity_graph: nx.Graph[str], targets: Iterable[str], sink: str
) -> dict[str, int]:
    """For every target, the number of edge-disjoint paths to ``sink`` in the
    undirected ``capacity_graph`` (integer ``capacity`` per edge: parallel
    physical edges are parallel capacity). A target with no path to the sink
    counts 0. The result preserves the order of ``targets``."""
    reachable = nx.node_connected_component(capacity_graph, sink)
    residual = build_residual_network(capacity_graph, CAPACITY)
    out: dict[str, int] = {}
    for node in targets:
        if node not in reachable:
            out[node] = 0
            continue
        out[node] = int(
            nx.maximum_flow_value(
                capacity_graph,
                node,
                sink,
                capacity=CAPACITY,
                flow_func=edmonds_karp,
                residual=residual,
            )
        )
    return out
