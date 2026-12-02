"""Verify transactional offline updates using the shipping service worker in Chromium."""
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def release(path, label):
    files = {"index.html": f"<h1>{label}</h1>", "sample.txt": label}
    manifest = []
    for name, content in files.items():
        data = content.encode()
        (path / name).write_bytes(data)
        manifest.append({"path": name, "bytes": len(data), "sha256": sha256(data).hexdigest()})
    (path / "assets.json").write_text(json.dumps(manifest))


CACHE = """async (parallel) => {
    const sw = (await navigator.serviceWorker.ready).active;
    function cache() {
      return new Promise(resolve => {
        const channel = new MessageChannel();
        channel.port1.onmessage = ({data}) => {
          if (data.done) { channel.port1.close(); resolve(data); }
        };
        sw.postMessage({type:"cache-all"}, [channel.port2]);
      });
    }
    return Promise.all(Array.from({length:parallel}, cache));
}"""


def main():
    with TemporaryDirectory() as directory, TemporaryDirectory() as profile, sync_playwright() as playwright:
        site = Path(directory) / "soma"
        site.mkdir()
        release(site, "first")
        shutil.copyfile(ROOT / "web/sw.js", site / "sw.js")
        options = {"executable_path": os.environ["SOMA_CHROMIUM"]} if "SOMA_CHROMIUM" in os.environ else {}
        context = playwright.chromium.launch_persistent_context(profile, **options)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=directory)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                page = context.new_page()
                url = f"http://127.0.0.1:{server.server_port}/soma/"
                page.goto(url)
                page.evaluate("() => navigator.serviceWorker.register('./sw.js')")
                page.wait_for_function("!!navigator.serviceWorker.controller")
                assert all(r["ok"] for r in page.evaluate(CACHE, 2))
                release(site, "second")
                (site / "sample.txt").write_text("damage")  # Same byte length as "second".
                [result] = page.evaluate(CACHE, 1)
                assert not result["ok"] and "Checksum mismatch" in result["text"], result
                page.reload()
                assert page.locator("h1").inner_text() == "first"
                assert page.evaluate("() => fetch('sample.txt?v=123').then(r => r.text())") == "first"
                assert page.evaluate("crossOriginIsolated")
                release(site, "second")
                assert all(r["ok"] for r in page.evaluate(CACHE, 2))
            finally:
                server.shutdown()
                thread.join()
        context.close()
        # A new browser process has no in-memory release pointer or renderer.
        context = playwright.chromium.launch_persistent_context(profile, **options)
        page = context.new_page()
        page.goto(url, timeout=15_000)
        assert page.locator("h1").inner_text() == "second"
        assert page.evaluate("() => fetch('sample.txt?v=456').then(r => r.text())") == "second"
        assert page.evaluate("crossOriginIsolated")
        names = page.evaluate("caches.keys()")
        assert len([n for n in names if n.endswith("-ready")]) == 1, names
        context.close()
    print("PASS concurrent provisioning, corrupt update rollback, clean replacement, offline restart and isolation")


if __name__ == "__main__":
    main()
