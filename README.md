# Soma

Soma is a local scientific workbench that runs in a browser tab. GNU Emacs 30.2 runs Doom 2.2.4 with native Emacs keys. A second WebAssembly worker runs CPython and NumPy. The editor and the browser REPL use one Python namespace. Plotly renders interactive figures beside the editor.

## Run locally

Use Python 3.12 or later for assembly. The first build downloads fixed versions of Wasmacs, Doom, Pyodide, NumPy, Plotly and xterm. Cached inputs can be reused for later builds.

```sh
python3 prepare.py
python3 serve.py
```

Open <http://localhost:8765/> in desktop Chrome or Chromium. The HTTP server serves static files. All code evaluation and plotting happen in the tab. A completed distribution is about 111 MiB. First startup also needs memory for the decompressed Emacs filesystem and the Wasm runtimes.

## Python language services (experimental)

Soma embeds Astral's real ty WebAssembly engine in a third, independent browser
worker. Editing a Python file or requesting a semantic operation starts ty on demand. It mirrors
the active Python buffer, other open Python buffers, and small saved project
files under /home/user, and indexes the Python sources and type stubs extracted
from the exact NumPy wheel used by the execution kernel. Neither editor content
nor analysis results are sent to a remote service.

| Key | Language service |
| --- | --- |
| Type a dotted API prefix | Asynchronous inline completion preview |
| TAB after a dotted API | Native type-aware Emacs completion |
| C-c TAB / C-M-i | Request explicit semantic completion |
| M-. / M-, | Go to definition / return |
| C-c C-d | Show type and documentation |
| C-c C-h | Show call signatures |
| C-c C-k | Show static diagnostics |
| C-c C-n | Rename the symbol at point across the analyzed project |
| C-c i | Complete an unqualified name and insert its import |
| C-c C-v | Toggle inline type and parameter hints |
| M-x soma-ty-eglot | Connect the built-in Eglot client to local ty |

Try typing np.linsp or x.resha after x = np.arange(8). The preview is not
inserted until completion is accepted. Library navigation displays a read-only
source excerpt, while local project navigation visits the real file. Static
analysis does not execute Python. Cached offline releases contain the entire
ty engine and NumPy analysis inputs.

Flymake reports diagnostics after edits. ElDoc shows the call signature as you
move through its arguments. Rename uses ty's semantic references, confirms
multi-file changes, and leaves the edited buffers open for review and saving
with **C-x s**. Inlay hints are display overlays.

Soma also includes an optional Eglot connection. **M-x soma-ty-eglot** starts
a local JSON-RPC language server worker. Eglot handles document synchronization,
completion, hover, signature help, source navigation, rename, inlay hints and
diagnostics. **M-x eglot-shutdown** closes the connection. The ordinary Python
bindings work without starting Eglot.

The project mirror covers up to 64 Python files and 300,000 characters under
`/home/user`. Saved project sources and the bundled stubs drive static
analysis. Variables created only at the REPL live in the Python kernel.
See the [ty engine provenance](third_party/ty/README.md).

## Arrange your workspace

Choose **Layout** in the toolbar: Side by side, Top / bottom, Three columns, Editor focus, or Results focus. Drag the dividers (or use arrow keys when focused). The editor and console remain live while switching layouts. Use the − and + buttons for the Emacs font (10–24 px); click the size to reset to 14 px. Layout, divider positions and font size are remembered for this site. C-c C-z reveals Python from Editor focus; Esc in Python returns to the editor from Results focus.

## Take a sine wave from the editor to the REPL

1. In the seeded `experiment.py`, press **C-c C-c**. The REPL displays `(400,)` and the 2D figure appears below it. Hover to inspect points or use the modebar to zoom.
2. Press **C-c C-z** to focus the REPL. Enter `float(np.max(y))` and press **Shift+Enter**. It reads the same array that Emacs created.
3. Run the following in the REPL. Drag the surface to orbit and scroll to zoom.

```python
u = np.linspace(-3, 3, 80)
a, b = np.meshgrid(u, u)
surface(np.cos(a*a + b*b) / (1 + a*a + b*b), x=u, y=u, title="Wave field")
```

| Where | Action | Key |
| --- | --- | --- |
| Python buffer | Run the selection, or the entire buffer when nothing is selected | C-c C-c |
| Python buffer | Run just the active region | C-c C-r |
| Python buffer | Run the definition at point, including its decorators | C-c C-f or C-M-x |
| Python buffer | Focus the REPL | C-c C-z |
| Python buffer | Save the file | C-x C-s |
| REPL | Run multiline input | Shift+Enter |
| REPL | Recall an earlier command and return to the current draft | Alt+Up / Alt+Down |
| REPL | Return to the editor | Esc |

The kernel provides `plot(x, y)`, `scatter(x, y)`, `heatmap(z)`, `surface(z, x=None, y=None)`, and `scatter3d(x, y, z)`. Each takes an optional title. Evaluations show stdout, stderr, the final expression, and tracebacks. Top-level `await` works. If Python is starting or busy, Emacs evaluations queue in order. **Interrupt** cancels queued evaluations and interrupts the running Python loop while preserving the namespace. **Restart kernel** starts a fresh interpreter.

## Debug live Python and NumPy

Open **Debug** and choose **Debug example**. Emacs opens a small attention
calculation and pauses inside `attention(q, k, v)`, just before it
exponentiates the scores. Select **scores** in Locals to explore the 8 × 8
matrix. Enter `scores.max(axis=1)` in the frame console to inspect the
row maxima. Step over the exponentiation, inspect `weights`, then continue.
The result remains available in the Python REPL as `result`, with shape
`(8, 4)`.

| In Emacs | Action |
| --- | --- |
| `C-c b` | Toggle a breakpoint on the current line |
| `C-u C-c b` | Add or edit a Python breakpoint condition |
| `C-c d` | Debug the selection, current Python buffer, or Org Python block |
| `C-u C-c d` | Debug a call using a function already loaded into the REPL |
| `F10` / `F11` / `Shift-F11` | Step over / into / out of user Python code |
| `F5` | Continue, or leave a post-mortem inspection |
| `M-x soma-debug-inspect` | Inspect an expression in the selected frame |
| `M-x soma-debug-post-mortem` | Open the last uncaught exception before the next evaluation |

Choose a stack frame to see its source and locals. Watches evaluate on each
stop in the selected frame. The console evaluates Python expressions against
the live objects, so mutations affect the program that will resume. Plot
helpers work there too. For example, `surface(scores)` adds an interactive
3D figure to **Python & figures**. Continue, Pause and Stop are also available
in the debugger toolbar. Stop cancels the run and preserves the kernel's
existing bindings and completed side effects.

The array inspector shows shape, dtype, strides, slice statistics, and a
line plot or heatmap. Select leading-axis indices to inspect a plane of a
higher-dimensional array, or compare with a second array of the same shape.
Statistics cover up to 8,192 evenly spaced elements per slice. The panel shows
the sample count. To check every element for a non-finite value, evaluate
`np.isfinite(scores).all()` in the paused frame.

Stepping follows the Python source submitted from Soma. A compiled NumPy
operation completes as a single call. If the buffer changes while paused,
Emacs can show the executed revision. **Inspect last exception** opens the
unwound Python frames for inspection. Offline provisioning includes the
debugger. See the [debugger integration notes](docs/DEBUGGER.md) for the
in-page adapter and qualification details.

## Keep a scientific notebook in Org

Run **M-x soma-org-open-example** to open `lab-notes.org`. Press **C-c C-c**
inside its first Python block and answer Org’s execution prompt. The block
prints a measurement under `#+RESULTS:` and draws the sampled signal in
**Python & figures**. The second block reuses that array to draw a 3D surface.
You can inspect the same variables at the REPL.

For your own experiments, use a Python source block in an Org file. Use
`:results output` for printed text or `:results value` for the final
expression. **C-x C-s** saves the source and textual results. Rerun a block
to regenerate its interactive figure after reopening the site. A block edited
during execution leaves its earlier output in the REPL.

## Work with an API

Use **HTTP / HAR** to compose a request. Inspect the status, elapsed time, response headers and JSON or text. **Inspect in Python** binds the response to a Python dictionary. For a JSON object containing a numeric `values` array, evaluate `np.asarray(response["body"]["values"]).mean()`.

Each send adds a local history entry. Select an entry to inspect its response,
expand a **JSON tree**, or choose a second response to **Diff** status, headers
and body. **Schema** infers field types and shared or optional properties from
the selected JSON samples. Select **Inspect in Python** to analyze that response
at the REPL or from an Org block.

History keeps the latest 20 requests and up to 8 MB of response data in tab memory. Each response is capped at 2 MB. Truncated responses remain available as raw text. Opt in to **Keep method, origin, path and
status after reload** to retain that metadata and the request time. Loading an
address into the composer lets you review it before sending again.

The composer follows the browser's CORS and mixed-content rules and omits ambient credentials. You can also call `await http(url)` directly from Python. The optional [Chrome DevTools panel](chrome/README.md) exports request metadata from the inspected tab. Import a HAR, choose a request, review the fields, then click **Send**. Bodies and query strings are omitted by the panel exporter.

## Reopen offline

Click **Cache offline** once while online. Soma checks the size and SHA-256 of each asset before activating the offline copy. Wait for **Offline cached**, then reopen the same site in the same browser profile. Clicking **Offline cached** while online checks for an updated copy. A failed download leaves the prior copy usable.

Save Emacs files under `/home/user` with **C-x C-s**. Wasmacs saves that directory to IndexedDB. **Export files** downloads a `.wasifs` snapshot. Use **Restore files** to review and replace the editor workspace from a backup. Restore accepts a regular-file/directory Wasmacs archive up to 64 MiB and 20,000 entries. Restoring leaves the running Python session available. Use one editing tab for a given project: simultaneous saves in two tabs can replace each other. If a snapshot exists from an earlier, unscoped Wasmacs build, **Recover earlier files** downloads it for review and restore. Python variables live for the kernel session. Reloading creates a fresh Python namespace. Python's virtual filesystem is separate from the editor's saved directory. Clearing site data removes local files and the cached site.

## Ship to GitHub Pages

The public workbench is at <https://phi9t.github.io/soma/>. Source lives on `main`; the site is served from the `gh-pages` branch, which contains the verified static distribution. To automate future deployments, install the [Pages workflow template](docs/pages-workflow.yml) at `.github/workflows/pages.yml` using a credential with workflow-write permission and switch **Settings → Pages** to GitHub Actions. The template builds `dist/`, runs the browser suites and uploads the static output. All app URLs are relative to the Pages project path. On a host without isolation headers, a service worker supplies them on the first controlled reload. HTTPS or localhost is required.

## Verify

```sh
python3 -m pip install numpy==2.4.6 playwright==1.65.3
python3 -m playwright install chromium
python3 -m unittest discover -s tests
python3 prepare.py
python3 tests/browser.py
python3 tests/browser_http.py
python3 tests/browser_offline.py
python3 tests/browser_home.py
python3 tests/browser_layout.py
python3 tests/browser_ty.py
python3 tests/browser_ty_extended.py
python3 tests/browser_ty_tools.py
python3 tests/browser_eglot.py
python3 tests/browser_org.py
python3 tests/browser_debug_editor.py
python3 tests/browser_debug_panel.py
python3 tests/browser_debug_protocol.py
python3 tests/browser_debug_worker.py
```

Set `SOMA_CHROMIUM` to use an existing Chromium binary. The browser suites use disposable profiles and loopback servers. The main suite operates the Emacs terminal, runs NumPy, inspects figures, saves a file, and opens it again offline. The HTTP suite exercises the exporter's Chrome callback contract, then makes real browser requests to a fixture with and without CORS. The offline suite exercises concurrent provisioning, failed updates and cold startup.

For the pinned Doom startup and its one-module profile, see [Browser Doom profile](docs/DOOM.md). The [scope](docs/SCOPE.md) describes the application boundaries.
