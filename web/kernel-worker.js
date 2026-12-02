import { loadPyodide } from "./pyodide/pyodide.mjs";
let py, run;
self.onmessage = async ({data:m}) => {
  if(m.type==="init") {
    try {
      py=await loadPyodide({indexURL:new URL("pyodide/",self.location.href).href});
      if(m.interrupt) py.setInterruptBuffer(new Uint8Array(m.interrupt));
      await py.loadPackage("numpy");
      py.runPython(await (await fetch("kernel.py")).text());
      run=py.globals.get("run_json");
      self.postMessage({type:"ready",version:py.runPython("np.__version__")});
    } catch(e) {self.postMessage({type:"fatal",error:String(e)});}
  } else if(m.type==="eval") {
    try {
      const result=JSON.parse(await run(m.code,m.file||"<repl>"));
      self.postMessage({type:"result",id:m.id,...result});
    } catch(e) {
      self.postMessage({type:"result",id:m.id,error:String(e),figures:[]});
    }
  }
};

