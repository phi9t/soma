# Soma

A small, independent, browser-only Emacs scientific workbench. First vertical
slice: upstream GNU Emacs (wasmacs), genuine Doom One theme, Emacs-native keys,
a persistent CPython/NumPy kernel in its own Web Worker, and interactive Plotly
2D/3D figures and browser HTTP/HAR exploration. No backend executes user code. No native-language toolchains, cloud
accounts, or Insula dependency.

**Status:** experimental. This profile uses Doom's actual theme, not a qualified
boot of Doom's package manager/core. Full minimal Doom startup is a distinct
acceptance gate; do not confuse a theme with the Doom distribution.

## Run

```sh
python3 prepare.py
python3 serve.py
# open http://localhost:8765/
```

Preparation acquires fixed upstream sources and packages; the resulting
`dist/` is static and self-contained. The server only serves files, with
cross-origin isolation headers. On GitHub Pages, the service worker bootstraps cross-origin isolation. Use the offline button to cache
all static assets, then verify a reload with network disabled. Workspace
persistence is upstream wasmacs IndexedDB storage; Python globals survive
evaluations, but not kernel restart or page reload.

## Workflow

Open the seeded `experiment.py` file. C-c C-c evaluates region or buffer;
C-c C-r evaluates a selected region; C-M-x evaluates the definition at point.
The native browser REPL shares the same Python globals. Use Shift-Enter in
the REPL for execution; Enter permits multiline input. Plot helpers
`plot(x,y)`, `scatter(x,y)`, `heatmap(z)`, `surface(z)`, and `scatter3d(x,y,z)` are available by default.
Kernel interrupt uses Pyodide's SharedArrayBuffer interrupt support; restart
explicitly discards globals. Emacs and Python run in separate workers.

## Boundaries

* Upstream wasmacs supplies the editor and VFS; no changes to its C core yet.
* CPython/Pyodide owns the sole interactive scientific namespace. We do not
  pretend the separate bundled wasmacs shell Python shares that state.
* Browser page owns presentation; Python sends data, never executable HTML.
* Worker execution is serial, with explicit request IDs and generation fencing.
* No remote compute transports or syncing in v0. Editor and kernel filesystems are
  separate in this slice; region evaluation transfers source, not a filesystem.
* Browser shortcuts reserved by the OS/browser may be unavailable.
* Upstream runtime and theme licensing applies. See generated licenses.
* Python arbitrary code runs locally; this is not an untrusted code isolation
  service. Open only trusted code. Offline caching is not a backup.

## Qualification gates

1. Real GNU Emacs boots, actual Doom theme loads, no upstream CDN requests.
2. Evaluate an Emacs selection into CPython; inspect the same variable in REPL.
3. NumPy computation, stdout, final expression, exception recovery.
4. Plotly scatter/heatmap with native hover, zoom, pan.
5. Infinite Python loop interrupt, then subsequent evaluation.
6. Save editor file, reload offline, reopen file.
7. Separate minimal *Doom core* bring-up, with reproducible package closure.
   Do not expand the scope to Rust, C++, CUDA or remote compute.

Run `python3 -m unittest discover -s tests` for protocol/source tests and
`python3 tests/browser.py` (Playwright and Chromium required) for browser
qualification. A missing browser is not a passing acceptance test.


See [scope](docs/SCOPE.md) for the web workbench and explicit acceptance gates.

Optional Chrome DevTools export: see [chrome/README.md](chrome/README.md).
Full Doom is tracked in [docs/DOOM.md](docs/DOOM.md).
