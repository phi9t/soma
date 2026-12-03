# Soma's Python debugger

## Execution and source identity

The editor, the REPL and the debugger share one CPython interpreter in the tab's Pyodide worker. Debug launches use Python's `bdb` infrastructure with the CPython 3.14 monitoring backend and a `settrace` fallback. Ordinary evaluations register their source so that a later debug call can enter a previously defined function. Tracing is enabled only for debug execution.

A breakpoint identifies a source path, a revision and an executable Python line. Emacs supplies the revision of the whole buffer along with the region's starting line. A programmatic launch may omit its revision, in which case the kernel hashes the submitted UTF-8 source. Nested code objects keep their associations with the executed source. Two live functions from different edits of the same file can therefore have different source locations. In Emacs the current line opens in the matching buffer, a retained read-only snapshot, or a read-only preview of the executed line.

The interpreter announces a stop and waits on a bounded shared-memory command slot. Emacs and the browser stay interactive. Frame IDs and variable references apply to one stop. Resuming, stopping or restarting the kernel invalidates them. Stop interrupts running Python or cancels a debug task suspended in a top-level await. Pause takes effect at the next traced Python line. A long-running compiled numerical operation can delay delivery until control returns to Python.

The latest uncaught runtime exception keeps its application frames until the next Python evaluation, closing the inspection, or kernel restart. A syntax error has no executing application frame. Closing post-mortem inspection releases the retained traceback. Source breakpoints and watches belong to the current tab session. Save source files and provision the offline cache to use the debugger on a subsequent offline visit.

## In-page Debug Adapter Protocol

A page-local client can import `connectDebugAdapter` from `./debug-adapter.js` and obtain a browser `MessagePort`. Send one structured DAP message per port message. Attach to a run started from Emacs, or launch code using the same kernel. Each connection belongs to one debug run.

```js
const {connectDebugAdapter} = await import("./debug-adapter.js");
const port = connectDebugAdapter();
let seq = 0;
const send = (command, args = {}) =>
  port.postMessage({seq: ++seq, type: "request", command, arguments: args});

port.onmessage = ({data: m}) => {
  if (m.type === "response" && m.command === "initialize" && m.success) {
    send("launch", {
      code: "a = np.arange(6)\na.sum()",
      source: {path: "/home/user/demo.py"},
      stopOnEntry: true
    });
  }
  if (m.type === "event" && m.event === "initialized") send("configurationDone");
  if (m.type === "event" && m.event === "stopped") send("stackTrace", {threadId: 1});
  console.log(m);
};
send("initialize", {adapterID: "soma", linesStartAt1: true});
```

With the port above, send `continue` to resume and `disconnect` after termination. Send `setBreakpoints` between `initialized` and `configurationDone` to configure a new launch. A client replacing breakpoints during execution gets an unverified response and the replacement is applied at the next pause. Clients can identify an exact executed revision with `source.adapterData.revision` from a returned stack frame.

| Operation | Requests |
| --- | --- |
| Session | `initialize`, `launch`, `attach`, `configurationDone`, `disconnect`, `terminate` |
| Execution | `setBreakpoints` with optional conditions, `pause`, `continue`, `next`, `stepIn`, `stepOut` |
| Inspection | `threads`, `stackTrace`, `source`, `scopes`, `variables`, `evaluate` |

Source paths use Emacs workspace paths. The adapter supports one logical Python thread. Browser clients can use `sourceReference` to read the version belonging to a frame. The native panel uses additional private requests for sampled array previews and comparisons.

## Qualification

From the repository root, run the unit tests and build as described in the README. The four debugger Chromium suites exercise different entry points.

| Test | Behavior under test |
| --- | --- |
| `tests/browser_debug_editor.py` | Native Emacs breakpoints and stepping, edited source, existing functions, Org and post-mortem |
| `tests/browser_debug_panel.py` | Attention example, NumPy preview, comparison, watches, plotting and frame changes |
| `tests/browser_debug_protocol.py` | Independent DAP clients, handle lifetimes, exactly-once resume, cancellation and an offline cold start |
| `tests/browser_debug_worker.py` | Both CPython tracing backends, live-object mutation, interruption and worker reuse |
