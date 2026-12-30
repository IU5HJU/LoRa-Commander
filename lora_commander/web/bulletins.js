// Bollettini via radio nella pagina Motore: che cosa si manda, che cosa si è ricevuto, Tempo Reale. Centrale operativa e comando avanzato fanno le stesse cose.
"use strict";
const LoRaBulletins = (() => {
  const box = $("bulletin-live");
  let until = 0;  // appena cambiato: si aspetta che lo stato lo confermi
  let boardsNow = [];
  box.onchange = async () => {
    if (box.checked && boardsNow.some(b => b.tx) && !confirm("Questo computer trasmetterà di continuo e terrà occupata la frequenza quasi sempre. Continuare?")) { box.checked = false; return; }
    until = Date.now() + 4000; $("bulletin-message").textContent = "";
    try {
      const r = await fetch("api/bulletins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ live: box.checked }) });
      if (!r.ok) throw new Error();
    } catch (e) { $("bulletin-message").textContent = "Non cambiato: il programma non risponde."; until = 0; }
  };
  const kilo = n => n < 1000 ? n + " byte" : (n / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " KB";
  function lines(b, s) {
    const refused = Object.entries(b.refused).map(([why, n]) => n + " " + why).join(", ");
    const sent = [b.tx ? "" : "PROVA: prepara i pacchetti ma non trasmette nulla." + (b.modem ? "" : " Il modem non è collegato, quindi non riceve."),
      (b.tx ? "Mandati " : "Preparati ") + b.count + " pacchetti, " + kilo(b.size) + (b.tx ? " · canale occupato al " : " · occuperebbero il canale al ") + Math.round(b.busy * 100) + "% negli ultimi 10 minuti, calcolato a " + b.speed + " bit/s",
      b.next ? "Prossimo bollettino " + (b.next > s.now ? "fra " + Math.ceil((b.next - s.now) / 60) + " min" : "adesso") : "Tempo Reale acceso"];
    const told = b.told;
    const has = !b.tx ? "" : !told || !told.fresh ? "Nessuna conferma " + (b.role === "bridge" ? "dal comando avanzato" : "dalla centrale operativa") + (told ? " da " + T.age(s.now - told.ts).replace(/ fa$/, "") : "") + ": finché non risponde, ogni ora si rimanda tutto" :
      told.new ? "Archivio nuovo dall'altra parte: si rimanda tutto" : told.lost ? "All'altra postazione mancavano " + told.lost + (told.lost === 1 ? " dato" : " dati") + ": si rimanda solo quello che manca" :
      told.last ? "✓ L'altra postazione ha tutto ciò che è partito fino alle " + new Date(told.last * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) : "L'altra postazione non ha ancora ricevuto niente";
    return [...sent, has, b.heard ? "Ricevuto da " + b.bridge + " (" + b.other.toLowerCase() + "): bollettino di " + T.age(s.now - b.heard) : "Ricevuto: ancora nessun bollettino",
      [["idrometri", b.rivers], ["operatori", b.operators], ["radio DMR", b.radios], ["messaggi", b.messages], ["punti", b.points], ["strade", b.roads], ["meteo", b.weather], ["terremoti", b.quakes], ["vulcani", b.volcanoes], ["altre stazioni", b.stations]].filter(([, n]) => n).map(([t, n]) => t + ": " + n).join(", ") + (b.missing ? " · pacchetti mancanti: " + b.missing + (b.tx ? " (richiesti)" : "") : ""),
      T.lateText(s), refused ? "⚠ Scartati: " + refused : ""];
  }
  function show(s) {
    const boards = s.bulletins.boards;
    boardsNow = boards;
    $("bulletin-content").hidden = !boards.length;
    $("bulletin-live-row").hidden = !boards.length;
    if (Date.now() > until) box.checked = s.bulletins.live;
    put("bulletin-boards", boards.map(b => el("div", "panel bulletin",
      el("div", "title", b.title + " " + b.callsign), ...lines(b, s).filter(Boolean).map(t => el("div", "label", t)),
      el("pre", "", b.last.slice(-8).reverse().map(([ts, text, got]) => new Date(ts * 1000).toLocaleTimeString("it-IT") + (got ? "  ← " : "  → ") + text).join("\n") || "Nessun pacchetto."))));
  }

  // ---- che cosa si manda
  const time = n => n < 60 ? Math.ceil(n) + " s" : (n / 60).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " min";
  let choices = [], changing = 0;
  function total() {
    const on = choices.filter(c => c.on), all = on.reduce((t, c) => t + c.seconds, 0);
    $("bulletin-total").textContent = "Tutto insieme, la prima volta (e ogni ora se l'altro non conferma): " + on.reduce((t, c) => t + c.packets, 0) + " pacchetti, circa " + time(all) + " di trasmissione (calcolati). Negli altri invii solo ciò che è cambiato." +
      (all > 450 ? " È più di metà del tempo fra due invii: quello che non ci sta parte con il successivo." : "");
  }
  async function content() {
    if (!$("bulletin-content").open) return;
    try {
      const r = await fetch("api/bulletins/content"), data = await r.json();
      if (!r.ok || !data) throw new Error();
      if (changing) return;
      choices = data.choices;
      put("bulletin-choices", choices.map(c => {
        const input = el("input", ""); input.type = "checkbox"; input.checked = c.on;
        input.onchange = async () => {
          c.on = input.checked; total(); changing++;
          try {
            const r = await fetch("api/bulletins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "content", off: choices.filter(x => !x.on).map(x => x.id) }) });
            if (!r.ok) throw new Error();
            $("bulletin-message").textContent = "";
          } catch (e) { c.on = input.checked = !input.checked; total(); $("bulletin-message").textContent = "Non cambiato: il programma non risponde."; }
          changing--;
        };
        return el("label", "alarm-option", input, el("span", "", c.name, el("span", "label muted", " · " + (c.items ? (c.items === 1 ? "1 voce" : c.items + " voci") + ", " + kilo(c.size) + ", circa " + time(c.seconds) : "niente, per ora"))));
      }));
      total();
    } catch (e) { $("bulletin-total").textContent = "Il programma non risponde."; }
  }
  $("bulletin-content").ontoggle = content;

  // ---- configurazione
  const field = name => $("b-" + name), NAMES = ["role", "callsign", "modem", "host", "ptt"];
  const PTT = { none: "senza PTT", RTS: "PTT su RTS", DTR: "PTT su DTR", "RTS DTR": "PTT su RTS e DTR", CM108: "PTT CM108", VOX: "VOX" };
  const judge = n => n < 5 ? ["bad", "troppo basso"] : n < 30 ? ["warn", "un po' basso"] : n <= 90 ? ["good", "giusto"] : n <= 110 ? ["warn", "un po' alto"] : ["bad", "troppo alto"];
  const say = (id, kind, text) => { if ($(id).textContent !== text) $(id).textContent = text; $(id).className = "verdict " + kind; };
  const option = (value, text, off) => { const o = el("option", "", text); o.value = value; o.disabled = !!off; return o; };
  let setup = null, filled = false, busy = false, moving = false, timer = 0;

  function visible() {
    const role = field("role").value, on = role !== "off", local = field("modem").value === "local", form = $("bulletins");
    for (const [name, yes] of [["on", on], ["local", on && local], ["network", on && !local]])
      for (const e of form.querySelectorAll(".b-" + name)) e.hidden = !yes;
    $("b-serial-label").hidden = !(on && local && /RTS|DTR/.test(field("ptt").value));
    $("b-ptt-test").hidden = !(on && local && /RTS|DTR/.test(field("ptt").value));
    $("b-tx-text").textContent = "Permetti la trasmissione: " + (role === "bridge" ? "appena salvi parte il primo bollettino" : "prima ascolta, poi risponde con ciò che sa") +
      ". Senza, questo computer riceve e basta: l'altro non saprà che cosa si sente da qui";
  }
  function fill() {
    const r = setup.radio, free = setup.inputs.filter(c => !c.used);
    for (const name of NAMES) field(name).value = r[name];
    field("port").value = r.port; field("burst").value = r.burst; field("tx").checked = r.tx;
    field("key").value = ""; field("key").placeholder = r.key ? "già salvata: vuoto per non cambiarla" : "almeno 16 caratteri";
    field("speed").replaceChildren(...[...new Set([9600, 1200, 300, r.speed])].map(v => option(v, v)));
    field("speed").value = r.speed;
    field("audio").replaceChildren(option("", free.length ? "Scegli…" : "Nessuna scheda audio libera"), ...setup.inputs.map(c => option(c.id, c.id + (c.used ? " (radio APRS)" : ""), c.used)),
      ...(r.audio && !setup.inputs.some(c => c.id === r.audio) ? [option(r.audio, r.audio + " (non collegata)")] : []));
    field("audio").value = r.audio || "";
    field("serial").replaceChildren(option("", "Scegli…"), ...setup.ports.map(p => option(p.path, p.device + (p.role === "ptt" ? " (Standard)" : p.role === "cat" ? " (Enhanced)" : "") + (p.used ? ": " + p.used : ""), p.used)),
      ...(r.serial && !setup.ports.some(p => p.path === r.serial) ? [option(r.serial, "porta non collegata")] : []));
    field("serial").value = r.serial || "";
    filled = true; visible();
  }
  function state() {
    const r = setup.radio, a = setup.audio, fresh = a && setup.now - a.ts <= 6, TITLE = { bridge: "Centrale operativa ", central: "Comando avanzato " };
    const where = r.modem === "network" ? "modem " + r.host + ":" + r.port : r.audio ? "scheda audio " + r.audio + ", " + PTT[r.ptt] : "scheda audio non scelta";
    say("bulletin-state", r.role === "off" ? "" : r.tx ? "warn" : "", r.role === "off" ? "Spento: questo computer non manda e non riceve bollettini." :
      TITLE[r.role] + r.callsign + ", " + r.speed + " bit/s, " + where + ". " + (r.tx ? "Riceve e TRASMETTE." : "Riceve, non trasmette."));
    $("b-levels").hidden = !(r.role !== "off" && r.modem === "local" && r.audio);
    const packets = fresh ? a.packets.filter(p => setup.now - p.ts < 1800).map(p => p.level).sort((x, y) => x - y) : [], level = packets[Math.floor(packets.length / 2)];
    if (!fresh) say("b-level", "bad", "Dire Wolf non dà dati: dopo un salvataggio aspetta qualche secondo. Se resta così, controlla il servizio lora-commander-modem.");
    else if (!packets.length) say("b-level", "", "In ascolto, livello adesso " + a.live + ". Nessun pacchetto negli ultimi 30 minuti: per giudicare aspetto il prossimo.");
    else say("b-level", judge(level)[0], "Livello dei pacchetti " + level + ": " + judge(level)[1] + (level < 30 ? ". Alza l'uscita audio della radio." : level > 90 ? ". Abbassa l'uscita audio della radio." : "."));
    if (!moving) { const v = setup.volume; $("b-volume").disabled = !v; if (v) $("b-volume").value = v.percent; $("b-volume-text").textContent = v ? v.percent + "%" : "non regolabile da qui"; }
    const log = $("b-log"), text = a ? a.log.join("\n") : "", low = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
    if (log.textContent !== text) { log.textContent = text; if (low) log.scrollTop = log.scrollHeight; }
  }
  async function load() {
    clearTimeout(timer);
    if (!$("bulletin-setup").open) return;
    try { const r = await fetch("api/bulletins"); if (!r.ok) throw new Error(); setup = await r.json(); if (!filled) fill(); state(); }
    catch (e) { say("bulletin-state", "bad", "Il programma non risponde."); }
    clearTimeout(timer); timer = setTimeout(load, 2000);
  }
  async function post(data, waiting) {
    busy = true; $("b-save").disabled = $("b-ptt-test").disabled = true; $("b-message").textContent = waiting;
    try {
      const r = await fetch("api/bulletins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }), reply = await r.json();
      $("b-message").textContent = r.ok ? "" : "Non salvato: " + reply.error;
      return r.ok;
    } catch (e) { $("b-message").textContent = "Il programma non risponde."; return false; }
    finally { busy = false; $("b-save").disabled = $("b-ptt-test").disabled = false; }
  }
  $("bulletin-setup").ontoggle = () => { filled = false; load(); };
  field("role").onchange = field("modem").onchange = field("ptt").onchange = visible;
  field("modem").addEventListener("change", () => { if (field("modem").value === "network" && !field("port").value) field("port").value = 8021; });
  $("b-generate").onclick = () => {
    if (setup && setup.radio.key && !confirm("C'è già una chiave. Con una nuova l'altro computer rifiuta tutto finché non la cambi anche lì. Continuare?")) return;
    field("key").value = [...crypto.getRandomValues(new Uint8Array(24))].map(n => "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"[n % 57]).join("");
    $("b-message").textContent = "Copia la chiave, poi premi Salva."; field("key").select();
  };
  $("bulletin-form").onsubmit = async event => {
    event.preventDefault();
    if (busy || !filled) return;
    const role = field("role").value, local = field("modem").value === "local", serial = /RTS|DTR/.test(field("ptt").value), tx = role !== "off" && field("tx").checked;
    if (tx && !confirm("Dopo il salvataggio la radio TRASMETTE un bollettino da sola" + (box.checked ? ", e con Tempo Reale acceso continua senza fermarsi" : ", poi uno ogni 15 minuti") + ". Antenna collegata e frequenza giusta? Continuare?")) return;
    const radio = role === "off" ? { role } : { role, callsign: field("callsign").value, key: field("key").value, modem: field("modem").value, speed: Number(field("speed").value), burst: Number(field("burst").value), tx,
      ...(local ? { audio: field("audio").value || null, ptt: field("ptt").value, serial: serial ? field("serial").value || null : null } : { host: field("host").value, port: Number(field("port").value) }) };
    if (await post({ action: "radio", radio }, "Salvo…")) { $("b-message").textContent = "Salvata."; filled = false; load(); }
  };
  $("b-ptt-test").onclick = async () => {
    if (!confirm("La radio dei bollettini andrà IN TRASMISSIONE per circa 1 secondo, sulla frequenza su cui è adesso. Vale la configurazione già salvata. Antenna collegata e frequenza libera? Continuare?")) return;
    if (await post({ action: "ptt_test" }, "Radio in trasmissione…")) $("b-message").textContent = "Prova finita: la radio è tornata in ricezione? Se non è andata in trasmissione, prova l'altra linea o l'altra porta.";
  };
  $("b-volume").oninput = () => { moving = true; $("b-volume-text").textContent = $("b-volume").value + "%"; };
  $("b-volume").onchange = async () => { await post({ action: "volume", percent: Number($("b-volume").value) }, ""); moving = false; };
  if (location.hash === "#bollettini") $("bulletin-setup").open = true;
  return { show };
})();
