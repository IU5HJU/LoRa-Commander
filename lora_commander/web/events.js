// Evento di protezione civile: apertura, operatori, blocchi. I dati stanno sul server, uguali per tutte le postazioni.
"use strict";
window.EventPanel = function ($, el, changed) {
  let event = null, drawn = "", choosing = 0;
  async function send(action, more = {}) {
    try {
      const r = await fetch("api/event", { method: "POST", headers: { "Content-Type": "application/json" },
                                           body: JSON.stringify({ action, id: event ? event.id : null, ...more }) });
      const data = await r.json();
      $("event-error").textContent = r.ok ? "" : data.error;
      await changed();
      return r.ok;
    } catch (e) { $("event-error").textContent = "Il programma non risponde."; return false; }
  }
  function button(text, action, cls = "label") {
    const b = el("button", cls, text);
    b.type = "button"; b.onclick = ev => { ev.stopPropagation(); action(); };
    return b;
  }
  // Tabella degli operatori: in ogni riga il minimo per decidere, il resto si apre con la freccia.
  const opened = new Set();
  const STATE = { alarm: "in allarme", warn: "in preallarme", unknown: "non verificabile", wait: "in attesa del primo contatto", ok: "sentito" };
  function member(call, s) {
    const heard = event.contacts[call], online = event.online[call], level = event.levels[call], name = LoRaText.member(s, call);
    const { place, shown } = LoRaMap.operator(s, call), only = event.devices[call] || [];
    const age = ts => ts ? LoRaMap.age(s.now - ts).replace(/ fa$/, "") : "—";
    const cell = (cls, text, title) => { const c = el("span", cls, text); c.title = title; return c; };
    const show = button("", () => { if (shown) LoRaMap.show(shown); }, "op-main");
    show.append(el("span", "op-name", el("strong", "", (level === "warn" || level === "alarm" ? "⚠ " : level === "unknown" ? "? " : level === "wait" ? "… " : "") + name), ...(only.length ? [el("small", "", "solo " + only.join(", "))] : [])),
      cell(level === "wait" ? "off" : "", age(heard), level === "wait" && heard ? "Prima dell'evento" : "Ultimo contatto via radio"),
      cell("", age(online), "Ultimo contatto da Internet" + (s.bridge ? " o " + s.bridge.from : "")),
      cell(place && !shown ? "off" : "", place ? place.located ? age(place.located) : "sì" : "—", !place ? "Posizione sconosciuta" : shown ? "Tocca per vederla in mappa" : "Si vede solo sulla mappa Internet, o la sua fonte è spenta"));
    show.setAttribute("aria-label", name + ", " + (STATE[level] || level) + ". Via radio: " + age(heard) + ". Da Internet: " + age(online) + ". Posizione: " + (place ? age(place.located) : "sconosciuta") + ".");
    const details = [(level === "unknown" ? "Non verificabile: si sentiva solo da Internet" + (s.bridge ? " o " + s.bridge.from : "") : level === "wait" ? "In attesa del primo contatto" + (heard ? "; prima, via radio " + LoRaMap.age(s.now - heard) : "") : heard ? "Sentito via radio " + LoRaMap.age(s.now - heard) : "Mai sentito via radio"),
      ...(online ? ["Da Internet" + (s.bridge ? " o " + s.bridge.from : "") + " " + LoRaMap.age(s.now - online)] : []),
      ...(event.confirmed[call] ? ["Conferma di consegna " + LoRaMap.age(s.now - event.confirmed[call])] : []),
      !place ? "Posizione sconosciuta" : "Posizione" + (place.located ? " di " + LoRaMap.age(s.now - place.located) : "") + ": " + (LoRaText.dmrNode(place) ? "radio DMR " : "") + place.node_id.replace(/^DMR/, "") + (place.network === "ponte" ? ", " + LoRaText.from() : place.internet ? ", da Internet" : "") + (shown ? "" : ", non su questa mappa")];
    const drop = button("Togli dall'evento", () => { if (confirm("Togliere " + name + " dall'evento?")) send("remove", { calls: call }); }, "label op-drop");
    drop.setAttribute("aria-label", "Togli " + name + " dall'evento");
    const more = el("div", "op-more", ...details.map(t => el("div", "label", t)), ...devices(call, s), drop);
    const arrow = button("▾", () => { opened.has(call) ? opened.delete(call) : opened.add(call); mark(); }, "op-arrow");
    const mark = () => { const on = opened.has(call); more.hidden = !on; arrow.textContent = on ? "▴" : "▾"; arrow.setAttribute("aria-expanded", String(on)); };
    arrow.setAttribute("aria-label", "Dettagli di " + name);
    mark();
    return el("div", "op " + level, show, arrow, more);
  }
  const opHead = () => { const h = el("div", "op-head label", ...["Operatore", "Radio", "Internet", "Posiz.", ""].map(t => el("span", "", t))); h.setAttribute("aria-hidden", "true"); return h; };
  // Quale apparato seguire: serve se l'operatore ne ha anche uno fisso, che risulterebbe sempre sentito.
  function devices(call, s) {
    const heard = event.heard[call] || [], chosen = event.devices[call] || [];
    if (heard.length < 2 && !chosen.length) return [];
    const list = document.createElement("select"), options = new Map([[call, "Segui tutti i suoi apparati"]]);
    for (const d of heard) options.set(d.id, "Segui solo " + d.id + " · " + LoRaMap.age(s.now - d.ts) + (d.internet ? " (Internet)" : "") + (d.weather ? " · stazione meteo" : ""));
    const current = chosen.join(" ") || call;
    if (!options.has(current)) options.set(current, "Segui solo " + chosen.join(", "));
    list.replaceChildren(...[...options].map(([value, text]) => new Option(text, value)));
    list.value = current; list.className = "device"; list.setAttribute("aria-label", "Apparato da seguire per " + call);
    list.onfocus = list.onpointerdown = () => { choosing = Date.now(); };
    list.onblur = () => { choosing = 0; };
    list.onchange = () => { choosing = 0; drawn = ""; send("device", { calls: list.value }); };
    return [list];
  }
  // Tutto l'evento, o una giornata: in un evento lungo il registro generale ha solo le posizioni più recenti.
  function reports(e) {
    if (e.days.length < 2) return [report(e.id)];
    const list = document.createElement("select");
    list.replaceChildren(new Option("Registro di una giornata…", ""), ...[...e.days].reverse().map(d => new Option(d.split("-").reverse().join("/"), d)));
    list.className = "device"; list.setAttribute("aria-label", "Scarica il registro di una giornata di " + e.name);
    list.onfocus = list.onpointerdown = () => { choosing = Date.now(); };
    list.onblur = () => { choosing = 0; };
    list.onchange = () => { choosing = 0; if (list.value) location.href = "api/event/" + e.id + "/" + list.value + ".xlsx"; list.value = ""; };
    return [report(e.id), list];
  }
  function report(id) {
    const a = el("a", "download label", "Scarica registro");
    a.href = "api/event/" + id + ".xlsx"; a.download = "";
    return a;
  }
  const chips = calls => calls.map(call => {
    const b = button(call + " ✕", () => { if (confirm("Togliere " + call + " dall'elenco?")) send("remove", { calls: call }); });
    b.setAttribute("aria-label", "Togli " + call);
    return b;
  });

  // L'evento dell'altra postazione: si apre, si unisce o si completa con un tocco, mai da solo.
  function bridge(s) {
    const b = s.bridge, e = b && b.event, some = (n, one, many) => n === 1 ? "1 " + one : n + " " + many;
    const list = (calls, codes) => [calls.map(c => LoRaText.member(s, c)).join(", "), codes.length ? some(codes.length, "idrometro", "idrometri") : ""].filter(Boolean).join(" e ");
    const news = e && !e.closed ? list(e.new_members, e.new_rivers) : "", gone = e && !e.closed ? list(e.gone_members, e.gone_rivers) : "";
    const lines = [LoRaText.lateText(s)], first = !e || e.closed || e.ignored ? "" : !s.event ? "open" : !e.same ? "join" : "";
    if (first === "open") lines.push(b.who + " " + b.name + " segue l'evento «" + e.name + "», con " + some(e.members.length, "operatore", "operatori") + (e.rivers ? " e " + some(e.rivers, "idrometro", "idrometri") : "") + ".");
    if (first === "join") lines.push(b.who + " " + b.name + " segue l'evento «" + e.name + "»: è lo stesso di qui? Se sì, i punti sulla mappa diventano comuni" + (news ? " e si aggiungono " + news : "") + ".");
    if (e && e.same && news) lines.push("Nell'evento " + (b.from.startsWith("dalla") ? "della " : "del ") + LoRaText.who() + " ci sono anche: " + news + ".");
    if (e && e.same && gone) lines.push(b.who + " " + b.name + " ha tolto dall'evento: " + gone + ".");
    const text = lines.filter(Boolean).join("\n");
    $("event-bridge").hidden = !text;
    if ($("event-bridge-text").textContent !== text) $("event-bridge-text").textContent = text;
    $("event-bridge-add").textContent = first === "open" ? "Apri lo stesso evento" : first === "join" ? "Sì, è lo stesso evento" : "Aggiungi anche qui";
    $("event-bridge-add").hidden = !(first || e && e.same && news);
    $("event-bridge-drop").hidden = !(e && e.same && gone);
    $("event-bridge-keep").hidden = !(first === "join" || e && e.same && (news || gone));
    $("event-bridge-keep").textContent = first === "join" ? "No, è un altro" : "Lascia così";
  }
  for (const [id, action] of [["add", "follow"], ["drop", "drop"], ["keep", "keep"]]) $("event-bridge-" + id).onclick = async () => {
    const buttons = ["add", "drop", "keep"].map(x => $("event-bridge-" + x));
    for (const b of buttons) b.disabled = true;
    try {
      const r = await fetch("api/bulletins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }) }), data = await r.json();
      $("event-error").textContent = r.ok ? "" : data.error;
    } catch (e) { $("event-error").textContent = "Il programma non risponde."; }
    for (const b of buttons) b.disabled = false;
    await changed();
  };

  $("event-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    if (await send("open", { name: $("event-name").value, calls: $("event-calls").value })) $("event-form").reset();
  });
  $("member-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    if (await send("add", { calls: $("member-new").value })) $("member-form").reset();
  });
  $("event-close").onclick = () => { if (confirm("Chiudere l'evento «" + event.name + "»? Si potrà riaprire.")) send("close"); };

  return {
    update(s) {
      event = s.event;
      bridge(s);
      // Si ridisegna solo se cambia qualcosa di visibile: i tempi sono in minuti.
      const order = ["alarm", "warn", "unknown"], rank = c => { const i = order.indexOf(event.levels[c]); return i < 0 ? order.length : i; };  // prima chi ha bisogno
      const rows = event ? [...event.members].sort((a, b) => rank(a) - rank(b)).map(call => member(call, s)) : [];
      const quiet = level => (event ? event.members : []).filter(c => event.levels[c] === level).map(c => { const last = Math.max(event.contacts[c] || 0, event.online[c] || 0); return LoRaText.member(s, c) + " (" + (last ? LoRaMap.age(s.now - last) : "mai sentito") + ")"; });
      const silent = [["alarm", s.settings.silence_alarm], ["warn", s.settings.silence_warn]].map(([level, after]) => [level, after, quiet(level)]).filter(x => x[2].length);
      const now = JSON.stringify([event && [event.id, event.name, event.blocked, event.days.length], silent, rows.map(r => r.textContent + r.className), s.past_events]);
      if (now === drawn || Date.now() - choosing < 30000) return;  // non si ridisegna un menu aperto
      drawn = now;
      $("map-silent").hidden = !silent.length;
      $("map-silent").replaceChildren(...silent.map(([level, after, calls]) => el("div", level,
        (level === "alarm" ? "⚠ Allarme" : "Preallarme") + ", non si sentono da oltre " + after + " minuti: " + calls.join(", "))));
      $("event-open").hidden = Boolean(event);
      $("event-active").hidden = !event;
      const when = ts => new Date(ts * 1000).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
      if (event) {
        $("event-title").textContent = event.name;
        $("event-since").textContent = "Aperto il " + when(event.opened) + " · " + (event.members.length === 1 ? "1 operatore" : event.members.length + " operatori");
        const top = $("event-members").scrollTop;
        $("event-members").replaceChildren(...(rows.length ? [opHead(), ...rows] : []));
        $("event-members").scrollTop = top;
        $("event-blocked-box").hidden = !event.blocked.length;
        $("event-blocked").replaceChildren(...chips(event.blocked));
      }
      $("event-report").replaceChildren(...(event ? reports(event) : []));
      $("event-past-title").hidden = !s.past_events.length;
      $("event-past").replaceChildren(...s.past_events.map(e => el("div", "past", el("div", "", e.name + " · " + when(e.opened)),
        el("div", "picks", ...reports(e), button("Riapri", () => { if (confirm("Riaprire l'evento «" + e.name + "»?")) send("reopen", { id: e.id }); })))));
    },
    // Riga in più sotto un messaggio diretto a noi da chi non è nell'evento.
    ask(m) {
      if (!m.ask || !event) return [];
      const call = m.sender.toUpperCase().split("-")[0];
      return [el("div", "ask", el("div", "label", call + " non è nell'evento «" + event.name + "»"),
        el("div", "picks", button("Aggiungi all'evento", () => send("add", { calls: call }), "label yes"), button("Blocca", () => send("block", { calls: call }))))];
    },
  };
};
