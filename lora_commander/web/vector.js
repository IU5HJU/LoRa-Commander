// Disegna la mappa di zona dalle tessere vettoriali (formato Mapbox Vector Tile, schema Protomaps 4). Senza librerie.
// La mappa si prepara su una tela nascosta, un po' più grande della finestra; mentre si trascina si sposta quella.
"use strict";
window.VectorMap = function (changed) {
  const base = document.createElement("canvas"), g = base.getContext("2d");
  const tiles = new Map(), MARGIN = .25;
  let drawn = null, timer = 0;

  // ---- lettura della tessera ----
  function reader(bytes) {
    let at = 0;
    const varint = () => { let v = 0, m = 1, b; do { b = bytes[at++]; v += (b & 127) * m; m *= 128; } while (b > 127); return v; };
    return {
      get more() { return at < bytes.length; }, varint,
      field() { const k = varint(); return [Math.floor(k / 8), k & 7]; },
      block() { const n = varint(), b = bytes.subarray(at, at + n); at += n; return b; },
      skip(type) { if (type === 0) varint(); else if (type === 2) { const n = varint(); at += n; } else at += type === 1 ? 8 : 4; },
      fixed(n) { const v = new DataView(bytes.buffer, bytes.byteOffset + at, n); at += n; return n === 8 ? v.getFloat64(0, true) : v.getFloat32(0, true); },
    };
  }
  const text = new TextDecoder();
  function value(bytes) {
    const r = reader(bytes);
    let v = null;
    while (r.more) {
      const [f, t] = r.field();
      if (f === 1) v = text.decode(r.block()); else if (f === 2) v = r.fixed(4); else if (f === 3) v = r.fixed(8);
      else if (f === 6) { const n = r.varint(); v = n % 2 ? -(n + 1) / 2 : n / 2; }
      else if (f === 7) v = r.varint() === 1; else if (f === 4 || f === 5) v = r.varint(); else r.skip(t);
    }
    return v;
  }
  function lines(bytes, scale) {  // elenco di linee, ognuna [x0, y0, x1, y1, ...]
    const r = reader(bytes), out = [];
    let x = 0, y = 0, line = null;
    while (r.more) {
      const c = r.varint(), op = c & 7;
      if (op === 7) { if (line) line.closed = true; continue; }
      for (let n = c >> 3; n > 0; n--) {
        const a = r.varint(), b = r.varint();
        x += (a >> 1) ^ -(a & 1); y += (b >> 1) ^ -(b & 1);
        if (op === 1) out.push(line = []);
        if (line) line.push(x * scale, y * scale);
      }
    }
    return out;
  }
  function eachFeature(bytes, use) {
    const r = reader(bytes);
    while (r.more) {
      const [f, t] = r.field();
      if (f !== 3) { r.skip(t); continue; }
      const l = reader(r.block()), keys = [], values = [], features = [];
      let name = "", extent = 4096;
      while (l.more) {
        const [lf, lt] = l.field();
        if (lf === 1) name = text.decode(l.block()); else if (lf === 2) features.push(l.block());
        else if (lf === 3) keys.push(text.decode(l.block())); else if (lf === 4) values.push(value(l.block()));
        else if (lf === 5) extent = l.varint(); else l.skip(lt);
      }
      for (const bytes of features) {
        const q = reader(bytes), p = {};
        let type = 0, shape = null;
        while (q.more) {
          const [qf, qt] = q.field();
          if (qf === 2) { const tags = reader(q.block()); while (tags.more) { const k = keys[tags.varint()]; p[k] = values[tags.varint()]; } }
          else if (qf === 3) type = q.varint(); else if (qf === 4) shape = q.block(); else q.skip(qt);
        }
        if (shape) use(name, type, p, lines(shape, 4096 / extent));
      }
    }
  }

  // ---- stile ----
  const FILL = {  // nell'ordine in cui si disegna
    earth: "#f7f4ec", farmland: "#f3efdc", residential: "#ebe7e0", industrial: "#e6e1e6", public: "#f0e2dc", green: "#d9ebc6",
    forest: "#c3dcae", sand: "#f3e9c4", rock: "#e3dfd8", airport: "#e2e4ec", water: "#a9cfe6", building: "#d8cfc4",
  };
  const KIND = {
    farmland: "farmland", orchard: "farmland", residential: "residential", urban_area: "residential", industrial: "industrial", commercial: "industrial", railway: "industrial", military: "industrial",
    hospital: "public", school: "public", university: "public", college: "public", park: "green", garden: "green", grass: "green", meadow: "green", golf_course: "green",
    recreation_ground: "green", cemetery: "green", scrub: "green", grassland: "green", wetland: "green", forest: "forest", wood: "forest",
    beach: "sand", sand: "sand", bare_rock: "rock", barren: "rock", glacier: "rock", aerodrome: "airport",
  };
  // [colore, bordo, zoom minimo, larghezza in punti a zoom 8, 12, 16, tratteggio]
  const LINE = {
    boundary: ["#9a86b8", null, 0, 1, 1.5, 2, [6, 4]], stream: ["#a9cfe6", null, 12, .4, .6, 2], river: ["#a9cfe6", null, 7, .8, 2, 6],
    ferry: ["#7fa9c9", null, 8, .8, 1, 1.5, [6, 5]], path: ["#b08a5e", null, 13, .4, .6, 1.4, [4, 3]], track: ["#b08a5e", null, 12.5, .4, .7, 2, [7, 3]],
    runway: ["#c4c8d6", null, 10, 1, 3, 20], minor: ["#fff", "#c9c2b6", 11.5, .4, 1, 7], medium: ["#fff6c4", "#c7b98a", 9.5, .6, 2.2, 10],
    major: ["#ffe08a", "#c9a24a", 7, 1, 3.2, 12], highway: ["#f59a6a", "#b85f35", 0, 1.8, 4.2, 14], rail: ["#8c8c94", null, 9, .6, 1.2, 2.2],
  };
  function roadStyle(p) {
    const d = p.kind_detail || "";
    if (p.kind === "highway") return "highway";
    if (p.kind === "major_road") return /^(trunk|primary)/.test(d) ? "major" : "medium";
    if (p.kind === "minor_road") return p.service || d === "service" ? "path_service" : "minor";
    if (p.kind === "path") return d === "track" ? "track" : "path";
    if (p.kind === "rail" || p.kind === "aerialway") return "rail";
    if (p.kind === "ferry") return "ferry";
    return p.kind === "aeroway" ? "runway" : null;
  }
  // Punti utili in emergenza: [sigla, colore, zoom minimo, si scrive anche il nome da zoom]
  const POI = {
    hospital: ["H", "#c62828", 10.5, 13], clinic: ["+", "#c62828", 14, 15], pharmacy: ["+", "#2e7d32", 15, 16], fire_station: ["VF", "#b71c1c", 11.5, 14], police: ["P", "#1a3f8b", 13, 15],
    townhall: ["C", "#5d4037", 13, 15], aerodrome: ["A", "#4a5a8a", 9.5, 11], helipad: ["E", "#4a5a8a", 12, 15], station: ["T", "#455a64", 12.5, 14], train_station: ["T", "#455a64", 12.5, 14],
    school: ["S", "#8d6e63", 15, 16], peak: ["▲", "#6d4c41", 11.5, 12], alpine_hut: ["R", "#6d4c41", 12, 13],
  };

  function build(bytes) {
    const fills = {}, strokes = {}, labels = [];
    const add = (group, key, shape, close) => {
      const path = group[key] || (group[key] = new Path2D());
      for (const l of shape) {
        path.moveTo(l[0], l[1]);
        for (let i = 2; i < l.length; i += 2) path.lineTo(l[i], l[i + 1]);
        if (close) path.closePath();
      }
    };
    eachFeature(bytes, (layer, type, p, shape) => {
      const name = p["name:it"] || p.name;
      if (type === 3) {
        const key = layer === "earth" || layer === "water" ? layer : layer === "buildings" ? "building" : KIND[p.kind];
        if (key) add(fills, key, shape, true);
      } else if (type === 2) {
        const key = layer === "roads" ? roadStyle(p) : layer === "boundaries" ? "boundary" : layer !== "water" ? null : p.kind_detail === "river" || p.kind_detail === "canal" ? "river" : "stream";
        if (!key) return;
        add(strokes, key === "path_service" ? "minor" : key, shape, false);
        if (layer === "boundaries") return;
        const line = shape.reduce((a, b) => b.length > a.length ? b : a, []);
        const ref = layer === "roads" && (key === "highway" || key === "major" || key === "medium") && (p.shield_text || p.ref);
        if (ref) labels.push({ kind: "ref", text: String(ref).split(";")[0], line, rank: key === "highway" ? 60 : key === "major" ? 50 : 30, from: key === "highway" ? 8 : key === "major" ? 10 : 11.5 });
        if (name && (layer === "water" || key !== "highway")) labels.push({ kind: "line", water: layer === "water", text: name, line, rank: layer === "water" ? 20 : 10, from: layer === "water" ? (key === "river" ? 10 : 14) : key === "path" || key === "track" ? 16.5 : key === "minor" || key === "path_service" ? 15.5 : 14.5 });
      } else if (type === 1 && shape.length) {
        const [x, y] = shape[0];
        if (layer === "places" && name && p.kind !== "country") {
          const d = p.kind_detail, population = p.population || 0;
          const small = p.kind === "neighbourhood" || p.kind === "macrohood" || /hamlet|isolated|farm|locality|allot|quarter|neighbour/.test(d || "");
          const size = p.kind === "region" ? 3 : d === "city" || population > 80000 ? 2 : small ? 0 : 1;
          labels.push({ kind: "place", text: name, x, y, size, region: p.kind === "region", rank: 100 + size * 100 + Math.min(99, Math.log2(population + 1) * 5),
            from: p.kind === "region" ? 5 : size === 2 ? 5 : size === 1 ? (population > 15000 ? 9 : population > 4000 ? 10 : 11) : d === "hamlet" || d === "village" ? 12.5 : 13.5, to: p.kind === "region" ? 8 : 18 });
        } else if (layer === "pois" && POI[p.kind]) labels.push({ kind: "poi", text: name || "", x, y, rank: 90 - POI[p.kind][2], from: POI[p.kind][2], poi: POI[p.kind] });
      }
    });
    return { fills, strokes, labels };
  }

  // ---- tessere ----
  function get(z, x, y) {
    const key = z + "/" + x + "/" + y;
    let t = tiles.get(key);
    if (t) { tiles.delete(key); tiles.set(key, t); return t; }  // la più usata resta
    t = { ready: false, data: null };
    tiles.set(key, t);
    fetch("tiles/" + key).then(r => r.ok ? r.arrayBuffer() : r.status === 404 ? null : Promise.reject())
      .then(b => { t.data = b && build(new Uint8Array(b)); t.ready = true; drawn = null; changed(); })
      .catch(() => { t.ready = true; setTimeout(() => { if (tiles.get(key) === t) tiles.delete(key); drawn = null; changed(); }, 5000); });
    while (tiles.size > 90) tiles.delete(tiles.keys().next().value);
    return t;
  }

  const width = ([, , , a, b, c], z) => z <= 8 ? a * 2 ** ((z - 8) / 2) : z <= 12 ? a * (b / a) ** ((z - 8) / 4) : b * (c / b) ** ((z - 12) / 4);

  // Prepara la tela: w x h punti, left/top = angolo in punti del mondo a questo zoom.
  function render(pack, zoom, w, h, left, top, dpr) {
    base.width = Math.round(w * dpr); base.height = Math.round(h * dpr);
    const z = Math.max(pack.minzoom, Math.min(pack.maxzoom, Math.floor(zoom) - 1)), size = 256 * 2 ** (zoom - z), n = 2 ** z, k = size / 4096;
    const shown = [];
    for (let ty = Math.max(0, Math.floor(top / size)); ty <= Math.min(n - 1, Math.floor((top + h) / size)); ty++)
      for (let tx = Math.max(0, Math.floor(left / size)); tx <= Math.min(n - 1, Math.floor((left + w) / size)); tx++) {
        const t = get(z, tx, ty);
        if (t.data) shown.push({ data: t.data, x: tx * size - left, y: ty * size - top });
      }
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = "#e9e6df"; g.fillRect(0, 0, base.width, base.height);
    // Uno strato alla volta su tutte le tessere: così i bordi di una non coprono le strade di quella vicina.
    const each = (group, key, paint) => { for (const t of shown) { const path = t.data[group][key]; if (path) { g.setTransform(dpr * k, 0, 0, dpr * k, dpr * t.x, dpr * t.y); paint(path); } } };
    for (const key in FILL) if (key !== "building" || zoom >= 14) { g.fillStyle = FILL[key]; each("fills", key, path => g.fill(path, "evenodd")); }
    g.lineJoin = "round";
    const visible = Object.keys(LINE).filter(key => zoom >= LINE[key][2]);
    for (const border of [true, false])
      for (const key of visible) {
        const s = LINE[key], px = width(s, zoom);
        if (border && (!s[1] || px < 2)) continue;
        g.strokeStyle = border ? s[1] : !s[1] || px >= 2 ? s[0] : s[1];
        g.lineWidth = (border ? px + 1.6 : px) / k; g.lineCap = s[6] ? "butt" : "round";
        g.setLineDash((s[6] || []).map(v => v / k));
        each("strokes", key, path => g.stroke(path));
      }
    g.setLineDash([]);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawLabels(shown, zoom, k, w, h);
  }

  function drawLabels(shown, zoom, k, w, h) {
    const all = [], boxes = [], seen = new Map();
    for (const t of shown) for (const l of t.data.labels) if (zoom >= l.from && zoom < (l.to || 99)) all.push([l, t]);
    all.sort((a, b) => b[0].rank - a[0].rank);
    const free = (x, y, bw, bh) => {
      const b = [x - bw / 2 - 2, y - bh / 2 - 1, x + bw / 2 + 2, y + bh / 2 + 1];
      if (b[2] < 0 || b[3] < 0 || b[0] > w || b[1] > h || boxes.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1])) return false;
      boxes.push(b); return true;
    };
    const write = (label, x, y, color) => { g.lineWidth = 3; g.strokeStyle = "rgba(255,255,255,.9)"; g.lineJoin = "round"; g.strokeText(label, x, y); g.fillStyle = color; g.fillText(label, x, y); };
    g.textAlign = "center"; g.textBaseline = "middle";
    const near = (key, x, y, distance) => {  // stessa scritta già vicina: capita fra tessere confinanti
      const list = seen.get(key) || [];
      if (list.some(p => Math.hypot(p[0] - x, p[1] - y) < distance)) return true;
      list.push([x, y]); seen.set(key, list); return false;
    };
    for (const [l, t] of all) {
      if (l.kind === "place") {
        const x = t.x + l.x * k, y = t.y + l.y * k, px = [11, 13, 16, 15][l.size] + (zoom > 12 && l.size ? 2 : 0);
        g.font = (l.size ? "600 " : "500 ") + px + "px system-ui, sans-serif";
        const label = l.region ? l.text.toUpperCase() : l.text;
        if (free(x, y, g.measureText(label).width, px + 2) && !near(label, x, y, 60)) write(label, x, y, l.region ? "#7a6a94" : l.size ? "#22262b" : "#4d555e");
      } else if (l.kind === "poi") {
        const x = t.x + l.x * k, y = t.y + l.y * k, [sign, color, , names] = l.poi;
        if (!free(x, y, 16, 16)) continue;
        g.fillStyle = color; g.beginPath(); g.arc(x, y, 8, 0, 7); g.fill(); g.lineWidth = 1.5; g.strokeStyle = "#fff"; g.stroke();
        g.fillStyle = "#fff"; g.font = "700 " + (sign.length > 1 ? 8 : 10) + "px system-ui, sans-serif"; g.fillText(sign, x, y + .5);
        g.font = "500 11px system-ui, sans-serif";
        if (l.text && zoom >= names && free(x, y + 16, g.measureText(l.text).width, 12)) write(l.text, x, y + 16, color);
      } else {
        // si scrive a metà del tratto più lungo
        let best = 0, sx = 0, sy = 0, angle = 0;
        for (let i = 2; i < l.line.length; i += 2) {
          const dx = l.line[i] - l.line[i - 2], dy = l.line[i + 1] - l.line[i - 1], d = Math.hypot(dx, dy);
          if (d > best) { best = d; sx = l.line[i - 2] + dx / 2; sy = l.line[i - 1] + dy / 2; angle = Math.atan2(dy, dx); }
        }
        const x = t.x + sx * k, y = t.y + sy * k;
        if (l.kind === "ref") {
          g.font = "600 10px system-ui, sans-serif";
          const tw = g.measureText(l.text).width + 6;
          if (tw > 60 || !free(x, y, tw, 14) || near(l.text, x, y, 160)) continue;
          g.fillStyle = l.rank === 60 ? "#1d7a3c" : "#2b5fa8"; g.fillRect(x - tw / 2, y - 7, tw, 14); g.fillStyle = "#fff"; g.fillText(l.text, x, y + .5);
        } else {
          g.font = (l.water ? "italic " : "") + "500 11px system-ui, sans-serif";
          const tw = g.measureText(l.text).width, bw = Math.abs(Math.cos(angle)) * tw + 10, bh = Math.abs(Math.sin(angle)) * tw + 10;
          let length = 0;
          for (let i = 2; i < l.line.length; i += 2) length += Math.hypot(l.line[i] - l.line[i - 2], l.line[i + 1] - l.line[i - 1]);
          if (length * k < tw * .8 || !free(x, y, bw, bh) || near(l.text, x, y, 260)) continue;
          if (angle > Math.PI / 2) angle -= Math.PI; else if (angle < -Math.PI / 2) angle += Math.PI;
          g.save(); g.translate(x, y); g.rotate(angle); write(l.text, 0, 0, l.water ? "#2f6f99" : "#5a4f42"); g.restore();
        }
      }
    }
  }

  // Disegna su `target` la parte visibile. Se la vista è cambiata usa subito la tela vecchia e la rifà appena ci si ferma.
  return {
    draw(target, pack, zoom, w, h, left, top, dpr) {
      const mx = Math.round(w * MARGIN), my = Math.round(h * MARGIN);
      const refresh = () => { drawn = { zoom, left: left - mx, top: top - my, w: w + 2 * mx, h: h + 2 * my, dpr }; render(pack, zoom, drawn.w, drawn.h, drawn.left, drawn.top, dpr); };
      const same = drawn && drawn.zoom === zoom && drawn.dpr === dpr && drawn.w === w + 2 * mx && drawn.h === h + 2 * my;
      const inside = same && left >= drawn.left && top >= drawn.top && left + w <= drawn.left + drawn.w && top + h <= drawn.top + drawn.h;
      if (!drawn) refresh();
      else if (!inside) { clearTimeout(timer); timer = setTimeout(() => { drawn = null; changed(); }, 120); }
      const f = 2 ** (zoom - drawn.zoom);
      target.fillStyle = "#e9e6df"; target.fillRect(0, 0, w, h);
      target.drawImage(base, drawn.left * f - left, drawn.top * f - top, drawn.w * f, drawn.h * f);
    },
  };
};
