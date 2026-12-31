"""Use the AINETUS generalization metric on observed synthetic scores only."""
import math
from statistics import mean, variance

from lfe.worker import check


def run():
    return study([90, 100, 110], [75, 80, 85])


def study(reference_scores, shifted_scores):
    from domain_shift_kpis import DsGeneralizationGap, EvalResult

    class Observations:
        def evaluate(self, scores):
            return EvalResult.from_episodes(scores)

    gap = DsGeneralizationGap(Observations(), list(map(float, reference_scores)),
                              list(map(float, shifted_scores)),
                              check_spaces=False)
    result = gap.compute()["agent"]
    # The reward drop has a direction. Both gap metrics measure magnitude.
    drop = mean(reference_scores) - mean(shifted_scores)
    error = math.sqrt((variance(reference_scores) + variance(shifted_scores)) / 3)
    check(math.isclose(result["reward_drop"], drop, abs_tol=1e-10)
          and math.isclose(result["generalization_gap"], abs(drop), abs_tol=1e-10)
          and math.isclose(result["relative_gap"], abs(drop) / mean(reference_scores), abs_tol=1e-10)
          and math.isclose(result["gap_std_error"], error, abs_tol=1e-10), "domain-gap")
    zero = DsGeneralizationGap(Observations(), [0.], [1.], check_spaces=False).compute()["agent"]
    check(zero["relative_gap"] is None and zero["gap_std_error"] is None, "undefined-metric")
    return dict(reference=round(float(result["reference_reward"]), 8),
                shifted=round(float(result["shift_reward"]), 8), drop=round(float(result["reward_drop"]), 8),
                relative=round(float(result["relative_gap"]), 8),
                standard_error=round(result["gap_std_error"], 8), zero_reference=zero["relative_gap"])
