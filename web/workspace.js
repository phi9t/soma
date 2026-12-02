// Wasmacs persists tar snapshots of /home/user. All writes, including the
// iframe's autosaves, compare the generation in this project's active record.
const scope = "soma-home:" + new URL("./", import.meta.url).pathname;
const head = scope + ":active";
const legacy = "wasmacs:user-filesystem.wasifs:v1";
const storeName = "snapshots";
const limit = 64 * 1024 * 1024;
const block = 512;

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("wasmacs-wasifs", 2);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(storeName)) request.result.createObjectStore(storeName);
    };
    request.onsuccess = () => {
      const db = request.result;
      db.onversionchange = () => db.close();
      resolve(db);
    };
    request.onerror = () => reject(request.error);
  });
}

function read(db, key, keysOnly = false) {
  const store = db.transaction(storeName).objectStore(storeName);
  const request = keysOnly ? store.getKey(key) : store.get(key);
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function replaceImage(db, previous, next, bytes) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, "readwrite", {durability: "strict"});
    const store = tx.objectStore(storeName);
    const current = store.get(head);
    let conflict = false;
    current.onsuccess = () => {
      if ((current.result ?? "initial") !== previous) {
        conflict = true;
        tx.abort();
        return;
      }
      store.put(bytes, scope + ":" + next);
      store.put(next, head);
      store.delete(scope + ":" + previous);
    };
    tx.oncomplete = resolve;
    tx.onabort = () => reject(conflict ? Error("Another tab restored these files. Reload before restoring again.") : tx.error);
  });
}

const utf8 = new TextDecoder("utf-8", {fatal: true});
function field(header, offset, length) {
  const value = header.subarray(offset, offset + length);
  const end = value.indexOf(0);
  return utf8.decode(end < 0 ? value : value.subarray(0, end));
}

function octal(header, offset, length) {
  const text = field(header, offset, length).trim();
  if (!/^[0-7]+$/.test(text)) throw Error("Invalid snapshot header");
  return parseInt(text, 8);
}

function validateImage(bytes) {
  if (bytes.length % block || bytes.length < 3 * block) throw Error("Invalid or truncated .wasifs snapshot");
  let offset = 0;
  const seen = new Set(), directories = new Set(), files = new Set();
  while (offset + block <= bytes.length) {
    const h = bytes.subarray(offset, offset + block);
    if (h.every(b => b === 0)) {
      if (seen.size && bytes.length - offset >= 2 * block && bytes.subarray(offset).every(b => b === 0)) return;
      break;
    }
    const checksum = h.reduce((sum, byte, i) => sum + (i >= 148 && i < 156 ? 32 : byte), 0);
    if (field(h, 257, 6) !== "ustar" || checksum !== octal(h, 148, 8)) throw Error("Invalid snapshot checksum or format");
    const size = octal(h, 124, 12);
    const name = field(h, 0, 100), prefix = field(h, 345, 155);
    const path = (prefix ? prefix + "/" + name : name).replace(/\/$/, "");
    const parts = path.split("/");
    const dir = h[156] === 53;
    if ((!dir && h[156] !== 48 && h[156] !== 0) || (dir && size !== 0)
        || parts[0] !== "home" || parts[1] !== "user" || (parts.length === 2 && !dir)
        || parts.some(p => !p || p === "." || p === ".." || /[\\\x00-\x1f\x7f]/.test(p))
        || name.trim() !== name || prefix.trim() !== prefix || seen.has(path)
        || (!dir && (directories.has(path) || name.endsWith("/")))) {
      throw Error("Unsupported file or path in .wasifs snapshot");
    }
    seen.add(path);
    if (seen.size > 20000) throw Error("Snapshot exceeds the 20,000-entry limit");
    let parent = "";
    for (const part of parts.slice(0, -1)) {
      parent += (parent ? "/" : "") + part;
      if (files.has(parent)) throw Error("Conflicting snapshot paths");
      directories.add(parent);
    }
    (dir ? directories : files).add(path);
    offset += block + Math.ceil(size / block) * block;
  }
  throw Error("Invalid or truncated .wasifs snapshot");
}

export async function openWorkspace(frame, onRestart) {
  const button = document.getElementById("restore");
  const input = document.getElementById("workspace-file");
  const notice = document.getElementById("notice");
  const recover = document.getElementById("legacy-export");
  let generation = "initial";
  const boot = () => {
    const url = new URL("wasmacs/app/xterm-atomics-pdump.html", import.meta.url);
    url.search = new URLSearchParams({embed: "1", options: "parent", home: generation});
    frame.src = url;
  };
  let db;
  try {
    db = await openDatabase();
    generation = await read(db, head) ?? "initial";
  } catch (error) {
    notice.textContent = "Editor file storage unavailable: " + error.message;
    boot();
    return;
  }
  boot();
  button.disabled = false;
  button.onclick = () => input.click();
  input.onchange = async () => {
    const file = input.files[0];
    input.value = "";
    if (!file || button.disabled) return;
    button.disabled = true;
    try {
      if (file.size > limit) throw Error("Snapshot exceeds the 64 MiB restore limit");
      const bytes = new Uint8Array(await file.arrayBuffer());
      validateImage(bytes);
      if (!confirm("Replace this project's editor files with " + file.name + "? Unsaved editor changes will be lost.")) {
        notice.textContent = "Restore cancelled.";
        return;
      }
      const next = crypto.randomUUID();
      await replaceImage(db, generation, next, bytes);
      generation = next;
      onRestart();
      boot();
      notice.textContent = "Restored " + file.name + ". Restarting Emacs.";
    } catch (error) {
      notice.textContent = "Restore failed: " + (error?.message ?? "Could not commit the files");
    } finally {
      button.disabled = false;
    }
  };
  if (recover && await read(db, legacy, true)) {
    recover.hidden = false;
    recover.onclick = async () => {
      try {
        const image = await read(db, legacy);
        if (!image) throw Error("Earlier snapshot unavailable");
        const url = URL.createObjectURL(new Blob([image]));
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = "earlier-workspace.wasifs";
        anchor.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        notice.textContent = "Earlier snapshot exported. Choose Restore files to load it in this project.";
      } catch (error) {
        notice.textContent = error.message;
      }
    };
  }
}
