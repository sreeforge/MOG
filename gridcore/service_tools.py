"""Read-only MCP projection of one privately replayed comparison. No management tools."""
from agents import mcp
from lfe.catalog import decode, encode, require

INFO = {"name": "mog-service-review", "version": "1.0.0"}


def definitions():
    for name, description in (
        ("mog_change_summary", "Read the outcome, missing evidence, holds and replay digest."),
        ("mog_change_capacity", "Inspect the candidate resource budget and replacement assumptions."),
        ("mog_change_trials", "Inspect the aggregate trial windows, counts and latency bounds."),
    ):
        props = {} if name == "mog_change_summary" else {
            "report_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}
        yield dict(name=name, description=description,
                   annotations=dict(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                    openWorldHint=False),
                   inputSchema=dict(type="object", properties=props,
                                    required=list(props), additionalProperties=False))


class Session(mcp.ToolSession):
    def __init__(self, report):
        super().__init__(definitions(), INFO, "Check the frozen comparison digest and arguments")
        self.report = decode(encode(report))

    def invoke(self, name, args):
        require(type(name) is str and name in self.definitions and type(args) is dict, "invalid-tool")
        report = self.report
        required = {} if name == "mog_change_summary" else {"report_sha256": report["report_sha256"]}
        require(args == required, "different-report")
        keys = ["revision", "basis", "mode", "as_of_ms", "outcome", "holds", "missing", "next_checks",
                "authenticated", "release_authorized", "operational_authority", "report_sha256"]
        if name == "mog_change_capacity":
            keys.extend(["policy", "candidate_size", "budget_remaining", "placement"])
        if name == "mog_change_trials":
            keys.extend(["policy", "windows", "rate_change_bp", "success_bounds_ms"])
        return decode(encode({key: report[key] for key in keys}))
