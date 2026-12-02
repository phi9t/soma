"""Persistent CPython namespace and JSON-only display contract."""
import ast
import contextlib
import io
import json
import traceback
import numpy as np

class Lab:
    def __init__(self):
        self.figures = []
        self.ns = {"__name__":"__main__", "np":np,
                   "plot":self.plot, "scatter":self.scatter, "heatmap":self.heatmap}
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
    def run(self, source, filename="<repl>"):
        out, err = io.StringIO(), io.StringIO()
        self.figures = []
        result, error = None, None
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                tree=ast.parse(source,filename,"exec")
                if tree.body and isinstance(tree.body[-1],ast.Expr):
                    prefix=ast.Module(body=tree.body[:-1],type_ignores=[])
                    exec(compile(prefix,filename,"exec"),self.ns)
                    value=eval(compile(ast.Expression(tree.body[-1].value),filename,"eval"),self.ns)
                    if value is not None:
                        self.ns["_"]=value
                        result=repr(value)
                else:
                    exec(compile(tree,filename,"exec"),self.ns)
        except (Exception,KeyboardInterrupt,SystemExit):
            error=traceback.format_exc()
        return {"stdout":out.getvalue()[:100000],"stderr":err.getvalue()[:100000],
                "result":None if result is None else result[:100000],"error":error,
                "figures":self.figures}

def clean(x):
    # Plotly's JSON transport uses null for non-finite values.
    if isinstance(x,float) and not np.isfinite(x): return None
    if isinstance(x,dict): return {k:clean(v) for k,v in x.items()}
    if isinstance(x,list): return [clean(v) for v in x]
    return x

lab=Lab()
def run_json(source,filename="<repl>"):
    return json.dumps(clean(lab.run(source,filename)),allow_nan=False)

