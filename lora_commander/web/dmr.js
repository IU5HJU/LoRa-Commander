// Pagina Motore: radio DMR ricevute con una o più chiavette SDR. Ogni rete ha frequenza, nome del gruppo e nomi delle radio scritti a mano.
"use strict";
const LoRaDmr = (() => {
  let edited = false, busy = false, cards = [], drawn = "";  // mentre si scrive, i dati che arrivano non toccano i campi
  async function post(data) {  // { error } oppure la risposta
    try {
      const r = await fetch("api/dmr", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      return await r.json();
    } catch (e) { return { error: "Il programma non risponde." }; }
  }
  const touch = () => { edited = true; $("dmr-message").textContent = "non salvato"; };
  const input = (value, name, more) => { const e = el("input"); Object.assign(e, { value, autocomplete: "off", ...more }); e.setAttribute("aria-label", name); return e; };
  const button = (text, action, cls = "label quiet") => { const b = el("button", cls, text); b.type = "button"; b.onclick = action; return b; };

  // Una scheda per frequenza.
  function card(n) {
    const c = { id: n.id };
    c.frequency = input(n.frequency === null ? "" : n.frequency, "Frequenza in MHz", { inputMode: "decimal", placeholder: "Per esempio 446.00625" });
    c.group = input(n.group, "Nome del gruppo", { maxLength: 40, required: true });
    c.kind = el("select"); c.kind.append(new Option("Radioamatoriale", "ham"), new Option("Civile", "civil")); c.kind.value = n.kind;
    c.on = el("input"); c.on.type = "checkbox"; c.on.checked = n.on;
    c.weak = el("input"); c.weak.type = "checkbox"; c.weak.checked = n.weak;
    c.signal = el("div", "label muted");
    c.status = el("div", "label muted"); c.legend = el("legend", "", n.group || "Nuova frequenza");
    c.priority = button("Priorità", async () => {
      const reply = await post({ action: "priority", network: c.priority.getAttribute("aria-pressed") === "true" ? null : c.id });
      $("dmr-message").textContent = reply.error || "";
      if (!reply.error) for (const o of cards) if (o.id !== null) press(o, o === c && c.priority.getAttribute("aria-pressed") !== "true");
    });
    c.priority.title = "Con meno chiavette che frequenze si ripassa da qui a ogni salto"; c.priority.disabled = n.id === null;
    c.drop = button("Togli", () => {
      if (c.id !== null && !confirm("Togliere la frequenza di «" + c.group.value + "» e i nomi delle sue radio? Vale quando premi Salva. Le sue radio spariranno dalla mappa e dall'evento.")) return;
      cards = cards.filter(o => o !== c); touch(); place();
    });
    c.box = el("fieldset", "", c.legend, el("label", "label", "Frequenza in MHz", c.frequency), c.signal, el("label", "label", "Nome del gruppo", c.group), el("label", "label", "Rete", c.kind),
      el("label", "alarm-option", c.on, el("span", "", "Da ricevere")), el("label", "alarm-option", c.weak, el("span", "", "Segnale debole")), el("div", "tools", c.priority, c.drop), c.status);
    press(c, n.priority);
    return c;
  }
  const press = (c, on) => { c.priority.setAttribute("aria-pressed", String(on)); c.priority.textContent = on ? "★ Prioritaria" : "Priorità"; };
  const place = () => { $("dmr-networks").replaceChildren(...cards.map(c => c.box)); for (const c of cards) c.drop.hidden = cards.length < 2; };
  $("dmr-form").addEventListener("input", touch);
  $("dmr-new").onclick = () => {
    cards.push(card({ id: null, kind: "ham", frequency: null, group: "GRUPPO " + (cards.length + 1), on: true, weak: false, priority: false })); touch(); place(); cards[cards.length - 1].frequency.focus();
  };
  $("dmr-form").onsubmit = async e => {
    e.preventDefault();
    if (busy) return;
    const on = $("dmr-on").checked, heard = new Set(on ? cards.filter(c => c.on.checked).map(c => c.id) : []);
    const lost = !state.event ? 0 : state.dmr.networks.filter(n => state.dmr.on && n.on && !heard.has(n.id)).flatMap(n => Object.values(n.radios)).filter(r => state.event.members.includes(r.member)).length;
    if (lost && !confirm("Nell'evento ci sono " + lost + " radio di una rete che smetti di ricevere: spariranno dalla mappa e dall'evento. Quando la riaccendi puoi rimetterle: quelle civili con «Aggiungi all'evento tutte le radio delle reti civili», quelle radioamatoriali una per una. Continuare?")) return;
    busy = true; $("dmr-save").disabled = true; $("dmr-message").textContent = "Salvo…";
    const reply = await post({ action: "receive", on, networks: cards.map(c => ({ id: c.id, kind: c.kind.value, frequency: c.frequency.value, group: c.group.value, on: c.on.checked, weak: c.weak.checked })) });
    if (!reply.error) { edited = false; cards = []; }
    $("dmr-message").textContent = reply.error || "Salvato.";
    busy = false; $("dmr-save").disabled = false;
  };
  $("dmr-all").onclick = async () => {
    if (!confirm("Aggiungo all'evento «" + state.event.name + "» tutte le radio delle reti civili ricevute nelle ultime 24 ore. Quelle che poi tacciono andranno in allarme, anche se le hanno solo spente. Continuare?")) return;
    $("dmr-all").disabled = true;
    const reply = await post({ action: "all" });
    $("dmr-all-message").textContent = reply.error || (reply.count === 1 ? "Aggiunta 1 radio" : "Aggiunte " + reply.count + " radio") + " delle reti civili." + (state.dmr.networks.some(n => n.kind === "ham") ? " Quelle radioamatoriali si aggiungono una per una." : "");
    $("dmr-all").disabled = false;
  };

  // Una riga per radio, che resta la stessa: mentre si scrive un nome i dati nuovi non lo cancellano.
  const lists = new Map();
  function row(id, network, added) {
    const title = el("div", "title"), detail = el("div", "label muted"), go = el("div", "dmr-go"), name = input("", "Nome della radio " + id, { maxLength: 8, placeholder: "Nome, max 8" }), save = el("button", "label", "Salva nome"), note = el("span", "label");
    note.setAttribute("role", "alert"); save.type = "submit";
    const event = button("", async () => {
      event.disabled = true;
      const reply = await post({ action: "event", network, radio: id, inside: r.adding });
      event.disabled = false; note.textContent = reply.error || (r.adding ? "Aggiunta." : "Tolta.");
    }), hint = button("", () => { name.value = r.suggested; name.oninput(); form.requestSubmit(); });
    const form = el("form", "dmr-pair", name, save, event, hint, note), r = { root: el("div", "", el("div", "body", title, detail, form), go), title, detail, go, name, event, hint, note, dirty: false };
    name.oninput = () => { r.dirty = true; note.textContent = "non salvato"; };
    form.onsubmit = async e => {
      e.preventDefault(); save.disabled = true;
      const reply = await post({ action: "name", network, radio: id, name: name.value });
      save.disabled = false; note.textContent = reply.error || "Salvato.";
      if (!reply.error) { r.dirty = false; added.delete(id); name.blur(); }
    };
    return r;
  }
  function list(network) {
    const added = new Set(), box = el("div", "panel rows"), title = el("h3"), id = input("", "ID di una radio non ancora ricevuta", { maxLength: 8, inputMode: "numeric", placeholder: "Altro ID", required: true }), add = el("button", "quiet", "Aggiungi radio");
    const form = el("form", "dmr-pair", id, add);
    form.onsubmit = e => {
      e.preventDefault();
      const value = id.value.trim();
      if (!/^\d{1,8}$/.test(value) || !Number(value)) { id.setCustomValidity("Solo cifre"); id.reportValidity(); return; }
      added.add(String(Number(value))); id.value = ""; showRadios(state, state.dmr);
    };
    id.oninput = () => id.setCustomValidity("");
    return { root: el("div", "", title, box, form), title, box, added, rows: new Map() };
  }
  function showRadios(s, d) {
    const members = s.event ? s.event.members : [];
    for (const id of [...lists.keys()]) if (!d.networks.some(n => n.id === id)) lists.delete(id);
    for (const net of d.networks) {
      if (!lists.has(net.id)) lists.set(net.id, list(net.id));
      const { title, box, added, rows } = lists.get(net.id), heard = new Map(s.nodes.filter(n => n.board_id === net.board).map(n => [n.node_id, n]));
      const ids = [...new Set([...heard.keys(), ...Object.keys(net.radios), ...added])].sort((a, b) => a - b);
      title.textContent = net.group + (net.kind === "ham" ? ", radioamatoriale" : "") + ": " + (heard.size === 1 ? "1 radio ricevuta" : heard.size + " radio ricevute");
      for (const id of [...rows.keys()]) if (!ids.includes(id)) rows.delete(id);
      for (const id of ids) {
        if (!rows.has(id)) rows.set(id, row(id, net.id, added));
        const r = rows.get(id), n = heard.get(id), known = net.radios[id] || { name: "", call: "", radioid: "", member: "" }, alone = members.includes(known.member), his = known.call && members.includes(known.call);
        r.title.textContent = (id + " " + (known.name || known.call)).trim() + (alone ? " · nell'evento" : his ? " · nell'evento, vale per " + known.call : known.call ? " · radioamatore, non nell'evento" : "");
        r.detail.textContent = n ? [n.comment, "via radio " + T.age(s.now - n.last_seen), n.lat.toFixed(5) + ", " + n.lon.toFixed(5)].filter(Boolean).join(" · ") : "nessuna posizione ricevuta";
        r.detail.className = n && s.now - n.last_seen > 3600 ? "label late" : "label muted";
        r.go.replaceChildren(...(n ? onMap(n, "dmr") : []));
        r.adding = !alone; r.event.hidden = !s.event || his && !alone;
        r.event.textContent = alone ? "Togli dall'evento" : known.call ? "Aggiungi " + known.call + " all'evento" : "Aggiungi all'evento";
        r.suggested = known.radioid; r.hint.hidden = !known.radioid || known.call === known.radioid;
        r.hint.textContent = "Per RadioID è " + known.radioid + ": abbina";
        if (!r.dirty && document.activeElement !== r.name) r.name.value = known.name;
      }
      const wanted = ids.length ? ids.map(id => rows.get(id).root) : [el("div", "empty", "Nessuna radio ricevuta.")];
      if (wanted.length !== box.children.length || wanted.some((x, i) => x !== box.children[i] && ids.length)) box.replaceChildren(...wanted);
    }
    const wanted = d.networks.map(n => lists.get(n.id).root), box = $("dmr-radios");
    if (wanted.length !== box.children.length || wanted.some((x, i) => x !== box.children[i])) box.replaceChildren(...wanted);
  }

  // Punti S sopra i 30 MHz: S9 = -93 dBm, 6 dB ogni punto. La chiavetta non è tarata, quindi "circa".
  const points = dbm => { const over = dbm + 93; return (over >= 5 ? "S9+" + Math.round(over / 10) * 10 : "S" + Math.max(0, Math.min(9, Math.round(9 + over / 6)))) + " circa (" + String(dbm).replace("-", "−") + " dBm)"; };
  function strength(n, s) {
    if (!s.dmr.on || !n.on) return ["label muted", "Segnale: non si riceve"];
    const m = n.signal;
    if (!m) return n.level === null ? ["label muted", "Segnale: non ancora misurato"]
      : ["label late", "Segnale: " + points(n.level) + " · nessun pacchetto DMR riconosciuto, BER non misurabile"];
    const high = m.ber >= 12, good = m.ber < 2;
    return ["label " + (good ? "muted" : "late"), "Segnale: " + points(m.dbm) + " · BER " + (high ? "oltre 12" : m.ber.toFixed(1).replace(".", ",")) + "% " + (good ? "(buono)" : m.ber < 5 ? "(disturbato)" : "(scarso)") + " · " + T.age(s.now - m.ts)];
  }
  function status(n, s) {
    const ago = ts => T.age(s.now - ts), plural = (k, one, more) => k + " " + (k === 1 ? one : more);
    if (!s.dmr.on || !n.on) return "Non si riceve.";
    if (n.error) return "Non riceve: " + n.error + ".";
    return [n.listening ? "▶ In ascolto da " + Math.round(s.now - n.listening) + " s, giri completi: " + (n.rounds || 0) : n.visits ? "Aspetta il suo turno" : "Aspetta il primo turno",
      n.heard ? "segnale DMR " + ago(n.heard) : n.visits ? "ancora nessun segnale DMR" : "", plural(n.fixes || 0, "posizione", "posizioni") + (n.discarded ? ", " + plural(n.discarded, "scartata perché impossibile", "scartate perché impossibili") : ""), n.blank ? plural(n.blank, "risposta Hytera", "risposte Hytera") + " senza GPS agganciato" : "",
      n.unread ? "messaggi Hytera di tipo non letto: " + Object.entries(n.unread).map(([kind, k]) => kind + " (" + k + ")").join(", ") : "", n.held && n.held.length ? "in attesa di conferma: ID " + n.held.join(", ") : ""].filter(Boolean).join(" · ") + ".";
  }
  return { show(s) {
    const d = s.dmr, active = d.networks.filter(n => d.on && n.on), radioid = d.radioid, box = $("dmr-networks");
    // dopo un salvataggio, o una modifica da un'altra postazione, le schede si rifanno; non sotto le dita
    const saved = JSON.stringify([d.on, d.networks.map(n => [n.id, n.kind, n.frequency, n.group, n.on, n.weak])]);
    if (saved !== drawn && !edited && !busy && !box.contains(document.activeElement) || !cards.length) {
      drawn = saved; cards = d.networks.map(card); place(); $("dmr-on").checked = d.on;
    }
    for (const c of cards) { const n = d.networks.find(n => n.id === c.id); if (n) { c.status.textContent = status(n, s); [c.signal.className, c.signal.textContent] = strength(n, s); press(c, n.priority); } }
    const listening = active.filter(n => n.listening), signal = listening.some(n => n.heard && s.now - n.heard < 60), few = d.dongles && d.dongles < active.length;
    const [kind, text] = !d.installed ? ["warn", "dsd-fme non è installato: le istruzioni sono in docs/dmr.md."] : !d.on ? ["", "Ricezione spenta."] : !active.length ? ["warn", "Nessuna frequenza da ricevere: metti almeno una spunta."] :
      s.airband.running || s.ais.running ? ["warn", "In pausa: la chiavetta ascolta " + (s.ais.running ? "le navi" : "i METAR") + " fino alle " + new Date((s.ais.running ? s.ais : s.airband).until * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) + ". Poi riparte da sola."] :
      d.dongles === 0 ? ["bad", "Chiavetta SDR non collegata."] : [signal ? "good" : "", (d.dongles === 1 ? "1 chiavetta" : (d.dongles || 0) + " chiavette") + " per " + (active.length === 1 ? "1 frequenza" : active.length + " frequenze") +
        (listening.length ? ": in ascolto " + listening.map(n => n.group).join(", ") : ": avvio l'ascolto…") + (few ? ". Si cambia dopo 2 giri di interrogazione" + (active.some(n => n.priority) ? ", ripassando ogni volta da " + active.find(n => n.priority).group : "") : "") + "."];
    $("dmr-state").className = "verdict " + kind; $("dmr-state").textContent = text;
    $("dmr-radioid").textContent = "Elenco dei radioamatori (RadioID.net): " + (radioid.time ? radioid.count.toLocaleString("it-IT") + " ID, scaricato " + T.age(s.now - radioid.time) + (radioid.failed ? "; l'ultimo aggiornamento non è riuscito" : "") : radioid.failed ? "non scaricato, riprovo" : "non ancora scaricato") + ". Si aggiorna da solo ogni settimana.";
    $("dmr-note").textContent =
      (d.networks.some(n => n.kind === "ham") ? " Reti radioamatoriali: gli ID che sono nell'elenco si abbinano da soli." : "") + (s.event ? "" : " Per farle entrare in un evento aprilo nella pagina principale.");
    $("dmr-all").parentElement.hidden = !s.event;
    showRadios(s, d);
  } };
})();
