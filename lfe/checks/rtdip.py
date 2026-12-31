"""Construct and round-trip the upstream SDK's AMI usage objects."""
from lfe.worker import check


def run():
    return study([420, 450, 480, 450])


def study(readings_kwh):
    from rtdip_sdk.data_models.meters.ami_meter import Usage
    from rtdip_sdk.data_models.meters.utils.CreateUsageObject import create_usage_vo

    start = 1735689600
    records = []
    for i, reading in enumerate(map(float, readings_kwh)):
        t = start + i * 900
        value = create_usage_vo("site", "electricity", t + 900, t, reading)
        parsed = Usage.parse_raw(value.json())
        check(parsed.Uid == "site" and parsed.IntervalTimestamp == t
              and parsed.Timestamp == t + 900 and parsed.Value == reading, "usage-round-trip")
        records.append(parsed.Value)
    return dict(interval_s=900, interval_start_epoch=start, readings_kwh=records,
                energy_kwh=sum(records))
