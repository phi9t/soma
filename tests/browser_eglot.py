"""Exercise the bundled Emacs Eglot client against the in-tab LSP worker."""
import json
import os
from time import monotonic
from playwright.sync_api import sync_playwright
from browser import elisp, pages_site, wait_for_runtimes
from browser_ty import key, screen


def inspect(page, frame, form):
    page.evaluate("window.eglotObservation = null")
    form = ('(soma--send (list :type "eglot-test" :value (condition-case err '
            + form + ' (error (format "error: %S" err)))))')
    elisp(frame, form)
    try:
        page.wait_for_function("window.eglotObservation !== null", timeout=15000)
    except Exception:
        print("No editor reply for", form, screen(frame), flush=True)
        raise
    return page.evaluate("window.eglotObservation.value")


def until(page, frame, form):
    deadline = monotonic() + 25
    while monotonic() < deadline:
        value = inspect(page, frame, form)
        if value is True:
            return
        page.wait_for_timeout(250)
    raise AssertionError((form, value, screen(frame)))


def main():
    with pages_site() as (site, _), sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page = browser.new_page(viewport={"width": 1550, "height": 960})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(site, wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            frame.wait_for_function("window.__wasmacsDebugScreenText().includes('Doom loaded') || window.__wasmacsDebugIdleWaitCount > 8", timeout=20000)
            page.evaluate("""() => addEventListener('message', e => {
                if (e.source !== document.querySelector('#editor').contentWindow ||
                    e.data?.type !== 'wasmacs:message') return;
                const m = JSON.parse(e.data.text);
                if (m.type === 'eglot-test') window.eglotObservation = m;
            })""")
            text = ('def twice(n: int) -> int:\n    return 2*n\n\n'
                    'note = "🧪"; bad: str = twice(3)\n')
            assert inspect(page, frame, '(progn (erase-buffer) (insert ' +
                           json.dumps(text, ensure_ascii=False).replace("🧪", r"\U0001F9EA") + ') t)') is True
            # Start through the real command name, allowing the normal
            # initialization, didOpen, and publishDiagnostics cycle to finish.
            key(frame, "Alt+x")
            frame.locator(".xterm-helper-textarea").press_sequentially("soma-ty-eglot")
            key(frame, "Enter")
            until(page, frame, "(and (eglot-managed-p) (eglot-current-server) t)")
            until(page, frame, '(and (seq-find (lambda (d) (string-prefix-p "ty [invalid-assignment]" (flymake-diagnostic-text d))) (flymake-diagnostics)) t)')
            print("PASS Eglot initialize and pushed ty diagnostics in native Flymake", flush=True)

            # Use synchronous jsonrpc requests through Eglot, including a
            # UTF-16 position following an astral character on the same line.
            assert inspect(page, frame, '(progn (goto-char (point-max)) (search-backward "twice") (forward-char 2) t)') is True
            hover = inspect(page, frame, '(plist-get (plist-get (eglot--request (eglot-current-server) :textDocument/hover (eglot--TextDocumentPositionParams)) :contents) :value)')
            assert "twice" in hover, hover
            assert inspect(page, frame, '(progn (eglot-rename "double_it") t)') is True
            assert inspect(page, frame, '(buffer-string)') == text.replace("twice", "double_it")
            print("PASS synchronous Eglot hover and semantic rename through a UTF-16 position", flush=True)

            numpy = "import numpy as np\nnp.linspace(0, 1, 5)\n"
            assert inspect(page, frame, '(progn (erase-buffer) (insert ' + json.dumps(numpy) +
                           ') (search-backward "linspace") (forward-char 2) t)') is True
            loc = inspect(page, frame, '(let* ((found (eglot--request (eglot-current-server) :textDocument/definition (eglot--TextDocumentPositionParams))) (uri (plist-get (aref found 0) :uri))) (with-temp-buffer (insert-file-contents (eglot-uri-to-path uri)) (buffer-string)))')
            assert "numpy" in loc and "def linspace" in loc, loc
            helper = "/home/user/measure.py"
            saved = "def metric(value: int) -> int:\n    return value * 3\n"
            using = "from measure import metric\nresult = metric(4)\n"
            assert inspect(page, frame, '(progn (with-temp-file "' + helper + '" (insert ' +
                           json.dumps(saved) + ')) (erase-buffer) (insert ' + json.dumps(using) +
                           ') (search-backward "metric") (forward-char 2) t)') is True
            # Drop an unsaved buffer overlay. The saved definition must still
            # be resolvable after didClose removes its open document.
            assert inspect(page, frame, '(with-current-buffer (find-file-noselect "' + helper +
                           '") (erase-buffer) (insert "def other(): pass") (set-buffer-modified-p nil)'
                           ' (kill-buffer (current-buffer)))') is True
            target = inspect(page, frame, '(let ((found (eglot--request (eglot-current-server) '
                             ':textDocument/definition (eglot--TextDocumentPositionParams)))) '
                             '(plist-get (aref found 0) :uri))')
            assert target == "file://" + helper, target
            print("PASS closed project module resolves from its saved source", flush=True)
            assert inspect(page, frame, '(progn (eglot-shutdown (eglot-current-server)) (not (eglot-managed-p)))') is True
            print("PASS NumPy source navigation and clean Eglot shutdown", flush=True)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    main()
