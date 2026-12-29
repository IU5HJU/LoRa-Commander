// Pagina Motore: radio DMR ricevute con la chiavetta SDR. Frequenza, nome del gruppo e nomi delle radio si scrivono a mano.
"use strict";
const LoRaDmr = (() => {
  const fields = ["dmr-frequency", "dmr-group", "dmr-names", "dmr-on"];
  let edited = false, busy = false;  // mentre si scrive, i dati che arrivano non toccano i campi
  for (const id of fields) $(id).addEventListener("input", () => { edited = true; });

  function names() {
    const found = {};
    for (const line of $("dmr-names").value.split("\n").map(l => l.trim()).filter(Boolean)) {
      const at = line.indexOf("=");
      if (at < 1) throw new Error("riga non valida: «" + line.slice(0, 40) + "». Si scrive ID = nome, uno per riga");
      found[line.slice(0, at).trim()] = line.slice(at + 1).trim();
    }
    return found;
  }
  $("dmr-form").onsubmit = async e => {
    e.preventDefault();
    if (busy) return;
    busy = true; $("dmr-save").disabled = true; $("dmr-message").textContent = "Salvo…";
    try {
      const r = await fetch("api/dmr", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ on: $("dmr-on").checked, frequency: $("dmr-frequency").value, group: $("dmr-group").value, names: names() }) });
      const reply = await r.json();
      if (r.ok) edited = false;
      $("dmr-message").textContent = r.ok ? "Salvato." : reply.error;
    } catch (err) { $("dmr-message").textContent = err instanceof TypeError ? "Il programma non risponde." : err.message; }
    busy = false; $("dmr-save").disabled = false;
  };

  return { show(s) {
    const d = s.dmr, board = s.boards.find(b => b.id === "dmr"), ago = ts => T.age(s.now - ts);
    if (!edited && !busy) {
      $("dmr-frequency").value = d.frequency === null ? "" : d.frequency; $("dmr-group").value = d.group; $("dmr-on").checked = d.on;
      $("dmr-names").value = Object.entries(d.names).map(([id, name]) => id + " = " + name).join("\n");
    }
    const count = d.fixes + (d.fixes === 1 ? " posizione" : " posizioni") + " dall'avvio" + (d.discarded ? ", " + d.discarded + (d.discarded === 1 ? " scartata perché impossibile" : " scartate perché impossibili") : "");
    const [kind, text] = !d.installed ? ["warn", "dsd-fme non è installato: le istruzioni sono in docs/dmr.md."] : !d.on ? ["", "Ricezione spenta."] :
      !board || board.status !== "online" ? ["warn", board && board.error ? "Non riceve: " + board.error + "." : "Avvio la ricezione…"] :
      d.heard ? [s.now - d.heard < 60 ? "good" : "", "Segnale DMR " + ago(d.heard) + " · " + count + "."] : ["warn", "In ascolto, ancora nessun segnale DMR su questa frequenza."];
    $("dmr-state").className = "verdict " + kind; $("dmr-state").textContent = text;
    const radios = s.nodes.filter(n => n.board_id === "dmr").sort((a, b) => b.last_seen - a.last_seen);
    put("dmr-radios", radios.length ? radios.map(n => el("div", "", el("div", "body", el("div", "title", n.name || n.node_id),
      el("div", s.now - n.last_seen > 3600 ? "label late" : "label muted", ["ID " + n.node_id, n.comment, "via radio " + ago(n.last_seen), n.lat.toFixed(5) + ", " + n.lon.toFixed(5)].filter(Boolean).join(" · "))),
      ...onMap(n, "dmr"))) : [el("div", "empty", "Nessuna radio ricevuta.")]);
  } };
})();
