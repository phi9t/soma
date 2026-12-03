"""Source-level debugger for the CPython interpreter owned by a Soma tab."""
import bdb
import contextlib
import dis
import inspect
import io
import itertools
import sys
import types
import weakref
from dataclasses import dataclass

import numpy as np


@dataclass
class Source:
    file: str
    revision: str
    line: int
    lines: list
    executable: set

    def text(self, line):
        index = line - self.line
        return self.lines[index][:500] if 0 <= index < len(self.lines) else ""


class Sources:
    """Code identity matters when old functions and edited buffers coexist."""
    def __init__(self):
        self.codes = {}

    def register(self, code, source):
        identity = id(code)
        def forget(ref):
            if self.codes.get(identity, (None,))[0] is ref:
                del self.codes[identity]
        self.codes[identity] = (weakref.ref(code, forget), source)
        source.executable.update(n for _, _, n in code.co_lines() if n and n >= source.line)
        for constant in code.co_consts:
            if isinstance(constant, types.CodeType):
                self.register(constant, source)

    def get(self, frame):
        entry = self.codes.get(id(frame.f_code))
        return entry[1] if entry and entry[0]() is frame.f_code else None

    def traceback(self, exc):
        found = []
        tb = exc.__traceback__
        while tb:
            if self.get(tb.tb_frame):
                found.append((tb.tb_frame, tb.tb_lineno))
            tb = tb.tb_next
        return found[-64:][::-1]


class DebugAbort(BaseException):
    pass


_NUMERIC_SCALARS = {np.dtype(code).type for code in np.typecodes["All"]
                    if np.dtype(code).kind in "biufc"}


def preview(value):
    """Preview without running user repr, descriptors, or ndarray formatting."""
    cls = type(value)
    if cls in _NUMERIC_SCALARS:
        scalar = value.item()
        return str(value) if type(scalar) in _NUMERIC_SCALARS else repr(scalar)
    if cls is np.ndarray:
        return f"ndarray(shape={value.shape}, dtype={value.dtype})"
    if value is None or cls in (bool, float, complex):
        return repr(value)
    if cls is int:
        return repr(value) if value.bit_length() < 1024 else f"<int, {value.bit_length()} bits>"
    if cls in (str, bytes):
        return repr(value[:180]) + ("…" if len(value) > 180 else "")
    if cls is tuple and len(value) <= 32 and all(type(item) is int and item.bit_length() <= 64 for item in value):
        return repr(value)
    if cls in (dict, list, tuple, set, frozenset):
        return f"{cls.__name__} ({len(value)})"
    if cls is types.FunctionType:
        return f"<function {value.__qualname__[:200]}>"
    return f"<{type.__getattribute__(cls, '__name__')}>"


class Stop:
    """A single suspension owns all frame and variable references."""
    def __init__(self, entries, allocate, sources):
        self.allocate = allocate
        self.frames = {}
        self.objects = {}
        self.identities = {}
        self.summary = []
        self.scope_ids = {}
        for frame, line in entries:
            source = sources.get(frame)
            handle = allocate()
            self.frames[handle] = frame
            self.summary.append(dict(id=handle, file=source.file, revision=source.revision,
                                     line=line, name=frame.f_code.co_name,
                                     sourceLine=source.text(line)))

    def reference(self, value):
        key = id(value)
        if key in self.identities:
            return self.identities[key]
        if len(self.objects) >= 8192:
            return 0
        handle = self.allocate()
        self.objects[handle] = value
        self.identities[key] = handle
        return handle

    def variable(self, name, value):
        cls = type(value)
        row = dict(name=name, type=type.__getattribute__(cls, "__name__"),
                   value=preview(value), variablesReference=0)
        if cls in (list, tuple, dict, np.ndarray):
            row["variablesReference"] = self.reference(value)
            if cls in (list, tuple):
                row["indexedVariables"] = len(value)
            if cls is dict:
                row["namedVariables"] = len(value)
        return row

    def scopes(self, args):
        fid = args["frameId"]
        frame = self.frames[fid]
        if fid not in self.scope_ids:
            self.scope_ids[fid] = []
            for name, values in (("Locals", frame.f_locals), ("Globals", frame.f_globals)):
                # f_locals is a write-through proxy on 3.13+. Keep it live.
                handle = self.allocate()
                self.objects[handle] = values
                self.scope_ids[fid].append(dict(name=name, variablesReference=handle))
        return {"scopes": self.scope_ids[fid]}

    def variables(self, args):
        value = self.objects[args["variablesReference"]]
        start = max(0, int(args.get("start", 0)))
        count = min(100, max(1, int(args.get("count", 50))))
        cls = type(value)
        if cls is np.ndarray:
            return {"variables": [], "total": 0}
        if cls in (tuple, list):
            rows = [self.variable(str(i), value[i]) for i in range(start, min(len(value), start + count))]
        else:
            # value is a built-in dict or CPython's f_locals proxy. User
            # objects aren't enumerated, so inspection never invokes getters.
            rows = [self.variable(k[:180] if type(k) is str else preview(k), v)
                    for k, v in itertools.islice(value.items(), start, start + count)]
        return {"variables": rows, "total": len(value)}

    def evaluate(self, args, lab):
        frame = self.frames[args["frameId"]]
        expression = args["expression"]
        if not isinstance(expression, str) or len(expression) > 16000:
            raise ValueError("Expected an expression of at most 16,000 characters")
        code = compile(expression, "<debug console>", "eval")
        stdout, stderr = io.StringIO(), io.StringIO()
        original_figures, lab.figures = lab.figures, []
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                value = eval(code, frame.f_globals, frame.f_locals)
            if inspect.iscoroutine(value):
                value.close()
                raise ValueError("Await expressions require resuming the interpreter")
            row = self.variable("", value)
            return dict(result=row["value"], type=row["type"], variablesReference=row["variablesReference"],
                        stdout=stdout.getvalue()[:12000], stderr=stderr.getvalue()[:12000],
                        figures=lab.figures)
        finally:
            lab.figures = original_figures

    def array(self, args):
        from debug_arrays import inspect_array
        value = self.objects[args["variablesReference"]]
        ref = args.get("compareReference")
        return inspect_array(value, args, self.objects[ref] if ref else None)


class Debugger(bdb.Bdb):
    def __init__(self, lab, options, emit, receive, poll_pause):
        # The deployed CPython supports bdb's PEP 669 backend. Native test
        # environments on older Python versions use the same dispatch via settrace.
        modern = sys.version_info >= (3, 14)
        backend = options.get("backend", "monitoring" if modern else "settrace")
        if backend not in ("monitoring", "settrace"):
            raise ValueError("Unknown debugger backend")
        if modern:
            super().__init__(backend=backend)
        else:
            super().__init__()
            backend = "settrace"
        self.backend = backend
        self.lab = lab
        self.emit = emit
        self.receive = receive
        self.poll_pause = poll_pause
        self.options = options
        self.breakpoints = {}
        self.step_reason = "entry" if options.get("stopOnEntry", True) else None
        self.allocate = itertools.count(1).__next__
        self.stop_id = 0
        self.latest_source = None

    def active_source(self, frame):
        source = self.lab.sources.get(frame)
        return source if source and source.file != "<debug-call>" else None

    def revision(self, file, revision, frames=()):
        if revision:
            return revision
        for frame, _ in frames:
            source = self.lab.sources.get(frame)
            if source.file == file:
                return source.revision
        if self.latest_source and self.latest_source.file == file:
            return self.latest_source.revision
        known = {src.revision for _, src in self.lab.sources.codes.values() if src.file == file}
        return next(iter(known)) if len(known) == 1 else None

    def set_breakpoints(self, file, revision, requests):
        if not isinstance(requests, list) or len(requests) > 1024:
            raise ValueError("Expected up to 1,024 source breakpoints")
        valid = set()
        seen = set()
        for _, source in self.lab.sources.codes.values():
            if source.file == file and source.revision == revision and id(source) not in seen:
                valid.update(source.executable)
                seen.add(id(source))
        pending = {}
        results = []
        for requested in requests:
            line = requested.get("line")
            row = dict(line=line, verified=False)
            if type(line) is not int or line not in valid:
                row["message"] = "No executable code in this source revision on this line"
            else:
                try:
                    condition = requested.get("condition")
                    if condition and (not isinstance(condition, str) or len(condition) > 16000):
                        raise ValueError("Invalid breakpoint condition")
                    pending[line] = compile(condition, "<breakpoint condition>", "eval") if condition else None
                    row["verified"] = True
                except (SyntaxError, ValueError) as error:
                    row["message"] = str(error)
            results.append(row)
        self.breakpoints[file, revision] = pending
        return {"file": file, "revision": revision, "breakpoints": results}

    def launch_breakpoints(self, source):
        groups = {(source.file, source.revision): []}
        for requested in self.options.get("breakpoints", []):
            file = requested.get("file") or source.file
            key = file, self.revision(file, requested.get("revision"))
            groups.setdefault(key, []).append(requested)
        verified = False
        for (file, revision), requests in groups.items():
            body = self.set_breakpoints(file, revision, requests)
            verified |= any(item["verified"] for item in body["breakpoints"])
            self.event("breakpoints", body)
        if self.options.get("breakpoints") and not verified and not self.step_reason:
            self.step_reason = "entry"
            self.entry_warning = "No breakpoint matches executable code. Stopped on entry."

    @contextlib.contextmanager
    def tracing(self, source):
        self.reset()
        self.latest_source = source
        self.launch_breakpoints(source)
        previous = sys.gettrace()
        modern = hasattr(self, "start_trace")
        if modern:
            try:
                self.start_trace()
            except (ValueError, RuntimeError, NotImplementedError):
                if self.backend != "monitoring":
                    raise
                self.monitoring_tracer = None
                self.backend = "settrace"
                self.start_trace()
        else:
            sys.settrace(self.trace_dispatch)
        try:
            yield
        finally:
            if modern:
                self.stop_trace()
            if self.backend == "settrace":
                sys.settrace(previous)
            self.stopframe = self.returnframe = self.botframe = self.cmdframe = None

    def trace_dispatch(self, frame, event, arg):
        source = self.active_source(frame)
        if not source:
            return None
        if event == "line":
            reason = None
            description = None
            applicable = self.breakpoints.get((source.file, source.revision), {})
            if frame.f_lineno in applicable:
                condition = applicable[frame.f_lineno]
                try:
                    if condition is None or eval(condition, frame.f_globals, frame.f_locals):
                        reason = "breakpoint"
                except Exception as error:
                    reason = "breakpoint"
                    description = f"Condition raised {type(error).__name__}: {error}"
            if self.poll_pause():
                reason = "pause"
            if not reason and self.step_reason and self.stop_here(frame):
                reason = self.step_reason
            if reason:
                if reason == "entry":
                    description = getattr(self, "entry_warning", None)
                self.interact(self.stack(frame), reason, description)
        elif event == "return" and frame is self.stopframe and self.step_reason:
            # A coroutine/generator suspension also looks like a return in a
            # trace callback. Keep stepping in this frame across its yield.
            if dis.opname[frame.f_code.co_code[frame.f_lasti]] != "YIELD_VALUE":
                parent = next((f for f, _ in self.stack(frame.f_back)), None)
                if parent:
                    self.set_next(parent)
                else:
                    self.set_step()
        return self.trace_dispatch

    def stack(self, frame):
        entries = []
        while frame and len(entries) < 64:
            if self.active_source(frame):
                entries.append((frame, frame.f_lineno))
            frame = frame.f_back
        return entries

    def event(self, event, body):
        self.emit({"type": "debug-event", "event": event, "body": body})

    def respond(self, seq, success, body=None, message=None):
        self.emit(dict(type="debug-response", request_seq=seq, success=success, body=body or {}, message=message))

    def interact(self, entries, reason, description=None, post_mortem=False):
        stop = Stop(entries, self.allocate, self.lab.sources)
        self.stop_id += 1
        self.event("stopped", dict(stopId=self.stop_id, reason=reason, description=description,
                                   frames=stop.summary, postMortem=post_mortem, backend=self.backend))
        while True:
            message = self.receive()
            seq, command = message.get("seq"), message.get("command")
            args = message.get("arguments") or {}
            try:
                if message.get("stopId") != self.stop_id:
                    raise ValueError("This stop has expired")
                if command in ("next", "stepIn", "stepOut", "continue", "terminate"):
                    if post_mortem and command not in ("continue", "terminate"):
                        raise ValueError("Execution has already unwound")
                    self.step_reason = "step"
                    if command == "stepIn":
                        self.set_step()
                    elif command == "next":
                        self.set_next(entries[0][0])
                    elif command == "stepOut" and len(entries) > 1:
                        self.set_next(entries[1][0])
                    else:
                        self.step_reason = None
                        self._set_stopinfo(None, None)
                    self.respond(seq, True)
                    self.event("continued", {"stopId": self.stop_id})
                    if command == "terminate" and not post_mortem:
                        raise DebugAbort()
                    return
                if command == "scopes":
                    body = stop.scopes(args)
                elif command == "variables":
                    body = stop.variables(args)
                elif command == "evaluate":
                    body = stop.evaluate(args, self.lab)
                elif command == "inspectArray":
                    body = stop.array(args)
                elif command == "source":
                    src = self.lab.sources.get(stop.frames[args["frameId"]])
                    if src.line + sum(map(len, src.lines)) + len(src.lines) > 500000:
                        raise ValueError("Executed source exceeds the 500 kB preview budget")
                    body = {"content": "\n" * (src.line - 1) + "\n".join(src.lines),
                            "mimeType": "text/x-python"}
                elif command == "stackTrace":
                    body = {"stackFrames": stop.summary, "totalFrames": len(entries)}
                elif command == "setBreakpoints":
                    file = args["file"]
                    revision = self.revision(file, args.get("revision"), entries)
                    body = self.set_breakpoints(file, revision, args.get("breakpoints", []))
                else:
                    raise ValueError(f"Unsupported debug command: {command}")
                self.respond(seq, True, body)
            except Exception as error:
                self.respond(seq, False, message=f"{type(error).__name__}: {error}"[:1000])
