"""Persistent CPython namespace and JSON-only display contract."""
import ast
import asyncio
import hashlib
from soma_debugger import Debugger, DebugAbort, Sources, Source
import contextlib
import io
import inspect
import json
import linecache
import textwrap
import traceback
import numpy as np

class Lab:
    def __init__(self):
        self.sources = Sources()
        self.last_trace = None
        self.debug_task = None
        self.figures = []
        self.ns = {"__name__":"__main__", "np":np,
                   "plot":self.plot, "scatter":self.scatter, "heatmap":self.heatmap,
                   "surface":self.surface, "scatter3d":self.scatter3d, "http":self.http}
    def trace(self, x, y, mode, title):
        x, y = np.asarray(x), np.asarray(y)
        if x.ndim != 1 or y.ndim != 1 or len(x) != len(y):
            raise ValueError("x and y must be equal-length 1-D arrays")
        if x.size > 100_000: raise ValueError("plot limit: 100,000 points")
        self.figures.append({"data":[{"type":"scatter","mode":mode,
                                      "x":x.tolist(),"y":y.tolist()}],
                             "layout":{"title":{"text":str(title)}}})
    def plot(self,x,y,title="Line plot"):
        self.trace(x,y,"lines",title)
    def scatter(self,x,y,title="Scatter plot"):
        self.trace(x,y,"markers",title)
    def heatmap(self,z,title="Heatmap"):
        z=np.asarray(z)
        if z.ndim!=2 or z.size>100_000: raise ValueError("expected 2-D matrix <=100,000 entries")
        self.figures.append({"data":[{"type":"heatmap","z":z.tolist(),"colorscale":"Viridis"}],
                             "layout":{"title":{"text":str(title)}}})
    def surface(self,z,x=None,y=None,title="Surface"):
        z=np.asarray(z)
        if z.ndim!=2 or z.size>100_000: raise ValueError("expected 2-D matrix <=100,000 entries")
        trace={"type":"surface","z":z.tolist(),"colorscale":"Viridis"}
        if x is not None: trace["x"]=np.asarray(x).tolist()
        if y is not None: trace["y"]=np.asarray(y).tolist()
        self.figures.append({"data":[trace],"layout":{"title":{"text":str(title)}}})
    def scatter3d(self,x,y,z,title="3-D scatter",mode="markers"):
        a=[np.asarray(v) for v in (x,y,z)]
        if any(v.ndim!=1 for v in a) or len({v.size for v in a})!=1 or a[0].size>100_000:
            raise ValueError("expected three equal-length 1-D arrays")
        self.figures.append({"data":[{"type":"scatter3d","mode":mode,
                            **dict(zip(("x","y","z"),[v.tolist() for v in a]))}],
                             "layout":{"title":{"text":str(title)}}})
    async def http(self, url, method="GET", headers=None, body=None):
        """Browser fetch: explicit requests only; browser CORS still applies."""
        from pyodide.http import pyfetch
        from urllib.parse import urlparse
        parsed=urlparse(url)
        if parsed.scheme not in ("http","https") or parsed.username or parsed.password:
            raise ValueError("Use HTTP(S) URL without embedded credentials")
        args={"method":method,"credentials":"omit","redirect":"error","headers":headers or {}}
        if body is not None: args["body"]=body
        return await pyfetch(url,**args)
    def prepare(self, source, filename, first_line, revision):
        lines = textwrap.dedent(source) if first_line > 1 else source
        offset = first_line - 1
        if not 0 <= offset <= 1_000_000:
            raise ValueError("Invalid source line offset")
        padded = "\n" * offset + lines
        old = linecache.cache.get(filename)
        previous = list(old[2]) if old and offset else []
        previous.extend(["\n"] * max(0, offset - len(previous)))
        update = lines.splitlines(keepends=True)
        previous[offset:offset + len(update)] = update
        linecache.cache[filename] = (sum(map(len, previous)), None, previous, filename)
        source_info = Source(filename, revision or hashlib.sha256(source.encode()).hexdigest(),
                             first_line, source.splitlines(), set())
        tree = ast.parse(padded, filename, "exec")
        value = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            value = compile(ast.Expression(tree.body.pop().value), filename, "eval",
                            flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        program = compile(tree, filename, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT) if tree.body else None
        if program:
            self.sources.register(program, source_info)
        if value:
            self.sources.register(value, source_info)
        return source_info, program, value

    async def run_async(self, source, filename="<repl>", first_line=1, revision=None, debugger=None):
        out, err = io.StringIO(), io.StringIO()
        self.figures = []
        self.last_trace = None
        result, error = None, None
        outcome = "completed"
        try:
            info, program, expression = self.prepare(source, filename, first_line, revision)
            tracing = debugger.tracing(info) if debugger else contextlib.nullcontext()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), tracing:
                if program:
                    pending = eval(program, self.ns)
                    if inspect.isawaitable(pending):
                        await pending
                if expression:
                    value = eval(expression, self.ns)
                    if inspect.isawaitable(value):
                        value = await value
                    if value is not None:
                        self.ns["_"] = value
                        result = repr(value)
        except (DebugAbort, KeyboardInterrupt, asyncio.CancelledError) as exc:
            outcome = "aborted"
            error = "Debug run stopped." if debugger else type(exc).__name__
        except (Exception, SystemExit) as exc:
            outcome = "error"
            error = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__.tb_next))
            frames = self.sources.traceback(exc)
            if frames:
                self.last_trace = (frames, f"{type(exc).__name__}: {exc}"[:1000])
        return {"stdout":out.getvalue()[:100000],"stderr":err.getvalue()[:100000],
                "result":None if result is None else result[:100000],"error":error,
                "figures":self.figures, "hasTraceback": self.last_trace is not None,
                **({"debugOutcome": outcome} if debugger else {})}

    def post_mortem(self, debugger):
        trace, self.last_trace = self.last_trace, None
        if trace is None:
            return {"error": "No exception frames are available", "debugOutcome": "error", "hasTraceback": False}
        try:
            debugger.interact(trace[0], "exception", trace[1], post_mortem=True)
        except (KeyboardInterrupt, DebugAbort):
            pass
        return {"debugOutcome": "completed", "hasTraceback": False}

    def run(self, source, filename="<repl>"):
        import asyncio
        return asyncio.run(self.run_async(source,filename))

def clean(x):
    # Plotly's JSON transport uses null for non-finite values.
    if isinstance(x,float) and not np.isfinite(x): return None
    if isinstance(x,dict): return {k:clean(v) for k,v in x.items()}
    if isinstance(x,list): return [clean(v) for v in x]
    return x

lab=Lab()
def set_http_response(payload):
    lab.ns["response"] = json.loads(payload)

async def run_json(source, filename="<repl>", first_line=1, revision=None):
    return json.dumps(clean(await lab.run_async(source, filename, first_line, revision)), allow_nan=False)

async def debug_json(source, filename, first_line, revision, options_json, send, receive, pause):
    options = json.loads(options_json)
    run = Debugger(lab, options, lambda msg: send(json.dumps(clean(msg), allow_nan=False)),
                   lambda: json.loads(receive()), pause)
    lab.debug_task = asyncio.current_task()
    try:
        if options.get("postMortem"):
            result = lab.post_mortem(run)
        else:
            result = await lab.run_async(source, filename, first_line, revision, run)
        return json.dumps(clean(result), allow_nan=False)
    finally:
        lab.debug_task = None

def cancel_debug():
    if lab.debug_task is not None:
        lab.debug_task.cancel()

