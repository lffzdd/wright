"""A language server for tests. A line ``BAD x`` is an error, and so is ``need x`` unless an open file has ``have x``.

Arguments choose its manners: ``pull`` answers questions, ``push`` reports on its own,
``silent`` never reports, ``mute`` does not even answer the first question, ``crash`` ends at the first open file, ``refuse`` does not start,
``linger`` closes its output but does not end, ``reading`` knows nothing until it has read the project,
``refusing`` answers no question.

A line ``def x`` defines x and ``use x`` uses it. Files that are not open are known as they were when the
server started or was last told of a change.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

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


def read_project():
    return {path.as_uri(): path.read_text() for path in Path.cwd().glob("*.py")}


on_disk = read_project()
done_reading = manner != "reading"


def lines_with(word, name):
    texts = {**on_disk, **{uri: text for uri, (_, text) in documents.items()}}
    return [
        {"uri": uri, "range": {"start": {"line": number, "character": 4}}}
        for uri, text in texts.items() for number, line in enumerate(text.splitlines()) if line == f"{word} {name}"
    ]


def answer(method, params):
    uri = params["textDocument"]["uri"]
    lines = documents[uri][1].splitlines()
    if method == "documentSymbol":
        return [
            {"name": line[4:], "kind": 12, "selectionRange": {"start": {"line": number, "character": 4}}}
            for number, line in enumerate(lines) if line.startswith("def ")
        ]
    name = lines[params["position"]["line"]][4:]
    if method == "hover":
        return {"contents": {"kind": "markdown", "value": f"about {name}"}}
    return lines_with("def" if method == "definition" else "use", name) if done_reading else []


def finish_reading():
    global done_reading
    time.sleep(0.6)
    done_reading = True
    send({"method": "$/progress", "params": {"token": "t", "value": {"kind": "end"}}})


QUESTIONS = {"definition", "references", "hover", "documentSymbol"}
PROVIDERS = {"definitionProvider": True, "referencesProvider": True, "hoverProvider": {}, "documentSymbolProvider": True}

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
        send({"id": number, "result": {"capabilities": {**PROVIDERS, **({"diagnosticProvider": {}} if manner == "pull" else {})}}})
        if manner == "reading":
            send({"method": "$/progress", "params": {"token": "t", "value": {"kind": "begin"}}})
            threading.Thread(target=finish_reading, daemon=True).start()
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
    elif method == "workspace/didChangeWatchedFiles":
        on_disk = read_project()
    elif method and method.removeprefix("textDocument/") in QUESTIONS:
        if manner == "refusing":
            send({"id": number, "error": {"code": -32603, "message": "no idea"}})
        else:
            send({"id": number, "result": answer(method.removeprefix("textDocument/"), params)})
    elif method == "shutdown":
        send({"id": number, "result": None})
    elif method == "exit":
        break
