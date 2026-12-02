# Soma v0 product contract

A standalone browser application shipped as static GitHub Pages assets. No
service to run user code, remote kernels, login, or account state. Chromium
desktop first; optional extensions only for browser capabilities unavailable to
ordinary web pages. Keep the source repo independent of Insula Doom.

## Scientific workbench

GNU Emacs + real minimal Doom profile (full Doom core remains a qualification
gate, current slice uses actual Doom One theme). Persistent Pyodide CPython /
NumPy namespace across REPL, region, definition, and buffer evaluations.
Independent workers, interrupt/restart, visible errors, native browser figures.
Plotly figure data is the wire contract, not HTML: line, scatter, heatmap,
surface, scatter3d. No C++/Rust/CUDA toolchains. Editor files persist through
upstream wasmacs snapshots. Full filesystem interoperability is not yet present.

## Web workbench

Manual HTTP composer with methods, headers, body, timings, status, response
headers, JSON/text; explicit transfer to Python. Fetch obeys CORS, COEP,
mixed content, redirects, browser header restrictions. No ambient credentials.
HAR import from Chrome DevTools gives request metadata, sanitized known secret
fields, and explicitly reviewed replay. Do not retain raw HAR or automatically
replay. Redaction is best effort, not a guarantee against secrets in URLs or
custom headers. User can import an already sanitized HAR. No proxy, TLS bypass,
extension host privileges or arbitrary tab access in core. Optional follow-up:
Chrome DevTools panel with opt-in HAR export via chrome.devtools.network.
No background interception.

## Required acceptance

1. Fresh static Pages-compatible hosting, including subpath and service-worker
   COOP/COEP bootstrap with no custom origin headers.
2. Actual GNU Emacs runtime and minimal Doom core (not merely a theme).
3. Real Python state shared between editor and REPL, multiline input,
   exception recovery, interrupt, 2D and 3D interactive figures.
4. HTTP composer, CORS failure, JSON-to-Python, HAR review and non-automatic replay.
5. Verified offline cache, editor file persistence, export, no network on offline reload.
6. Clearly report incomplete gates.

