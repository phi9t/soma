// Mount a local mailbox in the Emacs worker. Reading shared memory from an
// Emacs timer also works while jsonrpc.el waits in accept-process-output.
// Neither replies nor notifications enter the terminal's keyboard stream.
{
  const fs = Module.FS;
  const base = "/soma/eglot";
  fs.mkdirTree(base);
  fs.writeFile(base + "/send", "");
  fs.writeFile(base + "/receive", "[]");
  const device = fs.lookupPath(base + "/send").node;
  const sessions = new Map();
  const decoder = new TextDecoder();
  function closeSession(id) {
    self.postMessage({type: "soma-eglot", session: id, close: true});
    sessions.delete(id);
  }
  function exchange(command) {
    const id = command.session;
    if (command.close) { closeSession(id); return; }
    if (command.message?.method === "initialize") {
      closeSession(id);
      sessions.set(id, {pending: []});
    }
    const session = sessions.get(id);
    if (!session) throw Error("Unknown Eglot session");
    if (command.poll) {
      const messages = [];
      let acknowledgements = 0;
      while (session.pending.length) {
        const entry = session.pending[0];
        const size = Atomics.load(new Int32Array(entry.shared, 0, 1), 0);
        if (!size && performance.now() < entry.deadline) break;
        session.pending.shift();
        acknowledgements++;
        if (size) {
          messages.push(...JSON.parse(decoder.decode(new Uint8Array(entry.shared, 4, size).slice())));
        } else if (entry.id != null) {
          messages.push({jsonrpc: "2.0", id: entry.id,
            error: {code: -32603, message: "Local ty worker did not answer"}});
        }
      }
      fs.writeFile(base + "/receive", JSON.stringify({acknowledgements, messages}));
      return;
    }
    if (session.pending.length >= 64) throw Error("Local Eglot queue is full");
    const shared = new SharedArrayBuffer(128 * 1024 + 4);
    self.postMessage({type: "soma-eglot", session: id, message: command.message, files: command.files, shared});
    session.pending.push({shared, deadline: performance.now() + 25000, id: command.message.id});
  }
  device.stream_ops = {...device.stream_ops, close(stream) {
    if ((stream.flags & 3) === 0) return;
    try {
      exchange(JSON.parse(decoder.decode(device.contents.subarray(0, device.usedBytes))));
    } catch (error) {
      console.error("Soma Eglot mailbox:", error.message);
      throw new fs.ErrnoError(28); // Emscripten EINVAL, surfaced as a Lisp file error.
    }
  }};
}
