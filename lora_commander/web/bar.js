// Barra in alto, uguale nelle due pagine: evento aperto, radio, Internet e ora. I dati sono quelli di api/state.
"use strict";
window.LoRaBar = (() => {
  const $ = id => document.getElementById(id);
  const put = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
  function chip(id, level, text, title) {
    $(id).className = "state " + level; $(id).title = title; $(id).setAttribute("aria-label", title);
    put(id + "-text", text);
  }
  return {
    show(s) {
      const up = s.boards.filter(b => b.status === "online"), down = s.boards.filter(b => b.status !== "online"), e = s.event;
      chip("bar-radio", !down.length ? "good" : down.some(b => b.status === "offline") ? "bad" : "warn", up.length + "/" + s.boards.length,
        up.length + " di " + s.boards.length + " schede collegate" + (down.length ? ". Non collegate: " + down.map(b => b.name).join(", ") : ""));
      const net = s.net.ok;
      chip("bar-net", net === null ? "" : net ? "good" : "warn", net === false ? (s.net.kind === "aprs" ? "APRS-IS fermo" : "Senza Internet") : "Internet",
        net === null ? "Internet: controllo in corso" : net ? "Internet c'è" : s.net.kind === "aprs" ? "APRS da Internet fermo" : "Internet manca: si lavora via radio");
      put("bar-clock", new Date(s.now * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }));
      $("bar-clock").className = s.clock.ok ? "" : "wrong";
      $("bar-clock").title = s.clock.ok ? "Ora del Raspberry" : "Orologio del Raspberry non sincronizzato";
      $("bar-event").hidden = !e;
      if (!e) return;
      const count = level => e.members.filter(c => e.levels[c] === level).length, red = count("alarm"), yellow = count("warn");
      put("bar-event-name", e.name);
      put("bar-event-state", red ? red + " in allarme" : yellow ? yellow + " in preallarme" : e.members.length === 1 ? "1 operatore" : e.members.length + " operatori");
      $("bar-event-state").className = red ? "bad" : yellow ? "warn" : "";
    },
    lost() {  // meglio nessuno stato che uno vecchio in verde
      chip("bar-radio", "bad", "Dati fermi", "Il programma non risponde: ciò che si vede può essere vecchio");
      chip("bar-net", "", "Internet", "Stato sconosciuto");
    },
  };
})();
// Pagina Motore divisa in schede: un indirizzo con # apre quella giusta.
window.LoRaTabs = (() => {
  const box = document.getElementById("engine-tabs");
  if (!box) return null;
  const pages = [...document.querySelectorAll("[data-page]")], KEY = "engineTab";
  const wanted = { "#bollettini": "radio", "#taratura": "radio", "#dmr": "dmr" }[location.hash] || (location.hash.startsWith("#beacon") ? "radio" : "") || sessionStorage.getItem(KEY);
  const buttons = pages.map(p => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = p.dataset.title; b.onclick = () => open(p.dataset.page);
    return b;
  });
  function open(name) {
    const page = pages.find(p => p.dataset.page === name) || pages[0];
    pages.forEach((p, i) => { p.hidden = p !== page; buttons[i].setAttribute("aria-pressed", String(p === page)); });
    sessionStorage.setItem(KEY, page.dataset.page);
  }
  box.replaceChildren(...buttons);
  open(wanted);
  return { open };
})();
// Le spiegazioni (data-help) si aprono con il tasto «?» accanto al titolo che le precede.
for (const text of document.querySelectorAll("[data-help]")) {
  let title = null;
  for (const e of text.parentElement.querySelectorAll("h2, h3")) if (e.compareDocumentPosition(text) & Node.DOCUMENT_POSITION_FOLLOWING) title = e;
  if (!title) continue;
  const b = document.createElement("button"), name = title.textContent;
  const set = on => { text.hidden = !on; b.setAttribute("aria-expanded", String(on)); b.setAttribute("aria-label", (on ? "Chiudi" : "Apri") + " la spiegazione: " + name); };
  b.type = "button"; b.className = "ask-help"; b.textContent = "?"; b.onclick = () => set(text.hidden);
  title.append(b); set(false);
}
