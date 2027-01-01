// Pagina Motore: ascolto a richiesta dei METAR con la chiavetta SDR (airband.py). Intanto la ricezione DMR è ferma.
"use strict";
const LoRaMetar = (() => {
  const NAMES = { vdl2: "VDL Mode 2", acars: "ACARS" }, MINUTES = [5, 15, 30, 60];
  let busy = false, state = null;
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
    const minutes = Number($("metar-minutes").value);
    if (state.dmr.on && !confirm("Per " + (minutes === 60 ? "un'ora" : minutes + " minuti") + " la ricezione delle radio DMR si ferma: le loro posizioni non arrivano. Poi riparte da sola. Continuare?")) return;
    post({ action: "start", system: $("metar-system").value, minutes });
  };
  $("metar-stop").onclick = () => post({ action: "stop" });
  return { show(s) {
    state = s;
    const a = s.airband, T = LoRaText, count = (n, one, more) => n + " " + (n === 1 ? one : more), missing = Object.keys(NAMES).filter(k => !a.installed[k]);
    const heard = count(a.aircraft, "messaggio", "messaggi") + " da aerei, " + a.ground + " da terra, " + (a.metars.length ? "METAR di " + [...new Set(a.metars.map(m => m[0]))].join(", ") : "nessun METAR");
    const left = Math.max(1, Math.ceil((a.until - s.now) / 60));
    const [kind, text] = a.running ? [a.metars.length ? "good" : "", "▶ In ascolto" + (a.system ? " di " + NAMES[a.system] : "") + ", ancora " + (left === 1 ? "1 minuto" : left + " minuti") + ": " + heard + "."]
      : a.error ? ["bad", "Ascolto interrotto: " + a.error + "."]
      : a.ended ? [a.metars.length ? "good" : "warn", "Ultimo ascolto, " + T.age(s.now - a.ended) + ": " + heard + "." + (a.ground || a.metars.length ? "" : " I METAR li trasmettono le stazioni a terra: da qui non se ne è sentita nessuna.")]
      : missing.length === 2 ? ["warn", "I programmi di ascolto non sono installati: le istruzioni sono in docs/metar.md."] : ["", "Nessun ascolto fatto."];
    $("metar-state").className = "verdict " + kind;
    if ($("metar-state").textContent !== text) $("metar-state").textContent = text;
    $("metar-start").hidden = a.running; $("metar-stop").hidden = !a.running;
    $("metar-system").disabled = $("metar-minutes").disabled = a.running;
  } };
})();
