"""A language server for tests. A line ``BAD x`` is an error, and so is ``need x`` unless an open file has ``have x``.

Arguments choose its manners: ``pull`` answers questions, ``push`` reports on its own,
``silent`` never reports, ``mute`` does not even answer the first question, ``crash`` ends at the first open file, ``refuse`` does not start,
``linger`` closes its output but does not end.
"""

import json
import os
import sys
import time

manner = sys.argv[1]
documents: dict[str, tuple[int, str]] = {}


def send(message):
    body = json.dumps({"jsonrpc": "2.0", **message}).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()


def problems(uri):
    have = {line[5:] for _, text in documents.values() for line in text.splitlines() if line.startswith("have ")}
    found = []
    for number, line in enumerate(documents[uri][1].splitlines()):
        broken = line.startswith("BAD") or (line.startswith("need ") and line[5:] not in have)
        if broken or line.startswith("warn"):
            found.append({"range": {"start": {"line": number, "character": 0}}, "severity": 1 if broken else 2,
                          "message": line, "code": "x1"})
    return found


def publish():
    for uri, (version, _) in documents.items():
        send({"method": "textDocument/publishDiagnostics",
              "params": {"uri": uri, "version": version, "diagnostics": problems(uri)}})


while True:
    length = 0
    while line := sys.stdin.buffer.readline().strip():
        length = int(line.split(b":")[1])
    if not length:
        break
    message = json.loads(sys.stdin.buffer.read(length))
    method, params, number = message.get("method"), message.get("params") or {}, message.get("id")
    if method == "initialize" and manner != "mute":
        if manner == "refuse":
            print("no such project", file=sys.stderr)
            break
        if manner == "linger":
            os.close(1)
            time.sleep(60)
        send({"id": number, "result": {"capabilities": {"diagnosticProvider": {}} if manner == "pull" else {}}})
        send({"id": "q1", "method": "workspace/configuration", "params": {"items": [{"section": "python.analysis"}]}})
    elif method in {"textDocument/didOpen", "textDocument/didChange"}:
        if manner == "crash":
            break
        document = params["textDocument"]
        text = document["text"] if "text" in document else params["contentChanges"][0]["text"]
        documents[document["uri"]] = (document["version"], text)
        if manner == "push":
            publish()
    elif method == "textDocument/didClose":
        documents.pop(params["textDocument"]["uri"])
    elif method == "textDocument/diagnostic":
        send({"id": number, "result": {"kind": "full", "items": problems(params["textDocument"]["uri"])}})
    elif method == "shutdown":
        send({"id": number, "result": None})
    elif method == "exit":
        break
