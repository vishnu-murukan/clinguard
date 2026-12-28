"use strict";
/* Loads each page the first time it is opened, and switches between them. */

const PAGES = { overview: "Overview", query: "Query", quality: "Data Quality", privacy: "Privacy" };

const quality = () => get("/quality");
const status = () => get("/dashboard/status");
const names = () => get("/dashboard/options");

const LOAD = {
  overview() {
    fill(["row-cards"], quality, drawRowCards);
    fill(["field"], () => Promise.all([get("/research-question"), names()]), drawField);
    fill(["checks"], status, drawChecks);
  },
  query() {
    byId("submit").disabled = true;
    fill(["result"], names, (found) => {
      options = found;
      startForm();
    });
  },
  quality() { fill(["flow", "rules"], () => Promise.all([quality(), names()]), drawQuality); },
  privacy() { fill(["privacy-cards", "attacks"], status, drawPrivacy); },
};
const opened = new Set();

function openPage(moveFocus) {
  const asked = location.hash.slice(1);
  const page = Object.hasOwn(PAGES, asked) ? asked : "overview";
  for (const id of Object.keys(PAGES)) byId(id).hidden = id !== page;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === `#${page}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${PAGES[page]} - ClinGuard`;
  if (moveFocus) byId(`${page}-title`).focus();
  if (page !== "overview") field?.pause();
  else if (field && !lessMotion.matches) field.run();
  if (!opened.has(page)) {
    opened.add(page);
    LOAD[page]();
  }
}

window.addEventListener("hashchange", () => openPage(true));
openPage(false);
