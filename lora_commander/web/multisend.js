// Messaggio a tutti gli operatori dell'evento: scelta di chi lo riceve, avanzamento, esito per ognuno.
"use strict";
window.MultiSend = function ($, el, changed) {
  let on = false, state = null, drawn = "", choosing = 0;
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
  const targets = () => rows().filter(r => r.on).map(r => r.device);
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
      device.placeholder = "Per esempio " + r.call + "-1"; device.maxLength = 9; device.autocomplete = "off";
    }
    device.value = r.device; device.className = "device"; device.setAttribute("aria-label", "Apparato di " + r.call);
    device.onfocus = device.onpointerdown = () => { choosing = Date.now(); };
    device.onblur = () => { choosing = 0; };
    device.onchange = () => set(r.key, { device: device.value.trim().toUpperCase(), on: Boolean(device.value.trim()) });
    const why = { own: "è la nostra stazione", never: "mai sentito da questa scheda: non lo riceve, se non scrivi il suo apparato", internet: "sentito solo da Internet: via radio potrebbe non arrivare" }[r.why];
    const name = el("label", "alarm-option", check, el("strong", "", r.call));
    return el("div", "to-row", name, device, ...(why ? [el("div", "label muted", why)] : []));
  }

  function draw() {
    const event = state && state.event, list = on ? rows() : [], count = list.filter(r => r.on).length;
    $("to-event").hidden = !event && !on;  // l'evento chiuso da altri non riporta da solo a «A tutti»
    $("to-event").setAttribute("aria-pressed", String(on));
    $("to").hidden = on;
    $("form").classList.toggle("many", on);
    $("to-list").hidden = !on;
    $("send").textContent = on ? "Invia a " + count : "Invia";
    $("send").disabled = on && !count;
    const job = state && state.sending;
    const now = JSON.stringify([on, event && event.id, job, list.map(r => [r.key, r.on, r.device, r.why, r.devices.map(d => [d.id, d.internet, LoRaMap.age(state.now - d.ts)])])]);
    if (now === drawn || Date.now() - choosing < 30000) return;  // non si ridisegna un menu aperto
    drawn = now;
    $("sending").hidden = !job;
    $("sending").replaceChildren(...!job ? [] : [el("span", "", job.stopping ? "Mi fermo…" : "Invio agli operatori in corso: " + (job.total - job.left) + " di " + job.total),
      ...(job.stopping || !job.left ? [] : [button("Ferma", () => post({ action: "stop", id: job.id }))])]);
    if (!on) return;
    $("to-list").replaceChildren(...(!event ? [el("div", "label late", "L'evento è chiuso. Tocca «Operatori dell'evento» per tornare al destinatario normale.")]
      : !list.length ? [el("div", "label late", event.members.length ? "Questa scheda non invia messaggi: scegline un'altra." : "Nell'evento non c'è nessun operatore.")]
      : [el("div", "label muted", "Un messaggio diretto a ognuno, uno alla volta: da 5 a 20 secondi l'uno, di più se non confermano. Non è riservato: via radio può leggerlo chiunque."), ...list.map(row)]));
  }

  $("to-event").onclick = () => { on = !on; draw(); if (on) $("text").focus(); };
  $("board").addEventListener("change", () => { choosing = 0; drawn = ""; draw(); });

  return {
    get on() { return on; },
    off() { on = false; draw(); },  // si risponde a un messaggio: torna il destinatario singolo
    async send(text) {
      if (!state || !state.event) return false;
      $("send").disabled = true;  // un doppio tocco non deve partire due volte
      const ok = await post({ action: "start", id: state.event.id, board: $("board").value, text, targets: targets() });
      draw();
      return ok;
    },
    update(s) { state = s; draw(); },
    title: m => "Operatori dell'evento (" + m.sending.targets.length + ")",
    // Sotto il messaggio: riassunto, una riga per operatore e i tasti.
    outcome(m) {
      const { id, event_id, active, note, targets } = m.sending;
      const done = targets.filter(t => t.status === "delivered"), again = targets.filter(t => t.retry);
      const mark = t => t.status === "delivered" ? "✓ " : t.status === "failed" || t.status === "unsent" ? "✗ " : "… ";
      const open = state && state.event && state.event.id === event_id;
      return [el("div", "delivery label", (done.length === targets.length ? "✓ Consegnato a tutti" : "Consegnato a " + done.length + " su " + targets.length) + (note ? " · " + note : "")),
        ...targets.map(t => el("div", "label", mark(t) + t.to + ": " + LINES[t.status] + (t.tries > 1 ? " (" + t.tries + " tentativi)" : ""))),
        ...(!active && again.length && open ? [el("div", "picks", button("Ritenta chi manca (" + again.length + ")", () => post({ action: "retry", id })))] : [])];
    },
  };
};
