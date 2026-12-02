"""Persistent CPython namespace and JSON-only display contract."""
import ast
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
    async def run_async(self, source, filename="<repl>", first_line=1):
        out, err = io.StringIO(), io.StringIO()
        self.figures = []
        result, error = None, None
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                # Preserve editor line numbers in tracebacks, including later calls
                # to definitions evaluated from a region.
                lines = textwrap.dedent(source) if first_line > 1 else source
                offset = first_line - 1
                padded = "\n" * offset + lines
                old = linecache.cache.get(filename)
                previous = list(old[2]) if old and offset else []
                previous.extend(["\n"] * max(0, offset - len(previous)))
                update = lines.splitlines(keepends=True)
                previous[offset:offset + len(update)] = update
                linecache.cache[filename] = (sum(map(len, previous)), None, previous, filename)
                tree=ast.parse(padded,filename,"exec")
                if tree.body and isinstance(tree.body[-1],ast.Expr):
                    prefix=ast.Module(body=tree.body[:-1],type_ignores=[])
                    pending=eval(compile(prefix,filename,"exec",flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT),self.ns)
                    if inspect.isawaitable(pending): await pending
                    value=eval(compile(ast.Expression(tree.body[-1].value),filename,"eval",flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT),self.ns)
                    if inspect.isawaitable(value): value=await value
                    if value is not None:
                        self.ns["_"]=value
                        result=repr(value)
                else:
                    pending=eval(compile(tree,filename,"exec",flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT),self.ns)
                    if inspect.isawaitable(pending): await pending
        except (Exception,KeyboardInterrupt,SystemExit):
            # Keep the user frame and suppress the evaluator's own frame.
            import sys
            exc = sys.exception()
            error = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__.tb_next))
        return {"stdout":out.getvalue()[:100000],"stderr":err.getvalue()[:100000],
                "result":None if result is None else result[:100000],"error":error,
                "figures":self.figures}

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

async def run_json(source, filename="<repl>", first_line=1):
    return json.dumps(clean(await lab.run_async(source, filename, first_line)), allow_nan=False)

