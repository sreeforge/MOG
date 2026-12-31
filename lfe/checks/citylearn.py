"""Replay the six-hour reference schedule and independently check a lossy cycle."""
import math

from lfe.worker import check


def cycle(power, efficiency):
    from citylearn.base import EpisodeTracker
    from citylearn.energy_model import StorageDevice

    episode = EpisodeTracker(0, len(power))
    episode.next_episode(len(power) + 1, False, False, 7)
    store = StorageDevice(capacity=16000., initial_soc=0.375, loss_coefficient=0.,
                          efficiency=efficiency, episode_tracker=episode, random_seed=7)
    store.reset()
    energy = [6000]
    for step in power:
        store.next_time_step()
        store.charge(float(step))
        measured = float(store.soc[store.time_step]) * store.capacity
        expected = energy[-1] + (step * math.sqrt(efficiency) if step >= 0
                                 else step / math.sqrt(efficiency))
        check(abs(measured - expected) < .01, "energy-balance")
        energy.append(round(measured))
    return energy


def run():
    flows = [-2000, 8000, 4000, -8000, -4000, 2000]
    energy = cycle(flows, 1.)
    lossy = cycle([1000, -810], 0.81)
    check(lossy == [6000, 6900, 6000], "roundtrip-loss")
    return dict(power_kw=flows, energy_kwh=energy, lossy_cycle_kwh=lossy)


def study(power_kw):
    return dict(power_kw=power_kw, energy_kwh=cycle(power_kw, 1.0))
