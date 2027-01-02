// Pagina Motore: ascolto a richiesta dei METAR con la chiavetta SDR (airband.py). Intanto la ricezione DMR è ferma.
"use strict";
const LoRaMetar = (() => {
  const NAMES = { vdl2: "VDL Mode 2", acars: "ACARS" }, MINUTES = [5, 15, 30, 60];
  let busy = false, state = null, picked = null;
  try { picked = JSON.parse(localStorage.getItem("metarChannels")); } catch (e) { /* si riparte dalla scelta iniziale */ }
  const boxes = {};  // frequenza: casella, conteggio, sistema
  const chosen = () => Object.keys(boxes).filter(c => boxes[c].input.checked).sort();
  function turns() {
    const systems = new Set(chosen().map(c => boxes[c].system)), n = chosen().length;
    $("metar-turns").textContent = !n ? "Scegli almeno una frequenza." : systems.size === 2 ? "Frequenze di tutti e due i gruppi: la chiavetta li ascolta a turno, metà tempo per uno."
      : n === 1 ? "Ascolto continuo su questa frequenza." : "Ascolto continuo su " + n + " frequenze insieme, senza turni.";
  }
  function build(available) {
    if (!Array.isArray(picked) || !picked.length) picked = available.acars;
    $("metar-channels").replaceChildren(...Object.entries(available).map(([system, channels]) => {
      const group = document.createElement("fieldset"), title = document.createElement("legend");
      title.textContent = NAMES[system];
      group.append(title, ...channels.map(c => {
        const row = document.createElement("label"), input = document.createElement("input"), text = document.createElement("span"), count = document.createElement("span");
        row.className = "alarm-option"; input.type = "checkbox"; input.checked = picked.includes(c); text.textContent = c + " MHz"; count.className = "label";
        input.onchange = () => { localStorage.setItem("metarChannels", JSON.stringify(chosen())); turns(); };
        boxes[c] = { input, count, system };
        row.append(input, text, count);
        return row;
      }));
      return group;
    }));
    turns();
  }
  $("metar-minutes").replaceChildren(...MINUTES.map(m => new Option(m === 60 ? "1 ora" : m + " minuti", m)));
  $("metar-minutes").value = "15";
  async function post(data) {
    busy = true; $("metar-message").textContent = ""; $("metar-start").disabled = $("metar-stop").disabled = true;
    try {
      const r = await fetch("api/metar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }), reply = await r.json();
      if (!r.ok) $("metar-message").textContent = reply.error || "richiesta non riuscita";
    } catch (e) { $("metar-message").textContent = "Il programma non risponde."; }
    busy = false; $("metar-start").disabled = $("metar-stop").disabled = false;
  }
  $("metar-start").onclick = () => {
    const minutes = Number($("metar-minutes").value), channels = chosen();
    if (!channels.length) { $("metar-message").textContent = "Scegli almeno una frequenza."; return; }
    if (state.dmr.on && !confirm("Per " + (minutes === 60 ? "un'ora" : minutes + " minuti") + " la ricezione delle radio DMR si ferma: le loro posizioni non arrivano. Poi riparte da sola. Continuare?")) return;
    post({ action: "start", channels, minutes });
  };
  $("metar-stop").onclick = () => post({ action: "stop" });
  // Errori di pressione misurati con i METAR da Internet (correction.py).
  function corrections({ stations, time, failed }, now) {
    const T = LoRaText, known = stations.filter(x => x.error !== null), number = e => (e > 0 ? "+" : e < 0 ? "−" : "") + Math.abs(e).toFixed(1).replace(".", ",") + " hPa";
    const text = (known.length === 1 ? "1 stazione si può correggere" : known.length + " stazioni si possono correggere") + " su " + stations.length + " confrontate. " +
      (time ? "Ultimi METAR da Internet " + T.age(now - time) + (failed ? ", ora non raggiungibili." : ".") : "Nessun METAR da Internet ancora.");
    $("corrections-state").className = "verdict " + (known.length ? "good" : "");
    if ($("corrections-state").textContent !== text) $("corrections-state").textContent = text;
    $("corrections-list").hidden = !stations.length;
    const lines = [...stations].sort((a, b) => Math.abs(b.error || 0) - Math.abs(a.error || 0) || a.station.localeCompare(b.station))
      .map(x => x.station + ": " + (x.error !== null ? "segna " + number(x.error) + " rispetto agli aeroporti" : x.count < 6 ? x.count + " confronti su 6" : "errore troppo variabile, non si corregge") + " · ultimo confronto " + T.age(now - x.ts));
    if ($("corrections-list").open && $("corrections-rows").textContent !== lines.join(""))
      $("corrections-rows").replaceChildren(...lines.map(l => { const e = document.createElement("div"); e.className = "label"; e.textContent = l; return e; }));
  }
  $("corrections-list").ontoggle = () => state && corrections(state.corrections, state.now);
  return { show(s) {
    state = s;
    corrections(s.corrections, s.now);
    const a = s.airband, T = LoRaText, count = (n, one, more) => n + " " + (n === 1 ? one : more), missing = Object.keys(NAMES).filter(k => !a.installed[k]);
    if (!Object.keys(boxes).length) build(a.available);
    for (const [c, box] of Object.entries(boxes)) {
      const n = a.channels[c], text = n ? n[0] + " da aerei, " + n[1] + " da terra" + (n[2] ? ", " + n[2] + " bollettini" : "") : "";
      box.input.disabled = a.running;
      if (box.count.textContent !== text) box.count.textContent = text;
    }
    const heard = count(a.aircraft, "messaggio", "messaggi") + " da aerei, " + a.ground + " da terra" + (a.ground ? " (" + a.weather + " di meteo)" : "") + (a.asked ? ", " + count(a.asked, "ATIS chiesto", "ATIS chiesti") + " dagli aerei" : "") + ", " +
      ([["metar", "METAR"], ["atis", "ATIS"]].map(([k, name]) => [name, [...new Set(a.metars.filter(m => m[2] === k).map(m => m[0]))]]).filter(x => x[1].length).map(([name, who]) => name + " di " + who.join(", ")).join("; ") || "nessun METAR o ATIS");
    const left = Math.max(1, Math.ceil((a.until - s.now) / 60));
    const [kind, text] = a.running ? [a.metars.length ? "good" : "", "▶ In ascolto" + (a.system ? " di " + NAMES[a.system] : "") + ", ancora " + (left === 1 ? "1 minuto" : left + " minuti") + ": " + heard + "."]
      : a.busy ? ["warn", "La chiavetta sta ascoltando le navi: si può partire quando finisce."]
      : a.error ? ["bad", "Ascolto interrotto: " + a.error + "."]
      : a.ended ? [a.metars.length ? "good" : "warn", "Ultimo ascolto, " + T.age(s.now - a.ended) + ": " + heard + "." + (a.ground || a.metars.length ? "" : " I METAR li trasmettono le stazioni a terra: da qui non se ne è sentita nessuna.")]
      : missing.length === 2 ? ["warn", "I programmi di ascolto non sono installati: le istruzioni sono in docs/metar.md."] : ["", "Nessun ascolto fatto."];
    $("metar-state").className = "verdict " + kind;
    if ($("metar-state").textContent !== text) $("metar-state").textContent = text;
    $("metar-start").hidden = a.running; $("metar-stop").hidden = !a.running;
    $("metar-minutes").disabled = a.running; if (!busy) $("metar-start").disabled = a.busy;
  } };
})();
