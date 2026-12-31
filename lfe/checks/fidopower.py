"""Use FIDOpower's native graph and PYPOWER conversion on its small test network."""
from lfe.worker import ASSETS, check


def run():
    return study(100)


def study(four_bus_load_pct):
    import gld_pypower
    import numpy as np

    model = gld_pypower.Model(str(ASSETS / "data/case.json"))
    matrix = model.graphLaplacian()
    check(matrix.shape == (4, 4) and np.allclose(matrix, matrix.T)
          and np.allclose(matrix.sum(axis=1), 0) and np.linalg.matrix_rank(matrix) == 3,
          "graph-laplacian")
    case = model.as_case()
    case["bus"][:, 2:4] *= four_bus_load_pct / 100
    solution, success = model.runpf(casedata=case, VERBOSE=0, OUT_ALL=0)
    demand = solution["bus"][:, 2].sum()
    generated = solution["gen"][:, 1].sum()
    losses = (solution["branch"][:, 13] + solution["branch"][:, 15]).sum()
    check(success and abs(demand - 5 * four_bus_load_pct) < 1e-6 and losses > 0 and abs(generated - demand - losses) < 1e-5, "real-power-balance")
    return dict(buses=len(matrix), branches=len(solution["branch"]), demand_mw=round(float(demand), 5),
                generation_mw=round(float(generated), 5), losses_mw=round(float(losses), 5))
