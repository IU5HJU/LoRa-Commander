// Mappa della pagina principale. Logica ripresa dalla mappa di VoLoRa Chat (VoLoRa-v3):
// sfondo predefinito la MAPPA DI ZONA senza Internet; fuori zona o senza pacchetto le tessere OpenStreetMap,
// se c'è rete; altrimenti i QUADRATI (locatori Maidenhead). «Internet» e «Quadrati» si possono anche scegliere a mano.
"use strict";
(function () {
  const canvas = document.getElementById("map"), g = canvas.getContext("2d");
  const noteBox = document.getElementById("map-note"), credit = document.getElementById("map-credit");
  const COLORS = ["#00639b", "#b3261e", "#2e7d32", "#7b4fa8", "#a15c00", "#006a6a"];
  let pack = null, ready = false, mode = localStorage.getItem("mapMode") || "auto";
  let view = { lat: 42.5, lon: 12.5, zoom: 5 }, moved = false;
  const GRAVITY = ["", "ok", "wait", "unknown", "warn", "alarm"];
  let pinned = 0, restricted = false, silentAfter = 0;
  let offline = false, tried = Date.now();
  let points = [], colors = {}, ok = 0, failed = 0, queued = false;
  const cache = new Map();

  // Meteo. Le etichette vengono dalla radio e si vedono su ogni sfondo; gli strati vengono da Internet
  // (radar e stazioni della Protezione Civile, https://dpc-radar.readthedocs.io) e solo sullo sfondo Internet.
  const LAYER_CHECK = 120000, LAYER_OLD = { sri: 1800, srt1: 3600, srt24: 7200, temperature: 10800 };
  const RAIN = [["#7ff", "0"], ["#4bff4b", "10"], ["#ffff4b", "20"], ["#ff7d19", "40"], ["#ff1919", "60"], ["#ff19ff", "100 mm"]];
  const LAYERS = {
    sri: { name: "Pioggia ora", legend: [["#ccc", "area radar"], ["#64ffff", "debole"], ["#4bff4b", "moderata"], ["#ff8232", "intensa"], ["#ff4b4b", "forte"], ["#d24bff", "molto forte"]] },
    srt1: { name: "Pioggia in 1 ora", legend: RAIN },
    srt24: { name: "Pioggia in 24 ore", legend: RAIN },
    temperature: { name: "Temperatura", legend: [["#4b4bcd", "-20"], ["#4b91ff", "-5"], ["#00c8ff", "0"], ["#4bff4b", "5"], ["#7de664", "10"], ["#d7ff91", "15"], ["#d7c84b", "20"], ["#d7964b", "30"], ["#d24b4b", "40 °C"]] },
  };
  const legendBox = document.getElementById("map-legend"), infoBox = document.getElementById("map-info"), tip = document.getElementById("map-tip");
  const weatherButton = document.getElementById("weather"), layerSelect = document.getElementById("layer");
  let weather = [], weatherOn = localStorage.getItem("mapWeather") !== "no", selected = null, now = Date.now() / 1000;
  let layer = localStorage.getItem("mapLayer"), layerTime = 0, layerChecked = 0, layerError = false;
  if (!LAYERS[layer] && layer !== "") layer = "sri";

  const { num, age, has, WIND, windLevel, longText, alertText } = LoRaText, origin = w => LoRaText.origin(w, now), stale = w => LoRaText.stale(w, now);
  const { VOLCANO, volcanoName, quakeName } = LoRaText, quakeLines = q => LoRaText.quakeLines(q, now), volcanoLines = v => LoRaText.volcanoLines(v, now);
  function shortText(w) {
    const parts = [], over = w.alert.fields;
    if (w.board_id === "net:metar") {  // aeroporto, da Internet: da lontano solo la temperatura, il resto si legge toccandolo
      const values = [["temp", "°"], ["humidity", "%"], ["wind", " km/h"], ["pressure", " hPa"]].filter(([k]) => has(w[k])).slice(0, view.zoom < 9 ? 1 : 4).map(([k, unit]) => num(w[k]) + unit);
      return "✈ " + [...(view.zoom < 8 ? [] : [w.place]), ...values].join(" · ") + (stale(w) ? " · " + age(now - w.ts) : "");
    }
    if (has(w.temp)) parts.push(num(w.temp) + "°");
    if (has(w.rain)) parts.push(num(w.rain, 1) + " mm");
    if (has(w.wind)) parts.push(num(w.wind) + " km/h");
    if (over.includes("rain_day")) parts.push(num(w.rain_day, 1) + " mm oggi");
    if (over.includes("gust")) parts.push("raffica " + num(w.gust) + " km/h");
    if (!has(w.rain) && !has(w.wind) && has(w.humidity)) parts.push(num(w.humidity) + "%");
    if (!parts.length) parts.push(num(has(w.pressure) ? w.pressure : w.pressure_local) + " hPa");
    return (w.alert.level ? "⚠ " : "") + parts.join(" · ") + (stale(w) ? " · " + age(now - w.ts) : "");
  }
  const windButton = document.getElementById("wind"), windLegend = document.getElementById("wind-legend");
  let windOn = localStorage.getItem("mapWind") !== "no";
  function drawWind(w, x, y) {
    const old = stale(w), [, , color, thick] = windLevel(w), paint = old ? "#6b7280" : color;
    w.windAt = [x, y];
    const path = () => {
      g.beginPath();
      if (w.wind < 1 || !has(w.wind_dir)) { g.arc(0, 0, 13, 0, 7); return; }  // calma o direzione sconosciuta: un cerchio
      g.moveTo(0, 24); g.lineTo(0, -22); g.moveTo(-9, -12); g.lineTo(0, -24); g.lineTo(9, -12);
    };
    g.save(); g.translate(x, y); g.rotate(((w.wind_dir || 0) + 180) * Math.PI / 180);
    g.lineCap = g.lineJoin = "round";
    path(); g.lineWidth = thick + 4; g.strokeStyle = "#fff"; g.stroke();
    path(); g.lineWidth = thick; g.strokeStyle = paint; g.stroke();
    g.restore();
    const gust = has(w.gust) && w.gust >= 60;  // con il meteo acceso i numeri sono già nell'etichetta
    if (weatherOn || (view.zoom < 7 && w.wind < 40 && !gust)) return;
    const text = num(w.wind) + (gust ? " raff. " + num(w.gust) : "") + " km/h" + (old ? " · " + age(now - w.ts) : "");
    g.font = "700 11px system-ui, sans-serif"; g.textAlign = "center"; g.lineWidth = 4; g.lineJoin = "round"; g.strokeStyle = "#fff";
    g.strokeText(text, x, y + 39); g.fillStyle = paint; g.fillText(text, x, y + 39);
  }
  // Terremoti. Via radio si vedono su ogni sfondo; quelli dell'INGV, presi da Internet, solo sullo sfondo Internet.
  const quakeButton = document.getElementById("quakes");
  let quakes = [], quakesOn = localStorage.getItem("mapQuakes") !== "no", chosenQuake = null;
  const quakeKey = q => q.radio && q.id !== null ? "r" + q.id : q.ts + "/" + q.mag + "/" + q.lat;
  // Da Internet, su ogni mappa, solo gli operatori dell'evento.
  // Conta il pulsante scelto, non lo sfondo: fuori dalla zona caricata anche "Zona" usa uno sfondo da Internet, ma i dati restano quelli via radio.
  const here = item => !item.off && (!item.internet || item.bridge || mode === "osm");  // Zona e Quadrati: solo ciò che arriva via radio, bollettini compresi. off: fonte spenta (sources.js)
  const quakesHere = () => quakes.filter(q => q.radio || q.bridge || mode === "osm");
  const quakeColor = q => q.drill ? "#6b7280" : now - q.ts < 3600 ? "#c4001a" : now - q.ts < 86400 ? "#d95f00" : "#8a6d00";
  function drawQuake(q, x, y) {
    const r = 6 + 4 * q.mag, color = quakeColor(q);
    q.at = [x, y, Math.max(r, 12)];
    g.beginPath(); g.arc(x, y, r, 0, 7);
    g.globalAlpha = .25; g.fillStyle = color; g.fill(); g.globalAlpha = 1;
    g.lineWidth = 2.5; g.strokeStyle = color; if (q.approx) g.setLineDash([5, 4]); g.stroke(); g.setLineDash([]);
    g.beginPath(); g.moveTo(x - 4, y - 4); g.lineTo(x + 4, y + 4); g.moveTo(x + 4, y - 4); g.lineTo(x - 4, y + 4); g.stroke();
    if (q.mag < 3 && view.zoom < 7 && !q.drill) return;
    g.font = "700 12px system-ui, sans-serif"; g.textAlign = "center";
    const text = quakeName(q);
    g.lineWidth = 4; g.strokeStyle = "#fff"; g.lineJoin = "round"; g.strokeText(text, x, y - r - 5); g.fillStyle = color; g.fillText(text, x, y - r - 5);
  }

  // Punti dell'evento messi a mano: si vedono su ogni sfondo, non vengono né dalla radio né da Internet.
  const POINTS = { base: { name: "Sala radio", color: "#4a2c91", sign: "R" }, coc: { name: "Centro operativo (COC)", color: "#4a2c91", sign: "C" },
    area: { name: "Area di attesa", color: "#1a7f37", sign: "A" }, closed: { name: "Strada o ponte chiuso", color: "#c4001a", sign: "✕" },
    flood: { name: "Allagamento", color: "#0b62c4", sign: "≈" }, bank: { name: "Argine da sorvegliare", color: "#a34d00", sign: "!" },
    danger: { name: "Pericolo", color: "#c4001a", sign: "!" }, other: { name: "Altro", color: "#474e57", sign: "•" } };
  const pointsButton = document.getElementById("points-on"), pickBox = document.getElementById("map-pick");
  let marks = [], marksOn = localStorage.getItem("mapPoints") !== "no", chosenMark = null, picking = null;
  function drawMark(m, x, y) {
    const kind = POINTS[m.kind];
    m.at = [x, y, 16];
    g.fillStyle = "#fff"; g.fillRect(x - 13, y - 13, 26, 26); g.fillStyle = kind.color; g.fillRect(x - 11, y - 11, 22, 22);
    g.fillStyle = "#fff"; g.font = "700 16px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(kind.sign, x, y + 1); g.textBaseline = "alphabetic";
    if (view.zoom < 9 && m.id !== chosenMark) return;
    g.font = "700 12px system-ui, sans-serif"; g.lineWidth = 4; g.lineJoin = "round"; g.strokeStyle = "#fff";
    g.strokeText(m.name, x, y + 27); g.fillStyle = kind.color; g.fillText(m.name, x, y + 27);
  }
  const markLines = m => [m.name, POINTS[m.kind].name, m.note, (m.bridge ? "Messo a mano " + LoRaText.from() + " " + m.bridge + ": si cambia là, " : "Messo a mano ") + age(now - m.created) + (m.changed ? ", modificato " + age(now - m.changed) : "") + (m.by && !m.bridge ? " " + LoRaText.from() + " " + m.by : "")].filter(Boolean);
  function pick(text, done) {
    picking = done || null; pickBox.hidden = !picking; canvas.style.cursor = picking ? "crosshair" : "";
    if (!picking) return;
    const cancel = document.createElement("button");
    cancel.type = "button"; cancel.className = "label"; cancel.textContent = "Annulla"; cancel.onclick = () => pick(null);
    pickBox.replaceChildren(text, cancel);
  }

  // Navi sentite via radio con l'AIS (ships.py). Ferme: un rombo; in moto: una sagoma che punta dove vanno.
  const SHIP = { cargo: ["merci", "#1a7f37"], tanker: ["cisterna", "#a34d00"], passenger: ["passeggeri", "#0b62c4"], leisure: ["diporto", "#7b4fa8"], fishing: ["pesca", "#00796b"],
    rescue: ["soccorso e polizia", "#b3005e"], service: ["servizio e militari", "#4a2c91"], other: ["tipo non detto", "#474e57"] };
  const SHIP_STALE = 1800, shipButton = document.getElementById("ships"), shipLegend = document.getElementById("ship-legend");
  let ships = [], shipsOn = localStorage.getItem("mapShips") !== "no", chosenShip = null;
  const shipOld = s => now - s.ts > SHIP_STALE, shipName = s => s.name || (s.kind && (s.sos || s.drill) ? s.kind : "Nave " + s.mmsi), moving = s => has(s.speed) && s.speed >= 1;
  function drawShip(s, x, y, boxes) {
    const color = s.sos ? "#c4001a" : shipOld(s) ? "#8a9097" : SHIP[s.group][1], big = s.sos ? 1.6 : view.zoom < 8 ? .7 : 1, angle = has(s.heading) ? s.heading : s.course;
    s.at = [x, y, 13];
    g.save(); g.translate(x, y); g.scale(big, big); g.beginPath();
    if (moving(s) && has(angle)) { g.rotate(angle * Math.PI / 180); g.moveTo(0, -13); g.quadraticCurveTo(7, -5, 6, 10); g.lineTo(-6, 10); g.quadraticCurveTo(-7, -5, 0, -13); g.closePath(); }
    else { g.moveTo(0, -8); g.lineTo(8, 0); g.lineTo(0, 8); g.lineTo(-8, 0); g.closePath(); }
    g.lineJoin = "round"; g.lineWidth = 4; g.strokeStyle = "#fff"; g.stroke(); g.fillStyle = color; g.fill(); g.restore();
    if (!s.sos && s.mmsi !== chosenShip && view.zoom < (moving(s) ? 9 : 12)) return;
    const text = (s.sos ? "⚠ " : "") + shipName(s);
    g.font = (s.sos ? "700 13" : "600 11") + "px system-ui, sans-serif"; g.textAlign = "center";
    const half = g.measureText(text).width / 2 + 3, box = [x - half, y + 13, x + half, y + 28];
    if (!s.sos && s.mmsi !== chosenShip && boxes.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return;  // in porto i nomi si coprirebbero
    boxes.push(box);
    g.lineWidth = 4; g.strokeStyle = "#fff"; g.strokeText(text, x, y + 25); g.fillStyle = color; g.fillText(text, x, y + 25);
  }
  const toward = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ovest", "ovest", "nord-ovest"];
  function shipLines(s) {
    const close = ships.filter(o => o !== s && o.at && s.at && Math.hypot(o.at[0] - s.at[0], o.at[1] - s.at[1]) < 13).length;
    return [(s.sos ? "⚠ SOCCORSO · " : s.drill ? "PROVA · " : "") + shipName(s), [s.kind, s.status].filter(Boolean).join(" · "),
      !has(s.speed) ? "velocità non detta" : !moving(s) ? "ferma" : num(s.speed) + " km/h (" + num(s.speed / 1.852, 1) + " nodi)" + (has(s.course) ? " verso " + toward[Math.round(s.course / 45) % 8] + " (" + num(s.course) + "°)" : ""),
      s.destination ? "destinazione scritta a bordo: " + s.destination : "", has(s.km) ? "a " + num(s.km) + " km da qui" : "",
      "AIS via radio · posizione di " + age(now - s.ts) + (shipOld(s) ? ", DATO VECCHIO" : "") + " · MMSI " + s.mmsi, close ? "Qui accanto " + (close === 1 ? "un'altra nave" : "altre " + close + " navi") + ": ingrandisci" : ""].filter(Boolean);
  }

  // Fiumi, da Internet: il colore dice la soglia, la freccia se il livello sale o scende (rivers.py).
  const RIVER = { second: ["oltre la soglia 2", "#c4001a"], first: ["oltre la soglia 1", "#e87500"], below: ["sotto le soglie", "#00796b"], "": ["senza soglie", "#4b6584"] };
  const RIVER_STALE = 7200, RIVER_ORDER = ["", "below", "first", "second"];
  const riverButton = document.getElementById("rivers"), riverLegend = document.getElementById("river-legend");
  let rivers = [], riversOn = localStorage.getItem("mapRivers") !== "no", chosenRiver = null;
  const riversHere = () => mode === "osm" ? rivers : rivers.filter(r => r.via);
  const riverOld = r => now - r.ts > RIVER_STALE;
  const riverRank = r => riverOld(r) ? -1 : RIVER_ORDER.indexOf(r.state);
  const metres = v => v.toLocaleString("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " m";
  const signed = v => (v > 0 ? "+" : "") + metres(v);
  function riverLines(r) {
    const changes = [[r.change1, "1 ora"], [r.change3, "3 ore"], [r.change6, "6 ore"]].filter(([v]) => has(v)).map(([v, t]) => signed(v) + " in " + t);
    return [(r.river ? r.river + " · " : "") + r.name + (has(r.level) ? ": " + metres(r.level) + (r.trend > 0 ? " ↑" : r.trend < 0 ? " ↓" : "") : ""),
      (r.state === "first" || r.state === "second" ? "⚠ " : "") + (has(r.level) ? RIVER[r.state][0] : "livello non disponibile") + (has(r.first) ? " · soglia 1: " + metres(r.first) : "") + (has(r.second) ? " · soglia 2: " + metres(r.second) : ""),
      ...(changes.length ? [changes.join(", ")] : []), ...(has(r.flow) ? ["portata " + num(r.flow, 1) + " m³/s"] : []),
      "Da: Centro Funzionale Regione Toscana (" + (r.via ? "via radio, " + LoRaText.from() + " " + r.via : "Internet") + ") · misura di " + age(now - r.ts) + (riverOld(r) ? ", DATO VECCHIO" : "") + ", non validata" + (r.lat === null ? " · posizione sconosciuta" : "")];
  }
  const riverShort = r => [r.name + (has(r.level) ? ": " + metres(r.level) + (r.trend > 0 ? " ↑" : r.trend < 0 ? " ↓" : "") : ": nessuna misura"),
    (r.state === "first" || r.state === "second" ? "⚠ " + RIVER[r.state][0] + " · " : "") + (has(r.first) || has(r.second) ? [has(r.first) && "soglia 1: " + metres(r.first), has(r.second) && "soglia 2: " + metres(r.second)].filter(Boolean).join(" · ") : "senza soglie: non può avvisare") + (riverOld(r) ? " · DATO VECCHIO" : "")];
  function drawRiver(r, x, y, boxes) {
    const high = r.state === "first" || r.state === "second", color = riverOld(r) ? "#8a9097" : RIVER[r.state][1], size = high ? 12 : view.zoom < 9 && !r.trend ? 5 : 9;
    r.at = [x, y, Math.max(size, 10)];
    g.beginPath(); g.arc(x, y, size, 0, 7); g.fillStyle = color; g.fill(); g.lineWidth = 2; g.strokeStyle = high ? "#191c20" : "#fff"; g.stroke();
    if (size > 5) {  // freccia su, giù, oppure un trattino se è stabile
      g.save(); g.translate(x, y); if (r.trend < 0) g.rotate(Math.PI); g.beginPath();
      if (r.trend) { g.moveTo(0, 5); g.lineTo(0, -5); g.moveTo(-4, -1); g.lineTo(0, -5); g.lineTo(4, -1); } else { g.moveTo(-4, 0); g.lineTo(4, 0); }
      g.lineWidth = 2.5; g.lineCap = g.lineJoin = "round"; g.strokeStyle = "#fff"; g.stroke(); g.restore();
    }
    if (!has(r.level) || (view.zoom < 10 && !high && r.code !== chosenRiver)) return;
    const text = r.name + " " + metres(r.level);
    g.font = "700 11px system-ui, sans-serif"; g.textAlign = "center";
    const half = g.measureText(text).width / 2 + 2, box = [x - half, y + size + 2, x + half, y + size + 16];
    if (boxes.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return;  // una sull'altra non si leggono: resta la più grave
    boxes.push(box); g.lineWidth = 4; g.lineJoin = "round"; g.strokeStyle = "#fff"; g.strokeText(text, x, y + size + 13); g.fillStyle = color; g.fillText(text, x, y + size + 13);
  }

  // Vulcani: un triangolo del colore dell'avviso. Il codice VONA è per l'aviazione, non è l'allerta per la popolazione.
  const volcanoButton = document.getElementById("volcanoes");
  let volcanoes = [], volcanoesOn = localStorage.getItem("mapVolcanoes") !== "no", chosenVolcano = null;
  const volcanoKey = v => [v.volcano, v.kind, v.drill].join("/");
  const volcanoesHere = () => volcanoes.filter(v => v.radio || v.bridge || mode === "osm");
  function drawVolcano(v, x, y, label) {
    const color = v.drill ? "#6b7280" : VOLCANO[v.color][1];
    v.at = [x, y, 18];
    g.beginPath(); g.moveTo(x, y - 14); g.lineTo(x + 15, y + 11); g.lineTo(x - 15, y + 11); g.closePath();
    g.lineJoin = "round"; g.lineWidth = 5; g.strokeStyle = "#fff"; g.stroke();
    g.fillStyle = color; g.fill(); g.lineWidth = 2; g.strokeStyle = "#191c20"; g.stroke();
    if (view.zoom < 6 && v.color === "green") return;
    g.font = "700 12px system-ui, sans-serif"; g.textAlign = "center";
    g.lineWidth = 4; g.strokeStyle = "#fff"; g.strokeText(volcanoName(v), x, y + label); g.fillStyle = "#191c20"; g.fillText(volcanoName(v), x, y + label);
  }

  // Strade: un rombo del colore dell'avviso con la sigla. La posizione viene dai comuni nominati: è indicativa.
  const roadButton = document.getElementById("roads");
  const dmrButton = document.getElementById("dmr");
  let dmrOn = localStorage.getItem("mapDmr") !== "no", nodesNow = [];  // le radio DMR sono stazioni come le altre, ma si possono nascondere
  let roads = [], roadsOn = localStorage.getItem("mapRoads") !== "no", chosenRoad = null;
  const roadLines = r => LoRaText.roadLines(r, now), roadsHere = () => roads.filter(r => r.current && r.lat !== null && (r.radio || r.bridge || mode === "osm"));
  function drawRoad(r, x, y) {
    r.at = [x, y, 16];
    g.beginPath(); g.moveTo(x, y - 13); g.lineTo(x + 13, y); g.lineTo(x, y + 13); g.lineTo(x - 13, y); g.closePath();
    g.lineJoin = "round"; g.lineWidth = 5; g.strokeStyle = "#fff"; g.stroke();
    g.fillStyle = r.drill ? "#6b7280" : LoRaText.ROAD[r.level][1]; g.fill(); g.lineWidth = 2; g.strokeStyle = "#191c20"; g.stroke();
    if (view.zoom < 7) return;
    const text = LoRaText.roadCode(r);
    g.font = "700 12px system-ui, sans-serif"; g.textAlign = "center";
    g.lineWidth = 4; g.strokeStyle = "#fff"; g.strokeText(text, x, y + 27); g.fillStyle = "#191c20"; g.fillText(text, x, y + 27);
  }

  async function checkLayer() {
    layerChecked = Date.now();
    const asked = layer;
    try {
      const time = (await (await fetch("api/layer/" + asked)).json()).time;
      if (asked !== layer) return;
      layerError = !time;
      if (time) layerTime = time;
    } catch (e) { if (asked === layer) layerError = true; }
    redraw();
  }

  // Senza orario arriva l'ultima immagine pubblicata: indicarne uno troppo recente darebbe un'immagine vuota (radar.py).
  function layerUrl(z, x, y) {
    const half = 20037508.342789244, size = 2 * half / 2 ** z;
    const box = [x * size - half, half - (y + 1) * size, (x + 1) * size - half, half - y * size].map(v => v.toFixed(6)).join(",");
    return "https://radar-geowebcache.protezionecivile.it/service/wms?service=WMS&version=1.1.1&request=GetMap&styles=&format=image/png" +
      "&transparent=true&tiled=true&srs=EPSG:900913&width=256&height=256&layers=radar:" + layer + "&bbox=" + box + "&v=" + layerTime;
  }

  // Un'immagine vecchia non si disegna: la pioggia di ore fa sembrerebbe quella di adesso.
  const layerLate = () => layerTime > 0 && Date.now() / 1000 - layerTime > LAYER_OLD[layer];
  function drawLegend(visible) {
    layerSelect.hidden = !weatherOn || !visible;
    legendBox.hidden = !weatherOn || !visible || !layer;
    if (legendBox.hidden) return;
    const seconds = Date.now() / 1000 - layerTime;
    const title = document.createElement("div"), row = document.createElement("div");
    const late = layerLate();
    title.textContent = LAYERS[layer].name + ": " + (late ? "ultimi dati " + age(seconds) + ", troppo vecchi: non mostrati." + (layerError ? "" : " Il servizio della Protezione Civile non è aggiornato.") : layerTime ? "dati di " + age(seconds) : layerError ? "servizio non raggiungibile" : "carico…") +
      (layerTime && layerError ? " (rete assente)" : "");
    title.className = late || layerError ? "late" : "";
    if (!late) for (const [color, text] of LAYERS[layer].legend) {
      const swatch = document.createElement("i"); swatch.style.background = color;
      const item = document.createElement("span"); item.append(swatch, text); row.append(item);
    }
    legendBox.replaceChildren(title, row);
  }

  function drawWeather(w, x, y) {
    const text = shortText(w), old = stale(w), level = w.alert.level;
    g.font = "600 12px system-ui, sans-serif"; g.textAlign = "left";
    const width = g.measureText(text).width + 10, down = w.windAt ? 28 : 10;  // sotto la freccia del vento, se c'è
    g.fillStyle = old ? "#6b7280" : ["#0b4f8a", "#ffd23f", "#b3261e"][level]; g.fillRect(x + 10, y + down, width, 18);
    if (level) {  // un dato vecchio resta grigio: il colore è solo sul bordo
      g.lineWidth = 2; g.strokeStyle = !old ? "#191c20" : level === 2 ? "#b3261e" : "#ffd23f"; g.strokeRect(x + 10, y + down, width, 18);
    }
    g.fillStyle = level === 1 && !old ? "#191c20" : "#fff"; g.fillText(text, x + 15, y + down + 13);
    w.box = [x - 9, y - 10, x + 10 + width, y + down + 18];
  }

  function drawInfo() {
    const list = (weatherOn || windOn) && selected ? weather.filter(w => w.station === selected) : [];
    const shaken = quakesOn && chosenQuake ? quakesHere().find(q => quakeKey(q) === chosenQuake) : null;
    const volcano = volcanoesOn && chosenVolcano ? volcanoesHere().find(v => volcanoKey(v) === chosenVolcano) : null;
    const mark = marksOn && chosenMark ? marks.find(m => m.id === chosenMark) : null;
    const river = riversOn && chosenRiver ? riversHere().find(r => r.code === chosenRiver) : null;
    const road = roadsOn && chosenRoad !== null ? roadsHere().find(r => r.id === chosenRoad) : null;
    const ship = shipsOn && chosenShip ? ships.find(s => s.mmsi === chosenShip) : null;
    infoBox.hidden = !list.length && !ship && !shaken && !volcano && !mark && !river && !road;
    if (shaken || volcano || mark || river || road || ship) {
      infoBox.replaceChildren(...(ship ? shipLines(ship) : mark ? markLines(mark) : river ? riverLines(river) : road ? roadLines(road) : volcano ? ["Vulcano", ...volcanoLines(volcano)] : ["Terremoto", ...quakeLines(shaken)]).map((text, i) => { const e = document.createElement("div"); e.className = i ? "" : "title"; e.textContent = text; return e; }));
      return;
    }
    infoBox.replaceChildren(...list.flatMap((w, i) => [[i ? "" : w.station, "title"], [w.place, ""], [alertText(w), "alert" + w.alert.level], [longText(w), ""], [origin(w), stale(w) ? "late" : "muted"]]
      .filter(([text]) => text).map(([text, cls]) => { const e = document.createElement("div"); e.className = cls; e.textContent = text; return e; })));
  }

  // Il riquadro accanto al pallino o al simbolo toccato: chi era e quando era lì.
  function drawTip(left, top, w, h) {
    const track = trail.lines(), x = track && worldX(track.lon, view.zoom) - left, y = track && worldY(track.lat, view.zoom) - top;
    tip.hidden = !track || x < 0 || y < 0 || x > w || y > h;
    if (tip.hidden) return;
    const key = [track.color, track.name === trail.followed, ...track.text].join("\n");
    if (tip.dataset.key !== key) {  // il pulsante non si rifà sotto le dita
      tip.dataset.key = key; tip.style.borderColor = track.color;
      tip.replaceChildren(...track.text.map((text, i) => { const e = document.createElement("div"); e.className = i ? i > 1 ? "muted" : "" : "title"; e.textContent = text; return e; }));
      if (track.follow && track.name !== trail.followed) {  // per smettere c'è già il riquadro in basso
        const button = document.createElement("button");
        button.type = "button"; button.className = "label"; button.textContent = "Segui";
        button.onclick = () => { trail.follow(track.name); chase(13); redraw(); };
        tip.append(button);
      }
    }
    const wide = tip.offsetWidth, high = tip.offsetHeight;
    tip.style.left = clamp(x - wide / 2, 8, Math.max(8, w - wide - 8)) + "px";
    tip.style.top = clamp(y - high - 14 < 8 ? y + 16 : y - high - 14, 8, Math.max(8, h - high - 8)) + "px";
  }

  // Il ruolo lo decide il programma (roles.py). Disegni: Material Icons di Google, licenza Apache 2.0.
  const ROLES = {
    vehicle: new Path2D("M18.92 6.01C18.72 5.42 18.16 5 17.5 5h-11c-.66 0-1.21.42-1.42 1.01L3 12v8c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1h12v1c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-8l-2.08-5.99zM6.5 16c-.83 0-1.5-.67-1.5-1.5S5.67 13 6.5 13s1.5.67 1.5 1.5S7.33 16 6.5 16zm11 0c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zM5 11l1.5-4.5h11L19 11H5z"),
    foot: new Path2D("M13.5 5.5c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zM9.8 8.9L7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.1-2 .6-3C14.8 12 16.8 13 19 13v-2c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1L6 8.3V13h2V9.6l1.8-.7"),
    fixed: new Path2D("M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z"),
    still: new Path2D("M6 19h4V5H6v14zm8-14v14h4V5h-4z"),
  };
  function drawRole(p, x, y, color, r) {  // al posto del cerchio: bianco sul colore di sempre, che per gli operatori dice da quanto tacciono
    g.beginPath(); if (p.own) g.rect(x - r, y - r, 2 * r, 2 * r); else g.arc(x, y, r, 0, 7);
    g.fillStyle = color; g.fill(); g.lineWidth = 2; g.strokeStyle = "#fff"; g.stroke();
    const k = r * 1.4 / 24;
    g.save(); g.translate(x - 12 * k, y - 12 * k); g.scale(k, k); g.fillStyle = p.operator && !p.own && p.level === "warn" ? "#191c20" : "#fff"; g.fill(ROLES[p.role]); g.restore();
  }

  const worldX = (lon, z) => (lon + 180) / 360 * 256 * 2 ** z;
  const worldY = (lat, z) => { const f = lat * Math.PI / 180; return (1 - Math.log(Math.tan(f) + 1 / Math.cos(f)) / Math.PI) / 2 * 256 * 2 ** z; };
  const lonAt = (x, z) => x / (256 * 2 ** z) * 360 - 180;
  const latAt = (y, z) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / (256 * 2 ** z)))) * 180 / Math.PI;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function redraw() {
    if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); }
  }

  // Senza Internet lo sfondo passa da solo alla mappa di zona e poi torna: i dati restano quelli della mappa Internet, fermi.
  const blind = () => offline || (failed >= 2 && !ok);
  function background() {
    if (mode === "grid") return { kind: "grid", note: "" };
    const down = mode === "osm" && blind();
    if (mode === "osm" && !down) return { kind: "osm", note: "" };
    const b = pack && pack.bounds;
    if (pack && view.zoom >= pack.minzoom && (!b || (view.lon >= b[0] && view.lon <= b[2] && view.lat >= b[1] && view.lat <= b[3])))
      return { kind: "zone", note: down ? "Senza Internet: sfondo di zona, dati di Internet fermi" : "" };
    const why = pack ? "Fuori dalla zona caricata" : "Nessuna mappa di zona";
    return { kind: "grid", note: (down ? "Senza Internet. " : "") + why + ": quadrati" };  // mai lo sfondo da Internet: per quello c'è la sua mappa
  }

  function tile(kind, z, x, y) {
    const key = kind + (kind === "layer" ? layer + layerTime + "-" : "") + z + "/" + x + "/" + y;
    let image = cache.get(key);
    if (!image) {
      image = new Image();
      image.onload = () => { if (kind === "osm") ok++; redraw(); };
      image.onerror = () => { if (kind === "osm") { failed++; redraw(); } };
      image.src = kind === "layer" ? layerUrl(z, x, y) : kind === "osm" ? "https://tile.openstreetmap.org/" + z + "/" + x + "/" + y + ".png" : "tiles/" + z + "/" + x + "/" + y;
      cache.set(key, image);
      if (cache.size > 600) cache.delete(cache.keys().next().value);
    }
    return image;
  }

  function drawTiles(kind, w, h, left, top) {
    const max = kind === "zone" ? pack.maxzoom : kind === "layer" ? 11 : 19;
    const z = clamp(Math.floor(view.zoom), 0, max), size = 256 * 2 ** (view.zoom - z), n = 2 ** z;
    if (kind !== "layer") { g.fillStyle = "#e5e3df"; g.fillRect(0, 0, w, h); }
    for (let ty = Math.floor(top / size); ty <= Math.floor((top + h) / size); ty++)
      for (let tx = Math.floor(left / size); tx <= Math.floor((left + w) / size); tx++) {
        if (ty < 0 || ty >= n) continue;
        const image = tile(kind, z, ((tx % n) + n) % n, ty);
        if (image.complete && image.naturalWidth) g.drawImage(image, tx * size - left, ty * size - top, size + .5, size + .5);
      }
  }

  function locator(lat, lon, length) {
    let x = lon + 180, y = lat + 90, out = "";
    const A = "A".charCodeAt(0);
    out += String.fromCharCode(A + Math.floor(x / 20), A + Math.floor(y / 10)); x %= 20; y %= 10;
    out += Math.floor(x / 2) + "" + Math.floor(y); x %= 2; y %= 1;
    out += String.fromCharCode(A + Math.floor(x * 12), A + Math.floor(y * 24));
    return out.slice(0, length);
  }

  function drawGrid(w, h, left, top) {
    const levels = [{ dl: 20, dh: 10, n: 2 }, { dl: 2, dh: 1, n: 4 }, { dl: 2 / 24, dh: 1 / 24, n: 6 }];
    const z = view.zoom;
    let level = levels[0];
    for (const l of levels) if (worldX(l.dl - 180, z) >= 58) level = l;
    g.fillStyle = "#f5f0da"; g.fillRect(0, 0, w, h);
    const i0 = Math.floor((lonAt(left, z) + 180) / level.dl), i1 = Math.floor((lonAt(left + w, z) + 180) / level.dl);
    const j0 = Math.floor((latAt(top + h, z) + 90) / level.dh), j1 = Math.floor((latAt(top, z) + 90) / level.dh);
    if (i1 - i0 > 80 || j1 - j0 > 80) return;
    g.textAlign = "center"; g.textBaseline = "middle";
    for (let j = j0; j <= j1; j++)
      for (let i = i0; i <= i1; i++) {
        const lo = i * level.dl - 180, la = j * level.dh - 90;
        if (la < -80 || la >= 80) continue;
        const x0 = worldX(lo, z) - left, x1 = worldX(lo + level.dl, z) - left;
        const y0 = worldY(la + level.dh, z) - top, y1 = worldY(la, z) - top;
        if ((i + j) & 1) { g.fillStyle = "#e1ecdc"; g.fillRect(x0, y0, x1 - x0 + .5, y1 - y0 + .5); }
        const a = Math.max(x0, 0), b = Math.min(x1, w), c = Math.max(y0, 0), d = Math.min(y1, h);
        if (b - a > 40 && d - c > 16) {
          g.fillStyle = "#5b7266"; g.font = "500 " + clamp((x1 - x0) / 8, 10, 14) + "px system-ui, sans-serif";
          g.fillText(locator(la + level.dh / 2, ((lo + level.dl / 2 + 540) % 360) - 180, level.n), (a + b) / 2, (c + d) / 2);
        }
      }
    g.textBaseline = "alphabetic";
  }

  // Operatore dell'evento: verde se si sente, rosso se non si sente più, grigio un suo apparato spento mentre un altro si sente.
  // Radio DMR: un colore solo loro, mai il rosso degli operatori in silenzio; grigie dopo un'ora.
  const pointColor = p => LoRaText.dmrNode(p) && !p.operator ? (now - p.last_seen > 3600 ? "#6b7280" : "#00838f") : !p.operator || p.own ? colors[p.board_id] || COLORS[0] : p.level === "alarm" ? "#b3261e" : p.level === "warn" ? "#f2c200" : p.level === "unknown" ? "#7b3fa0" : now - Math.max(p.last_seen, p.confirmed || 0) > silentAfter ? "#6b7280" : "#1b7f3b";
  const dmrShown = n => !LoRaText.dmrNode(n) || dmrOn || n.operator;  // un operatore non sparisce mai
  function pointName(p) {
    const name = (p.name || p.node_id) + (p.network === "ponte" ? " (" + LoRaText.from() + ")" : p.internet ? " (" + (p.network ? p.network + ", " : "") + "Internet)" : "");
    if (LoRaText.dmrNode(p) && !p.operator) return name + (now - p.last_seen > 600 ? " · " + age(now - p.last_seen) : "");
    if (!p.operator || p.own) return name;
    return (p.level === "alarm" || p.level === "warn" ? "⚠ " : p.level === "unknown" ? "? " : "") + name + " · " + (p.confirmed > p.last_seen ? "conferma " + age(now - p.confirmed) : age(now - p.last_seen)) + (p.located && Math.max(p.last_seen, p.confirmed || 0) - p.located > 600 ? " · posizione di " + age(now - p.located) : "");
  }
  function drawPoint(p, x, y) {
    p.at = [x, y];
    if (p.internet && !p.own && !p.operator && !LoRaText.dmrNode(p)) {  // da Internet: tante, quindi un punto piccolo e il nome solo da vicino
      const near = view.zoom >= 10.5, icon = p.role && (near || p.role !== "fixed");  // le fisse sono tante: il disegno solo da vicino
      if (icon) drawRole(p, x, y, "#7b4fa3", 8);
      else { g.beginPath(); g.arc(x, y, 4, 0, 7); g.fillStyle = "#7b4fa3"; g.fill(); g.lineWidth = 1.5; g.strokeStyle = "#fff"; g.stroke(); }
      if (!near) return;
      g.font = "500 11px system-ui, sans-serif"; g.textAlign = "left"; g.lineWidth = 3; g.lineJoin = "round";
      const at = x + (icon ? 12 : 8) + (p.shift || 0);
      g.strokeText(p.name || p.node_id, at, y + 4); g.fillStyle = "#5b3480"; g.fillText(p.name || p.node_id, at, y + 4);
      return;
    }
    const color = pointColor(p), strong = p.operator && !p.own;
    if (p.role) drawRole(p, x, y, color, 10);
    else {
      g.beginPath();
      if (p.own) g.rect(x - 7, y - 7, 14, 14); else g.arc(x, y, 7, 0, 7);
      g.fillStyle = color; g.fill(); g.lineWidth = 2; g.strokeStyle = "#fff"; g.stroke();
    }
    g.font = (strong ? "600" : "500") + " 12px system-ui, sans-serif"; g.textAlign = "left";
    const name = pointName(p), width = g.measureText(name).width, at = x + (p.role ? 13 : 10) + (p.shift || 0);  // più in là della freccia del vento
    g.fillStyle = strong ? color : "rgba(255,255,255,.9)"; g.fillRect(at, y - 9, width + 8, 18);
    g.fillStyle = strong && p.level !== "warn" ? "#fff" : "#191c20"; g.fillText(name, at + 4, y + 4);
  }

  const vector = VectorMap(() => redraw());
  const field = WeatherField(() => redraw(), worldX, worldY);
  let fieldOff = "";  // fonti spente per la mappa meteo: se cambiano si ricalcola
  const trail = TrackLayer(() => redraw(), name => points.filter(p => p.station.toUpperCase() === name).sort((a, b) => (a.located || 0) - (b.located || 0)).pop());

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!w || !h || !ready) return;  // prima si aspetta di sapere se c'è la mappa di zona
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const bg = background();
    const left = worldX(view.lon, view.zoom) - w / 2, top = worldY(view.lat, view.zoom) - h / 2;
    if (bg.kind === "grid") drawGrid(w, h, left, top);
    else if (bg.kind === "zone" && pack.vector) vector.draw(g, pack, view.zoom, w, h, left, top, dpr);
    else drawTiles(bg.kind, w, h, left, top);
    if (mode === "osm" && !blind() && weatherOn && layer) {
      if (Date.now() - layerChecked > LAYER_CHECK) checkLayer();
      if (layerTime && !layerLate()) { g.globalAlpha = .6; drawTiles("layer", w, h, left, top); g.globalAlpha = 1; }
    }
    drawLegend(mode === "osm");
    canvas.dataset.background = bg.kind;
    trail.draw(g, lon => worldX(lon, view.zoom) - left, lat => worldY(lat, view.zoom) - top, w, h, points);  // sotto a tutti i simboli
    field.draw(g, view.zoom, left, top, mode === "osm", fieldOff);
    for (const r of roads) r.at = null;
    if (roadsOn) {
      const placed = {};  // più avvisi nello stesso posto: uno accanto all'altro
      for (const r of roadsHere().sort((a, b) => a.level - b.level || a.ts - b.ts)) {
        const spot = r.lat.toFixed(2) + "," + r.lon.toFixed(2), n = placed[spot] = (placed[spot] ?? -1) + 1;
        drawRoad(r, worldX(r.lon, view.zoom) - left + 30 * n, worldY(r.lat, view.zoom) - top);
      }
    }
    for (const q of quakes) q.at = null;
    if (quakesOn) for (const q of quakesHere().filter(q => q.lat !== null).sort((a, b) => b.mag - a.mag)) drawQuake(q, worldX(q.lon, view.zoom) - left, worldY(q.lat, view.zoom) - top);
    for (const v of volcanoes) v.at = null;
    if (volcanoesOn) {
      const beside = {};  // più avvisi sullo stesso vulcano: uno accanto all'altro
      for (const v of volcanoesHere().filter(v => v.lat !== null)) {
        const n = beside[v.volcano] = (beside[v.volcano] ?? -1) + 1;
        drawVolcano(v, worldX(v.lon, view.zoom) - left + 36 * n, worldY(v.lat, view.zoom) - top, [26, -20, 42][n] ?? 58);
      }
    }
    // Una freccia per stazione, la misura più recente che ha il vento. Le più deboli sotto, le vecchie sotto a tutte.
    const winds = new Map(), force = w => (stale(w) ? 0 : 1000) + w.wind;
    for (const item of weather) {
      item.windAt = null;
      if (windOn && item.lat !== null && has(item.wind) && !(winds.get(item.station)?.ts > item.ts)) winds.set(item.station, item);
    }
    for (const r of rivers) r.at = null;
    if (riversOn) {
      const shown = riversHere().filter(r => r.lat !== null).map(r => [r, worldX(r.lon, view.zoom) - left, worldY(r.lat, view.zoom) - top]).filter(([, x, y]) => x > -80 && y > -40 && x < w + 80 && y < h + 40);
      const boxes = [];
      shown.sort((a, b) => riverRank(a[0]) - riverRank(b[0]) || a[0].trend - b[0].trend);  // i più gravi sopra
      const names = shown.slice().reverse(), free = new Set();
      for (const item of names) { const before = boxes.length; drawRiver(...item, boxes); if (boxes.length > before) free.add(item[0].code); }
      boxes.length = 0;
      for (const item of shown) drawRiver(...item, free.has(item[0].code) ? [] : [[-1e6, -1e6, 1e6, 1e6]]);
    }
    riverLegend.hidden = !riversOn || mode !== "osm";
    for (const s of ships) s.at = null;
    if (shipsOn) {
      const boxes = [], first = s => s.sos ? 3 : s.mmsi === chosenShip ? 2 : moving(s) ? 1 : 0;
      for (const s of ships.slice().sort((a, b) => first(b) - first(a) || a.mmsi.localeCompare(b.mmsi))) {
        const x = worldX(s.lon, view.zoom) - left, y = worldY(s.lat, view.zoom) - top;
        if (x > -80 && y > -40 && x < w + 80 && y < h + 40) drawShip(s, x, y, boxes);
      }
    }
    shipLegend.hidden = !shipsOn || !ships.length;
    const place = p => drawPoint(Object.assign(p, { shift: winds.has(p.node_id) ? 16 : 0 }), worldX(p.lon, view.zoom) - left, worldY(p.lat, view.zoom) - top);
    points.filter(p => !p.operator).forEach(place);
    // Una sola etichetta per stazione: la misura fresca più grave, altrimenti la più recente. Le più gravi si disegnano sopra.
    for (const item of [...winds.values()].sort((a, b) => force(a) - force(b))) drawWind(item, worldX(item.lon, view.zoom) - left, worldY(item.lat, view.zoom) - top);
    windLegend.hidden = !winds.size;
    const urgency = w => stale(w) ? -1 : w.alert.level, labels = new Map();
    for (const item of weather) {
      item.box = null;
      if (!weatherOn || item.lat === null) continue;
      const other = labels.get(item.station);
      if (!other || urgency(item) > urgency(other) || (urgency(item) === urgency(other) && item.ts > other.ts)) labels.set(item.station, item);
    }
    for (const [station, item] of labels) if (winds.has(station)) item.windAt = winds.get(station).windAt;
    for (const item of [...labels.values()].sort((a, b) => urgency(a) - urgency(b)))
      drawWeather(item, worldX(item.lon, view.zoom) - left, worldY(item.lat, view.zoom) - top);
    for (const m of marks) m.at = null;
    if (marksOn) for (const m of marks) drawMark(m, worldX(m.lon, view.zoom) - left, worldY(m.lat, view.zoom) - top);
    points.filter(p => p.operator).forEach(place);  // gli operatori dell'evento stanno sopra a tutto, meteo compreso
    drawInfo(); drawTip(left, top, w, h);
    noteBox.textContent = bg.note;
    credit.textContent = bg.kind === "zone" ? pack.attribution + (mode === "osm" && riversOn ? " · fiumi: Regione Toscana (posizioni CC BY-SA)" : "") : bg.kind === "osm" ? "© OpenStreetMap contributors" + (weatherOn && weather.some(w => w.board_id === "net:metar") ? " · METAR: NOAA" : "") + (legendBox.hidden ? "" : " · meteo: Radar-DPC, Protezione Civile (CC BY-SA)") + (mode === "osm" && (quakesOn || volcanoesOn) ? " · " + [quakesOn && "terremoti", volcanoesOn && "vulcani"].filter(Boolean).join(" e ") + ": INGV (CC BY 4.0)" : "") + (mode === "osm" && riversOn ? " · fiumi: Regione Toscana (posizioni CC BY-SA)" : "") : "";
  }

  function chase(zoom = 0) {  // la stazione seguita ha una posizione nuova
    const place = trail.target();
    if (!place) return;
    view = { lat: place.lat, lon: place.lon, zoom: Math.max(view.zoom, zoom) }; moved = true;
  }

  function fit() {
    moved = false; trail.follow("");
    const near = [...points.filter(p => restricted ? p.operator || p.own : !p.internet || p.bridge || p.operator), ...(marksOn ? marks : [])];  // l'inquadratura la decidono le stazioni sentite via radio e i punti dell'evento
    if (near.length) {
      const lats = near.map(p => p.lat), lons = near.map(p => p.lon);
      const w = canvas.clientWidth - 120, h = canvas.clientHeight - 80;
      let z = 13;
      while (z > 2 && (worldX(Math.max(...lons), z) - worldX(Math.min(...lons), z) > w ||
                       worldY(Math.min(...lats), z) - worldY(Math.max(...lats), z) > h)) z--;
      view = { lat: (Math.min(...lats) + Math.max(...lats)) / 2, lon: (Math.min(...lons) + Math.max(...lons)) / 2, zoom: z };
    } else if (pack && pack.bounds) {
      const [o, s, e, n] = pack.bounds;
      view = { lat: (s + n) / 2, lon: (o + e) / 2, zoom: clamp(9, pack.minzoom, pack.maxzoom) };
    }
    redraw();
  }

  // Zoom tenendo fermo il punto (x, y) dello schermo.
  function zoomAt(delta, x, y) {
    const w = canvas.clientWidth, h = canvas.clientHeight, z = view.zoom, nz = clamp(z + delta, 3, 19);
    const px = worldX(view.lon, z) + x - w / 2, py = worldY(view.lat, z) + y - h / 2, k = 2 ** (nz - z);
    view = { zoom: nz, lon: lonAt(px * k - x + w / 2, nz), lat: latAt(py * k - y + h / 2, nz) };
    moved = true; redraw();
  }

  const pointers = new Map();
  let pressed = null;
  const local = e => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  canvas.addEventListener("pointerdown", e => { canvas.setPointerCapture(e.pointerId); pressed = pointers.size ? null : local(e); pointers.set(e.pointerId, local(e)); });
  canvas.addEventListener("pointerup", e => {
    const p = local(e);
    if (!pressed || Math.hypot(p.x - pressed.x, p.y - pressed.y) > 6) return;
    if (picking) {
      const done = picking, left = worldX(view.lon, view.zoom) - canvas.clientWidth / 2, top = worldY(view.lat, view.zoom) - canvas.clientHeight / 2;
      pick(null); done(latAt(p.y + top, view.zoom), lonAt(p.x + left, view.zoom)); return;
    }
    const mark = marksOn ? marks.filter(m => m.at && Math.hypot(p.x - m.at[0], p.y - m.at[1]) <= m.at[2]).pop() : null;
    chosenMark = mark ? mark.id : null; chosenRiver = chosenRoad = chosenShip = null;
    if (trail.hit(p.x, p.y, mark ? [] : points) && mark) trail.clear();
    if (mark || trail.lines()) { selected = chosenVolcano = chosenQuake = null; redraw(); return; }
    const hit = weather.slice().sort((a, b) => a.alert.level - b.alert.level).filter(w => w.box && p.x >= w.box[0] && p.x <= w.box[2] && p.y >= w.box[1] && p.y <= w.box[3]).pop();
    const blown = hit || !windOn ? null : weather.filter(w => w.windAt && Math.hypot(p.x - w.windAt[0], p.y - w.windAt[1]) <= 24).pop();
    selected = hit || blown ? (hit || blown).station : null;
    const near = v => v.at && Math.hypot(p.x - v.at[0], p.y - v.at[1]) <= v.at[2];
    const volcano = selected || !volcanoesOn ? null : volcanoes.filter(near).pop();
    chosenVolcano = volcano ? volcanoKey(volcano) : null;
    const shaken = selected || volcano || !quakesOn ? null : quakes.filter(near).sort((a, b) => a.mag - b.mag)[0];
    chosenQuake = shaken ? quakeKey(shaken) : null;
    const road = selected || volcano || shaken || !roadsOn ? null : roadsHere().filter(near).sort((a, b) => a.level - b.level || a.ts - b.ts).pop();
    chosenRoad = road ? road.id : null;
    if (!selected && !volcano && !shaken && !road && riversOn) {
      const river = riversHere().filter(near).sort((a, b) => riverRank(b) - riverRank(a) || Math.hypot(p.x - a.at[0], p.y - a.at[1]) - Math.hypot(p.x - b.at[0], p.y - b.at[1]))[0];
      chosenRiver = river ? river.code : null;
    }
    if (!selected && !volcano && !shaken && !road && !chosenRiver && shipsOn) {
      const ship = ships.filter(near).sort((a, b) => b.sos - a.sos || Math.hypot(p.x - a.at[0], p.y - a.at[1]) - Math.hypot(p.x - b.at[0], p.y - b.at[1]))[0];
      chosenShip = ship ? ship.mmsi : null;
    }
    if (!selected && !volcano && !shaken && !road && !chosenRiver && !chosenShip) trail.station(p.x, p.y, points);  // una stazione senza traccia: che cos'è
    redraw();
  });
  canvas.addEventListener("pointermove", e => {
    const old = pointers.get(e.pointerId);
    if (!old) return;
    const now = local(e), others = [...pointers].filter(([id]) => id !== e.pointerId).map(([, p]) => p);
    pointers.set(e.pointerId, now);
    if (others.length) {
      const o = others[0], before = Math.hypot(old.x - o.x, old.y - o.y), after = Math.hypot(now.x - o.x, now.y - o.y);
      if (before && after) zoomAt(Math.log2(after / before), (now.x + o.x) / 2, (now.y + o.y) / 2);
    } else {
      const z = view.zoom;
      view = { zoom: z, lon: lonAt(worldX(view.lon, z) - (now.x - old.x), z), lat: latAt(worldY(view.lat, z) - (now.y - old.y), z) };
      moved = true; redraw();
    }
  });
  for (const type of ["pointerup", "pointercancel"]) canvas.addEventListener(type, e => pointers.delete(e.pointerId));
  canvas.addEventListener("wheel", e => { e.preventDefault(); const p = local(e); zoomAt(e.deltaY < 0 ? .5 : -.5, p.x, p.y); }, { passive: false });

  document.getElementById("zoom-in").onclick = () => zoomAt(1, canvas.clientWidth / 2, canvas.clientHeight / 2);
  document.getElementById("zoom-out").onclick = () => zoomAt(-1, canvas.clientWidth / 2, canvas.clientHeight / 2);
  document.getElementById("fit").onclick = fit;
  for (const button of document.querySelectorAll("[data-mode]")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    button.onclick = () => {
      mode = button.dataset.mode; ok = failed = 0; cache.clear();
      localStorage.setItem("mapMode", mode);
      for (const b of document.querySelectorAll("[data-mode]")) b.setAttribute("aria-pressed", String(b === button));
      trail.update(now, mode === "osm"); redraw();
    };
  }
  weatherButton.setAttribute("aria-pressed", String(weatherOn));
  weatherButton.onclick = () => {
    weatherOn = !weatherOn; localStorage.setItem("mapWeather", weatherOn ? "si" : "no");
    weatherButton.setAttribute("aria-pressed", String(weatherOn)); redraw();
  };
  windLegend.replaceChildren(...[["#009fe3", "debole"], ["#1b3a9c", "moderato 20"], ["#e87500", "forte 40"], ["#c4001a", "molto forte 62 km/h"]].map(([color, text]) => {
    const swatch = document.createElement("i"), item = document.createElement("span"); swatch.style.background = color; item.append(swatch, text); return item;
  }), "→ dove va il vento");
  windButton.setAttribute("aria-pressed", String(windOn));
  windButton.onclick = () => {
    windOn = !windOn; localStorage.setItem("mapWind", windOn ? "si" : "no");
    windButton.setAttribute("aria-pressed", String(windOn)); redraw();
  };
  riverLegend.replaceChildren(...["below", "first", "second", ""].map(state => {
    const swatch = document.createElement("i"), item = document.createElement("span"); swatch.style.background = RIVER[state][1]; item.append(swatch, RIVER[state][0]); return item;
  }), "↑ sale ↓ scende, almeno 3 cm in un'ora");
  riverButton.setAttribute("aria-pressed", String(riversOn));
  riverButton.onclick = () => {
    riversOn = !riversOn; localStorage.setItem("mapRivers", riversOn ? "si" : "no");
    riverButton.setAttribute("aria-pressed", String(riversOn)); redraw();
  };
  shipLegend.replaceChildren(...Object.values(SHIP).map(([name, color]) => {
    const swatch = document.createElement("i"), item = document.createElement("span"); swatch.style.background = color; item.append(swatch, name); return item;
  }), "◆ ferma · grigia: non sentita da mezz'ora");
  shipButton.setAttribute("aria-pressed", String(shipsOn));
  shipButton.onclick = () => {
    shipsOn = !shipsOn; localStorage.setItem("mapShips", shipsOn ? "si" : "no");
    shipButton.setAttribute("aria-pressed", String(shipsOn)); redraw();
  };
  pointsButton.setAttribute("aria-pressed", String(marksOn));
  pointsButton.onclick = () => {
    marksOn = !marksOn; localStorage.setItem("mapPoints", marksOn ? "si" : "no");
    pointsButton.setAttribute("aria-pressed", String(marksOn)); redraw();
  };
  const layersOpen = document.getElementById("layers-open"), layersBox = document.getElementById("layers");
  const showLayers = open => { layersBox.hidden = !open; layersOpen.setAttribute("aria-expanded", String(open)); };
  layersOpen.onclick = () => showLayers(layersBox.hidden);
  document.addEventListener("pointerdown", e => { if (!layersBox.contains(e.target) && e.target !== layersOpen) showLayers(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") { showLayers(false); pick(null); } });
  quakeButton.setAttribute("aria-pressed", String(quakesOn));
  quakeButton.onclick = () => {
    quakesOn = !quakesOn; localStorage.setItem("mapQuakes", quakesOn ? "si" : "no");
    quakeButton.setAttribute("aria-pressed", String(quakesOn)); redraw();
  };
  volcanoButton.setAttribute("aria-pressed", String(volcanoesOn));
  volcanoButton.onclick = () => {
    volcanoesOn = !volcanoesOn; localStorage.setItem("mapVolcanoes", volcanoesOn ? "si" : "no");
    volcanoButton.setAttribute("aria-pressed", String(volcanoesOn)); redraw();
  };
  dmrButton.setAttribute("aria-pressed", String(dmrOn));
  dmrButton.addEventListener("click", () => {
    dmrOn = !dmrOn; localStorage.setItem("mapDmr", dmrOn ? "si" : "no");
    dmrButton.setAttribute("aria-pressed", String(dmrOn)); points = nodesNow.filter(dmrShown); redraw();
  });
  roadButton.setAttribute("aria-pressed", String(roadsOn));
  roadButton.onclick = () => {
    roadsOn = !roadsOn; localStorage.setItem("mapRoads", roadsOn ? "si" : "no");
    roadButton.setAttribute("aria-pressed", String(roadsOn)); redraw();
  };
  layerSelect.replaceChildren(...Object.entries(LAYERS).map(([id, l]) => new Option(l.name, id)), new Option("Nessuno strato", ""));
  layerSelect.value = layer;
  layerSelect.onchange = () => {
    layer = layerSelect.value; localStorage.setItem("mapLayer", layer);
    layerTime = layerChecked = 0; layerError = false; redraw();
  };
  window.addEventListener("online", () => { layerChecked = 0; ok = failed = 0; cache.clear(); redraw(); });
  window.addEventListener("offline", redraw);
  new ResizeObserver(() => { if (moved) redraw(); else fit(); }).observe(canvas);

  fetch("api/map").then(r => r.json()).then(info => { pack = info.pack; }).catch(() => {})
    .finally(() => { ready = true; if (!moved) fit(); else redraw(); });

  window.LoRaMap = {
    colors: COLORS, quakeLines, quakesHere, POINTS, pick,
    riverLines, riverShort, riversHere, metres,
    riversToWatch: () => riversHere().filter(r => !riverOld(r) && (r.state === "first" || r.state === "second" || r.trend > 0)).sort((a, b) => riverRank(b) - riverRank(a) || b.change1 - a.change1),
    showRiver(r) { trail.clear(); trail.follow(""); chosenRoad = chosenShip = null; chosenRiver = r.code; chosenMark = chosenQuake = chosenVolcano = selected = null; riversOn = true; riverButton.setAttribute("aria-pressed", "true"); view = { lat: r.lat, lon: r.lon, zoom: Math.max(view.zoom, 12) }; moved = true; redraw(); },
    showPoint(m) { trail.clear(); trail.follow(""); chosenRoad = chosenShip = null; chosenMark = m.id; chosenRiver = chosenQuake = chosenVolcano = selected = null; marksOn = true; pointsButton.setAttribute("aria-pressed", "true"); view = { lat: m.lat, lon: m.lon, zoom: Math.max(view.zoom, 13) }; moved = true; redraw(); },
    get internet() { return mode === "osm"; },
    // Posizione più recente di un operatore (a parità quella via radio) e quella che si può mostrare su questa mappa.
    operator(s, call) {
      const own = s.nodes.filter(n => n.operator && !n.double && n.lat !== null && n.station.toUpperCase().split("-")[0] === call);
      const order = n => n.located - (n.internet ? 300 : 0);
      own.sort((a, b) => order(b) - order(a));
      return { place: own[0], shown: own.find(here) };
    },
    showQuake(q) { trail.clear(); trail.follow(""); chosenRoad = chosenShip = null; chosenQuake = quakeKey(q); chosenVolcano = selected = chosenMark = chosenRiver = null; quakesOn = true; quakeButton.setAttribute("aria-pressed", "true"); view = { lat: q.lat, lon: q.lon, zoom: Math.max(Math.min(view.zoom, 11), 9) }; moved = true; redraw(); },
    volcanoLines, volcanoesHere,
    showVolcano(v) { trail.clear(); trail.follow(""); chosenRoad = chosenShip = null; chosenVolcano = volcanoKey(v); chosenQuake = selected = chosenMark = chosenRiver = null; volcanoesOn = true; volcanoButton.setAttribute("aria-pressed", "true"); view = { lat: v.lat, lon: v.lon, zoom: 9 }; moved = true; redraw(); },
    age, longText, alertText, origin, here,
    // onlyEvent: nella scheda Evento si vedono solo gli operatori e la nostra stazione.
    update(state, onlyEvent) {
      colors = Object.fromEntries(state.boards.map((b, i) => [b.id, COLORS[i % COLORS.length]]));
      const hadNone = !points.length, was = offline;
      offline = state.net.kind === "internet";
      if (was && !offline || !offline && blind() && Date.now() - tried > 60000) { tried = Date.now(); ok = failed = layerChecked = 0; cache.clear(); }  // si riprova lo sfondo
      now = state.now; fieldOff = state.sources.off.filter(k => k.startsWith("field ")).join(); weather = state.weather.filter(here); quakes = state.quakes; volcanoes = state.volcanoes; roads = state.roads; rivers = state.rivers; ships = state.ships || []; shipButton.hidden = !ships.length && !(state.ais && state.ais.installed); marks = [...(state.event ? state.event.points : []), ...(state.bridge ? state.bridge.points : [])];
      silentAfter = state.settings.silence_warn * 60;
      dmrButton.hidden = !state.boards.some(b => LoRaText.dmrBoard(b.id)) && !state.nodes.some(LoRaText.dmrNode);
      nodesNow = state.nodes.filter(here).filter(n => !n.double && n.lat !== null && n.lon !== null && (!onlyEvent || n.operator || n.own || LoRaText.dmrNode(n)))  // le radio DMR si vedono sempre
        .sort((a, b) => (b.internet ? 1 : 0) - (a.internet ? 1 : 0) || (a.operator ? 1 : 0) - (b.operator ? 1 : 0) || GRAVITY.indexOf(a.level) - GRAVITY.indexOf(b.level) || a.last_seen - b.last_seen);  // i più importanti sopra, poi i più recenti
      points = nodesNow.filter(dmrShown);
      const entered = onlyEvent !== restricted && (onlyEvent || !moved);
      restricted = onlyEvent;
      trail.update(now, mode === "osm"); chase();
      if (trail.followed) { redraw(); return; }
      if (entered && points.length && Date.now() > pinned) { fit(); return; }  // entrando nell'evento si inquadrano gli operatori
      if (hadNone && points.length && !moved) fit(); else redraw();
    },
    // Punto chiesto dalla pagina Motore: all'apertura non lo si copre con l'inquadratura degli operatori.
    open(node) { pinned = Date.now() + 10000; this.show(node); },
    show(node) { trail.clear(); trail.follow(""); view = { lat: node.lat, lon: node.lon, zoom: Math.max(view.zoom, 13) }; moved = true; redraw(); },
  };
})();
