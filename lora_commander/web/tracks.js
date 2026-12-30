// Tracce dei mezzi mobili, riprese dalla mappa del reflector di VoLoRa (site/mappa-tracce.js e mappa-app.js): una linea fra i punti,
// un pallino per punto, sfumata con il tempo, e «Segui». I punti e i colori li dà il programma (tracks.py), non il browser.
"use strict";
function TrackLayer(redraw, station) {  // station(nome): la stazione come si vede adesso sulla mappa, se si vede
  const $ = id => document.getElementById(id), button = $("tracks"), select = $("tracks-window"), note = $("tracks-note"), card = $("map-follow");
  const SPANS = [[900, "ultimi 15 minuti"], [3600, "ultima ora"], [21600, "ultime 6 ore"], [86400, "ultime 24 ore"], [604800, "ultimi 7 giorni"]];
  const EVERY = 10000, SILENCE = 1800;  // più di mezz'ora senza posizioni: linea tratteggiata, la strada fatta non si sa
  let on = localStorage.getItem("mapTracks") !== "no", span = Number(localStorage.getItem("mapTracksWindow"));
  if (!SPANS.some(([s]) => s === span)) span = 3600;
  let data = {}, colors = {}, moves = {}, internet = null, asked = 0, request = 0, failed = false, now = 0, dots = [], tags = [], chosen = null, followed = "", at = "";

  const clock = t => { const d = new Date(t * 1000), today = d.toDateString() === new Date(now * 1000).toDateString();
    return (today ? "" : d.toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit" }) + " ") + d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }); };
  const long = s => s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " ore";
  function metres(a, b) {
    const r = Math.PI / 180, h = Math.sin((b[2] - a[2]) * r / 2) ** 2 + Math.cos(a[2] * r) * Math.cos(b[2] * r) * Math.sin((b[3] - a[3]) * r / 2) ** 2;
    return 12742000 * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  const shown = () => on ? Object.keys(data).filter(name => station(name)) : [];

  async function load(net) {
    const mine = ++request;
    asked = Date.now();
    if (net !== internet) { data = {}; dots = []; tags = []; internet = net; }  // sulle mappe solo radio non deve restare niente di Internet
    try {
      const answer = await fetch("api/tracks?seconds=" + span + (net ? "&internet=1" : ""));
      if (!answer.ok) throw new Error(answer.status);
      const found = await answer.json();
      if (mine !== request) return;
      data = found.tracks; colors = found.colors; moves = found.moves; failed = false;
    } catch (e) { if (mine === request) failed = true; }
    describe(); redraw();
  }
  function describe() {
    const n = shown().length;
    note.hidden = select.hidden = !on;
    note.textContent = failed ? "Tracce non aggiornate" : n === 1 ? "1 stazione si è mossa" : n ? n + " stazioni si sono mosse" : "Nessuna stazione si è mossa";
  }

  // x(lon) e y(lat): dove cade un punto sullo schermo; live: le stazioni, per non mettere i nomi delle tracce sotto alle loro etichette
  function draw(g, x, y, w, h, live) {
    dots = []; tags = [];
    const named = [];
    g.save(); g.lineJoin = g.lineCap = "round";
    const main = name => name === followed || Boolean(chosen && chosen.name === name);
    for (const name of shown().sort((a, b) => main(a) - main(b))) {  // quella scelta sopra alle altre
      const points = data[name].map(p => [...p, x(p[3]), y(p[2])]), here = station(name), last = points[points.length - 1], paint = colors[name] || "#2b3238";
      if (here.located >= last[1] && metres(last, [0, 0, here.lat, here.lon]) < 200) points.push([here.located, here.located, here.lat, here.lon, 0, x(here.lon), y(here.lat), true]);  // fino al simbolo
      const alpha = p => main(name) ? 1 : .35 + .6 * Math.max(0, 1 - (now - p[1]) / span);
      for (const [width, stroke] of [[main(name) ? 10 : 7, "#fff"], [main(name) ? 7 : 4, paint]])
        points.forEach((p, i) => {
          const a = points[i - 1];
          if (!a || p[4] || Math.max(a[5], p[5]) < 0 || Math.min(a[5], p[5]) > w || Math.max(a[6], p[6]) < 0 || Math.min(a[6], p[6]) > h) return;
          g.globalAlpha = alpha(p) * (stroke === "#fff" ? .7 : 1); g.strokeStyle = stroke; g.lineWidth = width;
          g.setLineDash(p[0] - a[1] > SILENCE ? [2, 10] : []);
          g.beginPath(); g.moveTo(a[5], a[6]); g.lineTo(p[5], p[6]); g.stroke();
        });
      g.setLineDash([]);
      for (const p of points) {
        if (p[7] || p[5] < -5 || p[6] < -5 || p[5] > w + 5 || p[6] > h + 5) continue;
        const picked = chosen && chosen.name === name && chosen.ts === p[0];
        g.globalAlpha = Math.max(.6, alpha(p));
        g.beginPath(); g.arc(p[5], p[6], picked ? 7 : 3.5, 0, 7); g.fillStyle = paint; g.fill(); g.lineWidth = picked ? 2.5 : 1.5; g.strokeStyle = picked ? "#191c20" : "#fff"; g.stroke();
        dots.push([p[5], p[6], name, p[0]]);
      }
      named.push([name, paint, points.filter(p => p[5] > 0 && p[6] > 0 && p[5] < w && p[6] < h)]);
    }
    // Il nome sulla traccia, dove c'è posto: lontano dagli altri nomi e dal simbolo, che il nome ce l'ha già.
    g.globalAlpha = 1; g.font = "600 11px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    const busy = live.map(p => [x(p.lon), y(p.lat)]);  // a destra del simbolo c'è l'etichetta
    for (const [name, paint, points] of named.reverse()) {
      const text = station(name).name || name, half = g.measureText(text).width / 2 + 5;
      const spot = [.5, .4, .6, .3, .7, .2, .8, .1, .9, 0].map(f => points[Math.floor(f * points.length)]).find(p => p && p[5] > half && p[5] < w - half && p[6] > 26
        && !busy.some(([a, b]) => Math.abs(b - p[6] + 15) < 21 && p[5] + half > a - 12 && p[5] - half < a + 150) && !tags.some(t => Math.abs(t[0] - p[5]) < t[2] + half + 3 && Math.abs(t[1] - p[6] + 15) < 19));
      if (!spot) continue;
      const cx = spot[5], cy = spot[6] - 15;
      g.beginPath(); g.roundRect(cx - half, cy - 8, half * 2, 16, 4); g.fillStyle = paint; g.fill(); g.lineWidth = 1.5; g.strokeStyle = "#fff"; g.stroke();
      g.fillStyle = "#fff"; g.fillText(text, cx, cy + .5);
      tags.push([cx, cy, half, name]);
    }
    g.restore();
  }
  // Il punto toccato, oppure il simbolo di una stazione che ha una traccia
  function hit(px, py, live) {
    chosen = null;
    if (!on) return false;
    const symbol = live.filter(p => p.at && data[p.station.toUpperCase()] && Math.hypot(px - p.at[0], py - p.at[1]) <= 14).pop();
    const tag = symbol ? null : tags.find(t => Math.abs(px - t[0]) <= t[2] + 3 && Math.abs(py - t[1]) <= 12);
    const near = symbol || tag ? null : dots.map(d => [Math.hypot(px - d[0], py - d[1]), d]).filter(([r]) => r <= 10).sort((a, b) => a[0] - b[0])[0];
    if (near && live.some(p => p.at && Math.hypot(px - p.at[0], py - p.at[1]) < 10)) return false;  // si è toccata una stazione senza traccia, che sta sopra
    if (symbol) chosen = { name: symbol.station.toUpperCase(), ts: null };
    else if (tag) chosen = { name: tag[3], ts: null };
    else if (near) chosen = { name: near[1][2], ts: near[1][3] };
    return Boolean(chosen);
  }
  const label = name => { const s = station(name); return s && s.name && s.name.toUpperCase() !== name ? s.name + " (" + name + ")" : name; };
  const WHAT = { vehicle: "Mezzo", foot: "A piedi", fixed: "Postazione fissa", still: "Ferma" };
  const what = s => WHAT[s.role] ? WHAT[s.role] + ": " + s.role_why : "Ancora non si sa come si muove";
  function lines() {  // che cosa scrivere nel riquadro, e dove metterlo
    const live = chosen && station(chosen.name), points = live && on && data[chosen.name], name = chosen && chosen.name;
    if (!live) return null;
    if (!points) return chosen.ts !== null ? null : { name, lat: live.lat, lon: live.lon, color: "#72777f", text: [label(name), what(live), live.located ? "Posizione delle " + clock(live.located) : ""].filter(Boolean) };
    const p = chosen.ts === null ? null : points.find(p => p[0] === chosen.ts);
    if (chosen.ts !== null && !p) return null;
    const color = colors[name] || "#2b3238";
    const how = p && moves[name] ? { vehicle: "in auto", foot: "a piedi" }[moves[name][points.indexOf(p)]] : "";  // solo radio DMR
    if (p) return { name, lat: p[2], lon: p[3], color, text: [label(name),
      p[1] - p[0] >= 120 ? "dalle " + clock(p[0]) + " alle " + clock(p[1]) + " (" + long(p[1] - p[0]) + ")" + (how ? ", arrivata " + how : "") : clock(p[0]) + (how ? " · " + how : "") + " · " + long(Math.max(0, now - p[1])) + " fa"] };
    let way = 0;
    points.forEach((q, i) => { if (i && !q[4]) way += metres(points[i - 1], q); });
    return { name, lat: live.lat, lon: live.lon, color, follow: true, text: [label(name), what(live),
      "Ultima posizione alle " + clock(live.located || points[points.length - 1][1]),
      "Traccia: " + points.length + " punti, circa " + (way / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " km in linea retta fra i punti, dalle " + clock(points[0][0])] };
  }

  // Segui: la mappa si sposta quando arriva una posizione nuova; intanto la si può trascinare per guardare intorno.
  function follow(name) { followed = name; at = ""; showCard(); }
  function showCard() {
    card.hidden = !followed;
    if (!followed) { card.replaceChildren(); card.dataset.name = ""; return; }
    if (card.dataset.name !== followed) {
      const text = document.createElement("span"), stop = document.createElement("button");
      stop.type = "button"; stop.className = "label"; stop.textContent = "Smetti di seguire"; stop.onclick = () => { follow(""); redraw(); };
      card.replaceChildren(text, stop); card.dataset.name = followed;
    }
    const live = station(followed);
    card.firstChild.textContent = "Segui " + label(followed) + (live ? live.located ? " · posizione delle " + clock(live.located) : "" : " · non si vede su questa mappa");
  }
  function target() {  // dove spostare la mappa, o null se non è cambiato niente
    const live = followed && station(followed), where = live ? live.lat + "," + live.lon : at;
    if (!live || where === at) return null;
    at = where;
    return live;
  }

  button.setAttribute("aria-pressed", String(on));
  button.onclick = () => {
    on = !on; localStorage.setItem("mapTracks", on ? "si" : "no"); button.setAttribute("aria-pressed", String(on));
    if (on) load(Boolean(internet)); else chosen = null;
    describe(); redraw();
  };
  select.replaceChildren(...SPANS.map(([s, name]) => new Option(name, s)));
  select.value = span;
  select.onchange = () => { span = Number(select.value); localStorage.setItem("mapTracksWindow", span); load(Boolean(internet)); };

  function touch(px, py, live) {
    const found = live.filter(p => p.at && Math.hypot(px - p.at[0], py - p.at[1]) <= 14).pop();
    if (found) chosen = { name: found.station.toUpperCase(), ts: null };
  }

  return {
    draw, hit, station: touch, lines, follow, target, clear() { chosen = null; }, get followed() { return followed; },
    update(time, net) {
      now = time;
      if (on && (net !== internet || Date.now() - asked >= EVERY)) load(net);
      describe(); showCard();
    },
  };
}
