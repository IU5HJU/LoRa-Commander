// Testi usati sia dalla mappa sia dalla pagina Motore.
"use strict";
window.LoRaText = (function () {
  const num = (v, d = 0) => v.toLocaleString("it-IT", { maximumFractionDigits: d });
  const age = s => s < 60 ? "adesso" : s < 3600 ? Math.floor(s / 60) + " min fa" : s < 172800 ? Math.floor(s / 3600) + " h fa" : Math.floor(s / 86400) + " giorni fa";
  const has = v => v !== null && v !== undefined;
  // Vento: la freccia punta dove va, come sulle carte; il testo dice da dove viene. Le soglie forte e molto forte sono quelle
  // gialla e rossa di weather.py; 20 km/h separa la brezza (fino a forza 3 Beaufort) dal vento moderato.
  const WIND = [[62, "molto forte", "#c4001a", 5.5], [40, "forte", "#e87500", 5], [20, "moderato", "#1b3a9c", 4.5], [1, "debole", "#009fe3", 4], [0, "calma", "#009fe3", 3.5]];
  const windLevel = w => WIND.find(([from]) => w.wind >= from);
  const COMPASS = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ovest", "ovest", "nord-ovest"];
  const windText = w => !has(w.wind) ? "" : w.wind < 1 ? "vento calmo" : "vento " + windLevel(w)[1] + " " + num(w.wind) + " km/h" +
    (has(w.wind_dir) ? " da " + COMPASS[Math.round(w.wind_dir / 45) % 8] + " (" + num(w.wind_dir) + "°)" : ", direzione non indicata");
  function longText(w) {
    return [["temp", "", " °C", 1], ["humidity", "umidità ", "%", 0], ["rain", "pioggia ", " mm", 1], ["rain_day", "da mezzanotte ", " mm", 1],
      ["wind", "", "", 0], ["gust", "raffica ", " km/h", 0], ["pressure", "pressione ", " hPa", 1], ["pressure_local", "pressione in quota ", " hPa", 1]]
      .filter(([key]) => has(w[key])).map(([key, before, unit, digits]) => key === "wind" ? windText(w) : before + num(w[key], digits) + unit).join(" · ");
  }
  const alertText = w => w.alert.level ? (w.alert.level === 2 ? "Situazione grave: " : "Attenzione: ") + w.alert.reasons.join(", ") : "";
  const origin = (w, now) => w.network + ": " + (w.source === "text" ? "messaggio METEO" : "sensore della stazione") + " · " + age(now - w.ts) + (w.approx ? " · posizione dal locatore" : "");
  // Copia su chiavetta: se manca non è un guasto; lo sono un errore o copie ferme da più di due giorni.
  const backupLate = s => { const c = s.backup; return Boolean(c && (c.result === "error" || (c.result === "ok" && c.message) || (c.time && s.now - c.time > 2 * 86400))); };
  return { backupLate, num, age, has, WIND, windLevel, longText, alertText, origin };
})();
