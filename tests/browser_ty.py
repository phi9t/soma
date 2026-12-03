"""Exercise the real Emacs -> ty WebAssembly -> Emacs language-services loop."""
import os, json
from playwright.sync_api import sync_playwright, expect
from browser import pages_site, wait_for_runtimes, elisp, repl

def screen(frame):
    return frame.evaluate("window.__wasmacsDebugScreenText()")

def source(frame, text, position=None):
    if not frame.page.evaluate("!!window.somaTyFixtureListener"):
        # Wait for the first keyboard-read boundary after Doom finishes starting.
        frame.wait_for_function("window.__wasmacsDebugScreenText().includes('Doom loaded') || window.__wasmacsDebugIdleWaitCount > 8", timeout=20000)
    # ElDoc legitimately owns the echo area shortly after moving point.
    # Acknowledge fixture writes over the same editor-to-page bridge as real commands.
    frame.page.evaluate("""() => {
      if (!window.somaTyFixtureListener) {
        window.somaTyFixtureListener = true;
        window.addEventListener("message", event => {
          if (event.origin !== location.origin || event.data?.type !== "wasmacs:message") return;
          if (JSON.parse(event.data.text).type === "ty-test-fixture") window.somaTyFixture = true;
        });
      }
      window.somaTyFixture = false;
    }""")
    elisp(frame, "(progn (delete-other-windows) (erase-buffer) (insert "+json.dumps(text)+") (goto-char "+(str(position) if position else "(point-max)")+") (soma--send (list :type \"ty-test-fixture\")))")
    frame.page.wait_for_function("window.somaTyFixture",timeout=20000)

def key(frame, *keys):
    editor=frame.locator(".xterm-helper-textarea");editor.focus()
    for k in keys: editor.press(k)

def wait(frame, expected, timeout=20000):
    frame.wait_for_function("needle=>window.__wasmacsDebugScreenText().includes(needle)",arg=expected,timeout=timeout)

def main():
    with pages_site() as (site,_), sync_playwright() as p:
        b=p.chromium.launch(executable_path=os.environ.get("SOMA_CHROMIUM"))
        try:
            page=b.new_page(viewport={"width":1600,"height":1000})
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(site,wait_until="domcontentloaded")
            frame=wait_for_runtimes(page)
            expect(page.locator("#ty-status")).to_have_text("ty · on demand")
            repl(page,"ty_token = 42; ty_token","42")
            text="import numpy as np\nnp.linsp"
            source(frame,text)
            key(frame,"Tab")
            expect(page.locator("#ty-status")).to_have_text("ty · ready",timeout=30000)
            wait(frame,"np.linspace")
            print("PASS NumPy API completion from live Emacs",flush=True)
            source(frame,"import numpy as np\nx = np.arange(8)\nx.resha")
            key(frame,"Tab")
            wait(frame,"x.reshape")
            print("PASS inferred ndarray member completion",flush=True)
            text="def scale(x: int) -> int:\n    return x*2\n\nvalue = scale(3)\n"
            source(frame,text,text.index("scale(3)")+3)
            key(frame,"Control+c","Control+d")
            wait(frame,"*ty documentation*")
            wait(frame,"def scale")
            print("PASS hover documentation",flush=True)
            text="def scale(x: int) -> int:\n    return x*2\n\nvalue = scale(3)\n"
            source(frame,text,text.index("scale(3)")+len("scale(")+1)
            key(frame,"Control+c","Control+h")
            wait(frame,"*ty signature*")
            print("PASS signature help",flush=True)
            text="def scale(x: int) -> int:\n    return x*2\n\nvalue = scale(3)\n"
            source(frame,text,text.index("scale(3)")+3)
            key(frame,"Alt+Period")
            # Verify actual buffer point (using Lisp only for observation).
            frame.wait_for_function("window.__wasmacsDebugScreenText().includes('(1,')",timeout=12000)
            print("PASS definition jump",flush=True)
            source(frame,'bad: int = "wrong"\n')
            key(frame,"Control+c","Control+k")
            wait(frame,"invalid-assignment")
            print("PASS type diagnostics",flush=True)
            repl(page,"ty_token","42")
            assert not errors, errors
        except Exception:
            print("EDITOR SCREEN:\n"+screen(frame),flush=True)
            print("PAGE:\n"+page.locator("body").inner_text()[-1500:],flush=True)
            raise
        finally:b.close()
if __name__=="__main__":main()
