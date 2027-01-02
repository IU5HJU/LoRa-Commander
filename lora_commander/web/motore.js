// Pagina Motore: schede, fonti, meteo ricevuto e stazioni ascoltate. Solo lettura, dai dati di api/state.
"use strict";
const $ = id => document.getElementById(id), T = LoRaText;
// I testi arrivano dalla radio: si usa solo textContent, mai innerHTML.
function el(tag, cls, ...children) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...children);
  return e;
}
const STATUS = { online: "Online", connecting: "In attesa", offline: "Offline" }, SHOWN = 100;
let state = null;
const drawn = {};

function put(id, rows) {  // si ridisegna solo ciò che è cambiato: non si perde il testo che si sta copiando
  const text = rows.map(r => r.outerHTML).join("");
  if (drawn[id] === text) return;
  drawn[id] = text; $(id).replaceChildren(...rows);
}
function onMap(x, layer = "") {
  if (x.lat === null) return [];
  const link = el("a", "go label", "In mappa");
  link.href = "./#mappa=" + x.lat.toFixed(5) + "," + x.lon.toFixed(5) + (x.internet && !x.bridge ? ",internet" : "") + (layer && "," + layer);
  return [link];
}
function pick(list, words, text) {
  const found = list.filter(x => ($("origin").value === "all" || !x.internet || x.bridge) && words.every(w => text(x).toLowerCase().includes(w)));
  return [found.slice(0, SHOWN), found.length];
}
const counted = (n, what) => n + " " + what + (n > SHOWN ? ": qui le prime " + SHOWN + ", per le altre usa la ricerca" : "") + ".";

function show() {
  const s = state, ago = ts => T.age(s.now - ts), words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const names = Object.fromEntries(s.boards.map(b => [b.id, b.name]));
  put("boards", s.boards.map(b => el("div", "card",
    el("div", "head", el("div", "title", b.name), el("span", "chip label " + b.status, STATUS[b.status])),
    el("div", "label muted", [b.firmware, b.info].filter(Boolean).join(" · ") + " · " + (b.error || (b.last_contact ? "ultimo dato " + ago(b.last_contact) : "nessun dato ricevuto"))))));

  T.meet(s); LoRaBulletins.show(s);
  LoRaDmr.show(s); LoRaMetar.show(s); LoRaShips.show(s);
  const copy = s.backup, row = (title, text, late) => el("div", "", el("div", "body", el("div", "title", title), el("div", "label " + (late ? "late" : "muted"), text)));
  const feed = f => !f ? "non richiesta" : f.failed ? "non raggiungibile" + (f.time ? ", dati di " + ago(f.time) : "") : f.time ? "dati di " + ago(f.time) : "scarico…";
  put("sources", [
    ...(copy ? [row("Chiavetta USB", (copy.time ? "ultima copia dell'archivio " + ago(copy.time) : "ancora nessuna copia dell'archivio") + (copy.message ? " · " + copy.message : ""), T.backupLate(s))] : []),
    ...(s.disk ? [row("Spazio sulla SD", "liberi " + T.gigabytes(s.disk.free) + " su " + T.gigabytes(s.disk.total) + (s.disk.days ? " · " + (s.disk.days === 1 ? "1 giornata archiviata" : s.disk.days + " giornate archiviate") : "")
      + (s.disk.error ? " · archivio delle posizioni: " + s.disk.error : ""), T.diskLow(s) || s.disk.error)] : []),
    row("Internet", s.net.ok === null ? "controllo…" : s.net.ok ? "c'è" + (s.net.back ? ", tornata " + ago(s.net.back) : "") : (s.net.kind === "aprs" ? "APRS da Internet fermo" : "manca") + ", dal " + new Date(s.net.lost * 1000).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }), s.net.ok === false),
    row("Orologio del Raspberry", s.clock.ok ? "sincronizzato" : "non sincronizzato: gli orari possono essere sbagliati", !s.clock.ok),
    row("Terremoti, INGV", feed(s.quake_feed), s.quake_feed && s.quake_feed.failed),
    row("Vulcani, INGV", feed(s.volcano_feed), s.volcano_feed && s.volcano_feed.failed),
    row("METAR, NOAA", feed(s.corrections), s.corrections.failed),
    row("Fiumi, Centro Funzionale Toscana", feed(s.river_feed), s.river_feed && s.river_feed.failed)]);

  const [readings, many] = pick(s.weather.slice().sort((a, b) => b.ts - a.ts), words, w => w.station + " " + (w.place || ""));
  $("weather-note").textContent = "Ultima misura di ogni stazione, dalla più recente. " + counted(many, many === 1 ? "stazione" : "stazioni");
  put("weather", readings.length ? readings.map(w => {
    const old = T.stale(w, s.now);
    return el("div", "", el("div", "body",
      el("div", "title", w.station + (w.place ? " · " + w.place : "")),
      ...(w.alert.level ? [el("div", "alert" + w.alert.level, T.alertText(w))] : []),
      el("div", "", T.longText(w)),
      el("div", old ? "label late" : "label muted", T.origin(w, s.now) + (old ? ", dato vecchio" : "") + (w.lat === null ? " · posizione sconosciuta, non è in mappa" : ""))), ...onMap(w));
  }) : [el("div", "empty", "Nessun dato meteo.")]);

  // Terremoti e vulcani portano "radio", non "internet": quelli dell'INGV sono da Internet.
  const net = list => list.map(x => ({ ...x, internet: !x.radio && !x.bridge }));
  const natural = (id, list, lines, note, one, more, none, mark = () => []) => {
    const [found, n] = pick(net(list), words, x => lines(x, s.now).join(" "));
    $(id + "-note").textContent = note + " " + counted(n, n === 1 ? one : more);
    put(id, found.length ? found.map(x => { const [title, ...rest] = lines(x, s.now); return el("div", "", ...mark(x), el("div", "body", el("div", "title", title), ...rest.map(t => el("div", "label muted", t))), ...(id !== "roads" || x.current ? onMap(x, id) : [])); }) : [el("div", "empty", none)]);
  };
  natural("quakes", s.quakes, T.quakeLines, "Ultimi 3 giorni; quelli dell'INGV: Italia e dintorni, da M 2.", "terremoto", "terremoti", "Nessun terremoto.");
  natural("volcanoes", s.volcanoes, T.volcanoLines, "Ultimo avviso per ogni vulcano.", "avviso", "avvisi", "Nessun avviso.");

  const colored = r => { const e = el("span", "chip label road", r.level || !r.drill ? T.ROAD[r.level][0] : ""); e.style.borderLeftColor = r.drill ? "#6b7280" : T.ROAD[r.level][1]; return [e]; };
  natural("roads", s.roads, T.roadLines, "Ultime 24 ore, da messaggi via radio: non è una fonte ufficiale e la fine di un problema di solito non viene comunicata. In mappa restano 3 ore dopo l'ultimo avviso.", "avviso", "avvisi", "Nessun avviso sulle strade.", colored);

  const [nodes, all] = pick(s.nodes.filter(n => !T.dmrBoard(n.board_id)).sort((a, b) => (a.internet ? 1 : 0) - (b.internet ? 1 : 0) || b.last_seen - a.last_seen), words, n => (n.name || "") + " " + n.node_id + " " + (n.comment || ""));
  $("nodes-note").textContent = counted(all, all === 1 ? "stazione" : "stazioni");
  put("nodes", nodes.length ? nodes.map(n => {
    const from = (names[n.board_id] || n.board_id) + (n.network ? " · " + n.network : "");
    const details = [...(n.own ? ["questa scheda"] : []), ...(n.rssi === null ? [] : ["RSSI " + n.rssi + " dBm", "SNR " + n.snr + " dB"]),
      ...(n.battery === null ? [] : ["batteria " + n.battery + "%"]), ...(n.lat === null ? [] : [n.lat.toFixed(4) + ", " + n.lon.toFixed(4)])];
    return el("div", "", el("div", "body", el("div", "title", n.name || n.node_id),
      el("div", "muted", from + (n.internet && !n.bridge && !from.includes("Internet") ? " (Internet)" : "") + " · " + ago(n.last_seen)),
      el("div", "label muted", details.join(" · ")), el("div", "muted", n.comment || "")), ...onMap(n));
  }) : [el("div", "empty", "Nessuna stazione.")]);
}

$("search").oninput = $("origin").onchange = () => { if (state) show(); };
async function loop() {
  try {
    const r = await fetch("api/state?internet=1");
    if (!r.ok) throw new Error();
    state = await r.json(); LoRaBar.show(state); show();
    $("alert").textContent = "";
  } catch (e) { LoRaBar.lost(); $("alert").textContent = "Il programma non risponde."; }
  setTimeout(loop, 5000);
}
addEventListener("DOMContentLoaded", loop);  // dopo dmr.js
