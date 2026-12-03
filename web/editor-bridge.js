const encoder = new TextEncoder();

export function sendEditorMessage(frame, message) {
  const bytes = encoder.encode(JSON.stringify(message));
  if (bytes.length > 18000) return false;
  frame.contentWindow?.postMessage({type: "soma:editor-reply", bytes}, location.origin);
  return true;
}
