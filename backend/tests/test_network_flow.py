"""Hardening PR-9 — edge-disjoint path counts are a max-flow VALUE.

``network.flow.edge_disjoint_path_counts`` replaced one full
``nx.maximum_flow`` per node in the MineNetwork redundancy count (rule 70) and
in the capability graph's EMERGENCY_EGRESS route count. The value of a
maximum flow is unique, so the oracle here is the pre-change call itself,
compared on every node of many graphs — including the shapes a mine has
(a tree hanging off one portal, a ladder between a ramp and a shaft,
parallel physical edges, an unreachable pocket).
"""

from __future__ import annotations

import random
from itertools import pairwise

import networkx as nx
import pytest

from minegen.network.flow import edge_disjoint_path_counts

SINK = "__SURFACE__"


def _reference(cap: nx.Graph[str], targets: list[str]) -> dict[str, int]:
    """The pre-change formulation: a fresh full maximum flow per node."""
    out: dict[str, int] = {}
    for node in targets:
        if not nx.has_path(cap, node, SINK):
            out[node] = 0
            continue
        flow, _ = nx.maximum_flow(cap, node, SINK, capacity="capacity")
        out[node] = int(flow)
    return out


def _capacity_graph(edges: list[tuple[str, str]], surface: list[str]) -> nx.Graph[str]:
    cap: nx.Graph[str] = nx.Graph()
    for u, v in edges:
        cap.add_node(u)
        cap.add_node(v)
        if cap.has_edge(u, v):
            cap[u][v]["capacity"] += 1  # a parallel physical edge
        else:
            cap.add_edge(u, v, capacity=1)
    cap.add_node(SINK)
    for s in surface:
        cap.add_edge(SINK, s, capacity=len(edges) + 1)
    return cap


def _random_mine(seed: int) -> tuple[nx.Graph[str], list[str]]:
    rng = random.Random(seed)
    n = rng.randint(4, 60)
    names = [f"N{i:02d}" for i in range(n)]
    edges = [(names[rng.randrange(i)], names[i]) for i in range(1, n)]  # a spanning tree
    for _ in range(rng.randint(0, n)):  # loops, ladders and parallel edges
        a, b = rng.sample(names, 2)
        edges.append((a, b))
    pocket = [f"X{i}" for i in range(rng.randint(0, 3))]  # not connected to the surface
    edges += list(pairwise(pocket))
    surface = rng.sample(names, rng.randint(1, min(3, n)))
    cap = _capacity_graph(edges, surface)
    for x in pocket:
        cap.add_node(x)
    targets = [x for x in [*names, *pocket] if x not in surface]
    rng.shuffle(targets)
    return cap, targets


@pytest.mark.parametrize("seed", range(60))
def test_counts_equal_one_full_maximum_flow_per_node(seed: int) -> None:
    cap, targets = _random_mine(seed)
    counts = edge_disjoint_path_counts(cap, targets, SINK)
    assert counts == _reference(cap, targets)
    assert list(counts) == targets  # the caller's order, as before
    assert all(isinstance(v, int) for v in counts.values())


def test_the_shapes_a_mine_has() -> None:
    # one decline: a chain off the portal — one way out everywhere
    chain = _capacity_graph([("P", "A"), ("A", "B"), ("B", "C")], ["P"])
    assert edge_disjoint_path_counts(chain, ["A", "B", "C"], SINK) == {"A": 1, "B": 1, "C": 1}
    # ramp + shaft joined on two levels: two ways out between the joins, one
    # in the dead end below
    ladder = _capacity_graph(
        [
            ("P", "R1"),
            ("R1", "R2"),
            ("R2", "R3"),
            ("S", "T1"),
            ("T1", "T2"),
            ("R1", "T1"),
            ("R2", "T2"),
        ],
        ["P", "S"],
    )
    assert edge_disjoint_path_counts(ladder, ["R1", "R2", "R3", "T1", "T2"], SINK) == {
        "R1": 2,
        "R2": 2,
        "R3": 1,
        "T1": 2,
        "T2": 2,
    }
    # parallel physical edges are parallel capacity (rule 69)
    twin = _capacity_graph([("P", "A"), ("P", "A"), ("A", "B")], ["P"])
    assert edge_disjoint_path_counts(twin, ["A", "B"], SINK) == {"A": 2, "B": 1}
    # an unreachable pocket counts zero and never raises
    pocket = _capacity_graph([("P", "A")], ["P"])
    pocket.add_edge("X", "Y", capacity=1)
    assert edge_disjoint_path_counts(pocket, ["A", "X", "Y"], SINK) == {"A": 1, "X": 0, "Y": 0}
    assert edge_disjoint_path_counts(pocket, [], SINK) == {}


def test_repeated_calls_on_one_graph_do_not_leak_flow() -> None:
    # the residual network is shared by every node of one call; a second call
    # over the same capacity graph must still answer from zero flow
    cap, targets = _random_mine(7)
    first = edge_disjoint_path_counts(cap, targets, SINK)
    assert edge_disjoint_path_counts(cap, list(reversed(targets)), SINK) == {
        k: first[k] for k in reversed(targets)
    }
    assert "flow" not in next(iter(cap.edges(data=True)))[2]  # the caller's graph is untouched
