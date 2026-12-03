"""Qualify both CPython tracing backends and kernel interruption in Chromium."""
import os

from playwright.sync_api import sync_playwright

from browser import pages_site, wait_for_runtimes


HARNESS = """async () => {
  const transport = await import('./debug-transport.js');
  const worker = new Worker('./kernel-worker.js', {type: 'module'});
  const interrupt = new SharedArrayBuffer(1);
  const events = [];
  let pending, mailbox, stopId, seq = 0, id = 0;
  worker.onmessage = ({data}) => { events.push(data); if (pending) pending(); };
  async function event(match) {
    for (;;) {
      const index = events.findIndex(match);
      if (index >= 0) return events.splice(index, 1)[0];
      await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => {
          pending = null;
          reject(Error('No worker reply: ' + JSON.stringify(events).slice(-800)));
        }, 30000);
        pending = () => { clearTimeout(timeout); pending = null; resolve(); };
      });
    }
  }
  worker.postMessage({type: 'init', interrupt});
  const ready = await event(m => m.type === 'ready' || m.type === 'fatal');
  if (ready.type !== 'ready') throw Error(ready.error);
  window.kernel = {
    launch(code, options = {}) {
      id++; mailbox = transport.createDebugMailbox();
      worker.postMessage({type: 'debug', id, code, file: '/home/user/a.py', line: 1, mailbox, ...options});
    },
    async stopped() {
      const m = await event(m => m.id === id && (m.event === 'stopped' || m.type === 'result'));
      if (m.type === 'result') throw Error('Ended before stop: ' + JSON.stringify(m));
      stopId = m.body.stopId;
      return m.body;
    },
    async request(command, args = {}) {
      transport.writeDebugCommand(mailbox, {seq: ++seq, stopId, command, arguments: args});
      const reply = await event(m => m.type === 'debug-response' && m.id === id && m.request_seq === seq);
      if (!reply.success) throw Error(reply.message);
      return reply.body;
    },
    interrupt() {
      Atomics.store(new Uint8Array(interrupt), 0, 2);
      transport.wakeDebugger(mailbox);
      worker.postMessage({type: 'debug-cancel', id});
    },
    pause() { transport.requestDebugPause(mailbox); },
    result() { return event(m => m.type === 'result' && m.id === id); },
    async evaluate(code) {
      worker.postMessage({type:'eval', id:++id, file:'<repl>', line:1, code});
      return this.result();
    },
    close() { worker.terminate(); }
  };
}"""


def check_backend(page, backend):
    code = "def f(x):\n    q = np.arange(x)\n    return int(q.sum())\nres = f(4)\nres"
    page.evaluate("([code, backend]) => kernel.launch(code, {backend, stopOnEntry: false, breakpoints:[{line:4}]})",
                  [code, backend])
    stop = page.evaluate("kernel.stopped()")
    assert stop["backend"] == backend and stop["frames"][0]["line"] == 4, stop
    page.evaluate("kernel.request('stepIn')")
    assert page.evaluate("kernel.stopped()")["frames"][0]["line"] == 2
    page.evaluate("kernel.request('next')")
    frame = page.evaluate("kernel.stopped()")["frames"][0]
    assert frame["line"] == 3
    def evaluate(expression):
        return page.evaluate("args => kernel.request('evaluate', args)", {"frameId": frame["id"], "expression": expression})
    assert evaluate("np.isfinite(q).all()")["result"] == "True"
    array = evaluate("q")["variablesReference"]
    assert page.evaluate("h => kernel.request('inspectArray', {variablesReference:h})", array)["shape"] == [4]
    evaluate("q.__setitem__(0, 5)")
    page.evaluate("kernel.request('stepOut')")
    assert page.evaluate("kernel.stopped()")["frames"][0]["line"] == 5
    page.evaluate("kernel.request('continue')")
    result = page.evaluate("kernel.result()")
    assert result["result"] == "11" and result["debugOutcome"] == "completed", result
    print("PASS live worker", backend, "stepping, array inspection and same-object mutation", flush=True)


def main():
    with pages_site() as (site, _), sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page = browser.new_page()
            page.goto(site, wait_until="domcontentloaded")
            wait_for_runtimes(page)
            page.evaluate(HARNESS)
            for backend in ("monitoring", "settrace"):
                check_backend(page, backend)
            page.evaluate("code => kernel.launch(code)", "import asyncio\nawait asyncio.Event().wait()")
            page.evaluate("kernel.stopped()")
            page.evaluate("kernel.request('continue')")
            page.wait_for_timeout(250)
            page.evaluate("kernel.interrupt()")
            assert page.evaluate("kernel.result()")["debugOutcome"] == "aborted"
            assert page.evaluate("kernel.evaluate('1+2')")["result"] == "3"
            page.evaluate("code => kernel.launch(code, {stopOnEntry:false})", "n = 0\nwhile True:\n    n += 1")
            page.evaluate("kernel.pause()")
            assert page.evaluate("kernel.stopped()")["reason"] == "pause"
            page.evaluate("kernel.request('terminate')")
            assert page.evaluate("kernel.result()")["debugOutcome"] == "aborted"
            assert page.evaluate("kernel.evaluate('res')")["result"] == "11"
            print("PASS pause a running loop, terminate, cancel suspended await and reuse interpreter", flush=True)
            page.evaluate("kernel.close()")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
