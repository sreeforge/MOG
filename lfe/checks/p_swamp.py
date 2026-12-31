"""P-SWAMP PMU data models and their UTC and column-width checks."""
from lfe.worker import check


def run():
    return study(10, 50)


def study(nominal_kv, frequency_hz):
    from pswamp_models.pmu.frame import PmuFrame, PmuHeader
    from pydantic import ValidationError

    layout = PmuHeader(station=["Example", "Example"], channel=["A", "A"],
                       measurement=["Magnitude", "Angle"], units=["V", "deg"], data_rate=float(frequency_hz))
    values = [1000. * nominal_kv, 0.]
    fields = dict(timestamp="2025-01-01T00:00:00Z", mRID="example", header=layout)
    frame = PmuFrame(**fields, values=values)
    copy = PmuFrame.model_validate_json(frame.model_dump_json(exclude_computed_fields=True))
    check(copy.header.header_id == layout.header_id and copy.values == values, "frame-roundtrip")
    try:
        PmuFrame(**fields, values=values[:1])
    except ValidationError:
        pass
    else:
        raise ValueError("invalid-column-count")
    return dict(sample_hz=copy.header.data_rate, columns=copy.header.n_columns,
                nominal_v=copy.values[0], width_mismatch_refused=True)
