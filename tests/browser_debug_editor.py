"""Drive the production Emacs Wasm debugger against the tab's live CPython."""
import os
from time import monotonic

from playwright.sync_api import sync_playwright, expect
from browser import elisp, pages_site, repl, wait_for_runtimes
from browser_ty import key, screen, source, wait


def observe(page, frame, form):
    page.evaluate("window.somaDebugProbe = null")
    elisp(frame, '(soma--send (list :type "debug-test-observation" :value '
          '(condition-case err ' + form + ' (error (format "failed: %S" err)))))')
    page.wait_for_function("window.somaDebugProbe !== null", timeout=15000)
    return page.evaluate("window.somaDebugProbe.value")


def check(page, frame, predicate):
    deadline = monotonic() + 12
    while monotonic() < deadline:
        if observe(page, frame, predicate) is True:
            return
        page.wait_for_timeout(150)
    debug = observe(page, frame, '(format "%S" (list soma-debug--state soma-debug--run-id soma-debug--stop-id (buffer-name) soma-debug--marker soma-debug--deferred-location))')
    raise AssertionError((predicate, debug, screen(frame)))


def stop(page, frame, line, snapshot=False):
    expect(page.locator("#status")).to_contain_text("paused", timeout=30000)
    predicate = ('(and (equal soma-debug--state "paused") (overlayp soma-debug--marker) '
                 '(eq (overlay-buffer soma-debug--marker) (current-buffer)) '
                 '(= (line-number-at-pos (overlay-start soma-debug--marker)) %d)' % line)
    if snapshot:
        predicate += ' (eq (current-buffer) soma-debug--snap-view) buffer-read-only'
    check(page, frame, predicate + ')')


def main():
    with pages_site() as (site, _), sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"),
                                     args=["--enable-unsafe-swiftshader"])
        try:
            page = browser.new_page(viewport={"width": 1580, "height": 960})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(site, wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            page.evaluate("""() => addEventListener('message', e => {
                if (e.origin !== location.origin || e.source !== document.querySelector('#editor').contentWindow ||
                    e.data?.type !== 'wasmacs:message') return;
                const m = JSON.parse(e.data.text);
                if (m.type === 'debug-test-observation') window.somaDebugProbe = m;
            })""")
            text = ('def nested(n):\n    value = n + 1\n    return 2 * value\n\n'
                    'def calculate(seed):\n    total = 0\n    for i in range(3):\n'
                    '        total += nested(seed+i)\n    return total\n\n'
                    'answer = calculate(3)\nanswer\n')
            source(frame, text, text.index("total +=") + 1)
            key(frame, "Control+u", "Control+c", "b")
            wait(frame, "Break when")
            frame.locator(".xterm-helper-textarea").press_sequentially("i == 1")
            key(frame, "Enter")
            wait(frame, "Set breakpoint on line 8")
            key(frame, "Control+c", "d")
            stop(page, frame, 8)
            # This stop was in the second iteration, selected by the real condition.
            key(frame, "F11")
            stop(page, frame, 2)
            key(frame, "F10")
            stop(page, frame, 3)
            # Changing an unsaved file clears its marker immediately. The next
            # stop must visit an immutable copy of the executing revision.
            assert observe(page, frame, '(progn (goto-char (point-min)) (insert "# edited while paused\\n") (not soma-debug--marker))') is True
            key(frame, "Shift+F11")
            stop(page, frame, 7, snapshot=True)
            assert observe(page, frame, '(buffer-string)') == text
            key(frame, "F5")
            expect(page.locator("#status")).to_contain_text("ready", timeout=15000)
            page.get_by_role("button", name="Python & figures").click()
            repl(page, "answer", "30")
            check(page, frame, '(and (equal soma-debug--state "idle") (not soma-debug--marker) (not soma-debug-session-mode))')
            print("PASS Emacs conditional breakpoint, native stepping keys, immutable source and live continue", flush=True)

            # A debug call must execute the existing function object. The
            # result and its earlier revision survive an edit of the file.
            assert observe(page, frame, '(progn (switch-to-buffer "experiment.py") (goto-char (point-min)) (search-forward "total +=") t)') is True
            key(frame, "Control+c", "b")
            key(frame, "Control+u", "Control+c", "d")
            wait(frame, "Python call:")
            key(frame, "Control+a", "Control+k")
            frame.locator(".xterm-helper-textarea").press_sequentially("nested(10)")
            key(frame, "Enter")
            stop(page, frame, 2, snapshot=True)
            key(frame, "F5")
            expect(page.locator("#output > .result").last).to_have_text("22")
            print("PASS calling a pre-existing function stops on its original unsaved source", flush=True)

            assert observe(page, frame, '(progn (switch-to-buffer "experiment.py") t)') is True
            failing = 'def sample_error():\n    local_array = np.arange(6)\n    raise ValueError("debug fixture")\nsample_error()\n'
            source(frame, failing)
            key(frame, "Control+c", "Control+c")
            expect(page.locator("#output > .error").last).to_contain_text("ValueError: debug fixture")
            assert observe(page, frame, '(progn (goto-char (point-min)) (insert "# after exception\\n") t)') is True
            key(frame, "Alt+x")
            frame.locator(".xterm-helper-textarea").press_sequentially("soma-debug-post-mortem")
            key(frame, "Enter")
            stop(page, frame, 3, snapshot=True)
            assert observe(page, frame, '(buffer-string)') == failing
            key(frame, "F5")
            expect(page.locator("#status")).to_contain_text("ready")
            page.get_by_role("button", name="Python & figures").click()
            repl(page, "answer", "30")
            print("PASS post-mortem from an ordinary editor evaluation keeps the original revision", flush=True)

            check(page, frame, '(equal soma-debug--state "idle")')
            # Region launch keeps the file's source line numbers and leaves surrounding code alone.
            assert observe(page, frame, '(progn (switch-to-buffer "experiment.py") t)') is True
            region = 'raise AssertionError("outside region")\nregion_value = 19\nregion_value + 4\n'
            source(frame, region, region.index("region_value") + 1)
            key(frame, "Control+Space", "Control+n", "Control+e")
            key(frame, "Control+c", "d")
            stop(page, frame, 2)
            # Add a breakpoint after launch, then clear it at the next stop.
            key(frame, "Control+n", "Control+c", "b")
            wait(frame, "Set breakpoint on line 3")
            key(frame, "F5")
            stop(page, frame, 3)
            key(frame, "Control+c", "b")
            wait(frame, "Cleared breakpoint on line 3")
            key(frame, "F5")
            expect(page.locator("#output > .result").last).to_have_text("23")
            check(page, frame, '(equal soma-debug--state "idle")')
            print("PASS region-only execution, source offsets, and adding or removing live breakpoints", flush=True)

            # Org executes through the existing notebook result pipeline.
            key(frame, "Alt+x")
            frame.locator(".xterm-helper-textarea").press_sequentially("soma-org-open-example")
            key(frame, "Enter")
            wait(frame, "lab-notes.org")
            key(frame, "Control+c", "d")
            wait(frame, "Evaluate this python code block")
            key(frame, "y")
            expect(page.locator("#status")).to_contain_text("paused", timeout=20000)
            check(page, frame, '(and (equal soma-debug--state "paused") (derived-mode-p (quote org-mode)) (overlayp soma-debug--marker))')
            key(frame, "F5")
            expect(page.locator("#status")).to_contain_text("ready")
            check(page, frame, '(and (string-match-p (regexp-quote "#+RESULTS:\\n: 64 samples, peak 1.000") (buffer-string)) t)')
            print("PASS Org Python debugging preserves ordinary notebook results", flush=True)
            assert not errors, errors
        except Exception:
            if "frame" in locals():
                try:
                    print(screen(frame), flush=True)
                    print(page.locator("#output").inner_text(timeout=2000)[-1000:], flush=True)
                except Exception as diagnostic_error:
                    print(f"Browser diagnostics unavailable: {diagnostic_error}", flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
