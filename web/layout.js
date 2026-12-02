// Preferences are scoped by project URL; switching views never replaces DOM nodes.
const presets = {split:58, stack:48, columns:42, editor:100, results:0};
const splitModes = new Set(["split","stack","columns"]);
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, Math.round(n)));
const bounded = (n, fallback, lo, hi) => Number.isFinite(n) ? clamp(n,lo,hi) : fallback;

export function setupLayout(frame) {
  const $ = id => document.getElementById(id);
  const main = document.querySelector("main");
  const science = $("science-pane");
  const key = "soma-layout:v1:" + new URL("./",import.meta.url).pathname;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(key)) || {}; } catch {}
  const valid = name => Object.hasOwn(presets,name);
  let mode = valid(saved.mode) ? saved.mode : "split";
  let previous = splitModes.has(saved.previous) ? saved.previous : "split";
  let font = bounded(saved.font,14,10,24);
  const shares = {}, consoleShares = {};
  for (const name of Object.keys(presets)) {
    shares[name] = bounded(saved.shares?.[name],presets[name],25,78);
    consoleShares[name] = bounded(saved.consoleShares?.[name],50,25,75);
  }
  const store = () => {
    try { localStorage.setItem(key,JSON.stringify({mode,previous,font,shares,consoleShares})); } catch {}
  };
  const orientation = (container) => getComputedStyle(container).flexDirection === "row" ? "vertical" : "horizontal";
  function refresh() {
    main.dataset.layout = mode;
    $("layout").value = mode;
    main.style.setProperty("--editor-share",shares[mode]+"%");
    main.style.setProperty("--console-share",consoleShares[mode]+"%");
    $("divider").setAttribute("aria-valuenow",shares[mode]);
    $("science-divider").setAttribute("aria-valuenow",consoleShares[mode]);
    $("divider").setAttribute("aria-orientation",orientation(main));
    $("science-divider").setAttribute("aria-orientation",orientation(science));
  }
  function choose(name) {
    if (!valid(name)) return;
    mode = name;
    if (splitModes.has(mode)) previous = mode;
    refresh(); store();
  }
  $("layout").onchange = () => choose($("layout").value);
  function applyFont() {
    $("font-value").textContent = font;
    $("font-down").disabled = font <= 10;
    $("font-up").disabled = font >= 24;
    frame.contentWindow?.postMessage({type:"soma:font-size",fontSize:font},location.origin);
  }
  function changeFont(size) { font=clamp(size,10,24); applyFont(); store(); }
  $("font-down").onclick = () => changeFont(font-1);
  $("font-up").onclick = () => changeFont(font+1);
  $("font-reset").onclick = () => changeFont(14);

  function resize(handle, container, values, maximum) {
    function change(n) {
      values[mode]=clamp(n,25,maximum);
      refresh(); store();
    }
    handle.addEventListener("pointerdown",event=>{
      if (event.button!==0) return;
      handle.setPointerCapture(event.pointerId);
      document.body.classList.add("resizing");
    });
    handle.addEventListener("pointermove",event=>{
      if (!handle.hasPointerCapture(event.pointerId)) return;
      const r=container.getBoundingClientRect(), vertical=orientation(container)==="vertical";
      const total=vertical?r.width:r.height;
      if (total>0) change(100*(vertical?event.clientX-r.left:event.clientY-r.top)/total);
    });
    handle.addEventListener("lostpointercapture",()=>document.body.classList.remove("resizing"));
    handle.addEventListener("keydown",event=>{
      const keys=orientation(container)==="vertical" ? ["ArrowLeft","ArrowRight"] : ["ArrowUp","ArrowDown"];
      if (!keys.includes(event.key) && !["Home","End"].includes(event.key)) return;
      event.preventDefault();
      change(event.key==="Home"?25:event.key==="End"?maximum:values[mode]+(event.key===keys[0]?-3:3));
    });
  }
  resize($("divider"),main,shares,78);
  resize($("science-divider"),science,consoleShares,75);
  window.addEventListener("resize",refresh);
  refresh(); applyFont();
  return {fontSize:()=>font,applyFont,
    revealEditor:()=>{if(mode==="results")choose(previous);},
    revealResults:()=>{if(mode==="editor")choose(previous);}
  };
}
