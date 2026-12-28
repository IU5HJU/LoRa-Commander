// Avvisi con suono e riquadro: meteo rosso, terremoti forti e vicini, operatori in allarme. Ognuno ha la sua spunta, spenta finché non la si mette;
// le scelte e gli avvisi già visti restano in questo browser.
// Al posto di check può esserci active(): dice lui se è acceso (fiumi, una spunta per stazione).
// kinds: { storage, title, check, note, items(state) → [{ keys, name, text, age, fresh, show }], oppure null se i dati mancano }
"use strict";
window.RadioAlarm = function (box, el, kinds) {
  let state = null, audio = null, pending = false, drawn = "";
  for (const kind of kinds) {
    kind.on = kind.active ? kind.active() : localStorage.getItem(kind.storage) === "si"; kind.seen = new Set(); kind.sounded = new Set();
    try { kind.seen = new Set(JSON.parse(localStorage.getItem(kind.storage + "Seen") || "[]")); } catch (e) { /* si riparte da zero */ }
    kind.save = () => localStorage.setItem(kind.storage + "Seen", JSON.stringify([...kind.seen]));
  }
  const anyOn = () => kinds.some(kind => kind.on);

  function beep() {  // due note ripetute tre volte
    pending = false;
    for (let i = 0; i < 6; i++) {
      const tone = audio.createOscillator(), volume = audio.createGain(), at = audio.currentTime + i * .25;
      tone.frequency.value = i % 2 ? 660 : 880;
      volume.gain.setValueAtTime(.3, at); volume.gain.exponentialRampToValueAtTime(.001, at + .22);
      tone.connect(volume); volume.connect(audio.destination);
      tone.start(at); tone.stop(at + .23);
    }
  }
  function openAudio() {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!audio && Audio) { audio = new Audio(); audio.onstatechange = () => { if (pending && audio.state === "running") beep(); hint(); }; }
    return audio;
  }
  function sound() {
    if (!openAudio()) return;
    if (audio.state === "running") beep(); else { pending = true; audio.resume().catch(() => {}); }
    hint();
  }
  // I browser permettono il suono solo dopo un tocco sulla pagina: dopo un ricaricamento bisogna dirlo.
  function hint() {
    for (const kind of kinds) kind.note.hidden = !kind.on || Boolean(audio && audio.state === "running");
  }
  function touched() {
    if (!anyOn() || (audio && audio.state === "running")) return;
    if (openAudio()) audio.resume().then(hint).catch(() => {});
  }

  function update(s) {
    state = s;
    let ring = false;
    const groups = [];
    for (const kind of kinds) {
      if (kind.active) kind.on = kind.active();
      const items = kind.last = kind.items(s) || kind.last || [];  // null: non si sa, resta tutto com'era
      const active = new Set(items.flatMap(item => item.keys));
      // Finita la situazione si dimentica: se torna, avvisa di nuovo.
      let changed = false;
      for (const key of [...kind.seen]) if (!active.has(key)) { kind.seen.delete(key); changed = true; }
      for (const key of [...kind.sounded]) if (!active.has(key)) kind.sounded.delete(key);
      if (changed) kind.save();
      const open = kind.on ? items.filter(item => item.keys.some(key => !kind.seen.has(key))) : [];
      const fresh = open.filter(item => item.fresh).flatMap(item => item.keys).filter(key => !kind.seen.has(key) && !kind.sounded.has(key));
      if (fresh.length) { fresh.forEach(key => kind.sounded.add(key)); ring = true; }
      if (open.length) groups.push({ kind, open });
    }
    if (ring) sound();  // un suono solo, anche se gli avvisi nuovi sono più d'uno
    hint();

    const text = JSON.stringify(groups.map(({ kind, open }) => [kind.storage, open.map(item => [item.keys, item.name, item.text])]));
    const ages = groups.flatMap(({ open }) => open.map(item => item.age));
    if (text === drawn) { box.querySelectorAll(".age").forEach((e, i) => { if (e.textContent !== ages[i]) e.textContent = ages[i]; }); return; }
    drawn = text;
    box.hidden = !groups.length;
    box.replaceChildren(...groups.flatMap(({ kind, open }) => {
      const done = el("button", "label", "Ho visto");
      done.type = "button";
      done.onclick = () => { open.flatMap(item => item.keys).forEach(key => kind.seen.add(key)); kind.save(); update(state); };
      return [el("div", "title", kind.title), ...open.map(item => {
        const row = el("button", "row", el("strong", "", item.name), el("span", "", item.text), el("span", "age label", item.age));
        row.type = "button"; row.title = "Mostra in mappa";
        row.onclick = item.show;
        return row;
      }), done];
    }));
  }

  for (const kind of kinds.filter(k => k.check)) {
    kind.check.checked = kind.on;
    kind.check.onchange = () => {
      kind.on = kind.check.checked;
      localStorage.setItem(kind.storage, kind.on ? "si" : "no");
      if (!kind.on) kind.sounded.clear();
      if (!anyOn()) pending = false;
      if (state) update(state);
      if (kind.on && !kind.sounded.size) sound();  // suono di prova, se non è già partito quello di un avviso
      hint();
    };
  }
  for (const type of ["pointerup", "keydown"]) document.addEventListener(type, touched);
  hint();
  return { update, test: sound };
};
