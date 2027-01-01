"""Private pipe for the browser test. No sockets or HTTP identity headers."""
import base64
from contextlib import ExitStack
import io
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from energy import api, examples  # noqa: E402


# The test runner binds each isolated browser context to one synthetic principal.
# No request field or browser header selects the application identity.
SUBJECTS = ("demo", "peer", "observer", "other")
GRANTS = {"demo": ("test", "analyst"), "peer": ("test", "analyst"),
          "observer": ("test", "reader"), "other": ("separate", "analyst")}


def hosted(root, stack):
    """Use independent volume leases. The TLS lab separately tests binding a certificate."""
    from gridcore import local, settings

    apps = {}
    for i, tenant in enumerate(("test", "separate"), 1):
        doc = dict(revision=settings.REVISION, tenant=tenant, backend="sqlite", database=None,
                   generation=f"{i:032x}", origin="https://workspace.example.invalid", case_limit=256,
                   clients=[dict(subject=actor, role=role, sha256=f"{index:064x}") for index,
                            (actor, (t, role)) in enumerate(GRANTS.items(), 1) if t == tenant])
        path = root / tenant
        local.provision(path, doc)
        db = stack.enter_context(local.lease(path, doc))
        apps[tenant] = local.Local(db, doc, lambda: examples.RECORDED)
        apps[tenant].ready()
    return [apps[GRANTS[actor][0]] for actor in SUBJECTS]


def reply(apps, slot, request):
    if type(slot) is not int or slot not in range(len(SUBJECTS)):
        raise ValueError("unknown test context")
    headers = request["headers"]
    uri = request["path"]
    body = base64.b64decode(request["body"], validate=True)
    env = {"REQUEST_METHOD": request["method"], "PATH_INFO": uri,
           "REMOTE_USER": SUBJECTS[slot], "HTTP_HOST": "workspace.example.invalid",
           "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(body),
           "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": headers.get("content-type", "")}
    for name in ("origin", "cookie", "x-csrf-token", "idempotency-key", "x-mog-head", "x-mog-receipt"):
        if name in headers:
            env["HTTP_" + name.upper().replace("-", "_")] = headers[name]
    response = {}
    raw, = apps[slot](env, lambda code, h: response.update(status=int(code[:3]), headers=dict(h)))
    return dict(response, body=base64.b64encode(raw).decode())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        if sys.argv[1:] == ["--gridcore"]:
            applications = hosted(Path(tmp).resolve(), stack)
        elif not sys.argv[1:]:
            workspace = api.Application(Path(tmp) / "lab.db", "https://workspace.example.invalid",
                                        GRANTS, lambda: examples.RECORDED)
            applications = [workspace] * len(SUBJECTS)
        else:
            raise ValueError("unknown test profile")
        for line in sys.stdin.buffer:
            context, http = json.loads(line)
            print(json.dumps(reply(applications, context, http)), flush=True)
