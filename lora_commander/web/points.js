// Punti dell'evento messi a mano: elenco, aggiunta toccando la mappa, modifica. I dati stanno sul server (points.py).
"use strict";
window.EventPoints = function ($, el, changed) {
  const KINDS = LoRaMap.POINTS;
  let event = null, drawn = "", editing = null;
  $("point-kind").replaceChildren(...Object.entries(KINDS).map(([id, k]) => new Option(k.name, id)));

  async function post(body) {
    try {
      const r = await fetch("api/point", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json();
      $("point-error").textContent = r.ok ? "" : data.error;
      if (r.ok) await changed();
      return r.ok;
    } catch (e) { $("point-error").textContent = "Il programma non risponde."; return false; }
  }
  function button(text, action, cls = "label") {
    const b = el("button", cls, text);
    b.type = "button"; b.onclick = action;
    return b;
  }
  function open(point) {
    editing = { ...point, event: point.event || event.id };  // l'evento di quando si apre: se cambia, il server rifiuta
    $("point-title").textContent = point.id ? "Modifica punto" : "Nuovo punto";
    $("point-kind").value = point.kind || "closed";
    $("point-name").value = point.name || ""; $("point-note").value = point.note || "";
    $("point-where").textContent = point.lat.toFixed(5) + ", " + point.lon.toFixed(5);
    $("point-drop").hidden = !point.id; $("point-error").textContent = "";
    $("point").showModal();
    if (!point.id) $("point-name").focus();
  }
  const written = () => ({ ...editing, kind: $("point-kind").value, name: $("point-name").value, note: $("point-note").value });
  // Si chiude la finestra, si tocca la mappa e si torna alla finestra con quello che era già scritto.
  function pick(point) {
    $("point").close();
    LoRaMap.pick(point.id ? "Tocca la nuova posizione di «" + point.name + "»" : "Tocca la mappa nel posto del punto", (lat, lon) => open({ ...point, lat, lon }));
  }
  $("point-add").onclick = () => pick({ event: event.id });
  $("point-move").onclick = () => pick(written());
  $("point-cancel").onclick = () => $("point").close();
  $("point-drop").onclick = async () => {
    if (confirm("Togliere «" + editing.name + "» dalla mappa? Nel registro resta.") && await post({ action: "remove", event: editing.event, id: editing.id })) $("point").close();
  };
  $("point-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    const { event, id, kind, name, note, lat, lon } = written();
    $("point-save").disabled = true;
    if (await post({ action: id ? "edit" : "add", event, id: id || null, kind, name, note, lat, lon })) $("point").close();
    $("point-save").disabled = false;
  });

  return {
    update(s) {
      event = s.event;
      const list = event ? [...event.points, ...(s.bridge ? s.bridge.points : [])] : [], now = JSON.stringify([event && event.id, list]);
      if (now === drawn) return;
      drawn = now;
      if (!event) LoRaMap.pick(null);
      $("point-list").replaceChildren(...list.map(p => {
        const show = button("", () => LoRaMap.showPoint(p), "member");
        show.append(el("strong", "", p.name), el("span", "label", KINDS[p.kind].name + (p.note ? " · " + p.note : "") + (p.bridge || p.by ? " · " + LoRaText.from() : "")));
        show.style.borderLeftColor = KINDS[p.kind].color;
        if (p.bridge) return el("div", "member-row", show);
        const edit = button("✎", () => open(p));
        edit.setAttribute("aria-label", "Modifica " + p.name);
        return el("div", "member-row", show, edit);
      }));
    },
  };
};
