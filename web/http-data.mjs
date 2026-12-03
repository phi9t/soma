// The schema describes the inspected samples. Bound work on unusually large responses.
const nodeLimit = 12000;
const depthLimit = 32;
const typeOf = value => value === null ? "null" : Array.isArray(value) ? "array" :
  typeof value === "number" && Number.isInteger(value) ? "integer" : typeof value;

export function observedSchema(samples) {
  let remaining = nodeLimit;
  let partial = false;
  const node = () => ({types: new Set(), fields: new Map(), objectCount: 0});
  const root = node();

  function visit(schema, value, depth) {
    if (remaining <= 0 || depth > depthLimit) { partial = true; return; }
    remaining--;
    const type = typeOf(value);
    schema.types.add(type);
    if (type === "array") {
      schema.items ??= node();
      for (const item of value) {
        if (remaining <= 0) { partial = true; break; }
        visit(schema.items, item, depth + 1);
      }
    } else if (type === "object") {
      schema.objectCount++;
      for (const key of Object.keys(value)) {
        if (remaining <= 0) { partial = true; break; }
        let field = schema.fields.get(key);
        if (!field) {
          field = {schema: node(), count: 0};
          schema.fields.set(key, field);
        }
        field.count++;
        visit(field.schema, value[key], depth + 1);
      }
    }
  }

  function describe(schema) {
    if (schema.types.has("number")) schema.types.delete("integer");
    const types = Array.from(schema.types).sort();
    const result = {};
    if (types.length) result.type = types.length === 1 ? types[0] : types;
    if (schema.items && schema.items.types.size) result.items = describe(schema.items);
    if (schema.fields.size) {
      const fields = Array.from(schema.fields);
      result.properties = Object.fromEntries(fields.map(([key, field]) => [key, describe(field.schema)]));
      const required = fields.filter(([, field]) => field.count === schema.objectCount).map(([key]) => key);
      if (required.length && !partial) result.required = required;
    }
    return result;
  }
  for (const sample of samples) visit(root, sample, 0);
  return {schema: describe(root), partial};
}

export function pointer(parent, key) {
  return parent + "/" + String(key).replaceAll("~", "~0").replaceAll("/", "~1");
}

export function preview(value, limit = 140) {
  if (Array.isArray(value)) return '[' + value.length + ' items]';
  if (value !== null && typeof value === "object") return '{' + Object.keys(value).length + ' fields}';
  if (typeof value === "string" && value.length > limit) return JSON.stringify(value.slice(0, limit)) + "…";
  return JSON.stringify(value);
}

// Align changed lines for plain-text responses. Bound the LCS table; for larger
// edits the caller falls back to an explicitly abbreviated value comparison.
function lineDiff(a, b) {
  if (a.length + b.length > 240000) return null;
  const left = a.split("\n"), right = b.split("\n");
  let first = 0, leftEnd = left.length, rightEnd = right.length;
  while (first < Math.min(leftEnd, rightEnd) && left[first] === right[first]) first++;
  while (first < Math.min(leftEnd, rightEnd) && left[leftEnd-1] === right[rightEnd-1]) { leftEnd--; rightEnd--; }
  const width = rightEnd - first + 1, height = leftEnd - first + 1;
  if (width * height > 120000) return null;
  const table = new Uint32Array(width * height);
  for (let i = height - 2; i >= 0; i--) {
    for (let j = width - 2; j >= 0; j--) {
      const index = i * width + j;
      table[index] = left[first+i] === right[first+j] ? 1 + table[index+width+1] :
        Math.max(table[index+1], table[index+width]);
    }
  }
  const edits = [];
  let i = first, j = first;
  while ((i < leftEnd || j < rightEnd) && edits.length < 150) {
    const index = (i - first) * width + j - first;
    if (i < leftEnd && j < rightEnd && left[i] === right[j]) { i++; j++; continue; }
    if (j === rightEnd || (i < leftEnd && table[index+width] >= table[index+1])) {
      edits.push("− /body line " + (i+1) + "  " + preview(left[i++]));
    } else {
      edits.push("+ /body line " + (j+1) + "  " + preview(right[j++]));
    }
  }
  return {edits, partial: i < leftEnd || j < rightEnd};
}

// Compare structured bodies by JSON Pointer. For strings, show the first changed
// span even when both values share a long prefix (e.g. a plain-text report).
export function responseDiff(before, after) {
  const changes = [];
  let remaining = nodeLimit, partial = false;
  const missing = Symbol("absent");

  function compare(a, b, path, depth) {
    if (remaining-- <= 0 || changes.length >= 150 || depth > depthLimit) { partial = true; return; }
    if (a === b) return;
    if (a !== missing && b !== missing && a !== null && b !== null &&
        typeof a === "object" && typeof b === "object" && Array.isArray(a) === Array.isArray(b)) {
      if (Array.isArray(a)) {
        for (let i = 0; i < Math.max(a.length, b.length) && !partial; i++)
          compare(i < a.length ? a[i] : missing, i < b.length ? b[i] : missing, pointer(path, i), depth+1);
      } else {
        for (const k of Object.keys(a)) {
          if (partial) break;
          compare(a[k], Object.hasOwn(b, k) ? b[k] : missing, pointer(path, k), depth+1);
        }
        for (const k of Object.keys(b)) {
          if (partial) break;
          if (!Object.hasOwn(a, k)) compare(missing, b[k], pointer(path, k), depth+1);
        }
      }
      return;
    }
    if (a === missing) changes.push("+ " + path + "  " + preview(b));
    else if (b === missing) changes.push("− " + path + "  " + preview(a));
    else {
      if (path === "/body" && typeof a === "string" && typeof b === "string" && (a.includes("\n") || b.includes("\n"))) {
        const lines = lineDiff(a, b);
        if (lines) {
          const capacity = 150 - changes.length;
          changes.push(...lines.edits.slice(0, capacity));
          partial = lines.partial || lines.edits.length > capacity;
          return;
        }
        partial = true;
      }
      let offset = 0;
      if (typeof a === "string" && typeof b === "string") {
        while (offset < Math.min(a.length, b.length) && a[offset] === b[offset]) offset++;
      }
      const start = Math.max(0, offset - 25);
      const span = v => start ? "…" + preview(v.slice(start)) : preview(v);
      changes.push("~ " + path + "  " + span(a) + " → " + span(b));
    }
  }
  for (const key of ["status", "headers", "body"]) {
    const a = key === "headers" ? Object.fromEntries(before.headers) : before[key];
    const b = key === "headers" ? Object.fromEntries(after.headers) : after[key];
    compare(a, b, "/" + key, 0);
  }
  return {changes, partial};
}
