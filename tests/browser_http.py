"""Qualify HTTP, Python handoff and local Chrome HAR review with loopback fixtures."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser import pages_site, repl

PANEL = Path(__file__).resolve().parents[1] / "chrome" / "panel.js"


@contextmanager
def api_fixture(origin):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            if self.path != "/private":
                self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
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


def main():
    with pages_site() as (site, _), sync_playwright() as playwright:
        origin = urlsplit(site)
        with api_fixture(f"{origin.scheme}://{origin.netloc}") as (api, sent):
            browser = playwright.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
            try:
                context = browser.new_context()
                har = devtools_export(context, api)
                page = context.new_page()
                page.goto(site, wait_until="domcontentloaded")
                expect(page.locator("#run")).to_be_enabled(timeout=90_000)
                page.get_by_role("button", name="HTTP / HAR").click()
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
                print("PASS DevTools export fixture, manual HAR import, CORS and JSON response → NumPy", flush=True)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
