import {sendEditorMessage} from "./editor-bridge.js";

// Isolated from the Python runtime, with a bounded data-only response frame.
export function setupTy(frame) {
  const label=document.getElementById("ty-status");
  let worker=null, epoch=0;
  const pending=new Set();
  function reply(m){
    if (!sendEditorMessage(frame, {...m, type: "ty-response"})) {
      sendEditorMessage(frame, {type: "ty-response", id: m.id, error: "ty result exceeds the editor bridge limit"});
    }
  }
  function start(){
    const current=++epoch;
    label.textContent="ty · loading";
    worker=new Worker(new URL("./ty-worker.js",import.meta.url),{type:"module"});
    worker.onmessage=({data:m})=>{
      if(current!==epoch)return;
      if(m.type==="ready"){
        label.textContent="ty · ready";
        label.title="Local Astral ty "+m.version;
      }else if(m.type==="response"&&pending.delete(m.id)){
        if(m.error)label.title=m.error;
        else label.title="Local ty · last request "+m.elapsed+" ms";
        reply(m);
        if(m.fatal){
          for(const id of pending)reply({id,error:m.error});
          reset();
          label.textContent="ty · retry";
        }
      }
    };
    worker.onerror=()=>{
      if(current!==epoch)return;
      for(const id of pending)reply({id,error:"Local ty worker failed"});
      reset();
      label.textContent="ty · failed";
    };
  }
  function reset(){
    epoch++;worker?.terminate();worker=null;pending.clear();label.textContent="ty · on demand";
  }
  function request(m){
    if(!Number.isInteger(m.id)||pending.has(m.id))return;
    if(pending.size>=8){reply({id:m.id,error:"ty request queue is full"});return;}
    try{
      if(!worker)start();
      pending.add(m.id);
      worker.postMessage({...m,type:"request"});
    }catch(e){pending.delete(m.id);reply({id:m.id,error:String(e)});}
  }
  return {request,reset};
}
