// All debugger handles belong to one stop. A frame change also invalidates the
// open variable tree and its numerical measurements before new answers arrive.
const $ = id => document.getElementById("debug-" + id);
const basename = path => String(path || "").split("/").pop();
const shown = value => value == null ? "—" : typeof value === "number" && !Number.isInteger(value)
  ? Number(value.toPrecision(6)).toString() : String(value);
const shapeText = shape => "(" + shape.join(", ") + (shape.length === 1 ? "," : "") + ")";
const controlIds = {continue:"continue", next:"next", in:"stepIn", out:"stepOut", pause:"pause"};
const phaseNames = {idle:"Debugger ready", running:"Running", paused:"Paused", resuming:"Resuming",
  completed:"Run complete", aborted:"Run stopped", error:"Python exception"};
const pageSize = 24;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function button(text, action) {
  const b = element("button", text);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}

export function setupDebugPanel({request, start, openSource, stop, renderFigure}) {
  let state = {phase:"idle", frames:[]};
  let selected = null, scopes = [], trail = [], loaded = 0;
  let frameEpoch = 0, variablesEpoch = 0, inspectorEpoch = 0;
  let arrayItem = null, arrayData = null, reference = null, chartType = "preview";
  const watches = new Map();
  let chartGeneration = 0, plotNode = null;

  function message(text) { $("notice").textContent = text || ""; }
  function safeAction(fn) {
    return async () => {
      const before = frameEpoch;
      try { await fn(); }
      catch (e) { if (before === frameEpoch) message(e.message || String(e)); }
    };
  }
  function show() { document.querySelector('[data-view="debug"]').click(); }

  const actions = {launch:"launch", example:"example", postmortem:"postmortem", breakpoint:"toggleBreakpoint"};
  for (const [id, action] of Object.entries(actions)) {
    $(id).onclick = safeAction(() => start(action));
  }
  for (const [id, command] of Object.entries(controlIds)) {
    $(id).onclick = safeAction(() => request(command));
  }
  $("stop").onclick = safeAction(stop);
  document.addEventListener("keydown", e => {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || (e.shiftKey && e.key !== "F11") ||
        $("pane").hidden || !["running","resuming","paused"].includes(state.phase)) return;
    const id = {F5:"continue", F10:"next", F11:e.shiftKey ? "out" : "in"}[e.key];
    if (id) {
      e.preventDefault();
      if (!e.repeat && state.phase === "paused" && !state.postMortem && !$(id).disabled) $(id).click();
    }
  });

  function removePlot() {
    chartGeneration++;
    if (plotNode) {
      window.Plotly.purge(plotNode);
      plotNode.remove();
      plotNode = null;
    }
  }
  function closeArray() {
    inspectorEpoch++;
    arrayItem = arrayData = reference = null;
    $("inspector").hidden = true;
    $("reference").value = "";
    removePlot();
  }
  $("array-close").onclick = closeArray;

  function plotArray() {
    removePlot();
    const data = arrayData;
    if (!data?.preview || !data.stats.count) {
      $("chart").hidden = true;
      $("chart-controls").hidden = true;
      return;
    }
    const preview = data.preview;
    const isHistogram = chartType === "histogram";
    const histogram = data.histogram;
    const scalar = preview.kind === "scalar";
    $("chart-controls").hidden = scalar;
    $("chart").hidden = scalar;
    $("preview").setAttribute("aria-pressed", String(!isHistogram));
    $("histogram").setAttribute("aria-pressed", String(isHistogram));
    if (scalar) return;
    let trace, xTitle, yTitle;
    if (isHistogram) {
      trace = {type:"bar", x:histogram.centers, y:histogram.counts, marker:{color:"#8abbd4"}};
      xTitle = data.magnitude ? "Magnitude" : "Value"; yTitle = "Count";
    } else if (preview.kind === "line") {
      trace = {type:"scatter", mode:"lines+markers", x:preview.x, y:preview.values,
        marker:{size:4}, line:{color:"#85c5a6"}};
      xTitle = "Index"; yTitle = data.magnitude ? "Magnitude" : "Value";
    } else {
      trace = {type:"heatmap", x:preview.x, y:preview.y, z:preview.values, colorscale:"Viridis",
        hoverongaps:false, colorbar:{thickness:10}};
      xTitle = "Column index"; yTitle = "Row index";
    }
    const graph = element("div");
    graph.style.height = "100%";
    const generation = chartGeneration;
    plotNode = graph;
    $("chart").append(graph);
    $("chart").setAttribute("aria-label", (isHistogram ? "Histogram" : "Sampled slice") + " of " + arrayItem.name +
      ", shape " + shapeText(data.planeShape));
    const axis = {gridcolor:"#3b4658", zerolinecolor:"#536078", automargin:true};
    window.Plotly.newPlot(graph, [trace], {
      paper_bgcolor:"#1e2430", plot_bgcolor:"#1e2430", font:{color:"#bdcbda",size:10},
      margin:{l:25,r:20,t:6,b:25}, autosize:true,
      xaxis:{...axis,title:{text:xTitle}}, yaxis:{...axis,title:{text:yTitle},
        ...(trace.type === "heatmap" ? {autorange:"reversed"} : {})}
    }, {responsive:true, displaylogo:false, scrollZoom:false})
      .catch(e => { if (generation === chartGeneration) message("Could not draw the array: " + e.message); });
  }
  new ResizeObserver(() => {
    if (plotNode?._fullLayout && plotNode.offsetWidth) window.Plotly.Plots.resize(plotNode).catch(() => {});
  }).observe($("chart"));
  $("preview").onclick = () => { chartType = "preview"; plotArray(); };
  $("histogram").onclick = () => { chartType = "histogram"; plotArray(); };

  function describeArray(data, rebuildSlice) {
    $("array-name").textContent = arrayItem.name;
    const order = [data.cContiguous && "C", data.fContiguous && "F"].filter(Boolean).join("/") || "strided";
    $("array-meta").textContent = data.dtype + " " + shapeText(data.shape) + " · strides " +
      shapeText(data.strides) + " B · " + Number(data.nbytes).toLocaleString() + " logical bytes · " + order;
    if (rebuildSlice) {
      const labels = (data.indices || []).map((value, axis) => {
        const label = element("label", "Axis " + axis + " ");
        const input = document.createElement("input");
        input.type = "number"; input.required = true; input.step = "1";
        input.min = "0"; input.max = String(Math.max(0, data.shape[axis] - 1)); input.value = value;
        label.append(input);
        return label;
      });
      $("slice-indices").replaceChildren(...labels);
      $("slice").hidden = !labels.length || !data.stats;
    }
    const stats = data.stats;
    const note = stats ? (stats.sampled === stats.count
      ? "All " + stats.count.toLocaleString() + " values in this slice."
      : stats.sampled.toLocaleString() + " evenly spaced samples from " + stats.count.toLocaleString() + " values.") : "";
    $("array-note").textContent = data.message || (note + (data.magnitude ? " Charts and statistics use magnitude." : ""));
    const items = stats ? [["Minimum",stats.min],["Mean",stats.mean],["Maximum",stats.max],
      ["NaN",stats.nan],["+∞",stats.posinf],["−∞",stats.neginf]] : [];
    $("stats").replaceChildren(...items.map(([title,value]) => {
      const tile = element("div"); tile.append(element("dt",title), element("dd",shown(value))); return tile;
    }));
    $("compare").hidden = !stats || !stats.count;
    const cmp = data.comparison;
    $("comparison").textContent = cmp && reference ?
      "Compared with " + reference.expression + " · max |Δ| " + shown(cmp.maxAbs) +
      " · RMS " + shown(cmp.rmse) + " · " + cmp.finitePairs.toLocaleString() + " finite pairs" : "";
    plotArray();
  }
  async function measure(item, indices, comparing, rebuildSlice = false) {
    const epoch = ++inspectorEpoch;
    try {
      const data = await request("inspectArray", {variablesReference:item.variablesReference,
        ...(indices ? {indices} : {}), ...(comparing ? {compareReference:comparing.handle} : {})});
      if (epoch !== inspectorEpoch || state.phase !== "paused") return;
      arrayItem = item; arrayData = data; reference = comparing;
      $("inspector").hidden = false;
      describeArray(data, rebuildSlice);
      message("");
    } catch (e) {
      if (epoch === inspectorEpoch) {
        // Keep the last successful plot/measurements. Restore its visible indices.
        if (arrayData) describeArray(arrayData, true);
        message(e.message || String(e));
      }
    }
  }
  function inspectArray(item) {
    closeArray();
    chartType = "preview";
    void measure(item, null, null, true);
  }
  $("slice").onsubmit = e => {
    e.preventDefault();
    if (!arrayItem) return;
    const indices = [...$("slice-indices").querySelectorAll("input")].map(input => input.valueAsNumber);
    void measure(arrayItem, indices, reference);
  };
  $("compare").onsubmit = async e => {
    e.preventDefault();
    if (!arrayItem || !selected) return;
    const expression = $("reference").value.trim();
    const item = arrayItem, epoch = ++inspectorEpoch;
    try {
      const result = await request("evaluate", {frameId:selected.id, expression, context:"repl"});
      if (epoch !== inspectorEpoch) return;
      if (result.type !== "ndarray" || !result.variablesReference) throw Error("Reference must evaluate to a NumPy array.");
      await measure(item, arrayData.indices, {expression,handle:result.variablesReference});
    } catch (err) { if (epoch === inspectorEpoch) message(err.message || String(err)); }
  };

  function inspectable(item) {
    if (item.type === "ndarray") return () => inspectArray(item);
    return () => openVariables(item.name, item.variablesReference);
  }
  function variableRow(item) {
    const row = item.variablesReference ? button("", inspectable(item)) : element("div");
    row.className = "debug-variable";
    row.dataset.name = item.name;
    const name = element("span", item.name), value = element("span", item.value);
    row.title = item.name + " · " + item.type + " · " + item.value;
    if (item.variablesReference)
      row.setAttribute("aria-label", (item.type === "ndarray" ? "Inspect " : "Expand ") + item.name + ", " + item.value);
    row.append(name,value);
    return row;
  }
  async function variablesPage(append = false) {
    const epoch = ++variablesEpoch, scope = trail.at(-1);
    $("more").hidden = true;
    if (!append) { loaded = 0; $("variables").replaceChildren(); }
    if (!scope) return;
    try {
      const result = await request("variables", {variablesReference:scope.handle, start:loaded, count:pageSize});
      if (variablesEpoch !== epoch) return;
      const items = result.variables || [];
      $("variables").append(...items.map(variableRow));
      loaded += items.length;
      if (!loaded) $("variables").append(element("p","No variables in this scope."));
      $("more").hidden = !items.length || (Number.isInteger(result.total) ? loaded >= result.total : items.length < pageSize);
    } catch (err) { if (epoch === variablesEpoch) message(err.message || String(err)); }
  }
  function openVariables(name, handle) {
    trail.push({name,handle});
    $("back").hidden = trail.length < 2;
    if (trail.length > 1) $("back").textContent = "← " + trail.at(-2).name;
    void variablesPage();
  }
  $("more").onclick = () => variablesPage(true);
  $("back").onclick = () => {
    trail.pop(); $("back").hidden = trail.length < 2;
    if (trail.length > 1) $("back").textContent = "← " + trail.at(-2).name;
    void variablesPage();
  };
  function selectScope() {
    trail = [];
    closeArray();
    const scope = scopes[$("scope").selectedIndex];
    if (scope) openVariables(scope.name, scope.variablesReference);
  }
  $("scope").onchange = selectScope;

  function stack() {
    const buttons = state.frames.map(frame => {
      const b = button("", () => selectFrame(frame, true));
      b.setAttribute("aria-pressed", String(frame.id === selected?.id));
      b.title = (frame.file || "") + ":" + frame.line;
      b.append(element("span", frame.name), element("small", basename(frame.file) + ":" + frame.line));
      return b;
    });
    $("stack").replaceChildren(...buttons);
  }
  function selectFrame(frame, navigate = false) {
    if (navigate) openSource(frame);
    if (selected === frame) return;
    selected = frame;
    const epoch = ++frameEpoch;
    variablesEpoch++;
    scopes = []; trail = []; closeArray();
    $("scope").replaceChildren(); $("variables").replaceChildren();
    $("back").hidden = $("more").hidden = true;
    $("line").textContent = frame.sourceLine || "";
    $("location").textContent = basename(frame.file) + ":" + frame.line;
    $("location").title = (frame.file || "") + ":" + frame.line;
    stack();
    request("scopes", {frameId:frame.id}).then(body => {
      if (epoch !== frameEpoch) return;
      scopes = body.scopes || [];
      $("scope").replaceChildren(...scopes.map((s, i) => new Option(s.name, String(i))));
      if (scopes.length) selectScope();
    }).catch(e => { if (epoch === frameEpoch) message(e.message || String(e)); });
    for (const expression of watches.keys()) refreshWatch(expression, epoch);
  }

  function watchRows() {
    $("watches").hidden = !watches.size;
    $("watch-list").replaceChildren(...[...watches].map(([expr, value]) => {
      const row = element("div"), code = element("code", expr + " = " + (value ?? "…"));
      const remove = button("Remove", () => { watches.delete(expr); watchRows(); });
      remove.setAttribute("aria-label", "Remove watch " + expr);
      row.append(code, remove);
      return row;
    }));
  }
  async function refreshWatch(expression, epoch) {
    watches.set(expression, null);
    watchRows();
    try {
      const res = await request("evaluate", {frameId:selected.id,expression,context:"watch"});
      if (epoch === frameEpoch && watches.has(expression)) watches.set(expression, res.result);
    } catch (e) {
      if (epoch === frameEpoch && watches.has(expression)) watches.set(expression, e.message || String(e));
    }
    if (epoch === frameEpoch) watchRows();
  }
  $("watch-add").onclick = () => {
    const expr = $("expression").value.trim();
    if (!expr || !selected) { $("expression").focus(); return; }
    if (watches.size >= 12 && !watches.has(expr)) { message("Up to 12 watches can run at each pause."); return; }
    refreshWatch(expr, frameEpoch);
  };

  function history(expression, text, error, item, figures) {
    const entry = element("div",null,"debug-entry");
    entry.dataset.error = String(error);
    const origin = element("small", selected.name + " · " + basename(selected.file) + ":" + selected.line);
    origin.className = "debug-entry-frame";
    entry.append(origin, element("code",expression), element("pre",text));
    if (item?.variablesReference) {
      const inspect = button(item.type === "ndarray" ? "Inspect array" : "Browse value", inspectable(item));
      inspect.dataset.handle = "true"; entry.append(inspect);
    }
    if (figures) entry.append(element("small", figures === 1 ? "1 figure in Python & figures" : figures + " figures in Python & figures"));
    $("console-output").prepend(entry);
    while ($("console-output").childElementCount > 12) $("console-output").lastElementChild.remove();
  }
  async function inspect(expression, open = true) {
    if (!selected || state.phase !== "paused" || !expression?.trim()) return;
    const frame = selected, epoch = frameEpoch;
    try {
      const result = await request("evaluate", {frameId:frame.id, expression, context:"repl"});
      if (epoch !== frameEpoch) return;
      const figures = result.figures || [];
      for (const figure of figures) renderFigure(figure);
      const output = [result.stdout, result.stderr, result.result, result.error].filter(s => s != null && s !== "").join("\n");
      const item = {...result, name:expression};
      history(expression, output, Boolean(result.error), item, figures.length);
      if (open && item.variablesReference) inspectable(item)();
    } catch (e) {
      if (epoch === frameEpoch) history(expression, e.message || String(e), true);
    }
  }
  $("evaluate").onsubmit = e => { e.preventDefault(); inspect($("expression").value.trim(), false); };

  function clearFrame() {
    frameEpoch++; variablesEpoch++;
    selected = null; scopes = []; trail = [];
    closeArray();
    for (const b of $("console-output").querySelectorAll("[data-handle]")) b.remove();
    $("stack").replaceChildren(); $("variables").replaceChildren();
    $("scope").replaceChildren(); $("line").textContent = "";
  }
  function update(next) {
    const prior = state; state = next;
    const phase = state.phase, paused = phase === "paused";
    const active = paused || phase === "running" || phase === "resuming";
    const newStop = paused && (prior.phase !== "paused" || prior.stopId !== state.stopId || prior.runId !== state.runId);
    $("pane").dataset.phase = phase;
    const status = paused ? (state.postMortem ? "Post-mortem" : "Paused" + (state.reason ? " · " + state.reason : "")) : phaseNames[phase];
    if ($("status").textContent !== status) $("status").textContent = status;
    if (!paused) { $("location").textContent = ""; $("location").removeAttribute("title"); }
    $("launch-tools").hidden = active;
    $("run-tools").hidden = !active;
    $("session").hidden = !paused;
    $("help").hidden = active;
    for (const id of Object.keys(actions)) $(id).disabled = active || !state.available || (id === "postmortem" && !state.hasTraceback);
    for (const id of ["continue","next","in","out"]) $(id).hidden = !paused || state.postMortem;
    $("pause").hidden = phase !== "running" || state.postMortem;
    $("stop").textContent = state.postMortem ? "Close inspection" : "Stop";
    if (prior.runId !== state.runId) $("console-output").replaceChildren();
    if (newStop || prior.phase !== phase || prior.message !== state.message) message(state.message);
    if (newStop || !paused && selected) clearFrame();
    if (newStop && state.frames?.length) selectFrame(state.frames[0]);
  }
  update(state);
  return {update,show,inspect};
}
