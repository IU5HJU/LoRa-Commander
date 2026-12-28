// Evento di protezione civile: apertura, operatori, blocchi. I dati stanno sul server, uguali per tutte le postazioni.
"use strict";
window.EventPanel = function ($, el, changed) {
  let event = null, drawn = "";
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
  const chips = calls => calls.map(call => {
    const b = button(call + " ✕", () => { if (confirm("Togliere " + call + " dall'elenco?")) send("remove", { calls: call }); });
    b.setAttribute("aria-label", "Togli " + call);
    return b;
  });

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
      const now = JSON.stringify([event, s.past_events]);
      if (now === drawn) return;
      drawn = now;
      $("event-open").hidden = Boolean(event);
      $("event-active").hidden = !event;
      const when = ts => new Date(ts * 1000).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
      if (event) {
        $("event-title").textContent = event.name;
        $("event-since").textContent = "Aperto il " + when(event.opened) + " · " + (event.members.length === 1 ? "1 operatore" : event.members.length + " operatori");
        $("event-members").replaceChildren(...chips(event.members));
        $("event-blocked-box").hidden = !event.blocked.length;
        $("event-blocked").replaceChildren(...chips(event.blocked));
      }
      $("event-past").replaceChildren(...s.past_events.map(e => button("Riapri: " + e.name + " (" + when(e.opened) + ")", () => send("reopen", { id: e.id }))));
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
