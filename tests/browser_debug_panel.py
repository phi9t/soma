"""Use the on-screen debugger controls against a live Pyodide attention example."""
import os
from playwright.sync_api import expect, sync_playwright
from browser import pages_site, wait_for_runtimes


def main():
    with pages_site() as (site, _), sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(site, wait_until="domcontentloaded")
            wait_for_runtimes(page)
            page.locator("[data-view=debug]").click()
            page.locator("#debug-example").click()
            expect(page.locator("#debug-pane")).to_have_attribute("data-phase", "paused", timeout=60000)
            expect(page.locator("#debug-line")).to_contain_text("weights = np.exp")
            page.locator('#debug-variables [data-name="scores"]').click()
            expect(page.locator("#debug-array-meta")).to_contain_text("(8, 8)")
            expect(page.locator("#debug-array-note")).to_contain_text("All 64 values")
            page.wait_for_function("document.querySelector('#debug-chart .js-plotly-plot')?.data[0]?.type === 'heatmap'")
            page.locator("#debug-histogram").click()
            page.wait_for_function("document.querySelector('#debug-chart .js-plotly-plot')?.data[0]?.type === 'bar'")
            page.locator("#debug-reference").fill("scores + 1")
            page.locator("#debug-compare button").click()
            expect(page.locator("#debug-comparison")).to_contain_text("max |Δ| 1")
            page.locator("#debug-expression").fill("scores.shape")
            page.locator("#debug-watch-add").click()
            expect(page.locator("#debug-watch-list")).to_contain_text("scores.shape")
            expr = "np.broadcast_to(scores, (2,8,8))"
            page.locator("#debug-expression").fill(expr)
            page.locator("#debug-evaluate button").first.click()
            page.get_by_role("button",name="Inspect array").first.click()
            expect(page.locator("#debug-array-meta")).to_contain_text("(2, 8, 8)")
            page.locator("#debug-slice-indices input").fill("1")
            page.locator("#debug-slice button").click()
            expect(page.locator("#debug-slice-indices input")).to_have_value("1")
            page.locator("#debug-expression").fill("heatmap(scores)")
            page.locator("#debug-evaluate button").first.click()
            expect(page.locator("#debug-console-output")).to_contain_text("1 figure in Python & figures")
            page.wait_for_function("document.querySelector('#figures .js-plotly-plot')?.data[0]?.type === 'heatmap'")
            print("PASS real attention frame, array slice and distribution, reference comparison, watches and plotting", flush=True)
            for viewport in ({"width":840,"height":640}, {"width":360,"height":780}):
                page.set_viewport_size(viewport)
                page.locator("#debug-pane").evaluate("el => el.scrollTo(0, el.scrollHeight)")
                assert page.locator("#debug-pane").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                # The sticky execution toolbar remains accessible from the console.
                assert page.locator("#debug-next").evaluate("""b => {
                    const rect=b.getBoundingClientRect();
                    return rect.height > 0 && rect.top >= 0 && rect.bottom <= innerHeight;
                }""")
            page.locator("#debug-continue").focus()
            page.keyboard.press("Tab")
            expect(page.locator("#debug-next")).to_be_focused()
            # Preserve the standard Shift+F10 browser context-menu shortcut.
            assert page.evaluate("""() => document.dispatchEvent(new KeyboardEvent("keydown",
                {key:"F10", shiftKey:true, bubbles:true, cancelable:true}))""")
            page.keyboard.press("F10")
            page.set_viewport_size({"width":1500, "height":900})
            expect(page.locator("#debug-line")).to_contain_text("weights /=")
            expect(page.locator("#debug-inspector")).to_be_hidden()
            expect(page.locator("#debug-console-output button[data-handle]")).to_have_count(0)
            page.locator("#debug-stack button").last.click()
            expect(page.locator('#debug-variables [data-name="rng"]')).to_be_visible()
            page.locator("#debug-stack button").first.click()
            expect(page.locator('#debug-variables [data-name="scores"]')).to_be_visible()
            page.locator("#debug-continue").click()
            expect(page.locator("#debug-pane")).to_have_attribute("data-phase", "completed", timeout=20000)
            print("PASS narrow and mobile reflow, keyboard stepping, frame switching, handle expiry and resume", flush=True)
            assert not errors, errors
        except Exception:
            print(page.locator("#debug-pane").inner_text(timeout=2000)[-3600:], flush=True)
            print(page.locator("#output").inner_text(timeout=2000)[-1200:], flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
