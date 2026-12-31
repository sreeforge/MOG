"""Only the SEAPATH timestamp analysis functions run here. No packet capture or host access."""
from lfe.worker import check


def run():
    return study([8, 10, 9, 7])


def study(latency_us):
    import numpy as np
    from sv_timestamp_analysis import compute_latency, compute_pacing

    sent = np.array([[0, 0, 0, 0], [1, 2, 3, 4], [1000, 1250, 1500, 1750]])
    received = sent.copy()
    received[2] += latency_us
    latency, drops = compute_latency([sent], [received])
    pacing, = compute_pacing([sent])
    check(drops == 0 and list(latency[0]) == latency_us and list(pacing) == [250] * 3,
          "timestamp-difference")
    remaining, lost = compute_latency([sent], [received[:, [0, 2, 3]]])
    check(lost == 1 and list(remaining[0]) == latency_us[:1] + latency_us[2:], "missing-sample")
    return dict(pacing_us=pacing.tolist(), latency_us=list(map(int, latency[0])),
                missing_count=int(lost), matched_latency_us=list(map(int, remaining[0])))
