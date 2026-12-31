"""Batch and restore grid data with EnerGNN's graph API. No training or inference."""
from lfe.worker import check


def run():
    return study(400)


def study(line_milliohm):
    import numpy as np
    from energnn.graph.graph import Graph, collate_graphs, separate_graphs
    from energnn.graph.hyper_edge_set import HyperEdgeSet

    def grid(r):
        lines = HyperEdgeSet.from_dict(port_dict={"origin": np.array([0, 1]),
                                                 "end": np.array([1, 2])},
                                       feature_dict={"ohms": np.array([.12, r])})
        return Graph.from_dict(hyper_edge_set_dict={"line": lines}, n_addresses=3)

    ohms = [line_milliohm / 1000, (line_milliohm + 200) / 1000]
    graphs = separate_graphs(collate_graphs([grid(r) for r in ohms]))
    resistances = []
    for graph, r in zip(graphs, ohms, strict=True):
        line = graph.hyper_edge_sets["line"]
        check(graph.n_addresses == 3 and np.array_equal(line.port_dict["end"], [1, 2])
              and np.allclose(line.feature_dict["ohms"], [.12, r]), "graph-round-trip")
        resistances.append([round(float(x), 3) for x in line.feature_dict["ohms"]])
    return dict(graphs=len(graphs), addresses=3, branch_r_ohm=resistances)
