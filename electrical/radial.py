"""A closed-form high-voltage reference for one balanced radial network."""
import hashlib
import json
import math

REVISION = "mog.radial-ac/v1"
FREQUENCY_HZ = 50.0
CASES = {"idle": (0.0, 0.0), "loaded": (1_800_000.0, 650_000.0)}
COMPONENTS = {"node": (11, 12), "source": (21,), "line": (31,), "sym_load": (41,)}
ABS_TOL = {"v": 0.0001, "pu": 1e-7, "a": 0.00001, "w": 0.02, "var": 0.02}


class Withheld(ValueError):
    """A controlled verification failure, safe to report without input details."""


def check(ok, reason):
    if not ok:
        raise Withheld(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def pgm_input(case):
    check(case in CASES, "unknown-case")
    p, q = CASES[case]
    return {
        "version": "1.0", "type": "input", "is_batch": False, "attributes": {},
        "data": {
            "node": [{"id": 11, "u_rated": 10000.0}, {"id": 12, "u_rated": 10000.0}],
            "source": [{"id": 21, "node": 11, "status": 1, "u_ref": 1.0,
                        "u_ref_angle": 0.0, "sk": 500_000_000.0, "rx_ratio": 0.75}],
            "line": [{"id": 31, "from_node": 11, "to_node": 12,
                      "from_status": 1, "to_status": 1, "r1": 0.40, "x1": 0.30,
                      "c1": 0.0, "tan1": 0.0, "i_n": 200.0}],
            "sym_load": [{"id": 41, "node": 12, "status": 1, "type": 0,
                          "p_specified": p, "q_specified": q}],
        },
    }


def reference(case):
    """Use line-line voltages and total three-phase complex power throughout."""
    return reference_for(pgm_input(case))


def reference_for(document):
    """Evaluate this same radial topology with internally generated load and line parameters."""
    data = document["data"]
    source, line, load = (data[k][0] for k in ("source", "line", "sym_load"))
    nominal = data["node"][0]["u_rated"]
    emf = nominal * source["u_ref"]
    ratio = source["rx_ratio"]
    zs = complex(ratio, 1) * (nominal**2 / source["sk"]) / math.hypot(ratio, 1)
    zl = complex(line["r1"], line["x1"])
    power = complex(load["p_specified"], load["q_specified"])
    # E * conj(V) = |V|^2 + (Zs + Zline) * conj(S). Solve for |V|^2.
    drop = (zs + zl) * power.conjugate()
    center = emf**2 / 2 - drop.real
    discriminant = center**2 - abs(drop)**2
    check(center > 0 and discriminant >= 0, "no-high-voltage-solution")
    squared = center + math.sqrt(discriminant)
    voltage = (squared + drop.conjugate()) / emf
    current = (power / voltage).conjugate() / math.sqrt(3)
    sending = voltage + math.sqrt(3) * zl * current
    loss = 3 * abs(current)**2 * zl
    return {
        "sending_v": abs(sending), "receiving_v": abs(voltage),
        "receiving_pu": abs(voltage) / nominal, "current_a": abs(current),
        "loading_pu": abs(current) / line["i_n"], "line_loss_w": loss.real,
        "line_loss_var": loss.imag, "injection_w": power.real + loss.real,
        "injection_var": power.imag + loss.imag, "load_w": power.real, "load_var": power.imag,
    }


def benchmark():
    return {"mode": "synthetic", "revision": REVISION, "frequency_hz": FREQUENCY_HZ,
            "method": "balanced-closed-form", "native_import_verified": False,
            "operational_authority": False, "telemetry": False,
            "cases": {name: {"input": pgm_input(name), "input_sha256": fingerprint(pgm_input(name)),
                             "reference": reference(name)} for name in CASES}}
