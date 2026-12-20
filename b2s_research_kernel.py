"""Local Python subprocess for the research workspace (trusted user code only)."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import reprlib
import sys
import traceback
import types


def describe(namespace):
    """Bound representation size; inspecting trusted Python objects is not sandboxed."""
    formatter = reprlib.Repr()
    formatter.maxstring = 160
    formatter.maxother = 160
    formatter.maxlist = formatter.maxtuple = formatter.maxdict = 5
    rows = []
    for name, value in sorted(namespace.items()):
        if name.startswith("_") or isinstance(value, types.ModuleType) or callable(value):
            continue
        try:
            length = str(len(value)) if isinstance(value, (str, bytes, list, tuple, dict, set)) else ""
            shape = getattr(value, "shape", None)
            if shape is not None:
                length = str(shape)
            summary = formatter.repr(value)
        except BaseException:
            length, summary = "", "<representation unavailable>"
        rows.append({"name": name, "type": type(value).__name__, "size": length,
                     "value": summary[:240]})
        if len(rows) >= 500:
            break
    return rows


def serve():
    from b2s_research_pipeline import ResearchRun, read_json
    # A private protocol stream is distinct from redirected Python stdout.
    protocol = sys.stdout
    requests = sys.stdin
    # Interactive stdin would consume protocol messages; use script/console arguments instead.
    sys.stdin = io.StringIO("")
    ns = {"__name__": "__research__", "Path": Path, "ResearchRun": ResearchRun,
          "read_json": read_json}

    def reply(message):
        protocol.write(json.dumps(message, ensure_ascii=False) + "\n")
        protocol.flush()

    class Output(io.TextIOBase):
        def write(self, text):
            if text:
                reply({"event": "output", "text": text})
            return len(text)

        def flush(self):
            pass

    reply({"event": "ready", "variables": describe(ns),
           "python": sys.version.split()[0]})
    for line in requests:
        try:
            request = json.loads(line)
            source = request["code"]
            filename = request.get("filename") or "<console>"
            with contextlib.redirect_stdout(Output()), contextlib.redirect_stderr(Output()):
                try:
                    compiled = compile(source, filename, "eval")
                except SyntaxError:
                    exec(compile(source, filename, "exec"), ns)
                else:
                    value = eval(compiled, ns)
                    if value is not None:
                        ns["_"] = value
                        print(reprlib.repr(value))
            message = {"event": "done", "ok": True, "variables": describe(ns)}
            if request.get("bind_run"):
                message["run_dir"] = str(ns["run"].directory)
            reply(message)
        except BaseException:
            reply({"event": "output", "text": traceback.format_exc()})
            reply({"event": "done", "ok": False, "variables": describe(ns)})


if __name__ == "__main__":
    serve()
