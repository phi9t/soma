// Browser replies have their own channel so background analysis never types
// into Emacs's keyboard queue. The browser publishes bytes before the length.
{
  const fs = Module.FS;
  const base = "/soma/editor";
  fs.mkdirTree(base);
  fs.writeFile(base + "/poll", "");
  fs.writeFile(base + "/reply", "");
  const shared = new SharedArrayBuffer(4 + 18000);
  const length = new Int32Array(shared, 0, 1);
  const payload = new Uint8Array(shared, 4);
  // Emacs can check a single atomic word before opening the reply channel.
  fs.writeFile(base + "/ready", "");
  const ready = fs.lookupPath(base + "/ready").node;
  const attrs = ready.node_ops.getattr;
  ready.node_ops = {...ready.node_ops, getattr(node) {
    return {...attrs(node), size: Atomics.load(length, 0)};
  }};
  self.postMessage({type: "soma-editor-mailbox", shared});
  const node = fs.lookupPath(base + "/poll").node;
  node.stream_ops = {...node.stream_ops, close(stream) {
    if ((stream.flags & 3) === 0) return;
    const size = Atomics.load(length, 0);
    fs.writeFile(base + "/reply", payload.slice(0, size));
    if (size) Atomics.store(length, 0, 0);
  }};
}
