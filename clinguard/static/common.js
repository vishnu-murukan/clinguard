"use strict";
/* Helpers shared by every page.
   Every value is added as text, never as HTML. Patient counts come only from the guarded API. */

const byId = (id) => document.getElementById(id);

// --- Building blocks -----------------------------------------------------

function make(tag, className, ...content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...content); // strings become text nodes
  return node;
}

function shown(value) {
  if (typeof value === "number") return value.toLocaleString("en-US");
  const text = String(value);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/* The API hides small row counts as words. Adding up the rest would give them away. */
function total(values) {
  return values.every((value) => typeof value === "number")
    ? values.reduce((sum, value) => sum + value, 0) : "Hidden";
}

function badge(word, kind = "") {
  return make("span", `badge ${kind}`, word);
}

function card(label, value, className = "", kind = "card") {
  return make("dl", `${kind} ${className}`, make("dt", "", label), make("dd", "", value));
}

function draw(tag, attributes, ...content) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...content);
  return node;
}

/* Every picture repeats what the words beside it say, so screen readers skip it. */
function picture(box, attributes, ...content) {
  return draw("svg", { viewBox: box, "aria-hidden": "true", ...attributes }, ...content);
}

function bar(share) {
  const row = { height: "100%", rx: 3 };
  return picture("0 0 100 8", { preserveAspectRatio: "none" },
    draw("rect", { ...row, class: "track", width: 100 }), draw("rect", { ...row, class: "bar", width: share * 100 }));
}

// --- Motion --------------------------------------------------------------

const lessMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

/* Counts a number up or down to its real value. Words are shown as they are. */
function countTo(node, value, from = 0, length = 900) {
  const run = (node.countRun = (node.countRun ?? 0) + 1); // a newer count replaces an older one
  if (typeof value !== "number" || lessMotion.matches || from === value) {
    node.textContent = shown(value);
    return;
  }
  const start = performance.now();
  const tick = (now) => {
    if (node.countRun !== run) return;
    const share = Math.min(1, Math.max(0, now - start) / length);
    node.textContent = shown(Math.round(from + (value - from) * (1 - (1 - share) ** 3)));
    if (share < 1) requestAnimationFrame(tick);
  };
  node.textContent = shown(from);
  requestAnimationFrame(tick);
}

function numberCard(label, value) {
  const node = card(label, "", "glass");
  countTo(node.lastChild, value);
  return node;
}

// --- Talking to the API --------------------------------------------------

async function get(path) {
  const reply = await fetch(path);
  if (!reply.ok) throw new Error(`status ${reply.status}`);
  return reply.json();
}

/* Shows Loading, then the result, or Unavailable with a Retry button. */
async function fill(ids, load, draw) {
  const boxes = ids.map(byId);
  boxes.forEach((box) => box.replaceChildren(make("p", "state", "Loading")));
  try {
    draw(await load(), ...boxes);
  } catch {
    boxes.forEach((box) => {
      const retry = make("button", "plain", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => fill(ids, load, draw));
      box.replaceChildren(make("div", "state error", "Unavailable", retry));
    });
  }
}
