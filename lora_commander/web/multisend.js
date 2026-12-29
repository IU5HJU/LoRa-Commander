// Messaggio a tutti gli operatori dell'evento: scelta di chi lo riceve, avanzamento, esito per ognuno.
"use strict";
window.MultiSend = function ($, el, changed) {
  // on: si scrive solo agli operatori. Si accende da sola a ogni evento e a ogni caricamento della pagina; only: uno solo di loro.
  let on = false, state = null, drawn = "", choosing = 0, applied = null, only = "", open = false, back = null;  // back: la strada da cui è arrivato il messaggio a cui si risponde
 
  let busy = false;
  const picked = {};  // scelte fatte a mano: operatore -> { on, device, board }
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
  const name = id => { const b = state && state.boards.find(b => b.id === id); return b ? b.name : id; };
  const able = () => state.boards.filter(b => b.max_text_bytes);
  const label = d => d.id + " · " + name(d.board) + " · sentito " + LoRaMap.age(state.now - d.ts) + (d.internet ? " (solo da Internet)" : "") + (d.weather ? " (stazione meteo)" : "");
  // Chi lo riceve e per quale strada, con le scelte fatte a mano sopra quelle proposte. Una risposta va da dove è arrivato il messaggio.
  function rows() {
    return (state && state.event ? state.event.recipients : []).map(r => {
      const key = state.event.id + " " + r.call, mine = only === r.call && back || picked[key] || {};
      const device = mine.device !== undefined ? mine.device : r.device, board = mine.board || r.board || able()[0] && able()[0].id || "";
      return { ...r, key, device, board, chosen: Boolean(mine.device), on: Boolean(device && board) && (mine.on !== undefined ? mine.on : true) };
    });
  }
  const chosen = () => rows().filter(r => only ? r.call === only && r.device : r.on);
  function set(key, change) { picked[key] = { ...picked[key], ...change }; back = null; choosing = 0; drawn = ""; draw(); }

  function row(r) {
    const check = document.createElement("input");
    check.type = "checkbox"; check.checked = r.on; check.disabled = !r.device;
    check.onchange = () => set(r.key, { on: check.checked });
    const careful = x => { x.className = "device"; x.onfocus = x.onpointerdown = () => { choosing = Date.now(); }; x.onblur = () => { choosing = 0; }; return x; };
    let field;
    if (r.devices.length) {
      field = careful(document.createElement("select"));
      if (!r.device) field.append(new Option("Scegli l'apparato", ""));
      const same = d => d.id === r.device && d.board === r.board;
      if (r.device && !r.devices.some(same)) field.append(new Option(r.device + " · " + name(r.board), "x"));
      field.append(...r.devices.map((d, i) => new Option(label(d), String(i))));
      field.value = r.device ? (r.devices.some(same) ? String(r.devices.findIndex(same)) : "x") : "";
      field.setAttribute("aria-label", "Apparato e rete di " + r.call);
      field.onchange = () => { const d = r.devices[field.value]; if (d) set(r.key, { device: d.id, board: d.board, on: true }); };
    } else {
      const device = careful(document.createElement("input")), board = careful(document.createElement("select"));
      device.placeholder = "Mai sentito: scrivi l'apparato"; device.maxLength = 9; device.autocomplete = "off"; device.value = r.device;
      device.setAttribute("aria-label", "Apparato di " + r.call); board.setAttribute("aria-label", "Rete di " + r.call);
      board.append(...able().map(b => new Option(b.name, b.id))); board.value = r.board;
      device.onchange = board.onchange = () => set(r.key, { device: device.value.trim().toUpperCase(), board: board.value, on: Boolean(device.value.trim()) });
      field = el("div", "to-manual", device, board);
    }
    const why = problem(r);
    return el("div", "to-row", el("label", "alarm-option", check, el("strong", "", r.call)), field, ...(why ? [el("div", "label late", why)] : []));
  }
  // Che cosa deve sapere chi invia, prima di inviare.
  function problem(r) {
    if (!r.device && r.why === "weather") return r.call + ": si sente solo la sua stazione meteo, che non riceve messaggi";
    if (!r.device) return r.why === "internet" ? r.call + " si sente solo da Internet: via radio potrebbe non arrivare" : r.call + " non si è mai sentito via radio: scrivi il suo apparato";
    const board = state.boards.find(b => b.id === r.board), heard = r.devices.find(d => d.id === r.device && d.board === r.board);
    if (board && board.status !== "online") return r.device + ": " + board.name + " non è collegata";
    if (r.why === "other" && !r.chosen) return r.call + ": l'apparato scelto nell'evento non si sente via radio, scrivo a " + r.device;
    if (heard && !heard.internet && state.now - heard.ts > state.settings.silence_alarm * 60) return r.device + " non si sente via radio da " + LoRaMap.age(state.now - heard.ts).replace(/ fa$/, "");
    return "";
  }
  // Il testo deve passare su tutte le reti dei destinatari: tutti leggono la stessa cosa.
  function limit() {
    const to = on && state ? chosen() : [], boards = able0().filter(b => to.some(r => r.board === b.id)).sort((a, b) => a.max_text_bytes - b.max_text_bytes);
    const used = new TextEncoder().encode($("text").value.trim()).length, over = Boolean(boards.length) && used > boards[0].max_text_bytes;
    $("to-limit").hidden = !boards.length || !used;
    $("to-limit").className = "label " + (over ? "late" : "muted");
    $("to-limit").textContent = boards.length ? used + " di " + boards[0].max_text_bytes + " caratteri" + (boards.length > 1 ? ", il massimo di " + boards[0].name : "") + (over ? ": accorcia il testo" : "") + ($("text").value.trim().length !== used ? " (accenti e simboli valgono di più)" : "") : "";
    $("send").disabled = busy || on && (!to.length || over);
  }
  const able0 = () => state ? able() : [];
  $("text").addEventListener("input", limit);

  function draw() {
    const event = state && state.event;
    if (only && event && !event.members.includes(only)) { only = ""; back = null; }
    const list = on ? rows() : [], to = on ? chosen() : [];
    $("to-event").hidden = !event && !on;  // l'evento chiuso da altri non riporta da solo a «A tutti»
    $("to-event-on").checked = on;
    $("to").hidden = on;
    $("board").hidden = on || $("board").options.length < 2;
    $("form").classList.toggle("many", on);
    $("to-who").hidden = !on;
    $("to-note").hidden = !on;
    $("to-list").hidden = !on || !open || Boolean(only);
    $("send").textContent = !on ? "Invia" : only ? "Invia a " + only : "Invia a " + to.length;
    limit();
    const job = state && state.sending;
    const now = JSON.stringify([on, open, only, event && event.id, event && event.members, job, list.map(r => [r.key, r.on, r.device, r.board, r.why, problem(r), r.devices.map(d => [label(d)])])]);
    if (now === drawn || Date.now() - choosing < 30000) return;  // non si ridisegna un menu aperto
    drawn = now;
    $("sending").hidden = !job;
    $("sending").replaceChildren(...!job ? [] : [el("span", "", job.stopping ? "Mi fermo…" : "Invio agli operatori in corso: " + (job.total - job.left) + " di " + job.total),
      ...(job.stopping || !job.left ? [] : [button("Ferma", () => post({ action: "stop", id: job.id }))])]);
    if (!on) return;
    const others = list.filter(r => r.why !== "own" || r.device), out = others.filter(r => !r.on).map(r => r.call);
    $("to-who").replaceChildren(new Option("Tutti gli operatori (" + others.filter(r => r.on).length + ")", ""),
      ...others.filter(r => r.device).map(r => new Option("Solo " + r.device + " · " + name(r.board), r.call)));
    $("to-who").value = only;
    const stop = !event ? "L'evento è chiuso: togli la spunta per scrivere ad altri." : list.length ? "" : event.members.length && event.members.every(LoRaText.isDmr) ? "Nell'evento ci sono solo radio DMR: non ricevono messaggi." : event.members.length ? "Nessun operatore da raggiungere." : "Nell'evento non c'è nessun operatore.";
    const edit = button(open ? "Chiudi elenco" : "Modifica elenco", () => { open = !open; choosing = 0; drawn = ""; draw(); });
    edit.setAttribute("aria-expanded", String(open));
    const alerts = (only ? to : others.filter(r => r.on || !r.device)).map(problem).filter(Boolean);
    const ways = [...new Set(to.map(r => r.board))].map(b => name(b) + ": " + to.filter(r => r.board === b).map(r => r.device).join(", "));
    $("to-note").replaceChildren(...(stop ? [el("span", "label late", stop)] : [
      el("div", "", el("div", "label muted", (ways.length ? "Parte via " + ways.join(" · ") : "Non lo riceve nessuno") + (!only && out.length ? ". Esclusi: " + out.join(", ") : "") + (!only && event.members.some(LoRaText.isDmr) ? ". Le radio DMR non ricevono messaggi" : "")), ...alerts.map(a => el("div", "label late", "⚠ " + a))), ...(only ? [] : [edit])]));
    $("to-list").replaceChildren(...others.map(row));
  }

  // Ritentare: chi si sente anche su un'altra rete si prova di là, se da qui non ha confermato. Decide chi preme il tasto.
  const ways = {};
  function options(t) {
    const r = state.event.recipients.find(r => r.call === t.call);
    return [{ id: t.to, board: t.board }, ...(r ? r.devices : []).filter(d => !d.internet && !d.weather && !(d.id === t.to && d.board === t.board))];
  }
  function way(id, t) {
    const list = options(t), mine = list.find(d => d.board + " " + d.id === ways[id + " " + t.call]);
    const d = mine || t.status !== "unsent" && list.find(d => d.board !== t.board) || list[0];
    return { to: d.id, board: d.board };
  }
  function other(id, t) {
    const list = options(t), now = way(id, t);
    if (list.length < 2) return null;
    const pick = document.createElement("select");
    pick.className = "device"; pick.setAttribute("aria-label", "Come ritentare " + t.call);
    pick.append(...list.map(d => new Option(d.ts ? label(d) : d.id + " · " + name(d.board) + " · di nuovo", d.board + " " + d.id)));
    pick.value = now.board + " " + now.to;
    pick.onclick = ev => ev.stopPropagation();
    pick.onchange = () => { ways[id + " " + t.call] = pick.value; };
    return el("label", "label retry-way", "Ritenta " + t.call + " con", pick);
  }

  $("to-event-on").onchange = () => { on = $("to-event-on").checked; draw(); };
  $("to-who").onfocus = $("to-who").onpointerdown = () => { choosing = Date.now(); };
  $("to-who").onblur = () => { choosing = 0; };
  $("to-who").onchange = () => { only = $("to-who").value; back = null; choosing = 0; drawn = ""; draw(); };

  return {
    get on() { return on; },
    // Si risponde a un messaggio: con la spunta solo se l'ha scritto un operatore.
    reply(sender, board) {
      const event = state && state.event, call = sender.toUpperCase().split("-")[0], device = sender.toUpperCase();
      if (!event || !event.members.includes(call)) {
        $("alert").textContent = call + " non è un operatore dell'evento: per rispondere togli prima la spunta «Scrivi solo agli operatori dell'evento».";
        return;
      }
      only = call; back = able().some(b => b.id === board) ? { on: true, device, board } : null;  // da una rete solo in ascolto: si usa la strada proposta
      $("alert").textContent = ""; choosing = 0; drawn = ""; draw();
    },
    async send(text) {
      if (!state || !state.event) return false;
      if (busy) return false;  // un doppio tocco non deve partire due volte
      busy = true; $("send").disabled = true;
      const ok = await post({ action: "start", id: state.event.id, text, targets: chosen().map(r => ({ to: r.device, board: r.board })) });
      busy = false; draw();
      return ok;
    },
    update(s) {
      state = s;
      const id = s.event ? s.event.id : null;
      if (id === null) applied = null;
      else if (id !== applied && !$("text").value.trim()) { applied = id; on = true; only = ""; back = null; }  // non si cambia destinatario a un testo già scritto
      draw();
    },
    title: m => m.sending.targets.length === 1 ? m.sending.targets[0].to : "Operatori dell'evento (" + m.sending.targets.length + ")",
    via: m => [...new Set(m.sending.targets.map(t => name(t.board)))].join(" + "),
    // Sotto il messaggio: riassunto, una riga per operatore e i tasti.
    outcome(m) {
      const { id, event_id, active, note, targets } = m.sending;
      const done = targets.filter(t => t.status === "delivered"), again = targets.filter(t => t.retry);
      const mark = t => t.status === "delivered" ? "✓ " : t.status === "failed" || t.status === "unsent" ? "✗ " : "… ";
      const same = state && state.event && state.event.id === event_id;
      if (done.length === targets.length) return [el("div", "delivery label", "✓ Consegnato a " + (done.length > 1 ? "tutti: " : "") + done.map(t => t.to).join(", "))];
      return [el("div", "delivery label", "Consegnato a " + done.length + " su " + targets.length + (note ? " · " + note : "")),
        ...targets.map(t => el("div", "label", mark(t) + t.to + " via " + name(t.board) + ": " + LINES[t.status] + (t.times > 1 ? " · trasmesso " + t.times + " volte" : "") + (t.tries > 1 ? " (" + t.tries + " tentativi)" : ""))),
        ...(!active && again.length && same ? [...again.map(t => other(id, t)).filter(Boolean),
          el("div", "picks", button("Ritenta chi manca (" + again.length + ")", () => post({ action: "retry", id, targets: again.map(t => way(id, t)) })))] : [])];
    },
  };
};
