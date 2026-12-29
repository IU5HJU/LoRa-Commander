// Messaggio a tutti gli operatori dell'evento: scelta di chi lo riceve, avanzamento, esito per ognuno.
"use strict";
window.MultiSend = function ($, el, changed) {
  // on: si scrive solo agli operatori. Si accende da sola a ogni evento e a ogni caricamento della pagina; only: uno solo di loro.
  let on = false, state = null, drawn = "", choosing = 0, applied = null, only = "", open = false;
  let busy = false;
  const picked = {};  // scelte fatte a mano: scheda e operatore -> { on, device }
  const LINES = { queued: "in fila", unsent: "non inviato", sent: "inviato, nessuna risposta dalla scheda", accepted: "in attesa di conferma",
                  heard: "ripetuto, in attesa di conferma", gateway: "arrivato a un gateway, in attesa di conferma", held: "in custodia presso un altro nodo",
                  failed: "nessuna conferma", delivered: "consegnato" };

  async function post(body) {
    try {
      const r = await fetch("api/sending", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json();
      $("alert").textContent = r.ok ? "" : data.error;
      await changed();
      return r.ok;
    } catch (e) { $("alert").textContent = "Il programma non risponde: controlla in elenco se il messaggio è partito."; return false; }
  }
  function button(text, action) {
    const b = el("button", "label", text);
    b.type = "button"; b.onclick = async ev => { ev.stopPropagation(); b.disabled = true; await action(); b.disabled = false; };
    return b;
  }
  // Chi lo riceve, con le scelte fatte a mano sopra quelle proposte.
  function rows() {
    const board = $("board").value, list = state && state.event && state.event.recipients[board] || [];
    return list.map(r => {
      const key = state.event.id + " " + board + " " + r.call, mine = picked[key] || {};
      const device = mine.device !== undefined ? mine.device : r.device;
      return { ...r, key, device, on: Boolean(device) && (mine.on !== undefined ? mine.on : Boolean(r.device || mine.device)) };
    });
  }
  const chosen = () => rows().filter(r => only ? r.call === only && r.device : r.on);
  function set(key, change) { picked[key] = { ...picked[key], ...change }; choosing = 0; drawn = ""; draw(); }

  function row(r) {
    const check = document.createElement("input");
    check.type = "checkbox"; check.checked = r.on; check.disabled = !r.device;
    check.onchange = () => set(r.key, { on: check.checked });
    let device;
    if (r.devices.length) {
      device = document.createElement("select");
      if (!r.device) device.append(new Option("Scegli l'apparato", ""));
      device.append(...r.devices.map(d => new Option(d.id + " · sentito " + LoRaMap.age(state.now - d.ts) + (d.internet ? " (solo da Internet)" : ""), d.id)));
    } else {
      device = document.createElement("input");
      device.placeholder = "Mai sentito: scrivi l'apparato"; device.maxLength = 9; device.autocomplete = "off";
    }
    device.value = r.device; device.className = "device"; device.setAttribute("aria-label", "Apparato di " + r.call);
    device.onfocus = device.onpointerdown = () => { choosing = Date.now(); };
    device.onblur = () => { choosing = 0; };
    device.onchange = () => set(r.key, { device: device.value.trim().toUpperCase(), on: Boolean(device.value.trim()) });
    const why = r.why === "internet" ? "sentito solo da Internet: via radio potrebbe non arrivare" : "";
    const name = el("label", "alarm-option", check, el("strong", "", r.call));
    return el("div", "to-row", name, device, ...(why ? [el("div", "label muted", why)] : []));
  }

  function draw() {
    const event = state && state.event;
    if (only && event && !event.members.includes(only)) only = "";
    const list = on ? rows() : [], to = on ? chosen() : [];
    $("to-event").hidden = !event && !on;  // l'evento chiuso da altri non riporta da solo a «A tutti»
    $("to-event-on").checked = on;
    $("to").hidden = on;
    $("form").classList.toggle("many", on);
    $("to-who").hidden = !on;
    $("to-note").hidden = !on;
    $("to-list").hidden = !on || !open || Boolean(only);
    $("send").textContent = !on ? "Invia" : only ? "Invia a " + only : "Invia a " + to.length;
    $("send").disabled = busy || on && !to.length;
    const job = state && state.sending;
    const now = JSON.stringify([on, open, only, event && event.id, event && event.members, job, list.map(r => [r.key, r.on, r.device, r.why, r.devices.map(d => [d.id, d.internet, LoRaMap.age(state.now - d.ts)])])]);
    if (now === drawn || Date.now() - choosing < 30000) return;  // non si ridisegna un menu aperto
    drawn = now;
    $("sending").hidden = !job;
    $("sending").replaceChildren(...!job ? [] : [el("span", "", job.stopping ? "Mi fermo…" : "Invio agli operatori in corso: " + (job.total - job.left) + " di " + job.total),
      ...(job.stopping || !job.left ? [] : [button("Ferma", () => post({ action: "stop", id: job.id }))])]);
    if (!on) return;
    const others = list.filter(r => r.why !== "own" || r.device), out = others.filter(r => !r.on).map(r => r.call + (r.device || r.why !== "never" ? "" : " (mai sentito)"));
    $("to-who").replaceChildren(new Option("Tutti gli operatori (" + others.filter(r => r.on).length + ")", ""),
      ...others.filter(r => r.device).map(r => new Option("Solo " + r.device, r.call)));
    $("to-who").value = only;
    const problem = !event ? "L'evento è chiuso: togli la spunta per scrivere ad altri." : list.length ? "" : event.members.length && event.members.every(LoRaText.isDmr) ? "Nell'evento ci sono solo radio DMR: non ricevono messaggi." : event.members.length ? "Questa scheda non invia messaggi: scegline un'altra." : "Nell'evento non c'è nessun operatore.";
    const edit = button(open ? "Chiudi elenco" : "Modifica elenco", () => { open = !open; choosing = 0; drawn = ""; draw(); });
    edit.setAttribute("aria-expanded", String(open));
    $("to-note").replaceChildren(...(problem ? [el("span", "label late", problem)] : [
      el("span", "label muted", "Lo riceve solo: " + (to.map(r => r.device).join(", ") || "nessuno") + (!only && out.length ? ". Esclusi: " + out.join(", ") : "") + (!only && event.members.some(LoRaText.isDmr) ? ". Le radio DMR non ricevono messaggi" : "")), ...(only ? [] : [edit])]));
    $("to-list").replaceChildren(...others.map(row));
  }

  $("to-event-on").onchange = () => { on = $("to-event-on").checked; draw(); };
  $("to-who").onfocus = $("to-who").onpointerdown = () => { choosing = Date.now(); };
  $("to-who").onblur = () => { choosing = 0; };
  $("to-who").onchange = () => { only = $("to-who").value; choosing = 0; drawn = ""; draw(); };
  $("board").addEventListener("change", () => { choosing = 0; drawn = ""; draw(); });

  return {
    get on() { return on; },
    // Si risponde a un messaggio: con la spunta solo se l'ha scritto un operatore.
    reply(sender, board) {
      const event = state && state.event, call = sender.toUpperCase().split("-")[0], device = sender.toUpperCase();
      if (!event || !event.members.includes(call)) {
        $("alert").textContent = call + " non è un operatore dell'evento: per rispondere togli prima la spunta «Scrivi solo agli operatori dell'evento».";
        return;
      }
      picked[event.id + " " + board + " " + call] = { on: true, device }; only = call;
      $("alert").textContent = ""; choosing = 0; drawn = ""; draw();
    },
    async send(text) {
      if (!state || !state.event) return false;
      if (busy) return false;  // un doppio tocco non deve partire due volte
      busy = true; $("send").disabled = true;
      const ok = await post({ action: "start", id: state.event.id, board: $("board").value, text, targets: chosen().map(r => r.device) });
      busy = false; draw();
      return ok;
    },
    update(s) {
      state = s;
      const id = s.event ? s.event.id : null;
      if (id === null) applied = null;
      else if (id !== applied && !$("text").value.trim()) { applied = id; on = true; only = ""; }  // non si cambia destinatario a un testo già scritto
      draw();
    },
    title: m => m.sending.targets.length === 1 ? m.sending.targets[0].to : "Operatori dell'evento (" + m.sending.targets.length + ")",
    // Sotto il messaggio: riassunto, una riga per operatore e i tasti.
    outcome(m) {
      const { id, event_id, active, note, targets } = m.sending;
      const done = targets.filter(t => t.status === "delivered"), again = targets.filter(t => t.retry);
      const mark = t => t.status === "delivered" ? "✓ " : t.status === "failed" || t.status === "unsent" ? "✗ " : "… ";
      const same = state && state.event && state.event.id === event_id;
      if (done.length === targets.length) return [el("div", "delivery label", "✓ Consegnato a " + (done.length > 1 ? "tutti: " : "") + done.map(t => t.to).join(", "))];
      return [el("div", "delivery label", "Consegnato a " + done.length + " su " + targets.length + (note ? " · " + note : "")),
        ...targets.map(t => el("div", "label", mark(t) + t.to + ": " + LINES[t.status] + (t.tries > 1 ? " (" + t.tries + " tentativi)" : ""))),
        ...(!active && again.length && same ? [el("div", "picks", button("Ritenta chi manca (" + again.length + ")", () => post({ action: "retry", id })))] : [])];
    },
  };
};
