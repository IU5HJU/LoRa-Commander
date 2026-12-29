// Bollettini via radio nella pagina Motore: che cosa manda il ponte, che cosa ha ricevuto la centrale, Tempo Reale.
"use strict";
const LoRaBulletins = (() => {
  const box = $("bulletin-live");
  let until = 0;  // appena cambiato: si aspetta che lo stato lo confermi
  box.onchange = async () => {
    until = Date.now() + 4000; $("bulletin-message").textContent = "";
    try {
      const r = await fetch("api/bulletins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ live: box.checked }) });
      if (!r.ok) throw new Error();
    } catch (e) { $("bulletin-message").textContent = "Non cambiato: il programma non risponde."; until = 0; }
  };
  const kilo = n => n < 1000 ? n + " byte" : (n / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " KB";
  function lines(b, s) {
    if (b.role === "bridge") return [b.tx ? "" : "PROVA: prepara i pacchetti ma non trasmette nulla.",
      (b.tx ? "Mandati " : "Preparati ") + b.count + " pacchetti, " + kilo(b.size) + (b.tx ? " · canale occupato al " : " · occuperebbero il canale al ") + Math.round(b.busy * 100) + "% negli ultimi 10 minuti, calcolato a " + b.speed + " bit/s",
      b.next ? "Prossimo bollettino " + (b.next > s.now ? "fra " + Math.ceil((b.next - s.now) / 60) + " min" : "adesso") : "Tempo Reale acceso"];
    const refused = Object.entries(b.refused).map(([why, n]) => n + " " + why).join(", ");
    return [b.heard ? "Dal ponte " + b.bridge + ", bollettino di " + T.age(s.now - b.heard) : "Ancora nessun bollettino",
      "idrometri: " + b.rivers + ", operatori: " + b.operators + ", terremoti: " + b.quakes + (b.missing ? " · pacchetti mancanti: " + b.missing + (b.tx ? " (richiesti)" : "") : ""),
      refused ? "⚠ Scartati: " + refused : ""];
  }
  function show(s) {
    const boards = s.bulletins.boards;
    $("bulletins").hidden = !boards.length;
    $("bulletin-live-row").hidden = !boards.some(b => b.role === "bridge");
    if (Date.now() > until) box.checked = s.bulletins.live;
    put("bulletin-boards", boards.map(b => el("div", "panel bulletin",
      el("div", "title", (b.role === "bridge" ? "Ponte " : "Centrale ") + b.callsign), ...lines(b, s).filter(Boolean).map(t => el("div", "label", t)),
      el("pre", "", b.last.slice(-8).reverse().map(([ts, text]) => new Date(ts * 1000).toLocaleTimeString("it-IT") + "  " + text).join("\n") || "Nessun pacchetto."))));
  }
  return { show };
})();
