"""Qualify HTTP, Python handoff and local Chrome HAR review with loopback fixtures."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser import elisp, pages_site, repl, wait_for_runtimes
from browser_org import append_block, observe, run_block
from browser_ty import wait

PANEL = Path(__file__).resolve().parents[1] / "chrome" / "panel.js"


@contextmanager
def api_fixture(origin):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(201 if self.path.startswith("/updated") else 200)
            if self.path != "/private":
                self.send_header("Access-Control-Allow-Origin", origin)
            if self.path.startswith("/reports/"):
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                report = b"run\nloss=4\nstable\ncount=8" if self.path.endswith("first") else b"run\nloss=3\nstable\ncount=9"
                self.wfile.write(report)
                return
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.startswith("/updated"):
                self.wfile.write(json.dumps({"values": [3, None, 13], "a/b~": "<em>literal text</em>"}).encode())
                return
            self.wfile.write(b'{"values":[3,5,8],"message":"a string, including \\"quotes\\""}')

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def devtools_export(context, fixture_url):
    # Run the actual panel against the documented Chrome callback shape.
    # The panel receives the log itself, while a .har file wraps it in "log".
    page = context.new_page()
    page.set_content('<button id="export">Export</button><output id="status"></output>')
    page.evaluate("""url => {
      const entry = {time: 23, request: {method: 'GET', url: url + '/values?token=fixture#test',
        headers: [{name:'X-Api-Key', value:'fixture-key'}, {name:'Accept',value:'application/json'}],
        postData:{text:'example private body'}}, response:{status:200}};
      window.chrome = window.chrome || {};
      window.chrome.devtools = {network:{getHAR: callback => callback({version:'1.2', entries:[entry]})}};
    }""", fixture_url)
    page.add_script_tag(content=PANEL.read_text())
    with page.expect_download() as download:
        page.locator("#export").click()
    payload = download.value.path().read_bytes()
    record = json.loads(payload)["log"]["entries"][0]
    assert record["request"]["url"] == fixture_url + "/values"
    assert record["request"]["headers"] == [{"name": "Accept", "value": "application/json"}]
    assert b"fixture-key" not in payload and b"example private body" not in payload
    page.close()
    return payload


def qualify_org_handoff(page, frame):
    elisp(frame, "(soma-org-open-example)")
    wait(frame, "lab-notes.org")
    append_block(frame, 'samples = np.asarray(response["body"]["values"])\n'
                        'plot(np.arange(len(samples)), samples, title="Fetched samples")\n'
                        'print(f"HTTP sample total {samples.sum()}")', ":session soma :results output")
    run_block(frame)
    wait(frame, "Evaluate this python code block")
    frame.evaluate("window.__wasmacsDebugSendInputBytes([121,101,115,13])")
    page.wait_for_function("""() => [...document.querySelectorAll('.js-plotly-plot')].some(plot =>
        plot.layout.title.text === 'Fetched samples' && plot.data[0].y.join(',') === '3,5,8')""")
    wait(frame, "HTTP sample total 16")
    observe(frame, '(and (string-match-p (regexp-quote ": HTTP sample total 16") (buffer-string)) '
                   '(string-match-p "Figure: Fetched samples" (buffer-string)))', "http-org-results")
    print("PASS fetched JSON → shared NumPy → Org results and interactive Plotly figure", flush=True)


def main():
    with pages_site() as (site, _), sync_playwright() as playwright:
        origin = urlsplit(site)
        with api_fixture(f"{origin.scheme}://{origin.netloc}") as (api, sent):
            browser = playwright.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"),
                                                 args=["--enable-unsafe-swiftshader"])
            try:
                context = browser.new_context(viewport={"width": 1600, "height": 900})
                har = devtools_export(context, api)
                page = context.new_page()
                page.goto(site, wait_until="domcontentloaded")
                frame = wait_for_runtimes(page)
                page.get_by_role("button", name="HTTP / HAR").click()
                page.get_by_text("Chrome HAR import", exact=True).click()
                page.locator("#http-har").set_input_files(
                    {"name": "fixture.har", "mimeType": "application/json", "buffer": har})
                expect(page.locator("#http-captures option")).to_have_count(1)
                page.locator("#http-load").click()
                expect(page.locator("#http-url")).to_have_value(api + "/values")
                assert sent == [], sent
                page.locator("#http-send").click()
                expect(page.locator("#http-result")).to_contain_text('"values"')
                assert sent == ["/values"], sent
                page.locator("#http-python").click()
                expect(page.locator("#output > .result").last).to_contain_text("HTTP 200")
                repl(page, "(response['status'], int(np.asarray(response['body']['values']).sum()))", "(200, 16)")
                qualify_org_handoff(page, frame)
                # A response enters Python as structured data and is never echoed
                # as source code. The same endpoint can be called from the REPL.
                assert '"message"' not in page.locator("#output").inner_text()
                repl(page, f"reply = await http({api + '/values'!r})\nint(np.sum((await reply.json())['values']))", "16")
                page.get_by_role("button", name="HTTP / HAR").click()
                page.locator("#http-url").fill(api + "/private")
                page.locator("#http-send").click()
                expect(page.locator("#http-result")).to_contain_text("CORS")
                expect(page.locator("#http-python")).to_be_disabled()
                assert sent == ["/values", "/values", "/private"], sent
                # A structured clone failure must leave the persistent kernel available.
                page.evaluate("""() => window.dispatchEvent(new CustomEvent('soma:response',
                    {detail: {status: 200, body: () => {}}}))""")
                expect(page.locator("#notice")).to_contain_text("Could not send")
                page.get_by_role("button", name="Python & figures").click()
                repl(page, "int(np.sum(response['body']['values']))", "16")
                page.get_by_role("button", name="HTTP / HAR").click()
                # History selection and comparison never send another request.
                page.locator("#http-remember").check()
                page.locator("#http-url").fill(api + "/updated?project=test-run&access_token=secret-marker")
                page.locator("#http-send").click()
                expect(page.locator("#http-summary")).to_contain_text("201")
                page.get_by_role("button", name="JSON tree").click()
                page.locator("#http-tree summary").filter(has_text='"values"').click()
                expect(page.locator("#http-tree")).to_contain_text("13")
                expect(page.locator("#http-tree")).to_contain_text("<em>literal text</em>")
                expect(page.locator("#http-tree em")).to_have_count(0)
                page.get_by_role("button", name="Schema", exact=True).click()
                page.locator("#http-baseline").select_option(index=1)
                schema_text = page.locator("#http-result").inner_text()
                schema = json.loads(schema_text.split("\n\n", 1)[1])
                assert schema["required"] == ["values"] and "message" in schema["properties"], schema
                assert schema["properties"]["values"]["items"]["type"] == ["integer", "null"], schema
                page.get_by_role("button", name="Diff", exact=True).click()
                expect(page.locator("#http-result")).to_contain_text("/body/values/1  5 → null")
                expect(page.locator("#http-result")).to_contain_text("+ /body/a~1b~0")
                expect(page.locator("#http-result")).to_contain_text("/status  200 → 201")
                page.locator("#http-history").select_option(index=2)
                page.locator("#http-reuse").click()
                expect(page.locator("#http-url")).to_have_value(api + "/values")
                assert len(sent) == 4, sent
                archived = page.evaluate("""() => Object.entries(localStorage).find(([k]) =>
                    k.startsWith('soma.http.history.'))[1]""")
                for marker in ["access_token", "secret-marker", "test-run", "a/b~", "message", "headers", "body"]:
                    assert marker not in archived, archived
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#run")).to_be_enabled(timeout=90_000)
                page.get_by_role("button", name="HTTP / HAR").click()
                expect(page.locator("#http-history option")).to_have_count(3)
                expect(page.locator("#http-python")).to_be_disabled()
                page.locator("#http-reuse").click()
                expect(page.locator("#http-url")).to_have_value(api + "/updated")
                page.locator("#http-clear").click()
                expect(page.locator("#http-history")).to_be_disabled()
                assert len(sent) == 4, sent
                for name in ("first", "second"):
                    page.locator("#http-url").fill(api + "/reports/" + name)
                    page.locator("#http-send").click()
                    expect(page.locator("#http-result")).to_contain_text("count=8" if name == "first" else "count=9")
                page.get_by_role("button", name="Diff", exact=True).click()
                expect(page.locator("#http-result")).to_contain_text('− /body line 2  "loss=4"')
                expect(page.locator("#http-result")).to_contain_text('+ /body line 4  "count=9"')
                expect(page.get_by_role("button", name="JSON tree")).to_be_disabled()
                print("PASS retained metadata, lazy JSON tree, combined sample schema, response diffs and no replay", flush=True)
                print("PASS DevTools export fixture, manual HAR import, CORS and JSON response → NumPy", flush=True)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
