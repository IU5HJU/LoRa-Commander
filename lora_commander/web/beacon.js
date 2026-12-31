// Beacon di posizione APRS con la frequenza (beacon.py). I dati arrivano da radio.js, con lo stato della radio. Usa $, el e T di motore.js.
"use strict";
(() => {
  const DRAFT = "beaconDraft", FIELDS = ["frequency", "tone", "code", "shift", "source", "every", "path", "symbol", "text"];
  const comma = v => String(v).replace(".", ","), clock = ts => new Date(ts * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
  const ago = (now, ts) => { const m = Math.round((now - ts) / 60); return m < 1 ? "adesso" : m < 90 ? m + (m === 1 ? " minuto fa" : " minuti fa") : Math.round(m / 60) + " ore fa"; };
  let radio = null, filled = false, busy = false;

  function fields() {
    const kind = $("k-tone").value;
    $("k-code-label").hidden = kind === "off"; $("k-code").placeholder = kind === "D" ? "023" : "77,0";
    for (const e of document.querySelectorAll("#beacon .k-point")) e.hidden = $("k-source").value !== "point";
  }
  function fill(b) {
    for (const f of FIELDS) $("k-" + f).value = ["frequency", "code", "shift"].includes(f) ? comma(b[f]) : b[f];
    $("k-on").checked = b.on;
    for (const f of ["lat", "lon"]) $("k-" + f).value = b[f] === null || b[f] === "" ? "" : comma(b[f]);
    fields();
  }
  const written = () => ({ on: $("k-on").checked, lat: $("k-lat").value, lon: $("k-lon").value, ...Object.fromEntries(FIELDS.map(f => [f, $("k-" + f).value])) });
  const degrees = v => v.trim() === "" ? null : Number(v.trim().replace(",", "."));

  function show() {
    const b = radio.beacon, card = radio.cards[0];
    $("beacon").hidden = !card;
    if (!card) return;
    if (!filled) {
      filled = true;
      const back = /^#beacon=(-?[\d.]+),(-?[\d.]+)$/.exec(location.hash);
      let draft = null;
      try { draft = JSON.parse(sessionStorage.getItem(DRAFT)); sessionStorage.removeItem(DRAFT); } catch (e) { /* si parte da ciò che è salvato */ }
      fill(back && draft ? { ...b, ...draft } : b);
      if (back) {
        $("k-source").value = "point"; $("k-lat").value = comma(back[1]); $("k-lon").value = comma(back[2]); fields();
        history.replaceState(null, "", location.pathname);
        $("beacon-message").textContent = "Punto scelto: controlla e premi Salva.";
        $("beacon").scrollIntoView();
      }
    }
    const last = b.last ? " Ultimo invio alle " + clock(b.last) + ", " + ago(radio.now, b.last) + (b.by.length ? ", ripetuto da " + b.by.join(", ") : "") + "." : " Mai trasmesso.";
    const [kind, text] = !b.on ? ["", "Spento." + last] : !radio.radio.tx ? ["warn", "Fermo: la trasmissione della radio è spenta. Si permette in «Taratura e debug»." + last]
      : b.error || b.missing ? ["bad", "Non trasmesso: " + (b.error || b.missing) + "." + last] : ["good", "Acceso, come " + card.callsign + "." + last + " Prossimo alle " + clock(Math.max(b.next, radio.now)) + "."];
    $("beacon-state").textContent = text; $("beacon-state").className = "verdict " + kind;
    $("beacon-packet").textContent = b.packet ? "Pacchetto salvato: " + b.packet : "";
    $("beacon-meshcom").textContent = b.meshcom ? "MeshCom: " + b.meshcom.call + " manda la posizione da sola, ultima " + ago(radio.now, b.meshcom.ts) + ". Si regola sulla scheda, non da qui." : "";
    $("k-now").disabled = busy || !radio.radio.tx || !b.packet;
  }
  async function post(data, done) {
    busy = true; $("k-save").disabled = $("k-now").disabled = true; $("beacon-message").textContent = "";
    try {
      const r = await fetch("api/radio", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }), reply = await r.json();
      $("beacon-message").textContent = r.ok ? done : reply.error;
      if (r.ok) { const now = await fetch("api/radio"); if (now.ok) radio = await now.json(); }
    } catch (e) { $("beacon-message").textContent = "Il programma non risponde."; }
    finally { busy = false; $("k-save").disabled = false; show(); }
  }
  $("k-tone").onchange = $("k-source").onchange = fields;
  $("k-pick").onclick = () => { sessionStorage.setItem(DRAFT, JSON.stringify(written())); location.href = "./#beacon"; };
  $("beacon-form").addEventListener("submit", ev => {
    ev.preventDefault();
    const w = written(), lat = degrees(w.lat), lon = degrees(w.lon);
    if (Number.isNaN(lat) || Number.isNaN(lon)) { $("beacon-message").textContent = "Coordinate non valide: scrivile in gradi, per esempio 43,71100."; return; }
    if (w.on && !radio.beacon.on && !confirm("Accendo il beacon: la radio trasmetterà da sola posizione e frequenza ogni " + w.every + " minuti, e chiunque potrà leggerle, anche su Internet. Continuare?")) return;
    post({ action: "beacon", ...w, lat, lon, every: Number(w.every), path: Number(w.path) }, !w.on ? "Salvato. Il beacon è spento." : radio.radio.tx ? "Salvato: il beacon parte subito." : "Salvato: partirà quando permetti la trasmissione della radio.");
  });
  $("k-now").onclick = () => {
    if (confirm("La radio andrà IN TRASMISSIONE adesso con il pacchetto salvato:\n" + radio.beacon.packet + "\nContinuare?")) post({ action: "beacon_now" }, "Passato alla radio: parte appena la frequenza è libera.");
  };
  document.addEventListener("radio", ev => { radio = ev.detail; if (!busy) show(); });
})();
