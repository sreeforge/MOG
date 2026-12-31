"""An implicit Euler storage model independent of the FlexMeasures implementation."""
from pathlib import Path
import tempfile

from lfe.worker import check

PRICES = [100, 10, 20, 120, 90, 40]
MODEL = """model Buffer
  Real energy(start=6, fixed=true, min=4, max=16);
  input Real power(fixed=false, min=-8, max=8);
equation
  der(energy) = power;
end Buffer;
"""


def optimize(folder, reserve, prices):
    import numpy as np
    from rtctools.optimization.collocated_integrated_optimization_problem import (
        CollocatedIntegratedOptimizationProblem,
    )
    from rtctools.optimization.modelica_mixin import ModelicaMixin

    class Buffer(ModelicaMixin, CollocatedIntegratedOptimizationProblem):
        def times(self, variable=None):
            return np.arange(7, dtype=float)

        def constraints(self, ensemble_member):
            rows = super().constraints(ensemble_member)
            rows += [(self.state_at("energy", 6.), 6., 6.), (self.state_at("power", 0.), 0., 0.)]
            if reserve > 4:
                rows += [(self.state_at("energy", t), reserve, 16.) for t in range(1, 6)]
            return rows

        def objective(self, ensemble_member):
            return sum(self.state_at("power", i) * rate for i, rate in enumerate(prices, 1))

    study = Buffer(model_folder=folder)
    check(study.optimize(), "buffer-optimization")
    values = study.extract_results()

    def whole(x):
        check(abs(x - round(x)) < .001, "unexpected-precision")
        return int(round(x))

    energy = [whole(v * 1000) for v in values["energy"]]
    power = [whole(v * 1000) for v in values["power"][1:]]
    check(energy[0] == energy[-1] == 6000 and len(energy) == 7 and len(power) == 6
          and all(reserve * 1000 <= s <= 16000 for s in energy)
          and all(abs(p) <= 8000 and a + p == b for a, p, b in zip(energy, power, energy[1:])),
          "buffer-balance")
    cost = sum(p * price for p, price in zip(power, prices, strict=True)) / 1000
    check(cost == whole(study.objective_value), "buffer-cost")
    if prices == PRICES:
        check(cost == -60 * 6 + 130 * reserve - 70 * 16 - 40 * 8, "reference-minimum")
    return dict(power_kw=power, energy_kwh=energy, reserve_kwh=reserve * 1000,
                net_cost_eur=int(cost))


def run():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Buffer.mo").write_text(MODEL)
        return dict(prices_eur_per_mwh=PRICES, schedules=[optimize(tmp, r, PRICES) for r in (4, 6)])


def study(prices_eur_per_mwh, reserve_mwh):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Buffer.mo").write_text(MODEL)
        return optimize(tmp, reserve_mwh, prices_eur_per_mwh)
