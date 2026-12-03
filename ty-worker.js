// Genuine ty_wasm semantic engine. This worker never executes Python.
import init, {Workspace, Position, Range, PositionEncoding, version} from "./ty/ty_wasm.mjs";
const root="/home/user", packages="/soma-packages";
const files=new Map(), dependencies=new Map();
let workspace, initialization, initialized=false;
async function unpack(path) {
  const r=await fetch(new URL(path,import.meta.url));
  if(!r.ok)throw Error("Missing ty asset: "+path+" ("+r.status+")");
  return new Response(r.body.pipeThrough(new DecompressionStream("gzip")));
}
async function initialize() {
  await init({module_or_path:await (await unpack("./ty/ty_wasm_bg.wasm.pack")).arrayBuffer()});
  const sources=await (await unpack("./ty/numpy-sources.json.pack")).json();
  workspace=new Workspace(root,PositionEncoding.Utf32,{environment:{"python-version":"3.14"}});
  for(const [name,source] of Object.entries(sources)){
    const path=packages+"/"+name;
    dependencies.set(path,workspace.openFile(path,source));
  }
  workspace.updateOptions({environment:{"python-version":"3.14","extra-paths":[packages]}});
  initialized=true;
  postMessage({type:"ready",version:version()});
}
function validPath(path) {
  return typeof path==="string" && path.startsWith(root+"/") && /\.pyi?$/.test(path)
    && !path.split("/").some(p=>p===".." || p===".") && !path.includes("\0");
}
function sync(snapshot) {
  if(!Array.isArray(snapshot)||snapshot.length>65)throw Error("Invalid ty snapshot");
  const seen=new Set();let size=0;
  for(const doc of snapshot) {
    if(!validPath(doc.path)||typeof doc.text!=="string"||seen.has(doc.path))throw Error("Invalid Python document");
    size+=doc.text.length;
    if(size>350000)throw Error("Python analysis snapshot exceeds 350,000 characters");
    seen.add(doc.path);
    const old=files.get(doc.path);
    if(old){
      if(old.text!==doc.text){workspace.updateFile(old.handle,doc.text);old.text=doc.text;}
    }else files.set(doc.path,{handle:workspace.openFile(doc.path,doc.text),text:doc.text});
  }
  for(const [path,doc] of files)if(!seen.has(path)){workspace.closeFile(doc.handle);files.delete(path);}
}
const cut=(s,n=2000)=>String(s??"").slice(0,n);
function position(p){if(!p)return null;try{return {line:p.line,column:p.column};}finally{p.free();}}
function range(r){if(!r)return null;try{return {start:position(r.start),end:position(r.end)};}finally{r.free();}}
function mapFree(items,fn){return items.map(x=>{try{return fn(x);}finally{x.free();}});}
function definition(d){
  const path=d.path, at=range(d.selection_range??d.full_range)?.start;
  if(!at)return null;
  if(files.has(path))return {path,...at};
  let handle=dependencies.get(path),temporary=false;
  if(!handle&&path.startsWith("vendored://")){
    handle=workspace.getVendoredFile(path.slice("vendored://".length));temporary=true;
  }
  if(!handle)return {path,...at};
  try{
    const lines=workspace.sourceText(handle).split("\n");
    const first=Math.max(0,at.line-4);
    return {path,...at,first:first+1,source:cut(lines.slice(first,at.line+12).join("\n"),4500)};
  }finally{if(temporary)handle.free();}
}
const identifier = /^[\p{ID_Start}_][\p{ID_Continue}]*$/u;
const keywords = new Set("False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield".split(" "));

export async function analyze(message) {
  await (initialization ??= initialize());
  return request(message);
}
function request(m){
  sync(m.files);
  const file=files.get(m.path)?.handle;
  if(!file)throw Error("Current Python document missing");
  const pos=()=>new Position(m.line,m.column);
  switch(m.operation){
    case "autoImport":
    case "completion": {
      const imports = m.operation === "autoImport";
      const result = [];
      for (const item of workspace.completions(file, pos())) {
        try {
          const name = item.name;
          if (result.length >= 24 || !identifier.test(name) || !name.startsWith(m.prefix ?? "")) continue;
          const edits = mapFree(item.additional_text_edits ?? [], edit => ({
            range: range(edit.range), text: edit.new_text
          }));
          if (Boolean(edits.length) !== imports) continue;
          const candidate = {name, detail: cut(item.detail, 160)};
          if (imports) Object.assign(candidate, {module: item.module_name, edits});
          result.push(candidate);
        } finally { item.free(); }
      }
      return result;
    }
    case "prepareRename":
      return range(workspace.prepareRename(file, pos()));
    case "rename": {
      if (typeof m.newName !== "string" || !identifier.test(m.newName)
          || keywords.has(m.newName) || m.newName.length > 255)
        throw Error("Choose a valid Python identifier");
      const edits = mapFree(workspace.rename(file, pos(), m.newName), edit => ({
        path: edit.path, range: range(edit.range), text: edit.new_text
      }));
      if (edits.some(edit => !files.has(edit.path))) throw Error("Rename would edit a library file");
      return edits;
    }
    case "inlayHints": {
      const lines = files.get(m.path).text.split("\n");
      const last = {line: lines.length, column: Array.from(lines.at(-1)).length + 1};
      const start = m.start ?? {line: 1, column: 1}, end = m.end ?? last;
      const span = new Range(new Position(start.line, start.column), new Position(end.line, end.column));
      return mapFree(workspace.inlayHints(file, span), hint => ({
        position: position(hint.position),
        label: cut(mapFree(hint.label, part => part.label).join(""), 140),
        kind: hint.kind
      })).slice(0, 90);
    }
    case "signatureDetails": {
      const help = workspace.signatureHelp(file, pos());
      if (!help) return null;
      try {
        return {activeSignature: help.active_signature ?? 0,
                signatures: mapFree(help.signatures, sig => ({
                  label: cut(sig.label, 1200), activeParameter: sig.active_parameter,
                  parameters: mapFree(sig.parameters, param => ({label: cut(param.label, 180)}))
                })).slice(0, 5)};
      } finally { help.free(); }
    }
    case "hover":{
      const h=workspace.hover(file,pos());
      try{return cut(h?.markdown,5000);}finally{h?.free();}
    }
    case "signature":{
      const h=workspace.signatureHelp(file,pos());
      try{return h?mapFree(h.signatures,s=>cut(s.label,800)).slice(0,5).join("\n\n"):"";}
      finally{h?.free();}
    }
    case "definition":{
      const targets=workspace.gotoDefinition(file,pos());
      return mapFree(targets,d=>definition(d)).filter(Boolean).slice(0,2);
    }
    case "diagnostics":
      return mapFree(workspace.checkFile(file),d=>({id:d.id(),message:cut(d.message(),260),severity:d.severity(),range:range(d.toRange(workspace))})).filter(d=>d.range).slice(0,20);
    default:throw Error("Unknown ty operation");
  }
}
self.onmessage=async({data:m})=>{
  if(m.type!=="request")return;
  try{
    const start=performance.now(),result=await analyze(m);
    postMessage({type:"response",id:m.id,result,elapsed:Math.round(performance.now()-start)});
  }catch(e){
    postMessage({type:"response",id:m.id,error:String(e?.message??e),fatal:!initialized});
  }
};
