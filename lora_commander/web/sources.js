// «Fonti dei dati»: una spunta per ogni fonte di ogni strato (sources.py). Valgono per tutte le postazioni e cambiano solo ciò che si vede.
"use strict";
window.SourcesDialog = function ($, el, changed) {
  let state = null, off = new Set(), until = 0, drawn = "", queue = Promise.resolve();
  const box = $("sources"), key = (layer, id) => layer + " " + id;
  $("sources-open").onclick = $("sources-note").onclick = () => { $("sources-error").textContent = ""; box.showModal(); draw(); };
  $("sources-close").onclick = () => box.close();
  $("sources-all").onclick = () => save(() => off.clear());

  function save(change) {
    change(); until = Date.now() + 5000; draw();
    const list = [...off];
    queue = queue.then(async () => {  // una dopo l'altra: vale l'ultima
      try {
        const r = await fetch("api/sources", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ off: list }) });
        if (!r.ok) throw new Error();
        $("sources-error").textContent = "";
      } catch (e) { $("sources-error").textContent = "Non salvato: il programma non risponde."; until = 0; }
      await changed();
    });
  }
  function tick(name, keys, focus) {
    const input = el("input", ""), on = keys.filter(k => !off.has(k)).length;
    input.type = "checkbox"; input.checked = on > 0; input.indeterminate = on > 0 && on < keys.length; input.dataset.key = focus;
    input.onchange = () => save(() => { for (const k of keys) if (input.checked) off.delete(k); else off.add(k); });
    return el("label", "alarm-option", input, el("span", "", name));
  }
  function draw() {
    if (!state || !box.open) return;
    const { layers, list } = state.sources;
    const about = x => (x.status === "online" ? "in funzione" : x.status === "idle" ? "a richiesta, da Motore → " + (x.id === "ais" ? "Navi" : "METAR") : "⚠ non collegata") + (x.last ? " · ultimo dato " + LoRaMap.age(state.now - x.last) : " · ancora nessun dato");
    const text = JSON.stringify([list.map(x => [x.id, x.name, about(x)]), [...off].sort()]);
    if (text === drawn) return;
    drawn = text;
    const focus = box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    $("sources-list").replaceChildren(...list.map(x => {
      const master = tick(x.name, x.layers.map(l => key(l, x.id)), x.id);
      master.lastChild.className = "title";
      return el("div", "source", master, el("div", "label " + (x.status === "online" || x.status === "idle" ? "muted" : "late"), about(x)),
        ...(x.layers.length > 1 ? [el("div", "source-layers", ...x.layers.map(l => tick(layers[l], [key(l, x.id)], key(l, x.id))))] : [el("div", "label muted", layers[x.layers[0]])]));
    }));
    if (focus) { const again = [...box.querySelectorAll("input")].find(i => i.dataset.key === focus); if (again) again.focus({ preventScroll: true }); }
  }
  // Una fonte spenta si deve sempre vedere: chi arriva dopo non sa che qualcuno ha tolto una spunta.
  function describe() {
    const { layers, list } = state.sources;
    const parts = list.map(x => [x, x.layers.filter(l => off.has(key(l, x.id)))]).filter(([, gone]) => gone.length)
      .map(([x, gone]) => x.name + (gone.length === x.layers.length ? "" : " (" + gone.map(l => layers[l].toLowerCase()).join(", ") + ")"));
    const note = parts.length ? "Fonti spente: " + parts.join("; ") + ". Tocca per cambiare." : "";
    $("sources-note").hidden = !note;
    if ($("sources-note").textContent !== note) $("sources-note").textContent = note;
  }
  return { update(s) { state = s; if (Date.now() > until || s.sources.off.length === off.size && s.sources.off.every(k => off.has(k))) { off = new Set(s.sources.off); until = 0; } describe(); draw(); } };
};
