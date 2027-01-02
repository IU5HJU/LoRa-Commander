// Testi usati sia dalla mappa sia dalla pagina Motore.
"use strict";
window.LoRaText = (function () {
  const num = (v, d = 0) => v.toLocaleString("it-IT", { maximumFractionDigits: d });
  const age = s => s < 60 ? "adesso" : s < 3600 ? Math.floor(s / 60) + " min fa" : s < 172800 ? Math.floor(s / 3600) + " h fa" : Math.floor(s / 86400) + " giorni fa";
  const isDmr = call => /^DMR\d+(G\d+)?$/.test(call), dmrBoard = id => id === "dmr" || id.startsWith("dmr-");
  const dmrNode = n => dmrBoard(n.board_id) || Boolean(n.bridge) && /^(?:[A-Z0-9]+-)?DMR\d/.test(n.node_id);  // sentita da qui, o detta dall'altra postazione
  // Chi fa parte dell'evento: un nominativo, oppure una radio DMR con il suo ID, il nome se c'è e, dalla seconda rete in poi, il gruppo.
  const member = (s, call) => {
    if (!isDmr(call)) return call;
    const [, id, net] = /^DMR(\d+)(?:G(\d+))?$/.exec(call), group = net && s.dmr.groups[net];
    return "DMR " + id + (s.dmr.names[call] ? " " + s.dmr.names[call] : "") + (net ? " · " + (group || "rete " + net) : "");
  };
  const has = v => v !== null && v !== undefined;
  // Vento: la freccia punta dove va, come sulle carte; il testo dice da dove viene. Le soglie forte e molto forte sono quelle
  // gialla e rossa di weather.py; 20 km/h separa la brezza (fino a forza 3 Beaufort) dal vento moderato.
  const WIND = [[62, "molto forte", "#c4001a", 5.5], [40, "forte", "#e87500", 5], [20, "moderato", "#1b3a9c", 4.5], [1, "debole", "#009fe3", 4], [0, "calma", "#009fe3", 3.5]];
  const windLevel = w => WIND.find(([from]) => w.wind >= from);
  const COMPASS = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ovest", "ovest", "nord-ovest"];
  const windText = w => !has(w.wind) ? "" : w.wind < 1 ? "vento calmo" : "vento " + windLevel(w)[1] + " " + num(w.wind) + " km/h" +
    (has(w.wind_dir) ? " da " + COMPASS[Math.round(w.wind_dir / 45) % 8] + " (" + num(w.wind_dir) + "°)" : ", direzione non indicata");
  function longText(w) {
    return [["temp", "", " °C", 1], ["humidity", "umidità ", "%", 0], ["rain", "pioggia ", " mm", 1], ["rain_day", "da mezzanotte ", " mm", 1],
      ["wind", "", "", 0], ["gust", "raffica ", " km/h", 0], ["pressure", "pressione ", " hPa", 1], ["pressure_local", "pressione in quota ", " hPa", 1]]
      .filter(([key]) => has(w[key])).map(([key, before, unit, digits]) => key === "wind" ? windText(w) : before + num(w[key], digits) + unit).join(" · ");
  }
  const stale = (w, now) => now - w.ts > (w.source === "metar" || w.source === "atis" ? 5400 : 3600);  // un METAR può uscire una volta all'ora
  const alertText = w => w.alert.level ? (w.alert.level === 2 ? "Situazione grave: " : "Attenzione: ") + w.alert.reasons.join(", ") : "";
  const origin = (w, now) => w.network + ": " + (w.source === "metar" || w.source === "atis" ? (w.source === "atis" ? "ATIS" : "METAR") + " dell'aeroporto, misura delle " + new Date(w.ts * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) : w.source === "text" ? "messaggio METEO" : "sensore della stazione") + " · " + age(now - w.ts) + (w.approx ? " · posizione dal locatore" : "");
  const quakeName = q => (q.drill ? "ESERCITAZIONE · " : "") + "M " + num(q.mag, 1);
  const sources = (q, now) => ["Da: " + q.origins.map(o => o.network + (o.station ? " " + o.station + ", ricevuto " + age(now - o.ts) : "")).join("; "),
    ...(q.text ? ["«" + q.text + "»"] : [])];
  function quakeLines(q, now) {
    const when = new Date(q.ts * 1000).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    return [quakeName(q) + (q.place ? " · " + q.place : ""),
      (q.time_known ? when + " · " + age(now - q.ts) : "orario non indicato, ricevuto " + age(now - q.ts)) + (has(q.depth) ? " · profondità " + num(q.depth) + " km" : ""),
      ...(q.lat === null ? ["posizione sconosciuta"] : q.approx ? ["posizione ricavata dal nome del luogo"] : []),
      ...sources(q, now)];
  }
  const VOLCANO = { green: ["verde", "#1a7f37"], yellow: ["giallo", "#f2c200"], orange: ["arancione", "#e87500"], red: ["rosso", "#c4001a"] };
  const KINDS = { aviation: "codice aviazione", civil: "allerta Protezione Civile", "": "allerta, tipo non indicato" };
  const volcanoName = v => (v.drill ? "ESERCITAZIONE · " : "") + v.volcano + " · " + VOLCANO[v.color][0];
  function volcanoLines(v, now) {
    const when = new Date(v.ts * 1000).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    return [volcanoName(v), KINDS[v.kind] + (v.kind === "aviation" ? " (VONA): non è l'allerta per la popolazione" : ""),
      v.time_known ? "avviso del " + when + " · " + age(now - v.ts) : "orario non indicato, ricevuto " + age(now - v.ts),
      ...(v.lat === null ? ["posizione sconosciuta"] : []), ...sources(v, now)];
  }
  // Strade: niente di ufficiale e nessun messaggio di fine, quindi l'età dell'ultimo avviso si legge sempre.
  const ROAD = [["riaperta", "#1a7f37"], ["rallentamenti o lavori", "#f2c200"], ["incidente o code", "#e87500"], ["chiusa", "#c4001a"]];
  const roadCode = r => (/^(?:[A-Z]{1,3}\s?\d+|FI-?\s?PI-?\s?LI|GRA)/i.exec(r.road) || [r.road.split(" ")[0]])[0].replace(/\s/g, "");
  function roadLines(r, now) {
    const clock = t => new Date(t * 1000).toLocaleString("it-IT", { hour: "2-digit", minute: "2-digit" });
    return [(r.drill ? "ESERCITAZIONE · " : "") + r.road, r.event + (r.stretch ? " " + r.stretch : "") + (r.direction ? ", direzione " + r.direction : ""),
      "ultimo avviso " + age(now - r.ts) + (has(r.since) ? " · dalle " + clock(r.since) : "") + (r.ts - r.first > 60 ? " · segnalato la prima volta " + age(now - r.first) : ""),
      r.lat === null ? "posizione sconosciuta" : "posizione indicativa, " + (r.near.includes(" e ") ? "a metà fra " + r.near : "a " + r.near) + ": non è il punto sulla strada", ...sources(r, now)];
  }
  // Copia su chiavetta: è un problema un errore, o copie ferme da più di due giorni; con un evento aperto bastano 3 ore, o che non ce ne sia nessuna.
  const backupLate = s => { const c = s.backup; return Boolean(c && (c.result === "error" || (c.result === "ok" && c.message) || (c.time ? s.now - c.time > (s.event ? 3 * 3600 : 2 * 86400) : s.event))); };
  // I bollettini arrivano ogni 15 minuti: dopo 40 non ci si conta più.
  const bridged = s => { const r = s.river_feed && s.river_feed.radio; return r && s.now - r.heard < 2400 ? r : null; };
  // L'altra postazione: "dal comando avanzato" oppure "dalla centrale operativa", secondo com'è configurato questo computer.
  let peer = null;
  const meet = s => { peer = s.bridge; };
  const from = () => peer ? peer.from : "dall'altra postazione", who = () => peer ? peer.who.toLowerCase() : "altra postazione";
  const lateText = s => !s.bridge || s.bridge.late === null ? "" : "⚠ L'orologio di " + s.bridge.name + " (" + who() + ") e quello di qui sono diversi di " + Math.round(Math.abs(s.bridge.late) / 60) + " minuti: finché non si corregge, i punti dell'altra postazione non si aggiornano qui.";
  const gigabytes = n => (n / 1e9).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " GB";
  const diskLow = s => Boolean(s.disk && s.disk.free < s.disk.total / 10);
  return { meet, from, who, lateText, isDmr, dmrBoard, dmrNode, member, ROAD, roadCode, roadLines, VOLCANO, volcanoName, quakeName, quakeLines, volcanoLines, backupLate, bridged, diskLow, gigabytes, num, age, has, WIND, windLevel, longText, alertText, origin, stale };
})();
