"""Qualify a standard DAP client against the public in-page adapter in Chromium."""
import os
from playwright.sync_api import sync_playwright, expect
from browser import pages_site, repl, wait_for_runtimes

CLIENT = """async () => {
  const {connectDebugAdapter} = await import('./debug-adapter.js');
  const port = connectDebugAdapter(), events = [], pending = new Map();
  let seq = 0;
  port.onmessage = ({data: m}) => {
    if (m.type === 'event') { events.push(m); return; }
    const callback = pending.get(m.request_seq);
    if (callback) { pending.delete(m.request_seq); callback(m); }
  };
  window.dap = {
    events, request(command, args = {}) {
      const id = ++seq;
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => {pending.delete(id); reject(Error('No DAP reply: '+command));}, 15000);
        pending.set(id, m => { clearTimeout(timeout); m.success ? resolve(m.body) : reject(Error(m.message)); });
        port.postMessage({seq: id, type:'request', command, arguments:args});
      });
    }
  };
}"""


def request(page, command, args=None):
    return page.evaluate("([c,a])=>dap.request(c,a)", [command, args or {}])


def event(page, name):
    page.wait_for_function("n => dap.events.some(m => m.event === n)", arg=name, timeout=20000)
    return page.evaluate("n => dap.events.splice(dap.events.findIndex(m=>m.event===n),1)[0].body", name)


def launch(page, code, breakpoints=None):
    page.evaluate(CLIENT)
    caps = request(page, "initialize", {"adapterID": "soma", "linesStartAt1": False, "columnsStartAt1": False})
    assert caps["supportsConditionalBreakpoints"]
    page.evaluate("""code => {window.started = dap.request('launch', {code, source:{path:'/home/user/check.py'},
       stopOnEntry:false});}""", code)
    event(page, "initialized")
    request(page, "setBreakpoints", {"source": {"path": "/home/user/check.py"}, "breakpoints": breakpoints or []})
    request(page, "configurationDone")
    page.evaluate("window.started")


def main():
    with pages_site() as (site, server), sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(site, wait_until="domcontentloaded")
            wait_for_runtimes(page)
            repl(page, 'seen=[]; marker=np.arange(4096).reshape(64,64); before=id(marker); "seeded"', "'seeded'")
            code = ("def inner(a,k):\n    scaled = a*k\n    seen.append(k)\n    return scaled\n\n"
                    "def outer(a):\n    b=inner(a,2)\n    return b + 7\nanswer = outer(marker)\n")
            launch(page, code, [{"line": 2, "condition": "k == 2"}])
            stopped = event(page, "stopped")
            assert stopped["reason"] == "breakpoint", stopped
            stack = request(page, "stackTrace", {"threadId": 1})["stackFrames"]
            assert [f["name"] for f in stack[:2]] == ["inner", "outer"], stack
            top, parent = stack[:2]
            assert top["line"] == 2 and top["column"] == 0
            assert request(page, "source", {"sourceReference": top["source"]["sourceReference"]})["content"].strip() == code.strip()
            scopes = request(page, "scopes", {"frameId": top["id"]})["scopes"]
            handle = scopes[0]["variablesReference"]
            locals_ = request(page, "variables", {"variablesReference": handle})["variables"]
            assert any(row["name"] == "scaled" and row["type"] == "ndarray" for row in locals_)
            assert request(page, "evaluate", {"frameId": parent["id"], "expression": "id(a) == before"})["result"] == "True"
            # An independent, attached client can replace the source's breakpoints
            # using ordinary DAP paths. Disconnecting it keeps the owner alive.
            page.evaluate("window.owner = dap")
            page.evaluate(CLIENT)
            request(page, "initialize", {"adapterID": "soma"})
            page.evaluate("() => {window.attaching = dap.request('attach')}")
            event(page, "initialized")
            request(page, "setBreakpoints", {"source": {"path": top["source"]["path"]},
                                             "breakpoints": [{"line": 4}]})
            request(page, "configurationDone")
            page.evaluate("window.attaching")
            assert event(page, "breakpoint")["breakpoint"]["verified"]
            changed = request(page, "setBreakpoints", {"source": {"path": top["source"]["path"]},
                                                        "breakpoints": []})
            assert changed["breakpoints"] == []
            request(page, "disconnect")
            page.evaluate("window.dap = owner")
            request(page, "next", {"threadId": 1})
            event(page, "stopped")
            expired = page.evaluate("h=>dap.request('variables',{variablesReference:h}).then(()=>'',e=>e.message)", handle)
            assert "expired" in expired, expired
            request(page, "stepOut", {"threadId": 1})
            event(page, "stopped")
            assert request(page, "stackTrace")["stackFrames"][0]["name"] == "outer"
            request(page, "continue", {"threadId": 1})
            event(page, "terminated")
            page.locator('[data-view=science]').click()
            repl(page, "(seen, id(marker)==before, int(answer[2,3]))", "([2], True, 269)")
            print("PASS local DAP client, conditional breakpoint, actual caller, expired handles and exactly-once resume", flush=True)

            # Exercise a yielded asyncio task: there may be no more Python
            # bytecode events until the task is explicitly cancelled.
            launch(page, "import asyncio\nentered = True\nawait asyncio.Event().wait()")
            page.wait_for_timeout(250)
            assert "ended" in page.evaluate("owner.request('terminate').then(()=>'', e=>e.message)")
            page.evaluate("owner.request('disconnect', {terminateDebuggee:true})")
            request(page, "terminate")
            event(page, "terminated"); request(page, "disconnect")
            page.locator('[data-view=science]').click()
            repl(page, "(entered, id(marker)==before)", "(True, True)")
            print("PASS terminate suspended top-level await and reuse the kernel", flush=True)

            page.locator("#offline").click()
            expect(page.locator("#offline")).to_have_text("Offline cached", timeout=180000)
            server.shutdown(); server.server_close()
            page.context.set_offline(True)
            page.reload(wait_until="domcontentloaded"); wait_for_runtimes(page)
            launch(page, "seed = 6\nproduct = seed * 7", [{"line": 1}])
            event(page, "stopped"); request(page, "continue"); event(page, "terminated")
            request(page, "disconnect")
            page.locator('[data-view=science]').click()
            repl(page, "product", "42")
            print("PASS offline cold start, breakpoint, resume and result", flush=True)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    main()
