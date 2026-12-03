"""Exercise Soma in Chromium on a fresh, headers-free static project site.

Run prepare.py first. Install Playwright and its Chromium browser, then run
python tests/browser.py. SOMA_CHROMIUM may point to an installed executable.
"""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import tarfile
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
BOOT_MS = 180_000


class SiteHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def pages_site(*extra_scopes):
    if not (DIST / "assets.json").is_file():
        raise RuntimeError("Run python3 prepare.py before the browser test")
    with TemporaryDirectory() as directory:
        for scope in ("soma", *extra_scopes):
            (Path(directory) / scope).symlink_to(DIST, target_is_directory=True)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(SiteHandler, directory=directory)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}/soma/", server
            finally:
                server.shutdown()
                thread.join()


def wait_for_runtimes(page):
    page.wait_for_function("""() => {
        const status = document.querySelector('#status')?.textContent || '';
        const notice = document.querySelector('#notice')?.textContent || '';
        if (status.includes('failed') || notice.startsWith('Error:')) {
            throw Error(status + ' · ' + notice);
        }
        return status.includes('ready');
    }""", timeout=BOOT_MS)
    editor_status = page.locator("#editor-status")
    expect(editor_status).to_have_attribute("data-theme", "doom-one", timeout=BOOT_MS)
    expect(editor_status).to_have_attribute("data-doom", re.compile(r"^\d+\.\d+"), timeout=10_000)
    assert page.evaluate("crossOriginIsolated")
    frame = next(f for f in page.frames if "xterm-atomics-pdump" in f.url)
    frame.wait_for_function("window.__wasmacsDebugScreenText?.().includes('experiment.py')", timeout=BOOT_MS)
    return frame


def repl(page, source, expected, kind="result", contains=False):
    rows = page.locator("#output > ." + kind)
    before = rows.count()
    page.locator("#code").fill(source)
    page.locator("#code").press("Shift+Enter")
    row = rows.nth(before)
    if contains:
        expect(row).to_contain_text(expected, timeout=30_000)
    else:
        expect(row).to_have_text(expected, timeout=30_000)
    expect(page.locator("#status")).to_contain_text("ready")


def elisp(frame, form):
    # The upstream terminal test hook writes key bytes to the actual Emacs
    # input queue. Only fixture setup uses Lisp; tested shortcuts use Chromium.
    frame.evaluate("window.__wasmacsDebugSendInputBytes([27, 58])")
    frame.wait_for_function("window.__wasmacsDebugScreenText().split('\\n').some(line => line.startsWith('Eval:'))",
                            timeout=15000)
    frame.evaluate(r"""async form => {
        const compact = text => text.replace(/[\s\\]/g, "");
        const screen = () => compact(window.__wasmacsDebugScreenText());
        const chars = Array.from(form), encoder = new TextEncoder();
        let prefix = "";
        for (let i = 0; i < chars.length; i += 16) {
            const chunk = chars.slice(i, i + 16).join("");
            prefix += chunk;
            window.__wasmacsDebugSendInputBytes(encoder.encode(chunk));
            // Emacs can yield to its timers in the middle of a minibuffer
            // read. Wait for the echoed suffix before sending more input.
            // Ignore terminal padding and Emacs's right-margin wrap mark.
            const tail = compact(prefix).slice(-22);
            const until = performance.now() + 5000;
            while (!screen().includes(tail)) {
                if (performance.now() >= until) throw Error("Emacs fixture input stopped at " + JSON.stringify(tail));
                await new Promise(resolve => setTimeout(resolve, 10));
            }
        }
        window.__wasmacsDebugSendInputBytes([13]);
    }""", form)


def editor_keys(page, frame, *keys):
    editor = frame.locator(".xterm-helper-textarea")
    editor.focus()
    entries = page.locator("#output > .input")
    before = entries.count()
    for key in keys:
        editor.press(key)
    expect(entries).to_have_count(before + 1, timeout=15_000)
    expect(page.locator("#status")).to_contain_text("ready")


def export_workspace(page, expected_source):
    # Wasmacs emits a new image at an editor idle boundary after a write.
    deadline = time.monotonic() + 15
    while True:
        with page.expect_download() as pending:
            page.locator("#export").click()
        download = pending.value
        assert download.suggested_filename.endswith(".wasifs")
        with tarfile.open(download.path()) as archive:
            files = [m for m in archive if m.isfile() and m.name.rsplit("/", 1)[-1] == "experiment.py"]
            if any(archive.extractfile(m).read() == expected_source.encode() for m in files):
                return download.path().read_bytes()
        if time.monotonic() >= deadline:
            raise AssertionError("Exported workspace never contained the saved experiment.py")
        page.wait_for_timeout(250)


def qualify(page, context, site, server):
    errors, off_origin = [], set()
    page.on("pageerror", lambda error: errors.append(str(error)))
    origin = urlsplit(site).netloc

    def record(request):
        url = urlsplit(request.url)
        if url.scheme in {"http", "https"} and url.netloc != origin:
            off_origin.add(request.url)

    context.on("request", record)
    page.goto(site, wait_until="domcontentloaded")
    frame = wait_for_runtimes(page)
    print("PASS static project path and isolated", page.locator("#editor-status").inner_text(), flush=True)
    frame.locator(".xterm-helper-textarea").press("Control+c")
    frame.locator(".xterm-helper-textarea").press("Control+z")
    expect(page.locator("#code")).to_be_focused()
    repl(page, "import sys; (sys.implementation.name, sys.platform, int(np.arange(12).sum()))",
         "('cpython', 'emscripten', 66)")
    repl(page, "1 / 0", "ZeroDivisionError", kind="error", contains=True)
    repl(page, "import asyncio; await asyncio.sleep(0); int(np.arange(6) @ np.arange(6))", "55")
    editor_keys(page, frame, "Control+c", "Control+c")
    repl(page, "int(y.size)", "400")
    page.wait_for_function("""() => [...document.querySelectorAll('.js-plotly-plot')].some(p =>
        p._fullData?.[0]?.type === 'scatter' && p.data[0].y.length === 400 &&
        p.querySelector('.scatterlayer .js-line'))""")
    chart = page.locator(".js-plotly-plot").first
    initial_width = chart.evaluate("p => p._fullLayout.xaxis.range[1] - p._fullLayout.xaxis.range[0]")
    chart.locator(".modebar-btn[data-title='Zoom in']").click(force=True)
    page.wait_for_function("""width => {
        const axis = document.querySelector('.js-plotly-plot')._fullLayout.xaxis;
        return axis.range[1] - axis.range[0] < width * 0.99;
    }""", arg=initial_width)
    repl(page, "surface(np.arange(12).reshape(3,4)); 7*11", "77")
    page.wait_for_function("""() => [...document.querySelectorAll('.js-plotly-plot')].some(p =>
        p._fullData?.[0]?.type === 'surface' && p.data[0].z[2][3] === 11 &&
        p.querySelector('.gl-container canvas') && p._fullLayout.scene._scene?.glplot)""")
    camera = "() => document.querySelector('.js-plotly-plot')._fullLayout.scene._scene.getCamera().eye"
    initial_eye = page.evaluate(camera)
    plot = page.locator(".js-plotly-plot .gl-container canvas").first
    plot.scroll_into_view_if_needed()
    bounds = plot.bounding_box()
    x, y = bounds["x"] + bounds["width"] * 0.45, bounds["y"] + bounds["height"] * 0.5
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 45, y + 20, steps=8)
    page.mouse.up()
    page.wait_for_function(f"initial => JSON.stringify(({camera})()) !== JSON.stringify(initial)", arg=initial_eye)
    print("PASS persistent CPython / NumPy, top-level await, traceback recovery, 2D zoom and 3D orbit", flush=True)

    fixture = 'visits[0] += 1\ndef soma_twice(value):\n    return 2 * value\n\nvisits[1] += 1\n'
    repl(page, "visits = [0, 0]; visits", "[0, 0]")
    elisp(frame, f'(progn (erase-buffer) (insert {json.dumps(fixture)}) (save-buffer) (goto-char (point-min)) (message "soma-file-saved"))')
    frame.wait_for_function("window.__wasmacsDebugScreenText().includes('soma-file-saved')")
    editor_keys(page, frame, "Control+Space", "Control+e", "Control+c", "Control+r")
    repl(page, "(visits, 'soma_twice' in globals())", "([1, 0], False)")
    elisp(frame, '(progn (deactivate-mark) (goto-char (point-min)) (forward-line 2) (message "soma-function-point"))')
    frame.wait_for_function("window.__wasmacsDebugScreenText().includes('soma-function-point')")
    editor_keys(page, frame, "Control+Alt+x")
    repl(page, "(visits, soma_twice(17))", "([1, 0], 34)")
    editor_keys(page, frame, "Control+c", "Control+c")
    repl(page, "(visits, soma_twice(21))", "([2, 1], 42)")
    page.locator("#code").fill("unsent draft")
    page.locator("#code").press("Alt+ArrowUp")
    expect(page.locator("#code")).to_have_value("(visits, soma_twice(21))")
    page.locator("#code").press("Alt+ArrowDown")
    expect(page.locator("#code")).to_have_value("unsent draft")
    page.locator("#code").press("Escape")
    expect(frame.locator(".xterm-helper-textarea")).to_be_focused()
    export_workspace(page, fixture)
    print("PASS exported workspace contains exact saved source", flush=True)
    print("PASS shortcuts for region, definition, whole buffer, REPL focus and history", flush=True)

    # Hold the interpreter while dispatching real editor keys. The queued
    # buffer must execute exactly once after the currently running input.
    page.locator("#code").fill("await asyncio.sleep(3)")
    page.locator("#run").click()
    editor = frame.locator(".xterm-helper-textarea")
    for key in ("Control+c", "Control+c"):
        editor.press(key)
    expect(page.locator("#status")).to_contain_text("1 queued")
    expect(page.locator("#status")).to_have_text("Python · ready", timeout=15_000)
    repl(page, "visits", "[3, 2]")

    page.locator("#code").fill("while True:\n    pass")
    page.locator("#run").click()
    expect(page.locator("#interrupt")).to_be_enabled()
    for key in ("Control+c", "Control+c"):
        editor.press(key)
    expect(page.locator("#status")).to_contain_text("1 queued")
    before = page.locator("#output > .error").count()
    page.locator("#interrupt").click()
    expect(page.locator("#output > .error").nth(before)).to_contain_text("KeyboardInterrupt", timeout=30_000)
    repl(page, "soma_twice(4)", "8")
    repl(page, "visits", "[3, 2]")
    print("PASS queued editor evaluation, interrupt, queue cancellation and recovery", flush=True)

    page.locator("#offline").click()
    expect(page.locator("#offline")).to_have_text("Offline cached", timeout=BOOT_MS)
    server.shutdown()
    server.server_close()
    context.set_offline(True)
    page.reload(wait_until="domcontentloaded")
    frame = wait_for_runtimes(page)
    repl(page, "('visits' in globals(), np.arange(4).tolist())", "(False, [0, 1, 2, 3])")
    repl(page, "visits = [0, 0]; visits", "[0, 0]")
    editor_keys(page, frame, "Control+c", "Control+c")
    repl(page, "(visits, soma_twice(3))", "([1, 1], 6)")
    assert not errors, errors
    assert not off_origin, sorted(off_origin)
    print("PASS offline cold runtimes and editor file restored from IndexedDB", flush=True)


def main():
    with pages_site() as (site, server), sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("SOMA_CHROMIUM"),
            args=["--enable-unsafe-swiftshader"],
        )
        print("Chromium", browser.version, flush=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        try:
            qualify(page, context, site, server)
        except Exception:
            print("Workspace:", page.locator("body").inner_text(timeout=3000)[-3500:], flush=True)
            for frame in page.frames:
                if "xterm-atomics-pdump" in frame.url:
                    print("Editor:", frame.evaluate("window.__wasmacsDebugScreenText?.()"), flush=True)
                    print("Editor log:", frame.locator("#debug-panel").text_content(timeout=3000)[-2200:], flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
