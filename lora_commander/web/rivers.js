// Elenco degli idrometri con una spunta accanto a ogni stazione: quelle spuntate avvisano con suono e riquadro (alarm.js).
// Con un evento aperto la scelta è dell'evento, uguale per tutte le postazioni (hub.change_rivers); senza evento resta in questo browser. Il nome si salva insieme al codice, per poterla nominare anche se sparisce dai dati.
"use strict";
window.RiverPanel = function ($, el, changed) {
  let own = {}, followed = own, event = null, state = null, drawn = "", waiting = 0;
  try { own = followed = JSON.parse(localStorage.getItem("riverFollow") || "{}") || {}; } catch (e) { /* si riparte da zero */ }
  const count = () => Object.keys(followed).length;
  const canWarn = r => r.first !== null || r.second !== null;
  const title = r => (r.river ? r.river + " · " : "") + r.name;
  const stations = n => n === 1 ? "1 stazione" : n + " stazioni";
  const plain = t => t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

  function follow(s) {  // di chi è la scelta: va chiamata prima degli avvisi
    event = s.event; followed = event ? event.rivers : own;
  }
  // Scelte fatte in questo browser che l'evento non ha: non avvisano, quindi va detto finché non si decide.
  const left = () => event && localStorage.getItem("riverSkip") !== String(event.id) ? Object.keys(own).filter(code => !event.rivers[code]) : [];

  async function post(action, codes) {
    const id = event.id;  // se intanto l'evento cambia, il server rifiuta
    try {
      const r = await fetch("api/rivers", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, event: id, codes }) });
      const data = await r.json();
      $("river-error").textContent = r.ok ? "" : "Non salvato: " + data.error;
      return r.ok;
    } catch (e) { $("river-error").textContent = "Non salvato: il programma non risponde."; return false; }
  }

  async function set(list, on) {
    const before = count();
    localStorage.removeItem("riverAlarm");
    if (event) {
      const codes = list.filter(r => on ? canWarn(r) && !followed[r.code] : followed[r.code]).map(r => r.code);
      waiting++;
      const saved = await post(on ? "add" : "remove", codes);
      if (saved) for (const r of list) if (!on) delete followed[r.code]; else if (canWarn(r)) followed[r.code] = title(r);  // senza aspettare i dati nuovi: la spunta non deve sparire e tornare
      waiting--; drawn = ""; if (state) update(state);  // se non è stato salvato la spunta torna com'era
      return changed(saved && on && !before);
    }
    for (const r of list) if (!on) delete own[r.code]; else if (canWarn(r)) own[r.code] = title(r);
    localStorage.setItem("riverFollow", JSON.stringify(own));
    drawn = ""; if (state) update(state);
    changed(!before && count() > 0);
  }

  function tick(list, name) {  // una spunta per una o più stazioni; il trattino vuol dire "alcune"
    const able = list.filter(canWarn), on = able.filter(r => followed[r.code]).length;
    const box = el("input", ""), label = el("label", "river-tick", box);
    box.type = "checkbox"; box.disabled = !able.length; box.checked = on > 0 && on === able.length; box.indeterminate = on > 0 && on < able.length;
    box.setAttribute("aria-label", "Avvisa per " + name); box.dataset.key = name;
    box.onchange = () => set(able, box.checked);
    return label;
  }

  function groups(list, by) {
    const found = new Map();
    for (const r of list) {
      const key = by === "zone" ? r.zone : r.river;
      if (!found.has(key)) found.set(key, []);
      found.get(key).push(r);
    }
    return [...found].sort((a, b) => a[0].localeCompare(b[0], "it", { numeric: true })).map(([key, items]) => [by !== "zone" ? key || "Fiume non indicato" :
      "Zona di allerta " + (key || "non indicata") + [...new Set(items.map(r => r.area).filter(a => a && a !== "-"))].map((a, i) => (i ? ", " : " · ") + a).join(""), items]);
  }

  function update(s) {
    state = s;
    const rivers = LoRaMap.riversHere(), show = $("river-show").value, words = plain($("river-search").value).split(/\s+/).filter(Boolean);
    const high = r => r.state === "first" || r.state === "second", watch = new Set(LoRaMap.riversToWatch().map(r => r.code));
    const names = Object.values(followed).sort();
    $("river-follow").textContent = names.length ? "Avviso acceso per " + stations(names.length) + (event ? " dell'evento «" + event.name + "», su tutte le postazioni: " : ", solo in questo browser: ") + names.slice(0, 8).join(", ") + (names.length > 8 ? " e altre " + (names.length - 8) : "") + "." :
      "Avviso spento: nessuna stazione spuntata." + (event ? " Quelle che spunti varranno per l'evento, su tutte le postazioni." : "");
    const rest = left();
    $("river-carry").hidden = !rest.length;
    $("river-carry-text").textContent = "In questo browser avevi scelto altre " + stations(rest.length) + ", che nell'evento non ci sono e non avvisano: " + rest.slice(0, 8).map(c => own[c]).sort().join(", ") + (rest.length > 8 ? " e altre " + (rest.length - 8) : "") + ".";
    $("river-tools").hidden = $("river-list").hidden = !rivers.length;
    if (!rivers.length) { drawn = ""; return; }
    const listed = rivers.filter(r => (show === "all" || (show === "mine" ? followed[r.code] : watch.has(r.code))) &&
      words.every(w => plain([r.river, r.name, r.area, "zona " + r.zone, r.province].join(" ")).includes(w)));
    const rows = groups(listed, $("river-by").value).map(([name, items]) => [name, items.sort((a, b) => high(b) - high(a)).map(r => [r, LoRaMap.riverShort(r)])]);
    const text = JSON.stringify(rows.map(([name, items]) => [name, items.map(([r, lines]) => [r.code, lines, Boolean(followed[r.code])])]));
    if (text === drawn || waiting) return;  // non si ridisegna sotto il dito, né mentre si salva una spunta
    drawn = text;
    const box = $("river-list"), top = box.scrollTop, focus = box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    box.replaceChildren(...(listed.length ? [el("div", "river-group", tick(listed, "tutte quelle in elenco"), el("div", "title", "Tutte quelle in elenco (" + listed.length + ")"))] : [el("div", "empty", show === "mine" && !words.length ? "Nessuna stazione spuntata." : "Nessuna stazione.")]),
      ...rows.flatMap(([name, items]) => [
        el("div", "river-group", tick(items.map(([r]) => r), name), el("div", "title", name + " (" + items.length + ")")),
        ...items.map(([r, [head, ...rest]]) => {
          const body = el("div", "body" + (r.lat === null ? "" : " located"), el("div", "title", ($("river-by").value === "zone" && r.river ? r.river + " · " : "") + head), ...rest.map(t => el("div", "label " + (high(r) ? "late" : "muted"), t)));
          if (r.lat !== null) { body.title = "Mostra in mappa"; body.onclick = () => LoRaMap.showRiver(r); }
          return el("div", "river-row", tick([r], title(r)), body);
        })]));
    box.scrollTop = top;
    if (focus) { const again = [...box.querySelectorAll("input")].find(i => i.dataset.key === focus); if (again) again.focus({ preventScroll: true }); }
  }

  // Un avviso che non può suonare va detto, stazione per stazione: i dati vengono da Internet, che in emergenza può mancare.
  function trouble(s) {
    const feed = s.river_feed, rest = left().length;
    if (rest) return "⚠ Fiumi: " + stations(rest) + " di questo browser non sono nell'evento e non avvisano. Decidi nell'elenco Fiumi.";
    if (!count()) return localStorage.getItem("riverAlarm") === "si" ? "⚠ L'avviso per l'Arno è cambiato e ora è spento: scegli le stazioni nell'elenco Fiumi." : "";
    if (!feed || (!feed.time && !feed.failed && !feed.radio)) return "";
    if (feed.failed && LoRaText.bridged(s)) return "";  // le misure arrivano dal ponte, via radio
    if (feed.failed) return "⚠ Avviso dei fiumi fermo: Centro Funzionale non raggiungibile" + (feed.time ? ", ultimi dati di " + LoRaMap.age(s.now - feed.time) : "") + ".";
    const still = Object.keys(followed).filter(code => !(s.now - s.river_times[code] <= 7200)).map(code => followed[code]).sort();
    return still.length ? "⚠ Nessuna misura da oltre 2 ore, qui l'avviso non può suonare: " + still.slice(0, 4).join(", ") + (still.length > 4 ? " e altre " + (still.length - 4) : "") + "." : "";
  }

  for (const id of ["river-show", "river-by"]) $(id).onchange = () => state && update(state);
  $("river-search").oninput = () => state && update(state);
  $("river-carry-add").onclick = async () => {
    const id = event.id, before = count();
    const saved = await post("add", left());
    if (saved) localStorage.setItem("riverSkip", id);
    changed(saved && !before);
  };
  $("river-carry-skip").onclick = () => { localStorage.setItem("riverSkip", event.id); changed(false); };
  $("river-choose").onclick = () => {
    if (!LoRaMap.internet && !LoRaMap.riversHere().length) document.querySelector("[data-mode=osm]").click();
    $("layers-open").click();
    $("river-section").scrollIntoView({ block: "start" });
  };
  return { follow, update, trouble, needed: () => count() > 0 || left().length > 0, active: () => count() > 0, has: r => Boolean(followed[r.code]) };
};
