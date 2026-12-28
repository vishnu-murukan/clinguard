"use strict";
/* The patient field: one dot per patient, playing the funnel step by step.

   It is given only the counts the guarded API released. Which dots stay is random, so a dot
   stands for "a patient", never for a certain one. A hidden step has no count: it is named and skipped. */

const STEP_MS = 1600;      // five steps take 8 seconds
const MOVE_MS = 1250;      // how long the dots take to regroup
const FALL_MS = 1300;
const MOST_DOTS = 20000;   // above this, every dot stands for an equal share of patients
const TURN = Math.PI * 2;

const ease = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);
const mix = (from, to, share) => from + (to - from) * share;

/* A soft glowing dot, drawn once and then copied, which is much faster than blurring every dot. */
function glow(core, halo) {
  const size = 64, sprite = document.createElement("canvas");
  sprite.width = sprite.height = size;
  const pen = sprite.getContext("2d");
  const light = pen.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  light.addColorStop(0, core);
  light.addColorStop(0.16, core);
  light.addColorStop(0.24, halo.replace("A", "0.55"));
  light.addColorStop(0.5, halo.replace("A", "0.14"));
  light.addColorStop(1, halo.replace("A", "0"));
  pen.fillStyle = light;
  pen.fillRect(0, 0, size, size);
  return sprite;
}

class PatientField {
  /* steps: [{label, count}], where count is null if hidden. onStep(n) is called as each one starts. */
  constructor(canvas, steps, onStep) {
    this.canvas = canvas;
    this.pen = canvas.getContext("2d");
    this.steps = steps;
    this.onStep = onStep;
    this.sprites = {
      white: glow("rgba(226,236,255,1)", "rgba(140,170,255,A)"),
      violet: glow("rgba(178,146,255,1)", "rgba(139,92,246,A)"),
      teal: glow("rgba(160,255,240,1)", "rgba(45,226,197,A)"),
    };
    const everyone = steps.find((step) => step.count !== null)?.count ?? 0;
    this.perDot = Math.max(1, everyone / MOST_DOTS);
    this.dots = Array.from({ length: this.dotsFor(everyone) }, () => ({
      spread: Math.random(), depth: Math.random(), phase: Math.random() * TURN, pace: mix(0.3, 0.9, Math.random()),
      size: mix(0.75, 1.3, Math.random()), sprite: Math.random() < 0.38 ? "violet" : "white",
      from: null, to: null, fell: 0,
    }));
    this.running = false;
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  dotsFor(count) { return Math.round(count / this.perDot); }

  resize() {
    const box = this.canvas.getBoundingClientRect();
    if (!box.width) return; // the page is not showing
    const sharp = Math.min(window.devicePixelRatio || 1, 2);
    this.width = box.width;
    this.height = box.height;
    const [middle, list] = ["middle", "funnel"].map((name) => this.canvas.parentElement.querySelector(`.${name}`));
    this.floor = list ? list.offsetHeight + 28 : 0; // room for the list of steps below the dots
    if (middle) middle.style.bottom = `${this.floor}px`;
    this.canvas.width = Math.round(box.width * sharp);
    this.canvas.height = Math.round(box.height * sharp);
    this.pen.setTransform(sharp, 0, 0, sharp, 0, 0);
    if (this.alive !== undefined) {
      this.group();
      if (!this.running) this.draw(performance.now());
    }
  }

  /* Where the living dots gather: a wide field at first, then an ever tighter ring round the number. */
  group() {
    const share = this.steps.length > 1 ? this.step / (this.steps.length - 1) : 1;
    this.base = this.waiting ? 0 : this.floor;
    const half = { x: this.width / 2, y: (this.height - this.base) / 2 };
    const scale = Math.min(1, half.x / 290, half.y / 270);
    const hole = this.waiting ? 0 : scale; // room for the number, once there is one
    const inner = { x: mix(290, 186, share) * hole, y: mix(150, 186, share) * hole };
    const outer = { x: Math.max(inner.x + 8, mix(half.x * 0.97, 246 * scale, share ** 0.7)),
                    y: Math.max(inner.y + 8, mix(half.y * 0.95, 246 * scale, share)) };
    const living = this.dots.slice(0, this.alive);
    if (this.step > 0) living.sort((a, b) => a.to.angle - b.to.angle); // so nobody has to cross the number
    living.forEach((dot, n) => {
      const reach = Math.sqrt(dot.depth);
      const angle = this.step > 0 ? ((n + dot.spread * 0.8) / living.length) * TURN : dot.spread * TURN;
      // The first field reaches into the corners of the panel. Later ones are round.
      const corner = mix((Math.cos(angle) ** 6 + Math.sin(angle) ** 6) ** (-1 / 6), 1, Math.min(1, share * 4));
      const stretch = mix(1, corner, reach);
      dot.to = { angle, x: mix(inner.x, outer.x, reach) * stretch, y: mix(inner.y, outer.y, reach) * stretch };
      dot.from ??= { angle: angle - 0.7, x: dot.to.x * 0.55, y: dot.to.y * 0.55 };
    });
    const room = Math.PI * (outer.x * outer.y - inner.x * inner.y) / Math.max(1, this.alive);
    this.dotSize = Math.min(mix(1, 3.3, share), Math.max(0.6, Math.sqrt(room) / 9));
  }

  begin(n, now) {
    const { count } = this.steps[n];
    if (!this.waiting) this.onStep(n);
    if (count === null) return; // hidden: nothing moves, so the dots give nothing away
    this.dots.forEach((dot, i) => { if (dot.to && i < this.alive) dot.from = this.place(dot, now); });
    const left = Math.min(this.alive ?? Infinity, this.dotsFor(count));
    for (let i = left; i < (this.alive ?? 0); i += 1) this.dots[i].fell = now + Math.random() * 350;
    this.alive = left;
    this.oldTeal = this.teal ?? 0;
    this.teal = this.steps.length > 1 ? n / (this.steps.length - 1) : 1;
    this.oldSize = this.dotSize ?? 1;
    this.oldBase = this.base;
    this.step = n;
    this.moved = now;
    this.group();
    this.oldBase ??= this.base;
  }

  place(dot, now) {
    const share = ease(Math.min(1, Math.max(0, (now - this.moved) / MOVE_MS)));
    return { angle: mix(dot.from.angle, dot.to.angle, share), x: mix(dot.from.x, dot.to.x, share),
             y: mix(dot.from.y, dot.to.y, share) };
  }

  reset() {
    this.alive = this.dotSize = this.teal = this.base = undefined;
    this.step = 0;
    this.born = this.started = this.moved = performance.now();
    this.waiting = false;
    this.next = 0;
    for (const dot of this.dots) { dot.from = dot.to = null; dot.fell = 0; }
  }

  /* Only the drifting dots: no number, no step names, and nothing plays. */
  wait(still) {
    this.pause();
    this.reset();
    this.waiting = true;
    this.fresh = !still;
    this.begin(0, still ? this.started - 60000 : this.started);
    this.next = this.steps.length;
    if (!still) return this.run();
    this.still = true;
    this.draw(this.started);
  }

  play() {
    if (this.waiting) { // carry on from where the dots are
      this.waiting = this.fresh = false;
      this.started = performance.now();
      this.next = 0;
    } else {
      this.reset();
      this.fresh = true;
    }
    this.run();
  }

  /* The end of the story in one still picture, for people who turn motion off. */
  finish() {
    this.pause();
    this.reset();
    this.fresh = false;
    const long = this.started - 60000;
    this.steps.forEach((_, n) => this.begin(n, long));
    this.next = this.steps.length;
    for (const dot of this.dots) dot.fell = 0;
    this.still = true;
    this.draw(this.started);
  }

  run() {
    this.still = false;
    if (this.running) return;
    this.running = true;
    const tick = (now) => {
      if (!this.running) return;
      while (this.next < this.steps.length && now >= this.started + this.next * STEP_MS) this.begin(this.next++, now);
      this.draw(now);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  pause() { this.running = false; }

  draw(now) {
    if (this.alive === undefined || !this.width) return;
    const { pen } = this, share = ease(Math.min(1, (now - this.moved) / MOVE_MS));
    const middle = { x: this.width / 2, y: (this.height - mix(this.oldBase, this.base, share)) / 2 };
    const teal = mix(this.oldTeal, this.teal, share), size = mix(this.oldSize, this.dotSize, share) * 13;
    const arrive = this.fresh ? Math.min(1, (now - this.born) / 900) : 1;
    // While waiting the dots drift in place, or a long wait would turn the field out of its panel.
    const spin = this.still || this.waiting ? 0 : Math.max(0, now - this.started) / 1000 * 0.035;
    pen.clearRect(0, 0, this.width, this.height);
    pen.globalCompositeOperation = "lighter";
    this.drawHalo(middle, teal, now);
    this.dots.forEach((dot, i) => {
      if (!dot.to) return;
      const falling = i >= this.alive ? (now - dot.fell) / FALL_MS : 0;
      if (i >= this.alive && (falling >= 1 || !dot.fell)) return;
      const at = i < this.alive ? this.place(dot, now) : dot.from;
      const sway = this.still ? 0 : Math.sin((now / 1000) * dot.pace + dot.phase);
      const drop = Math.max(0, falling);
      const x = middle.x + Math.cos(at.angle + spin) * (at.x + sway * 7) + sway * 4 * drop;
      const y = middle.y + Math.sin(at.angle + spin) * (at.y + sway * 7) + drop * drop * 300;
      const wide = size * dot.size, strength = arrive * (1 - drop) * mix(0.8, 1, teal);
      const stamp = (sprite, alpha) => {
        if (alpha < 0.02) return;
        pen.globalAlpha = alpha;
        pen.drawImage(sprite, x - wide / 2, y - wide / 2, wide, wide);
      };
      stamp(this.sprites[dot.sprite], strength * (1 - teal));
      if (i < this.alive) stamp(this.sprites.teal, strength * teal);
    });
    pen.globalAlpha = 1;
    pen.globalCompositeOperation = "source-over";
  }

  /* Teal light behind the number, growing as the answer gets near. */
  drawHalo(middle, strength, now) {
    const beat = this.still ? 1 : 1 + Math.sin(now / 1100) * 0.06;
    const reach = Math.min(this.width / 2, middle.y) * 1.25 * beat;
    const light = this.pen.createRadialGradient(middle.x, middle.y, 0, middle.x, middle.y, reach);
    light.addColorStop(0, `rgba(45,226,197,${0.05 + 0.13 * strength})`);
    light.addColorStop(0.65, `rgba(45,226,197,${0.08 * strength})`);
    light.addColorStop(1, "rgba(45,226,197,0)");
    this.pen.fillStyle = light;
    this.pen.fillRect(middle.x - reach, middle.y - reach, reach * 2, reach * 2);
  }
}
