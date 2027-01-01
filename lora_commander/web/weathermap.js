// Mappa meteo fatta con le misure ricevute: un campo di colori, e per la pressione le isobare. La griglia la calcola weathermap.py.
const WeatherField = (redraw, worldX, worldY) => {
  const $ = id => document.getElementById(id), choice = $("field"), note = $("field-note");
  const FIELDS = {
    temp: { name: "Temperatura", unit: "°C", stops: [[-10, "#5b4bcd"], [0, "#4b91ff"], [5, "#3fd0d0"], [10, "#56c956"], [15, "#c9e04a"], [20, "#f2c230"], [30, "#ec7a2c"], [40, "#c42b2b"]] },
    humidity: { name: "Umidità", unit: "%", stops: [[20, "#d9b26a"], [40, "#efe3a0"], [60, "#a9dcc0"], [80, "#4fa8d8"], [100, "#2b4fb0"]] },
    pressure: { name: "Pressione", unit: "hPa", stops: [[985, "#5a4fc0"], [1000, "#4b91ff"], [1013, "#8fd6a8"], [1025, "#f2c230"], [1040, "#d9622b"]], lines: 2 },
  };
  let field = localStorage.getItem("mapField") || "", data = null, image = null, key = "", asked = 0, failed = false;
  if (!FIELDS[field]) field = "";
  const rgb = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
  function color(stops, v) {
    let i = stops.findIndex(s => v <= s[0]);
    if (i < 1) return rgb(stops[i < 0 ? stops.length - 1 : 0][1]);
    const [a, b] = [stops[i - 1], stops[i]], t = (v - a[0]) / (b[0] - a[0]), [p, q] = [rgb(a[1]), rgb(b[1])];
    return p.map((c, n) => Math.round(c + (q[n] - c) * t));
  }
  // Un pixel per quadretto, con le righe già nella proiezione della mappa: lo zoom lo fa il browser, sfumando.
  function prepare() {
    const info = data && data.fields[field], grid = info && info.grid;
    image = null;
    if (!grid) return;
    const values = new Map(grid.cells.map(([j, i, v]) => [j + "," + i, v])), js = grid.cells.map(c => c[0]), is = grid.cells.map(c => c[1]);
    const j0 = Math.min(...js), j1 = Math.max(...js), i0 = Math.min(...is), i1 = Math.max(...is), step = grid.step, half = step / 2;
    const c = document.createElement("canvas"); c.width = i1 - i0 + 1; c.height = j1 - j0 + 1;
    const pen = c.getContext("2d"), pixels = pen.createImageData(c.width, c.height);
    const north = worldY(j1 * step + half, 10), south = worldY(j0 * step - half, 10);
    const rows = Array.from({ length: j1 - j0 + 1 }, (_, n) => worldY((j0 + n) * step, 10));
    for (let y = 0; y < c.height; y++) {
      const at = north + (y + .5) * (south - north) / c.height;
      let near = 0; rows.forEach((v, n) => { if (Math.abs(v - at) < Math.abs(rows[near] - at)) near = n; });
      for (let x = 0; x < c.width; x++) {
        const v = values.get(j0 + near + "," + (i0 + x));
        if (v !== undefined) pixels.data.set([...color(FIELDS[field].stops, v), 255], 4 * (y * c.width + x));
      }
    }
    pen.putImageData(pixels, 0, 0);
    image = { canvas: c, north: j1 * step + half, south: j0 * step - half, west: i0 * step - half, east: i1 * step + half, lines: FIELDS[field].lines ? isolines(values, step, FIELDS[field].lines) : [] };
  }
  // Linee di uguale valore: in ogni quadrato fra quattro valori vicini, i tratti che lo attraversano.
  function isolines(values, step, every) {
    const out = new Map();
    for (const [name, a] of values) {
      const [j, i] = name.split(",").map(Number), corner = [[j, i, a], [j, i + 1], [j + 1, i + 1], [j + 1, i]];
      for (const c of corner.slice(1)) c.push(values.get(c[0] + "," + c[1]));
      if (corner.some(c => c[2] === undefined)) continue;
      const all = corner.map(c => c[2]);
      for (let level = Math.ceil(Math.min(...all) / every) * every; level <= Math.max(...all); level += every) {
        const cut = [];
        corner.forEach((p, n) => { const q = corner[(n + 1) % 4]; if ((p[2] < level) !== (q[2] < level)) { const t = (level - p[2]) / (q[2] - p[2]); cut.push([(p[0] + (q[0] - p[0]) * t) * step, (p[1] + (q[1] - p[1]) * t) * step]); } });
        for (let n = 0; n + 1 < cut.length; n += 2) out.set(level, [...(out.get(level) || []), [cut[n], cut[n + 1]]]);
      }
    }
    return [...out];
  }
  async function load(internet) {
    asked = Date.now();
    try {
      const r = await fetch("api/weathermap" + (internet ? "?internet=1" : ""));
      if (!r.ok) throw 0;
      data = await r.json(); failed = false;
    } catch { failed = true; }
    prepare(); redraw();
  }
  function tell() {
    note.hidden = !field;
    if (!field) return;
    const f = FIELDS[field], info = data && data.fields[field], text = document.createElement("div"), row = document.createElement("div");
    const metar = info ? info.used.filter(s => s.metar).length : 0, fixed = info ? info.used.filter(s => s.error !== undefined) : [];
    text.textContent = f.name + ": " + (!info ? failed ? "calcolo non riuscito" : "calcolo…" : !info.grid ? "servono almeno 3 stazioni fresche, ce ne sono " + info.used.length
      : info.used.length + " stazioni" + (metar ? ", " + metar + " METAR" : ", nessun METAR") + (fixed.length ? ", " + (fixed.length === 1 ? "1 corretta" : fixed.length + " corrette") : "") + (info.discarded.length ? "; " + info.discarded.length + " escluse perché troppo diverse dalle vicine" : ""));
    text.title = info ? [...info.discarded.map(s => "Esclusa " + s.station + ": " + s.value + ", attorno " + s.expected), ...fixed.map(s => "Corretta " + s.station + ": " + s.value + ", segnava " + Math.round((s.value + s.error) * 10) / 10)].join("\n") : "";
    for (const [v, c] of f.stops) { const e = document.createElement("span"), i = document.createElement("i"); i.style.background = c; e.append(i, v + (v === f.stops[f.stops.length - 1][0] ? " " + f.unit : "")); row.append(e); }
    note.replaceChildren(text, row);
  }
  choice.replaceChildren(new Option("Mappa meteo: spenta", ""), ...Object.entries(FIELDS).map(([id, f]) => new Option("Mappa meteo: " + f.name.toLowerCase(), id)));
  choice.value = field;
  choice.onchange = () => { field = choice.value; localStorage.setItem("mapField", field); prepare(); redraw(); };
  return {
    draw(g, zoom, left, top, internet, off) {
      tell();
      if (!field) return;
      if (key !== internet + off) { key = internet + off; asked = 0; }
      if (Date.now() - asked > 60000) load(internet);
      if (!image) return;
      const x = lon => worldX(lon, zoom) - left, y = lat => worldY(lat, zoom) - top;
      g.save(); g.globalAlpha = .5; g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
      g.drawImage(image.canvas, x(image.west), y(image.north), x(image.east) - x(image.west), y(image.south) - y(image.north));
      g.globalAlpha = 1; g.lineWidth = 1.5; g.strokeStyle = g.fillStyle = "#1c2f4f"; g.font = "700 11px system-ui, sans-serif"; g.textAlign = "center";
      for (const [level, parts] of image.lines) {
        g.beginPath();
        for (const [a, b] of parts) { g.moveTo(x(a[1]), y(a[0])); g.lineTo(x(b[1]), y(b[0])); }
        g.stroke();
        const [lat, lon] = parts[Math.floor(parts.length / 2)][0];
        g.save(); g.lineWidth = 4; g.strokeStyle = "#fff"; g.strokeText(level, x(lon), y(lat) + 4); g.fillText(level, x(lon), y(lat) + 4); g.restore();
      }
      g.restore();
    },
  };
};
