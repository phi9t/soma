// Only the CPython worker waits. One outstanding command owns the payload.
const READY = 0, LENGTH = 1, PAUSE = 2;
const OFFSET = 4 * Int32Array.BYTES_PER_ELEMENT;
const CAPACITY = 64 * 1024;
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", {fatal: true});
export function createDebugMailbox() {
  return new SharedArrayBuffer(OFFSET + CAPACITY);
}
export function writeDebugCommand(buffer, command) {
  const signal = new Int32Array(buffer, 0, 4);
  const bytes = encoder.encode(JSON.stringify(command));
  if (bytes.length > CAPACITY) throw Error("Debug command exceeds 64 KiB");
  if (Atomics.load(signal, READY)) throw Error("Previous debugger command is still pending");
  new Uint8Array(buffer, OFFSET, bytes.length).set(bytes);
  Atomics.store(signal, LENGTH, bytes.length);
  Atomics.store(signal, READY, 1);
  Atomics.notify(signal, READY);
}
export function requestDebugPause(buffer) {
  Atomics.store(new Int32Array(buffer, 0, 4), PAUSE, 1);
}
export function consumeDebugPause(buffer) {
  return Atomics.exchange(new Int32Array(buffer, 0, 4), PAUSE, 0) !== 0;
}
export function wakeDebugger(buffer) {
  Atomics.notify(new Int32Array(buffer, 0, 4), READY);
}
export function readDebugCommand(buffer, checkInterrupt) {
  const signal = new Int32Array(buffer, 0, 4);
  while (!Atomics.load(signal, READY)) {
    Atomics.wait(signal, READY, 0, 80);
    checkInterrupt();
  }
  try {
    const size = Atomics.load(signal, LENGTH);
    if (size <= 0 || size > CAPACITY) throw Error("Invalid debugger mailbox length");
    return JSON.parse(decoder.decode(new Uint8Array(buffer, OFFSET, size).slice()));
  } finally {
    Atomics.store(signal, READY, 0);
  }
}
