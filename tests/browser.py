"""Real Chromium smoke; requires running serve.py."""
from playwright.sync_api import sync_playwright, expect
import os
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
    page=browser.new_page()
    page.on("pageerror",lambda e: print("PAGE ERROR",e))
    page.goto(os.environ.get("LAB_URL","http://localhost:8765/"),wait_until="domcontentloaded")
    expect(page.locator("#status")).to_contain_text("ready",timeout=180000)
    expect(page.locator("#editor-status")).to_contain_text("doom-one",timeout=180000)
    def run(s,expected):
        page.locator("#code").fill(s);page.locator("#run").click()
        expect(page.locator("#output")).to_contain_text(expected,timeout=30000)
        expect(page.locator("#status")).to_contain_text("ready")
    run("a = np.arange(5); int(a.sum())","10")
    run("int(a[-1])","4")
    run("1/0","ZeroDivisionError")
    run("plot(a, a*a); 42","42")
    expect(page.locator(".js-plotly-plot")).to_have_count(1,timeout=30000)
    # Drive the real Emacs command loop, not a synthetic kernel request.
    editor=page.frame_locator("#editor")
    editor.locator(".xterm-helper-textarea").focus()
    page.keyboard.press("Control+c");page.keyboard.press("Control+c")
    expect(page.locator("#output")).to_contain_text("Sine wave",timeout=30000)
    expect(page.locator(".js-plotly-plot")).to_have_count(2,timeout=30000)
    run("int(y.size)","400")
    print("PASS real Emacs -> persistent NumPy -> Plotly")
    browser.close()

