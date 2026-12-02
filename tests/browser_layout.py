"""Real browser layout and terminal-font qualification."""
import os
from playwright.sync_api import expect, sync_playwright
from browser import pages_site, wait_for_runtimes, repl, editor_keys, elisp

def font(frame, px):
    expect(frame.locator("[data-soma-font-size]")).to_have_attribute("data-soma-font-size", str(px))
    # xterm's actual DOM character measurement changes with its font option.
    frame.wait_for_function("""size => {
        const el=document.querySelector('.xterm-char-measure-element');
        return el && parseFloat(getComputedStyle(el).fontSize) === size;
    }""", arg=px,timeout=10000)

def layout(page, value):
    page.locator("#layout").select_option(value)
    expect(page.locator("main")).to_have_attribute("data-layout", value)

def main():
    with pages_site() as (site, server), sync_playwright() as p:
        b=p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"),args=["--enable-unsafe-swiftshader"])
        try:
            page=b.new_page(viewport={"width":1440,"height":900})
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(site,wait_until="domcontentloaded")
            frame=wait_for_runtimes(page)
            font(frame,14)
            size=lambda: frame.evaluate("document.querySelector('.xterm-char-measure-element').getBoundingClientRect().width")
            initial=size()
            page.locator("#font-up").click();font(frame,15)
            assert size()>initial
            page.locator("#font-down").click();font(frame,14)
            page.locator("#font-down").click();font(frame,13)
            assert size()<initial
            page.locator("#font-reset").click();font(frame,14)
            print("PASS actual terminal glyph sizing and font reset",flush=True)
            repl(page,"layout_token = 73; layout_token","73")
            elisp(frame,'(progn (goto-char (point-max)) (insert "\\n# unsaved layout marker\\n") (message "layout-marker"))')
            frame.wait_for_function("window.__wasmacsDebugScreenText().includes('layout-marker')")
            editor_keys(page,frame,"Control+c","Control+c")
            page.wait_for_function("document.querySelector('.scatterlayer .js-line')")
            plot=page.locator(".js-plotly-plot").first
            plot.evaluate("el => el.__layoutSentinel = 73")
            for mode in ["stack","columns","results","editor","split"]:
                layout(page,mode)
                assert frame in page.frames,mode
                if mode=="editor":
                    expect(page.locator(".side")).to_be_hidden()
                    frame.locator(".xterm-helper-textarea").press("Control+c")
                    frame.locator(".xterm-helper-textarea").press("Control+z")
                    expect(page.locator("main")).to_have_attribute("data-layout","columns")
                    expect(page.locator("#code")).to_be_focused()
                elif mode=="results":
                    expect(page.locator(".editor")).to_be_hidden()
                    page.locator("#code").press("Escape")
                    expect(page.locator("main")).to_have_attribute("data-layout","columns")
                    expect(frame.locator(".xterm-helper-textarea")).to_be_focused()
                else:
                    expect(page.locator(".editor")).to_be_visible()
                    expect(page.locator(".side")).to_be_visible()
                assert plot.evaluate("el => el.__layoutSentinel")==73
                assert "unsaved layout marker" in frame.evaluate("window.__wasmacsDebugScreenText()")
                repl(page,"layout_token","73")
            print("PASS all five layouts preserve editor, unsaved buffer, plot and kernel; focus shortcuts recover hidden panes",flush=True)
            layout(page,"stack")
            page.locator("#divider").press("ArrowDown")
            expect(page.locator("#divider")).to_have_attribute("aria-valuenow","51")
            page.locator("#science-divider").press("ArrowDown")
            expect(page.locator("#science-divider")).to_have_attribute("aria-valuenow","53")
            page.locator("#font-down").click();font(frame,13)
            page.reload(wait_until="domcontentloaded");frame=wait_for_runtimes(page)
            expect(page.locator("#layout")).to_have_value("stack")
            expect(page.locator("#divider")).to_have_attribute("aria-valuenow","51")
            expect(page.locator("#science-divider")).to_have_attribute("aria-valuenow","53")
            font(frame,13)
            layout(page,"columns");page.set_viewport_size({"width":650,"height":820})
            expect(page.locator("#divider")).to_have_attribute("aria-orientation","horizontal")
            expect(page.locator("#science-divider")).to_have_attribute("aria-orientation","horizontal")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.set_viewport_size({"width":1440,"height":900})
            layout(page,"editor");page.reload(wait_until="domcontentloaded");frame=wait_for_runtimes(page)
            expect(page.locator("#layout")).to_have_value("editor");font(frame,13)
            frame.locator(".xterm-helper-textarea").press("Control+c");frame.locator(".xterm-helper-textarea").press("Control+z")
            expect(page.locator("#layout")).to_have_value("columns")
            repl(page,"int(np.arange(5).sum())","10")
            assert not errors,errors
            print("PASS split resizing, preferences after reload, narrow viewport and focus-mode startup",flush=True)
        finally: b.close()

if __name__=="__main__": main()
