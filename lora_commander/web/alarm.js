// Avviso per il meteo: suono e riquadro quando una stazione con posizione supera una soglia rossa.
// Spento finché non si mette la spunta; la scelta e gli avvisi già visti restano in questo browser.
"use strict";
window.WeatherAlarm = function (box, check, note, el) {
  let on = localStorage.getItem("weatherAlarm") === "si", seen = new Set(), state = null, audio = null, pending = false, drawn = "";
  try { seen = new Set(JSON.parse(localStorage.getItem("weatherAlarmSeen") || "[]")); } catch (e) { /* si riparte da zero */ }
  const sounded = new Set();
  const save = () => localStorage.setItem("weatherAlarmSeen", JSON.stringify([...seen]));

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
    note.hidden = !on || Boolean(audio && audio.state === "running");
  }
  function touched() {
    if (!on || (audio && audio.state === "running")) return;
    if (openAudio()) audio.resume().then(hint).catch(() => {});
  }

  function update(s) {
    state = s;
    const red = s.weather.filter(w => w.lat !== null && w.alert.red.length);
    const keys = w => w.alert.red.map(field => w.station + ":" + field);
    const active = new Set(red.flatMap(keys));
    // Finita la situazione si dimentica: se torna, avvisa di nuovo.
    let changed = false;
    for (const key of [...seen]) if (!active.has(key)) { seen.delete(key); changed = true; }
    for (const key of [...sounded]) if (!active.has(key)) sounded.delete(key);
    if (changed) save();
    const open = on ? red.filter(w => keys(w).some(key => !seen.has(key))) : [];
    const fresh = open.filter(w => s.now - w.ts <= 3600).flatMap(keys).filter(key => !seen.has(key) && !sounded.has(key));
    if (fresh.length) { fresh.forEach(key => sounded.add(key)); sound(); }
    hint();

    const text = JSON.stringify(open.map(w => [w.station, w.ts, w.alert.reasons]));
    const ages = open.map(w => LoRaMap.origin(w) + (s.now - w.ts > 3600 ? ", dato vecchio" : ""));
    if (text === drawn) { box.querySelectorAll(".age").forEach((e, i) => { if (e.textContent !== ages[i]) e.textContent = ages[i]; }); return; }
    drawn = text;
    box.hidden = !open.length;
    if (!open.length) { box.replaceChildren(); return; }
    const done = el("button", "label", "Ho visto");
    done.type = "button";
    done.onclick = () => { open.flatMap(keys).forEach(key => seen.add(key)); save(); update(state); };
    box.replaceChildren(el("div", "title", "⚠ Meteo: situazione grave"), ...open.map((w, i) => {
      const row = el("button", "row", el("strong", "", w.station + (w.place ? " · " + w.place : "")),
        el("span", "", w.alert.reasons.join(", ")), el("span", "age label", ages[i]));
      row.type = "button"; row.title = "Mostra in mappa";
      row.onclick = () => LoRaMap.show(w);
      return row;
    }), done);
  }

  check.checked = on;
  check.onchange = () => {
    on = check.checked;
    localStorage.setItem("weatherAlarm", on ? "si" : "no");
    if (!on) { pending = false; sounded.clear(); }
    if (state) update(state);
    if (on && !sounded.size) sound();  // suono di prova, se non è già partito quello di un avviso
    hint();
  };
  for (const type of ["pointerup", "keydown"]) document.addEventListener(type, touched);
  hint();
  return { update };
};
