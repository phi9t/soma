# Soma's browser scope

Soma ships one static directory. Desktop Chromium is the qualification target. The product includes a GNU Emacs Wasm worker, the upstream Doom core with a frozen single-module profile, a Pyodide CPython worker with NumPy, a persistent REPL for the life of the kernel, interactive plots, and a manual HTTP workbench. Native build toolchains, remote execution and authentication fall outside this release.

## Editor and computation

The `:tools soma` module supplies Python-mode evaluation, Org Python blocks and native keybindings. A local ty worker serves editor diagnostics, completions, refactorings and hints. Eglot can connect to ty over an in-tab JSON-RPC transport. Editor messages pass source, filename, starting line and selection kind into the Python worker. Saved editor files persist in IndexedDB. Python source evaluation shares the interpreter's namespace across editor and REPL commands. Kernel restarts clear variables and the Python virtual filesystem.

The source debugger runs in the existing Python worker. Each pause retains live CPython frames and uses a shared-memory command slot to receive controls while the page and Emacs stay responsive. Paused inspection includes locals, stack navigation, Python expressions and bounded NumPy slices. The latest uncaught runtime exception can be inspected until the following evaluation.

Line, scatter and heatmap figures use Plotly. Surface and 3D scatter require browser WebGL. Plot data crosses the worker boundary as JSON. Each figure can be explored independently and removed to release browser resources.

## Web requests

The HTTP composer and Python's asynchronous `http` helper use browser fetch. Access to cross-origin responses depends on the endpoint's CORS headers. Requests are explicit and use the browser's normal transport. The history keeps response bodies in tab memory for JSON inspection, schema inference and comparison. With opt-in, origin, path, method, status and time persist locally. Manual HAR import loads request metadata for review. The optional Chrome DevTools panel adds a metadata export command. URL paths and custom headers may still contain sensitive values.

## Persistence and hosting

The offline cache is opt-in per origin and project path. A new snapshot becomes active after every file passes SHA-256 verification. Saving source files and provisioning application assets are independent. Removing site data clears both. A static site at a GitHub Pages project subpath is sufficient to run the workbench.
