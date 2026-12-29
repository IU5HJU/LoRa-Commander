// Pagina Motore: radio DMR ricevute con la chiavetta SDR. Frequenza, nome del gruppo e nomi delle radio si scrivono a mano.
"use strict";
const LoRaDmr = (() => {
  const fields = ["dmr-frequency", "dmr-group", "dmr-on"];
  let edited = false, busy = false;  // mentre si scrive, i dati che arrivano non toccano i campi
  for (const id of fields) $(id).addEventListener("input", () => { edited = true; });

  async function post(data) {  // null se è andata bene, altrimenti la frase da mostrare
    try {
      const r = await fetch("api/dmr", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      return r.ok ? null : (await r.json()).error;
    } catch (e) { return "Il programma non risponde."; }
  }
  $("dmr-form").onsubmit = async e => {
    e.preventDefault();
    if (busy) return;
    busy = true; $("dmr-save").disabled = true; $("dmr-message").textContent = "Salvo…";
    const error = await post({ on: $("dmr-on").checked, frequency: $("dmr-frequency").value, group: $("dmr-group").value });
    if (!error) edited = false;
    $("dmr-message").textContent = error || "Salvato.";
    busy = false; $("dmr-save").disabled = false;
  };

  // Una riga per radio, che resta la stessa: mentre si scrive un nome i dati nuovi non lo cancellano.
  const rows = new Map(), added = new Set();
  function row(id) {
    const title = el("div", "title"), detail = el("div", "label muted"), go = el("div", "dmr-go"), name = el("input"), call = el("select"), save = el("button", "label", "Salva"), note = el("span", "label");
    name.maxLength = 8; name.placeholder = "Nome, max 8"; name.autocomplete = "off"; name.setAttribute("aria-label", "Nome della radio " + id);
    call.setAttribute("aria-label", "Radio nell'evento " + id); note.setAttribute("role", "alert"); save.type = "submit";
    const form = el("form", "dmr-pair", name, call, save, note), r = { root: el("div", "", el("div", "body", title, detail, form), go), title, detail, go, name, call, note, dirty: false };
    name.oninput = call.onchange = () => { r.dirty = true; note.textContent = "non salvato"; };
    form.onsubmit = async e => {
      e.preventDefault(); save.disabled = true;
      const error = await post({ radio: id, name: name.value, call: call.value });
      save.disabled = false; note.textContent = error || "Salvato.";
      if (!error) { r.dirty = false; added.delete(id); }
    };
    return r;
  }
  function show(s, d) {
    const heard = new Map(s.nodes.filter(n => n.board_id === "dmr").map(n => [n.node_id, n])), members = s.event ? s.event.members : [];
    const ids = [...new Set([...heard.keys(), ...Object.keys(d.radios), ...added])].sort((a, b) => a - b);
    $("dmr-note").textContent = "Radio ricevute, in ordine di ID. L'ID si vede sempre; il nome è facoltativo. " + (s.event ? "Nell'evento «" + s.event.name + "» una radio può stare con il suo ID, oppure valere come apparato di un operatore." : "Per farle entrare in un evento aprilo nella pagina principale.");
    for (const id of [...rows.keys()]) if (!ids.includes(id)) rows.delete(id);
    for (const id of ids) {
      if (!rows.has(id)) rows.set(id, row(id));
      const r = rows.get(id), n = heard.get(id), known = d.radios[id] || { name: "", call: "" };
      r.title.textContent = [id, known.name].filter(Boolean).join(" ") + (members.includes("DMR" + id) ? " · nell'evento" : known.call ? " · " + known.call : "");
      r.detail.textContent = n ? [n.comment, "via radio " + T.age(s.now - n.last_seen), n.lat.toFixed(5) + ", " + n.lon.toFixed(5)].filter(Boolean).join(" · ") : "nessuna posizione ricevuta";
      r.detail.className = n && s.now - n.last_seen > 3600 ? "label late" : "label muted";
      r.go.replaceChildren(...(n ? onMap(n, "dmr") : []));
      if (r.dirty || r.root.contains(document.activeElement)) continue;
      const inside = members.includes("DMR" + id), calls = [...new Set([...members.filter(c => !T.isDmr(c)), ...(known.call ? [known.call] : [])])];
      r.call.replaceChildren(new Option("Non nell'evento", ""), ...(s.event ? [new Option("Nell'evento con il suo ID", "DMR")] : []), ...calls.map(c => new Option("È di " + c + (members.includes(c) ? "" : " (non nell'evento)"), c)));
      r.name.value = known.name; r.call.value = inside ? "DMR" : known.call;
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
    const d = s.dmr, board = s.boards.find(b => b.id === "dmr"), ago = ts => T.age(s.now - ts);
    if (!edited && !busy) {
      $("dmr-frequency").value = d.frequency === null ? "" : d.frequency; $("dmr-group").value = d.group; $("dmr-on").checked = d.on;
    }
    const count = d.fixes + (d.fixes === 1 ? " posizione" : " posizioni") + " dall'avvio" + (d.discarded ? ", " + d.discarded + (d.discarded === 1 ? " scartata perché impossibile" : " scartate perché impossibili") : "");
    const [kind, text] = !d.installed ? ["warn", "dsd-fme non è installato: le istruzioni sono in docs/dmr.md."] : !d.on ? ["", "Ricezione spenta."] :
      !board || board.status !== "online" ? ["warn", board && board.error ? "Non riceve: " + board.error + "." : "Avvio la ricezione…"] :
      d.heard ? [s.now - d.heard < 60 ? "good" : "", "Segnale DMR " + ago(d.heard) + " · " + count + "."] : ["warn", "In ascolto, ancora nessun segnale DMR su questa frequenza."];
    $("dmr-state").className = "verdict " + kind; $("dmr-state").textContent = text;
    show(s, d);
  } };
})();
