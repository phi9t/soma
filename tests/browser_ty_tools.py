"""Exercise native Flymake, ElDoc and semantic edits in the real Wasm editor."""
import json
import os
from time import monotonic

from playwright.sync_api import expect, sync_playwright
from browser import pages_site, wait_for_runtimes, elisp
from browser_ty import source, key, screen, wait


def observe(frame, predicate, label, timeout=20):
    deadline = monotonic() + timeout
    marker = "checked-" + label
    # Allow the editor's background checks to reach their idle threshold.
    frame.page.wait_for_timeout(1500)
    while monotonic() < deadline:
        # Build the marker in Lisp so the input form does not match its own echo.
        elisp(frame, f'(message (if {predicate} (concat "checked-" "{label}") "waiting"))')
        frame.page.wait_for_timeout(1300)
        if marker in screen(frame):
            return
    raise AssertionError(label + "\n" + screen(frame))


def main():
    with pages_site() as (site, _), sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page = browser.new_page(viewport={"width": 1550, "height": 1000})
            page.goto(site, wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            # Hold one real reply so it lands in the middle of C-c C-z.
            frame.evaluate("""() => {
              function hold(event) {
                if (event.data?.type !== "soma:editor-reply") return;
                event.stopImmediatePropagation();
                window.removeEventListener("message", hold, true);
                window.heldTyReply = Array.from(event.data.bytes);
              }
              window.addEventListener("message", hold, true);
            }""")
            source(frame, 'bad: int = "wrong"\n')
            frame.wait_for_function("window.heldTyReply", timeout=30000)
            key(frame, "Control+c")
            page.evaluate("""bytes => document.querySelector("#editor").contentWindow.postMessage(
              {type:"soma:editor-reply", bytes: new Uint8Array(bytes)}, location.origin)""",
                          frame.evaluate("window.heldTyReply"))
            wait(frame, "Flymake[1 0]")
            key(frame, "Control+z")
            expect(page.locator("#code")).to_be_focused(timeout=10000)
            print("PASS a background diagnostic preserves an in-progress Emacs key sequence", flush=True)

            observe(frame, '(and flymake-mode (seq-some (lambda (d) (and (eq (flymake-diagnostic-type d) :error) (string-match-p "invalid-assignment" (flymake-diagnostic-text d)))) (flymake-diagnostics)))', "flymake")
            source(frame, "bad: int = 1\n")
            observe(frame, "(and (null (flymake-diagnostics)) (flymake-reporting-backends))", "corrected")
            print("PASS automatic Flymake error and clearing after correction", flush=True)

            text = "def scale(value: int, factor: float) -> float:\n    return value * factor\nsample = scale(2, 3.0)\n"
            source(frame, text, text.index("3.0)") + 1)
            key(frame, "ArrowRight")
            wait(frame, "factor: float", timeout=20000)
            observe(frame, '(and soma-ty--eldoc-text (string-match-p "factor" soma-ty--eldoc-text))', "eldoc")
            key(frame, "Control+c", "Control+v")
            observe(frame, '(and soma-ty-inlay-mode (seq-some (lambda (o) (string-match-p "float" (overlay-get o (quote before-string)))) soma-ty--inlays))', "inlays")
            observe(frame, f"(equal (buffer-string) {json.dumps(text)})", "unmodified")
            key(frame, "Control+c", "Control+v")
            observe(frame, "(and (null soma-ty-inlay-mode) (null soma-ty--inlays))", "hidden")
            print("PASS ElDoc signature and reversible display-only inlay hints", flush=True)

            helper = "def soma_double_it(value: int) -> int:\n    return value * 2\n"
            elisp(frame, f'(with-temp-file "/home/user/helper.py" (insert {json.dumps(helper)}))')
            source(frame, "answer = soma_doub")
            key(frame, "Control+c", "i")
            wait(frame, "ty: imported soma_double_it from helper")
            observe(frame, '(and (string-match-p "from helper import soma_double_it" (buffer-string)) (string-match-p "answer = soma_double_it" (buffer-string)))', "import")
            print("PASS ty completion inserts the selected symbol and its import", flush=True)

            text = 'from helper import soma_double_it\nanswer = soma_double_it(3)\nnote = "soma_double_it"\n'
            source(frame, text, text.index("soma_double_it(3)") + 3)
            key(frame, "Control+c", "Control+n")
            wait(frame, "Rename Python symbol to")
            frame.locator(".xterm-helper-textarea").press_sequentially("scale_twice")
            key(frame, "Enter")
            wait(frame, "Rename 3 references")
            key(frame, "y")
            wait(frame, "renamed 3 occurrences in 2 buffers")
            observe(frame, f"(equal (buffer-string) {json.dumps(text.replace('soma_double_it', 'scale_twice', 2))})", "rename")
            observe(frame, '(with-current-buffer (get-file-buffer "/home/user/helper.py") (and (buffer-modified-p) (string-prefix-p "def scale_twice(" (buffer-string))))', "otherfile")
            print("PASS cross-file symbol rename preserves string literals and stages all buffers", flush=True)
        except Exception:
            if "frame" in locals():
                print(screen(frame), flush=True)
                print(page.locator("#ty-status").inner_text(), page.locator("#ty-status").get_attribute("title"), flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
