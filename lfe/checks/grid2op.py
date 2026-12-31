"""Run an offline, fixed, do-nothing transition on the supplied educational case."""
import math
import os

from lfe.worker import architecture, check


def run():
    return study(1)


def study(simulation_steps):
    # Pandapower groups buses with NumPy argsort. Some emulated x86 CPUs
    # advertise AVX2 but cannot execute this sorting path reliably.
    if architecture() == "amd64":
        os.environ["NPY_DISABLE_CPU_FEATURES"] = "AVX2"
    import grid2op

    with grid2op.make("educ_case14_storage", test=True) as env:
        env.set_id(0)
        env.seed(7)
        start = env.reset()
        for number in range(1, simulation_steps + 1):
            step, _, done, info = env.step(env.action_space({}))
            check(not info["exception"] and not done and step.current_step == start.current_step + number
                  and all(map(math.isfinite, step.rho)), "reset-or-step")
        check(env.n_sub == 14 and env.n_storage == 2 and all(map(math.isfinite, step.rho)),
              "case-or-loading")
        return dict(substations=int(env.n_sub), storage_units=int(env.n_storage),
                    branches=int(env.n_line), step=int(step.current_step),
                    total_demand_mw=round(float(step.load_p.sum()), 3))
