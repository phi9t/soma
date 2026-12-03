// JSON-RPC/LSP endpoint used by the in-tab Eglot connection.
import {analyze} from "./ty-worker.js";

const documents = new Map();
const projectFiles = new Map();
let initialized = false;
let stopped = false;
let versionedEdits = false;
const uriFor = path => "file://" + path.split("/").map(encodeURIComponent).join("/");
function pathFor(uri) {
  const url = new URL(uri);
  const path = decodeURIComponent(url.pathname);
  if (url.protocol !== "file:" || url.host || !path.startsWith("/home/user/") ||
      path.split("/").some(p => p === ".." || p === ".") || !/\.pyi?$/.test(path)) {
    throw Error("Expected a Python file in the Soma workspace");
  }
  return path;
}
function lines(path) {
  const document = documents.get(path) ?? projectFiles.get(path);
  if (!document) throw Error("Unknown Python document");
  return document.lines ??= document.text.split("\n");
}
function toTy(path, pos) {
  const line = lines(path)[pos.line];
  if (line === undefined || pos.character < 0 || pos.character > line.length) throw Error("Invalid LSP position");
  const column = /[\uD800-\uDBFF]/.test(line) ? Array.from(line.slice(0, pos.character)).length : pos.character;
  return {line: pos.line + 1, column: column + 1};
}
function fromTy(path, pos) {
  const line = lines(path)[pos.line - 1] ?? "";
  const character = /[\uD800-\uDBFF]/.test(line)
    ? Array.from(line).slice(0, pos.column - 1).join("").length : pos.column - 1;
  return {line: pos.line - 1, character};
}
function toRange(path, range) {
  return {start: fromTy(path, range.start), end: fromTy(path, range.end)};
}
function snapshot(path) {
  const all = new Map([...projectFiles, ...documents]);
  return [{path, text: all.get(path).text}, ...[...all].filter(([p]) => p !== path)
    .map(([p, d]) => ({path: p, text: d.text}))];
}
function diagnostic(path, d) {
  return {range: toRange(path, d.range), message: d.message, code: d.id, source: "ty",
    severity: [3, 2, 1, 1, 4][d.severity] ?? 3};
}
async function dispatch({method, params = {}}, files, notify) {
  if (method === "initialize") {
    versionedEdits = !!params.capabilities?.workspace?.workspaceEdit?.documentChanges;
    initialized = true;
    return {capabilities: {positionEncoding: "utf-16", textDocumentSync: {openClose: true, change: 1},
      hoverProvider: true, definitionProvider: true, completionProvider: {triggerCharacters: ["."]},
      signatureHelpProvider: {triggerCharacters: ["(", ","]}, inlayHintProvider: true,
      renameProvider: {prepareProvider: true}}, serverInfo: {name: "Soma / Astral ty"}};
  }
  if (!initialized) throw Object.assign(Error("Server has not initialized"), {code: -32002});
  if (method === "shutdown") { stopped = true; return null; }
  if (method === "exit" || method === "initialized" || method === "workspace/didChangeConfiguration" || method.startsWith("$/")) return;
  if (stopped) throw Error("Server has shut down");
  if (!method.startsWith("textDocument/")) throw Object.assign(Error("Unknown LSP method"), {code: -32601});
  const doc = params.textDocument;
  const path = pathFor(doc.uri);
  if (files && method !== "textDocument/didClose") {
    projectFiles.clear();
    for (const file of files) projectFiles.set(file.path, {text: file.text});
  }
  const query = (operation, options = {}) => analyze({operation, files: snapshot(path), path,
    ...(params.position ? toTy(path, params.position) : {line: 1, column: 1}), ...options});
  switch (method) {
    case "textDocument/didOpen":
    case "textDocument/didChange": {
      const previous = documents.get(path);
      if (method.endsWith("didChange") && (!previous || doc.version <= previous.version)) return;
      const text = method.endsWith("didOpen") ? doc.text : params.contentChanges.at(-1)?.text;
      if (typeof text !== "string") throw Error("Expected full document text");
      documents.set(path, {text, version: doc.version});
      const diagnostics = (await query("diagnostics")).map(d => diagnostic(path, d));
      notify("textDocument/publishDiagnostics", {uri: doc.uri, version: doc.version, diagnostics});
      return;
    }
    case "textDocument/didClose":
      documents.delete(path);
      projectFiles.delete(path);
      // The closed buffer might have contained unsaved changes. Emacs sends
      // the on-disk file, if one remains, to keep project imports resolvable.
      if (files?.length && files[0].path === path) projectFiles.set(path, {text: files[0].text});
      notify("textDocument/publishDiagnostics", {uri: doc.uri, diagnostics: []});
      return;
    case "textDocument/hover": {
      const value = await query("hover");
      return value ? {contents: {kind: "markdown", value}} : null;
    }
    case "textDocument/signatureHelp": return await query("signatureDetails");
    case "textDocument/definition": {
      const locations = [];
      for (const d of await query("definition")) {
        let destination, pos;
        if (documents.has(d.path) || projectFiles.has(d.path)) {
          destination = d.path;
          pos = fromTy(d.path, d);
        } else if (d.source) {
          const name = d.path.split("/").at(-1).replace(/[^a-zA-Z0-9_.-]/g, "_");
          // A unique path lets xref revisit snippets from separate definitions
          // in the same library without invalidating an earlier marker.
          const key = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",
            new TextEncoder().encode(d.path + ":" + d.first))), b => b.toString(16).padStart(2, "0")).join("");
          destination = "/soma/eglot/sources/" + key + "/" + name;
          const line = d.line - d.first;
          pos = {line: line + 1, character: Array.from(d.source.split("\n")[line] ?? "").slice(0, d.column - 1).join("").length};
          notify("soma/libraryExcerpt", {path: destination,
            text: "# " + d.path + " (source excerpt beginning at line " + d.first + ")\n" + d.source});
        }
        if (destination) locations.push({uri: uriFor(destination), range: {start: pos, end: pos}});
      }
      return locations;
    }
    case "textDocument/completion": {
      const line = lines(path)[params.position.line].slice(0, params.position.character);
      const prefix = line.match(/[\p{ID_Continue}]*$/u)[0];
      const result = (await query("completion", {prefix})).map(item => ({label: item.name, detail: item.detail}));
      if (prefix.length >= 2 && !line.slice(0, line.length - prefix.length).endsWith(".")) {
        for (const item of await query("autoImport", {prefix})) {
          result.push({label: item.name, detail: item.module || item.detail,
            additionalTextEdits: item.edits.map(e => ({range: toRange(path, e.range), newText: e.text}))});
        }
      }
      return {isIncomplete: true, items: result};
    }
    case "textDocument/prepareRename": {
      const range = await query("prepareRename");
      return range ? toRange(path, range) : null;
    }
    case "textDocument/rename": {
      const edits = await query("rename", {newName: params.newName});
      const changes = new Map();
      for (const edit of edits) {
        if (!changes.has(edit.path)) changes.set(edit.path, []);
        changes.get(edit.path).push({range: toRange(edit.path, edit.range), newText: edit.text});
      }
      if (!versionedEdits) return {changes: Object.fromEntries([...changes].map(([p, e]) => [uriFor(p), e]))};
      return {documentChanges: [...changes].map(([p, edits]) =>
        ({textDocument: {uri: uriFor(p), version: documents.get(p)?.version ?? null}, edits}))};
    }
    case "textDocument/inlayHint": {
      const range = params.range;
      const hints = await query("inlayHints", {start: toTy(path, range.start), end: toTy(path, range.end)});
      return hints.map(h => ({position: fromTy(path, h.position), label: h.label, kind: h.kind + 1}));
    }
    default: throw Object.assign(Error("Unknown LSP method: " + method), {code: -32601});
  }
}
async function processMessage({message, files, shared, ticket}) {
  const messages = [];
  const notify = (method, params) => messages.push({jsonrpc: "2.0", method, params});
  const reply = body => messages.push({jsonrpc: "2.0", id: message.id, ...body});
  try {
    const result = await dispatch(message, files, notify);
    if (message.id != null) reply({result: result ?? null});
  } catch (error) {
    if (message.id != null) reply({error: {code: error.code ?? -32603, message: String(error.message)}});
    else notify("window/logMessage", {type: 1, message: String(error.message)});
  }
  const payload = new Uint8Array(shared, 4);
  const encode = data => new TextEncoder().encode(JSON.stringify(data));
  let bytes = encode(messages);
  if (bytes.length > payload.length) {
    bytes = encode(message.id == null ? [] : [{jsonrpc: "2.0", id: message.id,
      error: {code: -32603, message: "Response exceeds the local Eglot mailbox limit"}}]);
  }
  payload.set(bytes);
  Atomics.store(new Int32Array(shared, 0, 1), 0, bytes.length);
  self.postMessage({type: "ack", ticket});
}

// Preserve didOpen/Change ordering even while the engine initializes.
let previous = Promise.resolve();
self.onmessage = ({data}) => { previous = previous.then(() => processMessage(data)).catch(error => self.reportError(error)); };
