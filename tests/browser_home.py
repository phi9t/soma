"""Test workspace isolation and backup restore between two same-origin Pages paths."""
import json
import os
import re

from playwright.sync_api import expect, sync_playwright

from browser import BOOT_MS, editor_keys, elisp, export_workspace, pages_site, repl, wait_for_runtimes


def write_experiment(frame, source):
    form = (f'(progn (erase-buffer) (insert {json.dumps(source)}) '
            '(save-buffer) (goto-char (point-min)) (message "workspace-saved"))')
    elisp(frame, form)
    frame.wait_for_function("window.__wasmacsDebugScreenText().includes('workspace-saved')")


def choose_backup(page, payload):
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Restore files").click()
    chooser.value.set_files({
        "name": "soma-workspace.wasifs", "mimeType": "application/octet-stream", "buffer": payload,
    })


def confirm_backup(page, payload, accept):
    def decide(dialog):
        assert dialog.type == "confirm"
        if accept:
            dialog.accept()
        else:
            dialog.dismiss()

    page.once("dialog", decide)
    with page.expect_event("dialog", timeout=10_000):
        choose_backup(page, payload)


def main():
    with pages_site("second") as (site, _), sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.goto(site, wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            first_source = "# saved in project A\nworkspace_value = int(np.arange(10).sum())\n"
            write_experiment(frame, first_source)
            backup = export_workspace(page, first_source)

            # Same origin and browser profile, different GitHub project path.
            page.goto(site.removesuffix("/soma/") + "/second/", wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            screen = frame.evaluate("window.__wasmacsDebugScreenText()")
            assert "np.linspace" in screen and "saved in project A" not in screen, screen
            second_source = "# saved in project B\nworkspace_value = 81\n"
            write_experiment(frame, second_source)
            export_workspace(page, second_source)
            repl(page, "live_token = 7; live_token", "7")

            # Keep a structurally plausible archive and damage a header checksum.
            broken = bytearray(backup)
            broken[150] ^= 1
            choose_backup(page, bytes(broken))
            expect(page.locator("#notice")).to_contain_text(re.compile("invalid|corrupt|checksum", re.I))
            editor_keys(page, frame, "Control+c", "Control+c")
            repl(page, "(workspace_value, live_token)", "(81, 7)")
            confirm_backup(page, backup, accept=False)
            editor_keys(page, frame, "Control+c", "Control+c")
            repl(page, "(workspace_value, live_token)", "(81, 7)")
            page.reload(wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            editor_keys(page, frame, "Control+c", "Control+c")
            repl(page, "live_token = 7; (workspace_value, live_token)", "(81, 7)")
            print("PASS same-origin project isolation, damaged backup rejection and cancelled restore", flush=True)

            confirm_backup(page, backup, accept=True)
            expect(page.locator("#notice")).to_contain_text(re.compile("restored", re.I), timeout=BOOT_MS)
            page.wait_for_function("""() => document.querySelector('#editor').contentWindow
                .__wasmacsDebugScreenText?.().includes('saved in project A')""", timeout=BOOT_MS)
            frame = wait_for_runtimes(page)
            editor_keys(page, frame, "Control+c", "Control+c")
            repl(page, "(workspace_value, live_token)", "(45, 7)")
            page.reload(wait_until="domcontentloaded")
            frame = wait_for_runtimes(page)
            editor_keys(page, frame, "Control+c", "Control+c")
            repl(page, "(workspace_value, 'live_token' in globals())", "(45, False)")
            print("PASS restored file evaluates in existing Python session and survives page reload", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
