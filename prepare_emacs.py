"""Package the wasmacs interactive runtime and compress its split Emacs filesystem."""
import gzip
import hashlib
import json
import shutil
from pathlib import Path

EDITOR = Path("app/xterm-atomics-pdump.html")
WORKER = Path("app/src/emacs-atomics-pdump-worker.js")
RUNTIME = Path("artifacts/emacs-browser-atomics-pdump")


def prepare_emacs(source, dest, revision):
    for directory in ["licenses", "artifacts/userland"]:
        shutil.copytree(source / directory, dest / directory)
    for path in [EDITOR, WORKER, Path("app/src/xterm-emacs-terminal.js"),
                 Path("app/src/pdump-diagnostic-worker.js"), Path("artifacts/user-filesystem-empty.wasifs"),
                 RUNTIME / "temacs.js", RUNTIME / "temacs.wasm", RUNTIME / "bootstrap-emacs.pdmp"]:
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / path, dest / path)

    parts = RUNTIME / "temacs.data.parts"
    manifest = json.loads((source / parts / "manifest.json").read_text())
    (dest / parts).mkdir()
    for part in manifest["parts"]:
        payload = (source / parts / part["name"]).read_bytes()
        if len(payload) != part["size"] or hashlib.sha256(payload).hexdigest() != part["sha256"]:
            raise ValueError(f"Invalid upstream Emacs preload {part['name']}")
        # Opaque suffix prevents static servers applying Content-Encoding based
        # on filename. The application owns decompression after HTTP decoding.
        part["name"] += ".pack"
        (dest / parts / part["name"]).write_bytes(gzip.compress(payload, compresslevel=6, mtime=0))
    (dest / parts / "manifest.json").write_text(json.dumps(manifest, separators=(",", ":")))

    worker = dest / WORKER
    script = worker.read_text()
    before = "const buffer = await response.arrayBuffer();"
    if script.count(before) != 1:
        raise ValueError("Review the pinned wasmacs split-preload decoder")
    worker.write_text(script.replace(before, """const stream = response.body.pipeThrough(new DecompressionStream("gzip"));
    const buffer = await new Response(stream).arrayBuffer();"""))

    # Soma's editor typography is a live xterm option, not browser zoom.
    terminal = dest / "app/src/xterm-emacs-terminal.js"
    text = terminal.read_text()
    def replace_once(text, old, new):
        if text.count(old) != 1:
            raise ValueError("Review pinned Wasmacs terminal adapter: " + old)
        return text.replace(old, new)
    text = replace_once(text, "DEFAULT_XTERM_FONT_SIZE = 20", "DEFAULT_XTERM_FONT_SIZE = 14")
    text = replace_once(text, "if (!container.isConnected) return currentDimensions;",
                        "if (!container.isConnected || !container.clientWidth || !container.clientHeight) return currentDimensions;")
    text = replace_once(text, "    fit,\n    getDimensions()", """    fit,
    setFontSize(size) {
      if (!Number.isInteger(size) || size < 10 || size > 24) return;
      term.options.fontSize = size;
      container.dataset.somaFontSize = String(size);
      requestAnimationFrame(fit);
    },
    getDimensions()""")
    terminal.write_text(text)
    editor = dest / EDITOR
    text = editor.read_text()
    text = replace_once(text, "let terminal = null;", "let terminal = null;\nlet somaFontSize = 14;")
    text = replace_once(text, "terminal = createXtermEmacsTerminal(container, {",
                        "terminal = createXtermEmacsTerminal(container, {\n    fontSize: somaFontSize,")
    text = replace_once(text, "  terminal.onData((data)", "  terminal.setFontSize(somaFontSize);\n  terminal.onData((data)")
    text = replace_once(text, '    if (event.data?.type === "wasmacs:input" &&',
                        """    if (event.data?.type === "soma:font-size" && Number.isInteger(event.data.fontSize) &&
        event.data.fontSize >= 10 && event.data.fontSize <= 24) {
      somaFontSize = event.data.fontSize;
      terminal?.setFontSize(somaFontSize);
    }
    if (event.data?.type === "wasmacs:input" &&""")
    text = replace_once(text, '    window.removeEventListener("message", onOptions);',
                        """    window.removeEventListener("message", onOptions);
    if (Number.isInteger(event.data.fontSize) && event.data.fontSize >= 10 && event.data.fontSize <= 24) somaFontSize = event.data.fontSize;""")
    text = replace_once(text, '    if (msg.type === "host-network-fetch") {',
                        '    if (msg.type === "soma-eglot") { window.parent.postMessage(msg, location.origin); return; }\n'
                        '    if (msg.type === "host-network-fetch") {')
    text = replace_once(text, "let inputSAB  = null;",
                        (Path(__file__).parent / "doom/editor-replies.js").read_text() + "\nlet inputSAB  = null;")
    text = replace_once(text, '    if (msg.type === "host-network-fetch") {',
                        '    if (msg.type === "soma-editor-mailbox") { somaReplySlot = msg.shared; somaReplies = []; return; }\n'
                        '    if (msg.type === "host-network-fetch") {')
    text = replace_once(text, '    if (event.data?.type === "wasmacs:input" &&',
                        '''    if (event.data?.type === "soma:editor-reply") {
      const bytes = event.data.bytes;
      if (somaReplySlot && bytes instanceof Uint8Array && bytes.length > 0 && bytes.length <= 18000) {
        somaReplies.push(bytes);
        somaFlushReplies();
      }
      return;
    }
    if (event.data?.type === "wasmacs:input" &&''')
    editor.write_text(text)

    # Upstream uses one origin-wide key. Bind both the iframe and its worker
    # to the app's project path and the restored generation selected at startup.
    for path, depth, key in [(dest / EDITOR, "../../", "WASIFS_KEY"), (worker, "../../../", "USER_WASIFS_KEY")]:
        text = path.read_text()
        literal = '"wasmacs:user-filesystem.wasifs:v1"'
        guard = f'''const store = tx.objectStore(SOMA_STORE);
    const head = store.get(somaScope + ":active");
    head.onsuccess = () => {{
      if ((head.result ?? "initial") === somaGeneration) store.put(bytes, {key});
    }};'''
        old_put = "tx.objectStore(WASIFS_IDB_ST).put(bytes, WASIFS_KEY);" if path == dest / EDITOR else "tx.objectStore(WASIFS_IDB_STORE).put(bytes, USER_WASIFS_KEY);"
        store = "WASIFS_IDB_ST" if path == dest / EDITOR else "WASIFS_IDB_STORE"
        if text.count(literal) != 1 or text.count(old_put) != 1:
            raise ValueError(f"Review upstream snapshot adapter in {path.name}")
        text = text.replace(literal, 'somaScope + ":" + somaGeneration')
        declarations = f'''const somaScope = "soma-home:" + new URL("{depth}", location.href).pathname;
const somaGeneration = new URL(location.href).searchParams.get("home") || "initial";
'''
        text = text.replace("const " + key + " ", declarations + "const " + key + " ", 1)
        text = text.replace(old_put, guard.replace("SOMA_STORE", store))
        if path == dest / EDITOR:
            previous = '"bootstrap-emacs.pdmp";'
            if text.count(previous) != 1:
                raise ValueError("Review upstream pdump storage key")
            text = text.replace(previous, f'somaScope + ":pdump:{revision}";')
            src = 'new Worker("./src/emacs-atomics-pdump-worker.js?v=" + Date.now())'
            if text.count(src) != 1:
                raise ValueError("Review upstream worker launch")
            text = text.replace(src, 'new Worker("./src/emacs-atomics-pdump-worker.js?v=" + Date.now() + "&home=" + encodeURIComponent(somaGeneration))')
        path.write_text(text)
