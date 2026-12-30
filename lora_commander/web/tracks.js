// Tracce dei mezzi mobili, riprese dalla mappa del reflector di VoLoRa (site/mappa-tracce.js e mappa-app.js): una linea fra i punti,
// un pallino rosso per punto, sfumata con il tempo, e «Segui». I punti li tiene il programma (tracks.py), non il browser.
"use strict";
function TrackLayer(redraw, station) {  // station(nome): la stazione come si vede adesso sulla mappa, se si vede
  const $ = id => document.getElementById(id), button = $("tracks"), select = $("tracks-window"), note = $("tracks-note"), card = $("map-follow");
  const SPANS = [[900, "ultimi 15 minuti"], [3600, "ultima ora"], [21600, "ultime 6 ore"], [86400, "ultime 24 ore"], [604800, "ultimi 7 giorni"]];
  const PALETTE = ["#3b4cc8", "#2e7d32", "#7b1fa2", "#00838f", "#6d4c41", "#c2185b", "#455a64", "#1565c0"];
  const EVERY = 10000, SILENCE = 1800;  // più di mezz'ora senza posizioni: linea tratteggiata, la strada fatta non si sa
  let on = localStorage.getItem("mapTracks") !== "no", span = Number(localStorage.getItem("mapTracksWindow"));
  if (!SPANS.some(([s]) => s === span)) span = 3600;
  let data = {}, internet = null, asked = 0, request = 0, failed = false, now = 0, dots = [], chosen = null, followed = "", at = "";

  const color = name => { let h = 0; for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0; return PALETTE[h % PALETTE.length]; };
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
    if (net !== internet) { data = {}; dots = []; internet = net; }  // sulle mappe solo radio non deve restare niente di Internet
    try {
      const answer = await fetch("api/tracks?seconds=" + span + (net ? "&internet=1" : ""));
      if (!answer.ok) throw new Error(answer.status);
      const found = (await answer.json()).tracks;
      if (mine !== request) return;
      data = found; failed = false;
    } catch (e) { if (mine === request) failed = true; }
    describe(); redraw();
  }
  function describe() {
    const n = shown().length;
    note.hidden = select.hidden = !on;
    note.textContent = failed ? "Tracce non aggiornate" : n === 1 ? "1 stazione si è mossa" : n ? n + " stazioni si sono mosse" : "Nessuna stazione si è mossa";
  }

  // x(lon) e y(lat): dove cade un punto sullo schermo
  function draw(g, x, y, w, h) {
    dots = [];
    g.save(); g.lineJoin = g.lineCap = "round";
    for (const name of shown()) {
      const points = data[name].map(p => [...p, x(p[3]), y(p[2])]), live = station(name), last = points[points.length - 1], paint = color(name);
      if (live.located >= last[1] && metres(last, [0, 0, live.lat, live.lon]) < 200) points.push([live.located, live.located, live.lat, live.lon, 0, x(live.lon), y(live.lat), true]);  // fino al simbolo
      const alpha = p => name === followed ? 1 : .35 + .6 * Math.max(0, 1 - (now - p[1]) / span);
      for (const [width, stroke] of [[name === followed ? 9 : 7, "#fff"], [name === followed ? 6 : 4, paint]])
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
        g.beginPath(); g.arc(p[5], p[6], picked ? 7 : 3.5, 0, 7); g.fillStyle = "#e53935"; g.fill(); g.lineWidth = picked ? 2.5 : 1; g.strokeStyle = picked ? "#191c20" : "#fff"; g.stroke();
        dots.push([p[5], p[6], name, p[0]]);
      }
    }
    g.restore();
  }
  // Il punto toccato, oppure il simbolo di una stazione che ha una traccia
  function hit(px, py, live) {
    chosen = null;
    if (!on) return false;
    const symbol = live.filter(p => p.at && data[p.station.toUpperCase()] && Math.hypot(px - p.at[0], py - p.at[1]) <= 14).pop();
    const near = symbol ? null : dots.map(d => [Math.hypot(px - d[0], py - d[1]), d]).filter(([r]) => r <= 10).sort((a, b) => a[0] - b[0])[0];
    if (symbol) chosen = { name: symbol.station.toUpperCase(), ts: null };
    else if (near) chosen = { name: near[1][2], ts: near[1][3] };
    return Boolean(chosen);
  }
  const label = name => { const s = station(name); return s && s.name && s.name.toUpperCase() !== name ? s.name + " (" + name + ")" : name; };
  function lines() {
    const points = chosen && on && station(chosen.name) && data[chosen.name];
    if (!points) return null;
    const p = chosen.ts === null ? null : points.find(p => p[0] === chosen.ts);
    let way = 0;
    points.forEach((q, i) => { if (i && !q[4]) way += metres(points[i - 1], q); });
    const live = station(chosen.name);
    return { name: chosen.name, text: [label(chosen.name),
      p ? (p[1] - p[0] >= 120 ? "Qui dalle " + clock(p[0]) + " alle " + clock(p[1]) + " (" + long(p[1] - p[0]) + ")" : "Qui alle " + clock(p[0]) + ", " + long(Math.max(0, now - p[1])) + " fa")
        : "Ultima posizione alle " + clock(live.located || points[points.length - 1][1]),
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

  return {
    draw, hit, lines, follow, target, clear() { chosen = null; }, get followed() { return followed; },
    update(time, net) {
      now = time;
      if (on && (net !== internet || Date.now() - asked >= EVERY)) load(net);
      describe(); showCard();
    },
  };
}
