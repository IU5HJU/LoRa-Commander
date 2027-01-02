// Pagina Motore: ascolto a richiesta delle navi (AIS) con la chiavetta SDR (airband.py, ships.py). Intanto la ricezione DMR è ferma.
"use strict";
const LoRaShips = (() => {
  const T = LoRaText;
  let state = null, drawn = "";
  $("ships-minutes").replaceChildren(...[5, 15, 30, 60].map(m => new Option(m === 60 ? "1 ora" : m + " minuti", m)));
  $("ships-minutes").value = "15";
  async function post(data) {
    $("ships-message").textContent = ""; $("ships-start").disabled = $("ships-stop").disabled = true;
    try {
      const r = await fetch("api/ships", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }), reply = await r.json();
      if (!r.ok) $("ships-message").textContent = reply.error || "richiesta non riuscita";
    } catch (e) { $("ships-message").textContent = "Il programma non risponde."; }
    $("ships-start").disabled = $("ships-stop").disabled = false;
  }
  $("ships-start").onclick = () => {
    const minutes = Number($("ships-minutes").value);
    if (state.dmr.on && !confirm("Per " + (minutes === 60 ? "un'ora" : minutes + " minuti") + " la ricezione delle radio DMR si ferma: le loro posizioni non arrivano. Poi riparte da sola. Continuare?")) return;
    post({ action: "start", minutes });
  };
  $("ships-stop").onclick = () => post({ action: "stop" });
  const title = s => (s.sos ? "⚠ SOCCORSO · " : s.drill ? "PROVA · " : "") + (s.name || (s.sos || s.drill ? s.kind : "Nave " + s.mmsi));
  const speed = s => s.speed === null ? "velocità non detta" : s.speed < 1 ? "ferma" : T.num(s.speed) + " km/h";
  return { show(s) {
    state = s;
    const a = s.ais, heard = a.aircraft + " messaggi da navi, " + a.ground + " da stazioni costiere, fari e boe";
    const left = Math.max(1, Math.ceil((a.until - s.now) / 60));
    const [kind, text] = a.running ? [a.aircraft ? "good" : "", "▶ In ascolto, ancora " + (left === 1 ? "1 minuto" : left + " minuti") + ": " + heard + "."]
      : a.busy ? ["warn", "La chiavetta sta ascoltando i METAR: si può partire quando finisce."]
      : !a.installed ? ["warn", "AIS-catcher non è installato: le istruzioni sono in docs/ais.md."]
      : a.error ? ["bad", "Ascolto interrotto: " + a.error + "."]
      : a.ended ? [a.aircraft ? "good" : "warn", "Ultimo ascolto, " + T.age(s.now - a.ended) + ": " + heard + "."] : ["", "Nessun ascolto da quando il programma è partito."];
    $("ships-state").className = "verdict " + kind;
    if ($("ships-state").textContent !== text) $("ships-state").textContent = text;
    $("ships-start").hidden = a.running; $("ships-stop").hidden = !a.running;
    $("ships-start").disabled = a.busy || !a.installed; $("ships-minutes").disabled = a.running;
    const list = s.ships.slice().sort((x, y) => y.sos - x.sos || (y.speed || 0) - (x.speed || 0) || (x.km || 0) - (y.km || 0));
    const moving = list.filter(x => x.speed >= 1).length;
    $("ships-note").textContent = !list.length ? "Nessuna nave sentita nelle ultime 24 ore." : (list.length === 1 ? "1 nave" : list.length + " navi") + " nelle ultime 24 ore, " + moving + " in moto. Prima quelle in moto, poi le più vicine.";
    const rows = list.map(x => [x, title(x), [x.kind, x.status, speed(x), x.km === null ? "" : "a " + T.num(x.km) + " km da qui"].filter(Boolean).join(" · "), "posizione di " + T.age(s.now - x.ts) + (s.now - x.ts > 1800 ? ", dato vecchio" : "")]);
    const key = JSON.stringify(rows.map(r => r.slice(1)));
    if (key === drawn) return;
    drawn = key; $("ships-list").hidden = !list.length;
    put("ships-list", rows.map(([x, name, about, when]) => el("div", "", el("div", "body", el("div", "title", name), el("div", "", about), el("div", "label " + (s.now - x.ts > 1800 ? "late" : "muted"), when)), ...onMap(x, "ships"))));
  } };
})();
