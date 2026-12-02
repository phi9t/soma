import { loadPyodide } from "./pyodide/pyodide.mjs";

let py, run;
self.onmessage = async ({data: m}) => {
  if (m.type === "init") {
    try {
      py = await loadPyodide({indexURL: new URL("pyodide/", self.location.href).href});
      if (m.interrupt) py.setInterruptBuffer(new Uint8Array(m.interrupt));
      await py.loadPackage("numpy");
      const kernel = await fetch("kernel.py");
      if (!kernel.ok) throw Error("Could not load kernel.py (" + kernel.status + ")");
      py.runPython(await kernel.text());
      run = py.globals.get("run_json");
      self.postMessage({type: "ready", version: py.runPython("np.__version__"),
        python: py.runPython("__import__('platform').python_version()")});
    } catch (e) {
      self.postMessage({type: "fatal", error: String(e)});
    }
    return;
  }
  try {
    if (m.type === "response") {
      // Cross the boundary as data. Even a large response never becomes source code.
      const setResponse = py.globals.get("set_http_response");
      try {
        setResponse(JSON.stringify(m.response));
      } finally {
        setResponse.destroy();
      }
      self.postMessage({type: "result", id: m.id, result: "Available as response (HTTP " + m.response.status + ")"});
    } else if (m.type === "eval") {
      const result = JSON.parse(await run(m.code, m.file, m.line));
      self.postMessage({type: "result", id: m.id, ...result});
    }
  } catch (e) {
    self.postMessage({type: "result", id: m.id, error: String(e)});
  }
};
