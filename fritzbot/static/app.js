"use strict";

document.querySelectorAll("[data-pruefen]").forEach((knopf) => {
  knopf.addEventListener("click", async () => {
    const formular = knopf.form;
    const ausgabe = knopf.closest("section").querySelector("output");
    ausgabe.className = "";
    ausgabe.textContent = "Wird geprüft …";
    knopf.disabled = true;
    try {
      const antwort = await fetch(knopf.dataset.pruefen, { method: "POST", body: new FormData(formular) });
      const ergebnis = await antwort.json();
      ausgabe.className = ergebnis.ok ? "erfolg" : "fehler";
      ausgabe.textContent = ergebnis.text;
      (ergebnis.chats || []).forEach((chat) => {
        const wahl = document.createElement("button");
        wahl.type = "button";
        wahl.className = "zweit";
        wahl.textContent = `${chat.name} (${chat.id})`;
        wahl.addEventListener("click", () => {
          formular.elements.telegram_chat_id.value = chat.id;
          ausgabe.textContent = `Übernommen: ${chat.name}`;
        });
        ausgabe.append(" ", wahl);
      });
    } catch {
      ausgabe.className = "fehler";
      ausgabe.textContent = "Der Bot antwortet nicht. Läuft der Container noch?";
    } finally {
      knopf.disabled = false;
    }
  });
});

document.querySelectorAll("form[data-frage]").forEach((formular) => {
  formular.addEventListener("submit", (ereignis) => {
    if (!window.confirm(formular.dataset.frage)) ereignis.preventDefault();
  });
});

const auswahl = document.getElementById("auswahl");
if (auswahl) {
  const alle = document.getElementById("alle-waehlen");
  const anwenden = document.getElementById("anwenden");
  const meldung = document.getElementById("alle-meldung");
  const papierkorb = document.getElementById("alle-papierkorb");
  const haken = [...document.querySelectorAll("[data-typ]")];
  const speichern = document.getElementById("speichern");
  const beschriftung = document.getElementById("auswahl-text");
  [alle, ...haken].forEach((element) => { element.hidden = false; });

  const aktualisieren = () => {
    const anzahl = haken.filter((h) => h.checked).length;
    alle.checked = anzahl === haken.length;
    alle.indeterminate = anzahl > 0 && anzahl < haken.length;
    anwenden.disabled = anzahl === 0 || (meldung.value === "-" && papierkorb.value === "-");
    beschriftung.textContent = `${anzahl} ausgewählt`;
    auswahl.hidden = anzahl === 0;
    speichern.hidden = anzahl > 0;
  };
  alle.addEventListener("change", () => {
    haken.forEach((h) => { h.checked = alle.checked; });
    aktualisieren();
  });
  [...haken, meldung, papierkorb].forEach((e) => e.addEventListener("change", aktualisieren));

  anwenden.addEventListener("click", () => {
    const felder = anwenden.form.elements;
    haken.filter((h) => h.checked).forEach((h) => {
      if (meldung.value !== "-") felder[`meldung-${h.dataset.typ}`].value = meldung.value;
      if (papierkorb.value !== "-") felder[`papierkorb-${h.dataset.typ}`].value = papierkorb.value;
    });
    anwenden.form.requestSubmit();
  });
  aktualisieren();
}

const menue = document.querySelector(".menue");
if (menue) {
  document.addEventListener("click", (ereignis) => {
    if (!menue.contains(ereignis.target)) menue.open = false;
  });
  document.addEventListener("keydown", (ereignis) => {
    if (ereignis.key !== "Escape" || !menue.open) return;
    menue.open = false;
    menue.querySelector("summary").focus();
  });
}
