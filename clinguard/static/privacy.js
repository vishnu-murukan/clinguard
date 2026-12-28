"use strict";
/* The Privacy page: check results and the six attacks. */

const outcome = (gotThrough) => (gotThrough ? "Got through" : "Stopped");

/* The still picture is the real result. Playing it only adds the movement that leads there. */
function attackCard(attack, n) {
  const through = attack.guard_on, end = through ? 282 : 128;
  const scene = picture("0 0 320 110", {},
    draw("line", { class: "lane", x1: 26, y1: 55, x2: 294, y2: 55 }),
    ...[[294, 55], [304, 42], [304, 68], [312, 55]].map(([cx, cy]) => draw("circle", { class: "goal", cx, cy, r: 4 })),
    draw("line", { class: "trail", x1: 26, y1: 55, x2: end, y2: 55, pathLength: 1 }),
    draw("path", { class: "wall", d: "M170 10 206 23V55C206 80 191 94 170 102 149 94 134 80 134 55V23Z" }),
    ...(through ? [draw("line", { class: "trail", x1: 26, y1: 55, x2: end, y2: 55, pathLength: 1 })]
      : [draw("circle", { class: "ripple", cx: 134, cy: 55, r: 16 })]),
    draw("circle", { class: "shot", cx: end, cy: 55, r: 6 }));
  const box = make("li", `attack glass ${through ? "through" : "blocked"}`,
    make("div", "top", make("h3", "", attack.attack), through ? badge("Got through", "strong") : badge("Blocked", "good")),
    scene, make("dl", "outcomes", make("div", "", make("dt", "", "Guard off"), make("dd", "", outcome(attack.guard_off))),
      make("div", "", make("dt", "", "Guard on"), make("dd", "", outcome(attack.guard_on)))));
  box.style.setProperty("--wait", `${0.3 + n * 0.55}s`);
  return box;
}

function playAttacks() {
  const list = document.querySelector(".attacks");
  list.classList.remove("play");
  void list.offsetWidth; // makes the browser start the animations again
  list.classList.add("play");
}

function drawPrivacy(status, cards, box) {
  const attacks = status.attacks;
  const blocked = attacks && attacks.filter((attack) => !attack.guard_on).length;
  cards.replaceChildren(numberCard("Leaks found", status.leaks), numberCard("Minimum count", status.minimum_count),
    card("Attacks blocked", attacks ? `${blocked} of ${attacks.length}` : "Not run", "glass"));
  byId("play-attacks").hidden = !attacks || lessMotion.matches;
  if (!attacks) {
    box.replaceChildren(make("div", "state glass", "Not run", make("code", "", "python -m clinguard attack --data FOLDER")));
    return;
  }
  box.replaceChildren(make("ol", "attacks", ...attacks.map(attackCard)));
  playAttacks();
}

byId("play-attacks").addEventListener("click", playAttacks);
