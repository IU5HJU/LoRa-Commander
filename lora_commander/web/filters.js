// Filtri di ricezione, come nell'app MeshCom: categorie, gruppi seguiti e una scheda per ognuno.
// La scelta resta in questo browser. Il filtro lo applica il server (filters.py): qui si sceglie soltanto.
"use strict";
window.MessageFilters = function ($, el, changed) {
  const KINDS = ["all", "direct", "others", "group"];
  const state = { all: true, direct: true, others: true, group: true, groups: [], view: "" };
  let heard = [], drawn = "";
  try {
    const saved = JSON.parse(localStorage.getItem("messageFilters") || "{}");
    for (const kind of KINDS) if (saved[kind] === false) state[kind] = false;
    if (Array.isArray(saved.groups)) state.groups = saved.groups.filter(g => /^\d{1,6}$/.test(g));
    if (typeof saved.view === "string") state.view = saved.view;
  } catch (e) { /* filtri spenti */ }

  const boxes = [...document.querySelectorAll("[data-filter]")];
  const shown = () => !state.group ? [] : state.groups.length ? state.groups : heard;  // gruppi che hanno una scheda
  function tabs() {
    return [["", "Tutto"], ...(state.direct || state.others ? [["direct", "Diretti"]] : []), ...(state.all ? [["all", "A tutti"]] : []),
      ...shown().map(g => [g, g])];
  }
  // Nella scheda di un gruppo si scrive a quel gruppo. Un destinatario scritto a mano non si tocca.
  let filled = "", addressed = "";
  function address() {
    if (state.view === addressed) return;
    addressed = state.view;
    const to = $("to"), group = /^\d+$/.test(state.view) ? state.view : "";
    if (["", filled].includes(to.value.trim())) to.value = filled = group; else filled = "";
  }
  function change() {
    if (!tabs().some(([id]) => id === state.view)) state.view = "";
    localStorage.setItem("messageFilters", JSON.stringify(state));
    address(); draw(); changed();
  }
  function button(text, pressed, action) {
    const b = el("button", "label", text);
    b.type = "button"; b.setAttribute("aria-pressed", String(pressed)); b.onclick = action;
    return b;
  }
  function draw() {
    const open = !$("filters").hidden, limited = KINDS.some(k => !state[k]) || state.groups.length;
    const now = JSON.stringify([state, heard, open]);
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
      $("hidden-note").textContent = s.hidden === 1 ? "1 messaggio delle ultime 24 ore nascosto dai filtri." : s.hidden + " messaggi delle ultime 24 ore nascosti dai filtri.";
      if (!tabs().some(([id]) => id === state.view)) change(); else draw();
    },
  };
};
