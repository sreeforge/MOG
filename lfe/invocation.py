"""Create the offline worker command for either local runtime."""
from .catalog import encode, require


def invocation(key, row, runtime, request, event):
    argv = runtime["Cmd"]
    data = None
    if event is not None:
        from . import depot

        require(key == depot.LAB and request is None, "wrong-event-target")
        event_id, data = event
        depot.case(event_id, data)
        argv = ["replay", event_id]
    elif request is not None:
        from .parameters import validate_task

        require(row["scope"] != "service-lab", "fixed-lab-only")
        argv = ["study", key, "--input", encode(validate_task(key, request)).decode("ascii")]
    return argv, data


def command_output(result, args, data, failure):
    """Recognize only the exact timeout response from an attached event replay."""
    if (result.returncode == 2 and data is not None and len(args) == 4
            and args[:3] == ("start", "--attach", "--interactive")
            and result.stdout == b'{"error":"TimeoutExpired","status":"withheld"}\n'
            and result.stderr == b""):
        raise ValueError("service-step-timeout")
    require(result.returncode == 0, failure)
    return result.stdout
