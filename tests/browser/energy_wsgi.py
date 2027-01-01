"""Private pipe for the browser test. No sockets or HTTP identity headers."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from energy import api, examples  # noqa: E402


def reply(app, request):
    headers = request["headers"]
    uri = request["path"]
    body = base64.b64decode(request["body"], validate=True)
    env = {"REQUEST_METHOD": request["method"], "PATH_INFO": uri,
           "REMOTE_USER": "demo", "HTTP_HOST": "workspace.example.invalid",
           "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(body),
           "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": headers.get("content-type", "")}
    for name in ("origin", "cookie", "x-csrf-token", "idempotency-key", "x-mog-head", "x-mog-receipt"):
        if name in headers:
            env["HTTP_" + name.upper().replace("-", "_")] = headers[name]
    response = {}
    raw, = app(env, lambda code, h: response.update(status=int(code[:3]), headers=dict(h)))
    return dict(response, body=base64.b64encode(raw).decode())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        workspace = api.Application(Path(tmp) / "lab.db", "https://workspace.example.invalid",
                                    {"demo": ("test", "analyst")}, lambda: examples.RECORDED)
        for line in sys.stdin.buffer:
            print(json.dumps(reply(workspace, json.loads(line))), flush=True)
