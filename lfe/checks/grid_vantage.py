"""Use GridVantage OMF's feeder writer and graph conversions on an invented path."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory

from lfe.worker import ASSETS, check


def feeder():
    # This pinned release ends with a Python 2 test driver. Preserve the full
    # original with its notices. Load the preceding functions unchanged in scratch.
    source = ASSETS / "omf" / "feeder.py"
    module, marker, tests = source.read_bytes().partition(b"\ndef _tests():")
    check(marker and b"if __name__" in tests, "omf-source")
    with TemporaryDirectory() as tmp:
        file = Path(tmp) / "feeder.py"
        file.write_bytes(module)
        spec = importlib.util.spec_from_file_location("feeder", file)
        adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
    return adapter


def run():
    return study(4, 2)


def study(path_vertices, separation_after):
    import networkx as nx

    omf = feeder()
    labels = list("ABCDEFGHIJKLMNOPQRST"[:path_vertices])
    tree = {str(i): dict(object="node", name=v, phases="ABCN") for i, v in enumerate(labels)}
    for i, (u, v) in enumerate(zip(labels, labels[1:]), 1):
        tree[str(path_vertices + i)] = {"object": "overhead_line", "name": "line" + str(i),
                                        "from": u, "to": v, "phases": "ABCN", "length": "100"}

    def groups(lines):
        glm = omf.write(tree)
        check(glm.count("object node") == path_vertices and glm.count("object overhead_line") == lines,
              "feeder-write")
        graph = omf.treeToNxGraph(tree)
        directed = omf.treeToDiNxGraph(tree)
        check(set(graph) == set(directed) == set(labels) and graph.number_of_edges() == lines
              and directed.number_of_edges() == lines and nx.is_forest(graph), "graph-conversion")
        check(all(e["attr_dict"]["phases"] == 3 for _, _, e in graph.edges(data=True)), "phase-count")
        components = sorted(sorted(group) for group in nx.connected_components(graph))
        weak = sorted(sorted(group) for group in nx.weakly_connected_components(directed))
        check(components == weak, "directed-conversion")
        return components

    before = groups(path_vertices - 1)
    del tree[omf.nameIndex(tree)["line" + str(separation_after)]]
    after = groups(path_vertices - 2)
    check(before == [labels] and after == [labels[:separation_after], labels[separation_after:]],
          "connectivity")
    return dict(connected=before, separated=after, phases=3, original_lines=path_vertices - 1,
                remaining_lines=path_vertices - 2, directed_agreement=True)
