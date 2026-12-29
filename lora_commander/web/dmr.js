// Pagina Motore: radio DMR ricevute con la chiavetta SDR. Frequenza, nome del gruppo e nomi delle radio si scrivono a mano.
"use strict";
const LoRaDmr = (() => {
  const USES = ["civil", "ham"], field = (use, what) => $("dmr-" + use + "-" + what);
  let edited = false, busy = false;  // mentre si scrive, i dati che arrivano non toccano i campi
  $("dmr-form").addEventListener("input", () => { edited = true; });

  async function post(data) {  // { error } oppure la risposta
    try {
      const r = await fetch("api/dmr", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      return await r.json();
    } catch (e) { return { error: "Il programma non risponde." }; }
  }
  $("dmr-form").onsubmit = async e => {
    e.preventDefault();
    if (busy) return;
    const use = $("dmr-use").value, old = state.dmr, inside = state.event ? state.event.members.filter(T.isDmr).length : 0;
    if (old.on && inside && use !== old.use && !confirm("Nell'evento ci sono " + inside + " radio DMR: se smetti di ricevere la loro rete andranno in allarme di silenzio. Continuare?")) return;
    busy = true; $("dmr-save").disabled = true; $("dmr-message").textContent = "Salvo…";
    const reply = await post({ action: "receive", on: Boolean(use), use: use || old.use, ...Object.fromEntries(USES.map(u => [u, { frequency: field(u, "frequency").value, group: field(u, "group").value }])) });
    if (!reply.error) edited = false;
    $("dmr-message").textContent = reply.error || "Salvato.";
    busy = false; $("dmr-save").disabled = false;
  };
  $("dmr-all").onclick = async () => {
    if (!confirm("Aggiungo all'evento «" + state.event.name + "» tutte le radio ricevute nelle ultime 24 ore. Quelle che poi tacciono andranno in allarme, anche se le hanno solo spente. Continuare?")) return;
    $("dmr-all").disabled = true;
    const reply = await post({ action: "all" });
    $("dmr-all-message").textContent = reply.error || (reply.count === 1 ? "Aggiunta 1 radio." : "Aggiunte " + reply.count + " radio.");
    $("dmr-all").disabled = false;
  };

  // Una riga per radio, che resta la stessa: mentre si scrive un nome i dati nuovi non lo cancellano.
  const rows = new Map(), added = new Set();
  let shown = "";
  function row(id, use) {
    const title = el("div", "title"), detail = el("div", "label muted"), go = el("div", "dmr-go"), name = el("input"), save = el("button", "label", "Salva nome"), event = el("button", "label quiet"), hint = el("button", "label quiet"), note = el("span", "label");
    name.maxLength = 8; name.placeholder = "Nome, max 8"; name.autocomplete = "off"; name.setAttribute("aria-label", "Nome della radio " + id);
    note.setAttribute("role", "alert"); save.type = "submit"; event.type = hint.type = "button";
    const form = el("form", "dmr-pair", name, save, event, hint, note), r = { root: el("div", "", el("div", "body", title, detail, form), go), title, detail, go, name, event, hint, note, dirty: false };
    name.oninput = () => { r.dirty = true; note.textContent = "non salvato"; };
    form.onsubmit = async e => {
      e.preventDefault(); save.disabled = true;
      const reply = await post({ action: "name", use, radio: id, name: name.value });
      save.disabled = false; note.textContent = reply.error || "Salvato.";
      if (!reply.error) { r.dirty = false; added.delete(id); name.blur(); }
    };
    event.onclick = async () => {
      event.disabled = true;
      const reply = await post({ action: "event", use, radio: id, inside: r.adding });
      event.disabled = false; note.textContent = reply.error || (r.adding ? "Aggiunta." : "Tolta.");
    };
    hint.onclick = () => { name.value = r.suggested; name.oninput(); form.requestSubmit(); };
    return r;
  }
  function show(s, d) {
    if (shown !== d.use) { shown = d.use; rows.clear(); added.clear(); }
    const board = d.use === "ham" ? "dmr-ham" : "dmr", heard = new Map(s.nodes.filter(n => n.board_id === board).map(n => [n.node_id, n])), members = s.event ? s.event.members : [];
    const ids = [...new Set([...heard.keys(), ...Object.keys(d.radios), ...added])].sort((a, b) => a - b), list = d.radioid;
    $("dmr-radioid").textContent = "Elenco dei radioamatori (RadioID.net): " + (list.time ? list.count.toLocaleString("it-IT") + " ID, scaricato " + T.age(s.now - list.time) + (list.failed ? "; l'ultimo aggiornamento non è riuscito" : "") : list.failed ? "non scaricato, riprovo" : "non ancora scaricato") + ". Si aggiorna da solo ogni settimana.";
    $("dmr-note").textContent = (d.use === "ham" ? "Rete radioamatoriale: gli ID che sono nell'elenco si abbinano da soli al loro nominativo." :
      "Rete civile: le radio non sono di nessun radioamatore. Solo se come nome scrivi un nominativo, per esempio N0CALL, la radio si abbina a quell'operatore.") + (s.event ? "" : " Per farle entrare in un evento aprilo nella pagina principale.");
    $("dmr-all").hidden = d.use !== "civil" || !s.event;
    for (const id of [...rows.keys()]) if (!ids.includes(id)) rows.delete(id);
    for (const id of ids) {
      if (!rows.has(id)) rows.set(id, row(id, d.use));
      const r = rows.get(id), n = heard.get(id), known = d.radios[id] || { name: "", call: "", radioid: "" }, alone = members.includes("DMR" + id), his = known.call && members.includes(known.call);
      r.title.textContent = id + " " + (known.name || known.call) + (alone ? " · nell'evento" : his ? " · nell'evento, vale per " + known.call : known.call ? " · radioamatore, non nell'evento" : "");
      r.detail.textContent = n ? [n.comment, "via radio " + T.age(s.now - n.last_seen), n.lat.toFixed(5) + ", " + n.lon.toFixed(5)].filter(Boolean).join(" · ") : "nessuna posizione ricevuta";
      r.detail.className = n && s.now - n.last_seen > 3600 ? "label late" : "label muted";
      r.go.replaceChildren(...(n ? onMap(n, "dmr") : []));
      r.adding = !alone; r.event.hidden = !s.event || his && !alone;
      r.event.textContent = alone ? "Togli dall'evento" : known.call ? "Aggiungi " + known.call + " all'evento" : "Aggiungi all'evento";
      r.suggested = known.radioid; r.hint.hidden = !known.radioid || known.call === known.radioid;
      r.hint.textContent = "Per RadioID è " + known.radioid + ": abbina";
      if (!r.dirty && document.activeElement !== r.name) r.name.value = known.name;
    }
    const wanted = ids.length ? ids.map(id => rows.get(id).root) : [el("div", "empty", "Nessuna radio ricevuta.")], box = $("dmr-radios");
    if (wanted.length !== box.children.length || wanted.some((x, i) => x !== box.children[i] && ids.length)) box.replaceChildren(...wanted);
  }
  $("dmr-add").onsubmit = e => {
    e.preventDefault();
    const id = $("dmr-id").value.trim();
    if (!/^\d{1,8}$/.test(id) || !Number(id)) { $("dmr-id").setCustomValidity("Solo cifre"); $("dmr-id").reportValidity(); return; }
    added.add(String(Number(id))); $("dmr-id").value = "";
    if (state) show(state, state.dmr);
  };
  $("dmr-id").oninput = () => $("dmr-id").setCustomValidity("");

  return { show(s) {
    const d = s.dmr, board = s.boards.find(b => T.dmrBoard(b.id)), ago = ts => T.age(s.now - ts);
    if (!edited && !busy) {
      for (const u of USES) { field(u, "frequency").value = d[u].frequency === null ? "" : d[u].frequency; field(u, "group").value = d[u].group; }
      $("dmr-use").value = d.on ? d.use : "";
    }
    const count = d.fixes + (d.fixes === 1 ? " posizione" : " posizioni") + " dall'avvio" + (d.discarded ? ", " + d.discarded + (d.discarded === 1 ? " scartata perché impossibile" : " scartate perché impossibili") : "");
    const [kind, text] = !d.installed ? ["warn", "dsd-fme non è installato: le istruzioni sono in docs/dmr.md."] : !d.on ? ["", "Ricezione spenta."] :
      !board || board.status !== "online" ? ["warn", board && board.error ? "Non riceve: " + board.error + "." : "Avvio la ricezione…"] :
      d.heard ? [s.now - d.heard < 60 ? "good" : "", "Segnale DMR " + ago(d.heard) + " · " + count + "."] : ["warn", "In ascolto, ancora nessun segnale DMR su questa frequenza."];
    $("dmr-state").className = "verdict " + kind; $("dmr-state").textContent = text;
    show(s, d);
  } };
})();
