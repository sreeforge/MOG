"""Load a fixed set of reviewed upstream modules inside a new guest scratch directory."""
import json
import os
import subprocess
import tempfile

from lfe.worker import ASSETS, SCRATCH

BOOT = """
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('/opt/lfe/ts/lib/typescript.js');
const params = JSON.parse(fs.readFileSync(0, 'utf8'));
function write(file, text) {
    fs.mkdirSync(path.dirname(file), {recursive: true});
    fs.writeFileSync(file, text, {flag: 'wx'});
}
function compile(name) {
    const text = fs.readFileSync('/opt/lfe/src/' + name + '.ts', 'utf8');
    const {outputText, diagnostics} = ts.transpileModule(text, {
        fileName: name + '.ts', reportDiagnostics: true,
        compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS}
    });
    assert.equal(diagnostics.length, 0);
    write(name + '.js', outputText);
}
"""


def invoke(program, params):
    with tempfile.TemporaryDirectory(dir=SCRATCH) as folder:
        return json.loads(subprocess.check_output(
            [ASSETS / "node/bin/node", "-e", BOOT + program],
            input=json.dumps(params, allow_nan=False).encode(), cwd=folder,
            env={**os.environ, "NODE_PATH": str(ASSETS)}, timeout=60))
