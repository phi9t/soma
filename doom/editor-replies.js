// Sole producer for the mailbox owned by the current Emacs worker. Deliver
// complete UTF-8 JSON messages, preserving order while a previous reply waits.
let somaReplySlot;
let somaReplyTimer;
let somaReplies = [];

function somaFlushReplies() {
  if (!somaReplySlot || !somaReplies.length) return;
  const length = new Int32Array(somaReplySlot, 0, 1);
  if (Atomics.load(length, 0) === 0) {
    const bytes = somaReplies.shift();
    new Uint8Array(somaReplySlot, 4).set(bytes);
    Atomics.store(length, 0, bytes.length);
  }
  if (somaReplies.length && !somaReplyTimer) {
    somaReplyTimer = setTimeout(() => { somaReplyTimer = null; somaFlushReplies(); }, 35);
  }
}
