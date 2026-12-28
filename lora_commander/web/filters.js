// Filtri di ricezione, come nell'app MeshCom: categorie, gruppi seguiti e una scheda per ognuno.
// La scelta resta in questo browser. Il filtro lo applica il server (filters.py): qui si sceglie soltanto.
"use strict";
window.MessageFilters = function ($, el, changed) {
  const KINDS = ["all", "direct", "others", "group"];
  const state = { all: true, direct: true, others: true, group: true, groups: [], view: "", event: null };
  let heard = [], drawn = "", event = null;
  try {
    const saved = JSON.parse(localStorage.getItem("messageFilters") || "{}");
    for (const kind of KINDS) if (saved[kind] === false) state[kind] = false;
    if (Array.isArray(saved.groups)) state.groups = saved.groups.filter(g => /^\d{1,6}$/.test(g));
    if (Number.isInteger(saved.event)) state.event = saved.event;
    if (typeof saved.view === "string") state.view = saved.view;
  } catch (e) { /* filtri spenti */ }

  const boxes = [...document.querySelectorAll("[data-filter]")];
  const shown = () => !state.group ? [] : state.groups.length ? state.groups : heard;  // gruppi che hanno una scheda
  function tabs() {
    return [...(event ? [["event", "Evento" + (event.pending ? " (" + event.pending + ")" : "")]] : []), ["", "Tutto"], ...(state.direct || state.others ? [["direct", "Diretti"]] : []), ...(state.all ? [["all", "A tutti"]] : []),
      ...shown().map(g => [g, g])];
  }
  // Nella scheda di un gruppo si scrive a quel gruppo. Un destinatario scritto a mano non si tocca.
  let filled = "", addressed = "";
  function address(automatic) {
    if (state.view === addressed) return;
    addressed = state.view;
    // La scheda è cambiata da sola mentre si scrive: il destinatario di quel testo non si tocca.
    if (automatic && $("text").value.trim()) { filled = ""; return; }
    const to = $("to"), group = /^\d+$/.test(state.view) ? state.view : "";
    if (["", filled].includes(to.value.trim())) to.value = filled = group; else filled = "";
  }
  function change(automatic) {
    if (!tabs().some(([id]) => id === state.view)) state.view = "";
    localStorage.setItem("messageFilters", JSON.stringify(state));
    address(automatic); draw(); changed();
  }
  function button(text, pressed, action) {
    const b = el("button", "label", text);
    b.type = "button"; b.setAttribute("aria-pressed", String(pressed)); b.onclick = action;
    return b;
  }
  function draw() {
    const open = !$("filters").hidden, limited = KINDS.some(k => !state[k]) || state.groups.length;
    const now = JSON.stringify([state, heard, open, event && event.pending]);
    if (now === drawn) return;  // non si ridisegna sotto le dita ogni due secondi
    drawn = now;
    const settings = button("Filtri" + (limited ? " ●" : ""), false, () => { $("filters").hidden = open; draw(); });
    settings.removeAttribute("aria-pressed"); settings.setAttribute("aria-expanded", String(open));
    settings.setAttribute("aria-controls", "filters");
    $("tabs").replaceChildren(...tabs().map(([id, text]) => button(text, id === state.view, () => { state.view = id; change(); })), settings);
    for (const box of boxes) box.checked = state[box.dataset.filter];
    $("group-box").hidden = !state.group;
    $("group-note").textContent = state.groups.length ? "Si vedono solo i gruppi scelti:" : "Nessun gruppo scelto: si vedono tutti. Tocca quelli da seguire:";
    const known = [...new Set([...state.groups, ...heard])].sort((a, b) => a - b);
    $("picks").replaceChildren(...known.map(g => button(g, state.groups.includes(g), () => {
      state.groups = state.groups.includes(g) ? state.groups.filter(x => x !== g) : [...state.groups, g];
      change();
    })));
  }
  for (const box of boxes) box.onchange = () => { state[box.dataset.filter] = box.checked; change(); };
  $("group-form").addEventListener("submit", ev => {
    ev.preventDefault();
    const group = String(Number($("group-new").value));
    $("group-new").value = "";
    if (/^[1-9]\d{0,5}$/.test(group) && !state.groups.includes(group)) { state.groups.push(group); change(); }
  });
  address(); draw();

  return {
    get view() { return state.view; },
    query() {
      const q = new URLSearchParams();
      for (const kind of KINDS) if (!state[kind]) q.set(kind, "0");
      if (state.groups.length) q.set("groups", state.groups.join(","));
      if (state.view) q.set("view", state.view);
      return q.toString();
    },
    update(s) {
      heard = s.groups.sort((a, b) => a - b);  // ordine fisso: le schede non si spostano col traffico
      $("hidden-note").hidden = !s.hidden;
      $("hidden-note").textContent = state.view === "event" ? s.hidden + " messaggi delle ultime 24 ore fuori dall'evento: sono in «Tutto»." : s.hidden === 1 ? "1 messaggio delle ultime 24 ore nascosto dai filtri." : s.hidden + " messaggi delle ultime 24 ore nascosti dai filtri.";
      event = s.event;
      if (!event && state.event !== null) { state.event = null; localStorage.setItem("messageFilters", JSON.stringify(state)); }  // se si riapre, ci si torna
      if (event && event.id !== state.event) { state.event = event.id; state.view = "event"; change(true); return; }  // appena aperto: si passa lì
      if (!tabs().some(([id]) => id === state.view)) change(true); else draw();
    },
  };
};
