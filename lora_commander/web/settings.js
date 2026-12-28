// Menu Impostazioni. I valori stanno sul server e valgono per tutte le postazioni.
// Per aggiungerne uno: un campo con data-setting="nome" nella finestra e il suo valore di base in settings.py.
"use strict";
window.SettingsMenu = function ($, changed) {
  let values = {};
  const box = $("settings"), fields = [...box.querySelectorAll("[data-setting]")];
  $("settings-open").onclick = () => {
    for (const field of fields) field.value = values[field.dataset.setting] ?? "";
    $("settings-error").textContent = "";
    box.showModal();
  };
  $("settings-cancel").onclick = () => box.close();
  $("settings-form").addEventListener("submit", async ev => {
    ev.preventDefault();
    try {
      const r = await fetch("api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(fields.map(f => [f.dataset.setting, Number(f.value)]))) });
      const data = await r.json();
      $("settings-error").textContent = r.ok ? "" : data.error;
      if (r.ok) { box.close(); await changed(); }
    } catch (e) { $("settings-error").textContent = "Il programma non risponde."; }
  });
  return { update(s) { values = s.settings; } };
};
