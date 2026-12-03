"""Run Org blocks through native Emacs keys and the browser's actual CPython."""
import json
import os
from playwright.sync_api import expect, sync_playwright
from browser import BOOT_MS, elisp, pages_site, repl, wait_for_runtimes
from browser_ty import key, screen, wait


def observe(frame, predicate, label):
    elisp(frame, f'(message "{label}=%s" (and {predicate} t))')
    wait(frame, label + "=t")


def run_block(frame):
    key(frame, "Control+c", "Control+c")


def append_block(frame, source, headers=""):
    block = f"\n#+begin_src python {headers}\n{source}\n#+end_src\n"
    elisp(frame, '(progn (goto-char (point-max)) (let ((start (point))) (insert ' +
          json.dumps(block) + ') (goto-char (1+ start))) (message "block-at-%s" (line-number-at-pos)))')
    wait(frame, "block-at-")
    observe(frame, '(equal (org-element-property :value (org-element-at-point)) ' +
            json.dumps(source + "\n") + ')', "org-fixture-source")


def main():
    with pages_site() as (site, server), sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"),
                                    args=["--enable-unsafe-swiftshader"])
        try:
            page = browser.new_page(viewport={"width": 1600, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(site, wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            key(frame, "Control+x", "Control+f")
            wait(frame, "Find file:")
            frame.locator(".xterm-helper-textarea").press_sequentially("lab-notes.org")
            key(frame, "Enter")
            wait(frame, "lab-notes.org")
            observe(frame, "(derived-mode-p 'org-mode)", "org-find-file")
            key(frame, "Alt+x")
            frame.locator(".xterm-helper-textarea").press_sequentially("soma-org-open-example")
            key(frame, "Enter")
            wait(frame, "* Sample a signal")

            run_block(frame)
            wait(frame, "Evaluate this python code block")
            key(frame, "y")
            page.wait_for_function("document.querySelector('.js-plotly-plot')?.data?.[0]?.type === 'scatter'")
            wait(frame, "64 samples, peak")
            observe(frame, '(string-match-p (regexp-quote "#+RESULTS:\\n: 64 samples, peak 1.000") (buffer-string))',
                    "org-output")
            # Preserve and test Org's ordinary confirmation once; skip prompts for the remaining fixture.
            elisp(frame, '(progn (setq-local org-confirm-babel-evaluate nil) (goto-char (point-max)) (search-backward "field.shape") (message "second-block"))')
            wait(frame, "second-block")
            run_block(frame)
            page.wait_for_function("document.querySelector('.js-plotly-plot')?.data?.[0]?.type === 'surface'")
            wait(frame, "(64, 64)")
            repl(page, "int(field.size)", "4096")
            run_block(frame)
            expect(page.locator(".figure-card")).to_have_count(3)
            wait(frame, "Code block evaluation complete")
            observe(frame, '(= 2 (how-many "^#\\\\+RESULTS:" (point-min) (point-max)))', "org-replace")
            print("PASS Org output/value results, notebook replacement, shared NumPy, scatter and surface", flush=True)

            append_block(frame, 'raise ValueError("org failure")')
            run_block(frame)
            wait(frame, "ValueError: org failure")
            observe(frame, '(string-match-p "lab-notes.org\\\", line [0-9]+" (buffer-string))', "org-traceback")

            # An asynchronous result must follow its source, even across edits.
            append_block(frame, 'import asyncio\nawait asyncio.sleep(3)\n"stale value"')
            run_block(frame)
            expect(page.locator("#status")).to_contain_text("running")
            elisp(frame, '(progn (search-forward "stale value") (replace-match "edited value") (message "edited-pending-block"))')
            wait(frame, "edited-pending-block")
            wait(frame, "Python block changed")
            observe(frame, '(not (string-match-p ": .stale value" (buffer-string)))', "org-stale")

            append_block(frame, 'raise AssertionError("should not run")', ":eval never")
            count = page.locator("#output .input").count()
            run_block(frame)
            wait(frame, "disabled")
            assert page.locator("#output .input").count() == count
            elisp(frame, '(progn (goto-char (point-max)) (insert "\\n- [ ] decision\\n") (forward-line -1) (message "on-checkbox"))')
            wait(frame, "on-checkbox")
            run_block(frame)
            observe(frame, '(string-match-p (regexp-quote "[X] decision") (buffer-string))', "org-checkbox")
            elisp(frame, '(progn (save-buffer) (kill-buffer) (find-file "/home/user/lab-notes.org") (message "notes-reopened"))')
            wait(frame, "notes-reopened")
            observe(frame, '(string-match-p "Figure: Signal products" (buffer-string))', "org-saved")
            print("PASS traceback, stale-result suppression, disabled block, native checkbox, saved results", flush=True)
            page.locator("#offline").click()
            expect(page.locator("#offline")).to_have_text("Offline cached", timeout=BOOT_MS)
            server.shutdown()
            server.server_close()
            page.context.set_offline(True)
            page.reload(wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            elisp(frame, "(soma-org-open-example)")
            wait(frame, "lab-notes.org")
            observe(frame, '(string-match-p "Figure: Signal products" (buffer-string))', "org-offline-saved")
            elisp(frame, '(progn (setq-local org-confirm-babel-evaluate nil) (goto-char (point-min)) (search-forward "import numpy") (message "offline-block"))')
            wait(frame, "offline-block")
            run_block(frame)
            expect(page.locator(".figure-card")).to_have_count(1)
            repl(page, "wave.size", "64")
            print("PASS saved notebook, Python evaluation and plot after offline cold reload", flush=True)
            assert not errors, errors
        except Exception:
            if "frame" in locals():
                print(screen(frame), flush=True)
            if "page" in locals():
                print(page.locator("#output").inner_text()[-1200:], flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
