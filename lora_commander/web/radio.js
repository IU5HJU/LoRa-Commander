// Taratura e debug della radio APRS: livelli audio, porte seriali e CAT. Usa $, el, put e T di motore.js.
"use strict";
(() => {
  const box = $("tuning"), SCALE = 150;
  const judge = n => n < 5 ? ["bad", "troppo basso"] : n < 30 ? ["warn", "un po' basso"] : n <= 90 ? ["good", "giusto"] : n <= 110 ? ["warn", "un po' alto"] : ["bad", "troppo alto"];
  const ROLE = { cat: "porta CAT (Enhanced)", ptt: "porta Standard, di solito per il PTT" };
  let radio = null, filled = false, busy = false, timer = 0, moving = false;

  function meter(level, big) {
    const mark = el("i"), bar = el("div", big ? "meter big" : "meter", mark);
    mark.style.left = Math.min(100, Math.max(0, level / SCALE * 100)).toFixed(1) + "%";
    bar.setAttribute("role", "img"); bar.setAttribute("aria-label", "livello " + level);
    return bar;
  }
  const say = (id, kind, text) => { if ($(id).textContent !== text) $(id).textContent = text; $(id).className = "verdict " + kind; };
  const megahertz = f => (f / 1e6).toFixed(3) + " MHz";

  function audio() {  // il giudizio si dà sui pacchetti, non sul silenzio
    const a = radio.audio;
    if (!radio.cards.length) return ["", "Nessuna radio con scheda audio nel config.json."];
    if (!a || radio.now - a.ts > 6) return ["bad", "Dire Wolf non dà dati: l'ascolto dalla radio è fermo."];
    const recent = a.packets.filter(p => radio.now - p.ts < 600).map(p => p.level).sort((x, y) => x - y);
    if (!recent.length) return ["", "Nessun pacchetto negli ultimi 10 minuti: aspetto il prossimo per giudicare."];
    const level = recent[Math.floor(recent.length / 2)], [kind, word] = judge(level);
    return [kind, "Livello " + level + ": " + word + (level < 30 ? ". Alza l'uscita audio." : level > 90 ? ". Abbassa l'uscita audio." : ".") + " Valore tipico di " + recent.length + (recent.length === 1 ? " pacchetto." : " pacchetti.")];
  }
  function cat() {
    const c = radio.cat;
    if (c.status === "off") return ["", "Nessun CAT: la frequenza si sceglie sulla radio."];
    if (c.status === "lent") return ["", "Il CAT è in uso per il PTT: la frequenza non si legge."];
    if (c.status === "online") return c.frequency === 144800000 ? ["good", "Radio collegata: " + megahertz(c.frequency) + ", " + c.mode] : ["warn", "Radio collegata: " + megahertz(c.frequency) + ", " + c.mode + ". L'APRS è a 144.800 MHz."];
    return c.status === "offline" ? ["bad", c.error] : ["", "Collegamento in corso…"];
  }

  const PTT = { none: "senza PTT", RTS: "PTT su RTS", DTR: "PTT su DTR", "RTS DTR": "PTT su RTS e DTR", CAT: "PTT via CAT", CM108: "PTT CM108", VOX: "VOX" };
  function set() {
    const r = radio.radio, port = radio.ports.find(p => p.path === r.port);
    return [r.tx ? "warn" : "", (r.tx ? "Riceve e TRASMETTE" : "Solo ricezione, non trasmette") + ": " + PTT[r.ptt] + (r.port ? port ? ", " + port.device : ", porta non collegata" : "") + "."];
  }
  function show() {
    const [, heard] = audio(), [, rig] = cat(), row = (title, text, ...more) => el("div", "", el("div", "body", el("div", "title", title), el("div", "label muted", text)), ...more);
    if (!$("radio").firstChild) {
      const open = el("button", "go quiet", "Taratura e debug"); open.type = "button"; open.onclick = start;
      const line = row("", "", open); line.querySelector(".title").id = "radio-audio"; line.querySelector(".label").id = "radio-cat";
      $("radio").append(line);
    }
    $("radio-audio").textContent = heard; $("radio-cat").textContent = rig;
    if (!box.open) return;
    say("level-verdict", ...audio()); say("cat-state", ...cat()); say("radio-state", ...set());
    const a = radio.audio, fresh = a && radio.now - a.ts <= 6;
    if (!moving) { const v = radio.volume; $("volume").disabled = !v; if (v) $("volume").value = v.percent; $("volume-text").textContent = v ? loud(v.percent, v.db) : "non regolabile da qui"; }
    put("level-live", fresh ? [meter(a.live, true)] : []);
    put("level-packets", fresh ? a.packets.slice().reverse().map(p => el("div", "packet", el("div", "label", p.call), meter(p.level), el("div", "label", p.level + " " + judge(p.level)[1]))) : []);
    put("ports", [...radio.cards.map(c => row("Audio: scheda " + c.card, c.board + (fresh ? " · " + a.rate.toFixed(1) + " kHz, " + a.errors + " errori" : " · ferma"))),
      ...radio.ports.map(p => row(p.device, [p.product, ROLE[p.role], p.radio && "stessa interfaccia dell'audio", radio.cat.config && radio.cat.config.port === p.path && "in uso per il CAT", radio.radio.port === p.path && "scelta per il PTT"].filter(Boolean).join(" · "))),
      ...(radio.ports.length ? [] : [el("div", "empty", "Nessuna porta seriale USB.")])]);
    const log = $("radio-log"), text = a ? a.log.join("\n") : "", low = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
    if (log.textContent !== text) { log.textContent = text; if (low) log.scrollTop = log.scrollHeight; }
  }

  function option(value, text) { const o = el("option", "", text); o.value = value; return o; }
  function serial() { $("radio-port-label").hidden = !$("radio-ptt").value.match(/RTS|DTR/); }
  function fillRadio() {
    const r = radio.radio, now = radio.cards[0], best = radio.ports.find(p => p.path === r.port) || radio.ports.find(p => p.role === "ptt") || radio.ports.find(p => p.radio);
    $("radio-card").replaceChildren(...[...new Set([...(now ? [now.card] : []), ...radio.inputs])].map(c => option(c, c + (radio.inputs.includes(c) ? "" : " (non collegata)"))));
    if (now) $("radio-card").value = now.card;
    $("radio-port").replaceChildren(...radio.ports.map(p => option(p.path, p.device + (p.role === "ptt" ? " (Standard)" : p.role === "cat" ? " (Enhanced)" : ""))));
    if (best) $("radio-port").value = best.path;
    $("radio-ptt").value = r.ptt; $("radio-tx").checked = r.tx; serial();
    $("radio-tx-text").textContent = "Permetti la trasmissione: chi apre la pagina potrà inviare messaggi APRS" + (now ? " come " + now.callsign : "") + ", e a chi ci scrive parte da sola la ricevuta";
  }
  async function fill() {
    fillRadio();
    const r = await (await fetch("api/radio/models")).json(), brands = {}, c = radio.cat.config;
    for (const m of r.models) (brands[m.brand] = brands[m.brand] || []).push(m);
    $("cat-model").replaceChildren(option("", r.models.length ? "Scegli…" : "Hamlib non è installato"), ...Object.keys(brands).sort().map(b => { const g = el("optgroup", "", ...brands[b].map(m => option(m.id, b + " " + m.name))); g.label = b; return g; }));
    $("cat-speed").replaceChildren(...r.speeds.map(s => option(s, s + " baud")));
    const usable = radio.ports.filter(p => p.role !== "ptt");
    $("cat-port").replaceChildren(...usable.map(p => option(p.path, p.device + (p.role === "cat" ? " (CAT)" : ""))));
    const best = usable.find(p => c && p.path === c.port) || usable.find(p => p.role === "cat") || usable.find(p => p.radio);
    if (best) $("cat-port").value = best.path;
    $("cat-speed").value = c ? c.speed : 38400;
    if (c) $("cat-model").value = c.model;
    filled = true;
  }
  async function post(data, waiting, note = "cat-message") {
    busy = true; buttons(); $(note).textContent = waiting;
    try {
      const r = await fetch("api/radio", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }), reply = await r.json();
      $(note).textContent = r.ok ? "" : reply.error;
      return r.ok ? reply : null;
    } catch (e) { $(note).textContent = "Il programma non risponde."; return null; }
    finally { busy = false; buttons(); load(); }
  }
  const buttons = () => { for (const id of ["cat-search", "cat-save", "cat-off", "radio-save", "radio-test", "packet-test"]) $(id).disabled = busy; };
  const result = (kind, text) => { $("volume-message").hidden = false; say("volume-message", kind, text); };
  const loud = (p, db) => p + "%" + (db === null || db === undefined ? "" : " · " + db.toFixed(0) + " dB");
  $("radio-ptt").onchange = serial;
  $("radio-save").onclick = async () => {
    const tx = $("radio-tx").checked;
    if (tx && !radio.radio.tx && !confirm("Accendo la trasmissione: chi apre la pagina potrà far trasmettere la radio, e la radio risponderà da sola con la ricevuta ai messaggi diretti a noi. Continuare?")) return;
    if (await post({ action: "radio", audio: $("radio-card").value || null, ptt: $("radio-ptt").value, port: $("radio-ptt").value.match(/RTS|DTR/) ? $("radio-port").value : null, tx }, "", "radio-message"))
      $("radio-message").textContent = "Salvata. L'ascolto riparte entro un minuto.";
  };
  $("radio-test").onclick = async () => {
    if (!confirm("La radio andrà IN TRASMISSIONE per circa 1 secondo, sulla frequenza su cui è adesso. Antenna collegata e frequenza libera? Continuare?")) return;
    if (await post({ action: "ptt_test" }, "Radio in trasmissione…", "radio-message")) $("radio-message").textContent = "Prova finita: la radio è tornata in ricezione? Se non è andata in trasmissione, prova l'altra linea o l'altra porta.";
  };
  $("volume").oninput = () => { moving = true; $("volume-text").textContent = loud($("volume").value); };
  $("volume").onchange = async () => {
    const done = await post({ action: "volume", percent: Number($("volume").value) }, "", "volume-text");
    moving = false; if (done) $("volume-message").hidden = true;
  };
  $("packet-test").onclick = async () => {
    const who = radio.cards.length ? radio.cards[0].callsign : "";
    if (!confirm("La radio andrà IN TRASMISSIONE per circa 3 secondi, sulla frequenza su cui è adesso, con un pacchetto APRS a nome " + who + ". Antenna collegata e radio a 144.800? Continuare?")) return;
    result("", "Trasmetto e aspetto i ripetitori, fino a 20 secondi…");
    const reply = await post({ action: "packet_test" }, "", "radio-message");
    if (!reply) { result("bad", $("radio-message").textContent); return; }
    result(...(reply.found.length ? ["good", "Funziona: il pacchetto è stato ripetuto da " + reply.found.join(", ") + ". Il livello va bene."] :
      ["warn", "Trasmesso, ma nessun ripetitore si è sentito. Alza un po' il volume e riprova; se non cambia, controlla PTT, frequenza e antenna."]));
  };
  $("cat-search").onclick = async () => {
    if (!confirm("La ricerca apre la porta seriale e per un attimo alza RTS e DTR: se il PTT è collegato lì, la radio può andare in trasmissione. Continuare?")) return;
    const reply = await post({ action: "search", port: $("cat-port").value }, "Cerco la radio, fino a 10 secondi…");
    if (!reply) return;
    const f = reply.found; $("cat-speed").value = f.speed;
    if (f.model) $("cat-model").value = f.model;
    $("cat-message").textContent = f.id === "FT-817" ? "Trovata una radio tipo FT-817, 818, 857 o 897 a " + f.speed + " baud: controlla il modello e premi Salva." :
      f.model ? "Trovata: " + $("cat-model").selectedOptions[0].textContent + " a " + f.speed + " baud. Premi Salva e collega." : "La radio risponde a " + f.speed + " baud con il codice " + f.id + ", che non conosco: scegli il modello.";
  };
  $("cat-save").onclick = () => confirm("Il CAT apre la porta seriale e la tiene aperta: se il PTT è su RTS o DTR di questa porta, la radio resta in trasmissione. È davvero la porta del CAT?") && post({ action: "save", port: $("cat-port").value, model: Number($("cat-model").value), speed: Number($("cat-speed").value) }, "");
  $("cat-off").onclick = () => post({ action: "off" }, "");
  $("tuning-close").onclick = () => box.close();

  async function start() { box.showModal(); show(); load(); if (!filled) await fill().catch(() => { $("cat-message").textContent = "Elenco delle radio non disponibile."; }); }
  async function load() {
    clearTimeout(timer);
    try { const r = await fetch("api/radio"); if (!r.ok) throw new Error(); radio = await r.json(); show(); document.dispatchEvent(new CustomEvent("radio", { detail: radio })); }
    catch (e) { if (box.open) say("level-verdict", "bad", "Il programma non risponde."); }
    clearTimeout(timer); timer = setTimeout(load, box.open ? 1000 : 5000);
  }
  load().then(() => { if (location.hash === "#taratura" && radio) start(); });
})();
