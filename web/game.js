// The games: draws the level over the same painted set the films use.
import { newGame, step } from "./physics.js";
import { api, el } from "./app.js";

const hexMix = (a, b, t) => "#" + [1, 3, 5].map(i => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - t) + parseInt(b.slice(i, i + 2), 16) * t).toString(16).padStart(2, "0")).join("");
const picture = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error("The painted set did not load.")); i.src = src; });

export async function play(title, stage, viewer, leave) {
  const level = title.media.level, C = title.media.colours;
  const layers = await Promise.all(title.media.layers.map(picture));
  const canvas = el("canvas", { "aria-label": title.name + ", a side-scrolling game" }), ctx = canvas.getContext("2d");
  const meter = el("meter", { min: 0, max: 1, low: 0.3, high: 0.5, optimum: 1 });
  const clues = el("span"), quit = el("button", { class: "btn", onclick: () => end() }, "Leave");
  const music = el("audio", { src: title.media.music, loop: true }); music.volume = 0.6;
  const keys = new Set(), pressed = new Set();
  const touch = (label, key) => el("button", {
    "aria-label": label, onpointerdown: e => { e.preventDefault(); keys.add(key); pressed.add(key); },
    onpointerup: () => keys.delete(key), onpointercancel: () => keys.delete(key), onpointerleave: () => keys.delete(key),
  }, { left: "◀", right: "▶", jump: "Jump", light: "Light" }[key]);
  stage.replaceChildren(canvas,
    el("div", { class: "hud" }, el("label", {}, "Nerve ", meter), clues, quit),
    el("div", { class: "touch" }, el("div", {}, touch("Left", "left"), touch("Right", "right")), el("div", {}, touch("Light", "light"), touch("Jump", "jump"))),
    music);

  let g = newGame(level), over = false, card = null, last = performance.now(), spare = 0, cam = 0, camY = 2, shake = 0, notice = "", noticeFor = 0, padWas = {};
  window.briansflixGame = { get state() { return g; }, level }; // for tests and tinkering
  const map = { ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right", ArrowUp: "jump", KeyW: "jump", Space: "jump", ArrowDown: "down", KeyS: "down", KeyE: "light", KeyF: "light", ShiftLeft: "light" };
  const down = e => {
    if (e.code === "Escape") { e.preventDefault(); return card ? 0 : pause(); }
    const k = map[e.code]; if (!k || card) return; e.preventDefault(); if (!e.repeat) pressed.add(k); keys.add(k); music.play().catch(() => {});
  };
  const up = e => keys.delete(map[e.code]), blur = () => keys.clear();
  addEventListener("keydown", down); addEventListener("keyup", up); addEventListener("blur", blur);

  function end() {
    over = true; music.pause();
    removeEventListener("keydown", down); removeEventListener("keyup", up); removeEventListener("blur", blur);
    delete window.briansflixGame; leave();
  }
  function show(...parts) {
    card?.remove(); keys.clear(); pressed.clear();
    card = el("div", { class: "choose", role: "dialog" }, ...parts); stage.append(card); card.querySelector("button")?.focus();
  }
  function hide() { card?.remove(); card = null; last = performance.now(); }
  function pause() { show(el("h2", {}, "Paused"), el("button", { class: "btn", onclick: hide }, "Carry on"), el("button", { class: "btn", onclick: end }, "Leave the game")); }

  async function accuse() {
    const facts = Object.assign({}, ...level.clues.filter((c, i) => g.found[i]).map(c => c.establishes || {}));
    const missing = g.found.filter(f => !f).length;
    const list = await api("/api/suspects", { title: title.id, facts });
    show(el("h2", {}, "Who did it?"),
      el("p", {}, missing ? `You left ${missing} ${missing === 1 ? "clue" : "clues"} behind.` : "You found everything there was to find."),
      ...list.filter(s => s.possible).map(s => el("button", { class: "btn", onclick: () => name(s.id) }, `${s.name}, ${s.role}`)),
      missing ? el("button", { class: "btn", onclick: () => { g.x = level.exit - 4; hide(); } }, "Go back and look again") : "");
  }
  async function name(who) {
    const r = await api("/api/accuse", { title: title.id, viewer, who, stability: g.stability });
    show(...r.lines.map(l => el("p", {}, l.name ? el("b", {}, l.name + ": ") : "", l.text)), el("h2", {}, r.ending),
      el("p", {}, `${r.found} of ${r.endings} endings found.`),
      el("button", { class: "btn", onclick: () => { g = newGame(level); hide(); } }, "Play again"), el("button", { class: "btn", onclick: end }, "Back to the lobby"));
  }
  const say = t => { notice = t; noticeFor = 2.6; };

  function controls() {
    const pad = [...(navigator.getGamepads?.() || [])].find(p => p?.connected);
    let move = (keys.has("right") ? 1 : 0) - (keys.has("left") ? 1 : 0), held = keys.has("jump"), jump = pressed.has("jump"), light = pressed.has("light"), dn = keys.has("down");
    if (pad) {
      const b = i => !!pad.buttons[i]?.pressed, ax = pad.axes[0] || 0, now = { a: b(0), x: b(2) || b(1) || b(5), start: b(9) };
      if (card) { // the pad also works the cards
        const all = [...card.querySelectorAll("button")], at = all.indexOf(document.activeElement), y = b(13) || pad.axes[1] > 0.6 ? 1 : b(12) || pad.axes[1] < -0.6 ? -1 : 0;
        if (y && !padWas.y) all[(at + y + all.length) % all.length]?.focus();
        if (now.a && !padWas.a) document.activeElement?.click?.();
        padWas = { ...now, y };
      } else {
        if (Math.abs(ax) > 0.25) move = ax; if (b(14)) move = -1; if (b(15)) move = 1;
        jump ||= now.a && !padWas.a; held ||= now.a; light ||= now.x && !padWas.x; dn ||= b(13) || pad.axes[1] > 0.7;
        if (now.start && !padWas.start) pause(); padWas = now;
      }
    }
    pressed.clear();
    return { move, jump, held, light, down: dn };
  }

  function person(x, y, s, face, col, lit, stride, hat) { // x,y: feet, in pixels; s: height
    ctx.save(); ctx.translate(x, y); ctx.scale(face * s, -s); ctx.lineCap = "round";
    const body = (c, o) => {
      ctx.strokeStyle = ctx.fillStyle = c; ctx.lineWidth = 0.075 + o;
      for (const q of [0, Math.PI]) { const a = Math.sin(stride + q) * 0.16; ctx.beginPath(); ctx.moveTo(0, 0.48); ctx.lineTo(a * 0.6, 0.24); ctx.lineTo(a, 0.04 + Math.max(0, Math.cos(stride + q)) * 0.05); ctx.stroke(); }
      ctx.beginPath(); ctx.moveTo(-0.09 - o, 0.82); ctx.lineTo(0.09 + o, 0.82); ctx.lineTo(0.13 + o, 0.34 - o); ctx.lineTo(-0.15 - o, 0.34 - o); ctx.fill();
      ctx.lineWidth = 0.055 + o; ctx.beginPath(); ctx.moveTo(0.02, 0.78); ctx.lineTo(0.08, 0.6); ctx.lineTo(0.17, 0.56); ctx.stroke();
      ctx.beginPath(); ctx.arc(0.02, 0.92, 0.072 + o / 2, 0, 7); ctx.fill();
      if (hat) { ctx.fillRect(-0.08, 0.95, 0.2, 0.025 + o); ctx.fillRect(-0.045, 0.95, 0.13, 0.085); }
    };
    ctx.translate(-0.012, 0.008); body(lit, 0.012); ctx.translate(0.02, -0.012); body(col, 0);
    ctx.restore();
  }

  function draw() {
    const dpr = Math.min(2, devicePixelRatio || 1), W = canvas.clientWidth, H = canvas.clientHeight;
    if (canvas.width !== Math.round(W * dpr)) canvas.width = Math.round(W * dpr);
    if (canvas.height !== Math.round(H * dpr)) canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const T = Math.max(30, Math.min(H / 12, W / 14)), t = g.time;
    cam += (g.x + g.face * 1.5 - cam) * 0.09; camY += (g.y - camY) * 0.06;
    const left = Math.max(0, Math.min(level.ground.length - W / T, cam - W / T / 2)), jolt = shake * Math.sin(t * 70) * 5;
    const X = x => (x - left) * T + jolt, Y = y => H - (y - Math.max(0, camY - 4)) * T - T;
    layers.forEach((img, k) => { // the set, mirrored at each end so it never shows a seam
      const w = img.width * H / img.height, off = left * T * [0.03, 0.14, 0.32][k];
      for (let i = Math.floor(off / w); i * w < off + W; i++) {
        ctx.save(); ctx.translate(i * w - off + (i % 2 ? w : 0), 0); if (i % 2) ctx.scale(-1, 1); ctx.drawImage(img, 0, 0, w + 1, H); ctx.restore();
      }
      if (k === 0 && title.world === "coast") {
        ctx.fillStyle = hexMix(C.low, C.near, 0.55); ctx.fillRect(0, H * 0.66, W, H); ctx.fillStyle = C.light;
        for (let i = 0; i < 70; i++) { const d = i / 70; ctx.globalAlpha = 0.12 + 0.12 * Math.sin(t * 2 + i * 7); ctx.fillRect((i * 97.3 % 1) * W + ((i * 211) % W), H * (0.665 + d * d * 0.33), 14 + 60 * d, 1 + d * 2); }
        ctx.globalAlpha = 1;
      }
    });
    const earth = hexMix(C.near, "#000000", 0.25), edge = hexMix(C.far, C.light, 0.35);
    const a = Math.max(0, Math.floor(left) - 1), b = Math.min(level.ground.length, Math.ceil(left + W / T) + 1);
    for (let x = a; x < b; x++) { const h = level.ground[x]; if (!h) continue; ctx.fillStyle = earth; ctx.fillRect(X(x), Y(h), T + 1, H); ctx.fillStyle = edge; ctx.fillRect(X(x), Y(h), T + 1, 3);
      if ((level.ground[x - 1] ?? h) < h) ctx.fillRect(X(x), Y(h), 2, (h - level.ground[x - 1]) * T); }
    for (const l of level.ledges) { ctx.fillStyle = earth; ctx.fillRect(X(l.from), Y(l.y), (l.to - l.from) * T, T * 0.3); ctx.fillStyle = edge; ctx.fillRect(X(l.from), Y(l.y), (l.to - l.from) * T, 3); }
    ctx.textAlign = "center"; ctx.font = `700 ${T * 0.42}px "Avenir Next Condensed","Arial Narrow",sans-serif`;
    const sign = (x, y, s) => { const w = ctx.measureText(s).width + T * 0.5; ctx.fillStyle = earth; ctx.fillRect(X(x) - 3, Y(y + 2), 6, T * 2); ctx.fillRect(X(x) - w / 2, Y(y + 2.8), w, T * 0.8); ctx.fillStyle = C.light; ctx.fillText(s, X(x), Y(y + 2.24)); };
    for (const s of level.signs) sign(s.x, level.ground[s.x], s.text);
    sign(level.exit, level.ground[level.exit], "Name the culprit");
    level.clues.forEach((c, i) => { if (g.found[i]) return; const x = X(c.x), y = Y(c.y + 0.6 + 0.1 * Math.sin(t * 2.5)), r = T * 1.3, q = ctx.createRadialGradient(x, y, 0, x, y, r);
      q.addColorStop(0, C.light + "cc"); q.addColorStop(1, C.light + "00"); ctx.fillStyle = q; ctx.fillRect(x - r, y - r, 2 * r, 2 * r); ctx.fillStyle = "#fffdf0"; ctx.fillRect(x - T * 0.17, y - T * 0.22, T * 0.34, T * 0.44); });
    for (const w of g.watchers) { person(X(w.x), Y(w.y), T * 1.75, w.face, earth, w.stunned > 0 ? "#ffffff" : "#e2553f", w.stunned > 0 ? 0 : w.x * 2.6, true);
      if (w.stunned <= 0) { const lx = X(w.x + w.face * 0.32), ly = Y(w.y + 0.95), q = ctx.createRadialGradient(lx, ly, 0, lx, ly, T); q.addColorStop(0, "#ff6a4fbb"); q.addColorStop(1, "#ff6a4f00"); ctx.fillStyle = q; ctx.fillRect(lx - T, ly - T, 2 * T, 2 * T); } }
    if (g.light) { const x = X(g.x), y = Y(g.y + 1), q = ctx.createLinearGradient(x, 0, x + g.face * T * 7, 0); q.addColorStop(0, "#fff8dcdd"); q.addColorStop(1, "#fff8dc00"); ctx.globalAlpha = g.light * 2; ctx.fillStyle = q; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + g.face * T * 7, y - T * 2); ctx.lineTo(x + g.face * T * 7, y + T * 1.6); ctx.fill(); ctx.globalAlpha = 1; }
    if (!g.safe || Math.floor(t * 12) % 2) person(X(g.x), Y(g.y), T * 1.75, g.face, "#0d1020", C.light, g.grounded ? g.walked * 2.6 : 0.9, false);
    const v = ctx.createRadialGradient(W / 2, H / 2, H * 0.45, W / 2, H / 2, W * 0.75); v.addColorStop(0, "#0000"); v.addColorStop(1, `rgba(0,0,0,${0.75 - 0.45 * g.stability})`); ctx.fillStyle = v; ctx.fillRect(0, 0, W, H);
    if (noticeFor > 0) { ctx.font = `600 ${T * 0.46}px "Avenir Next",system-ui,sans-serif`; ctx.fillStyle = "#fff"; ctx.shadowColor = "#000"; ctx.shadowBlur = 8; ctx.fillText(notice, W / 2, H * 0.24); ctx.shadowBlur = 0; }
    meter.value = g.stability; clues.textContent = `Clues ${g.found.filter(Boolean).length} of ${g.found.length}`;
  }

  function frame(now) {
    if (over) return;
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const input = controls();
    if (!card) {
      spare += dt; noticeFor -= dt; shake = Math.max(0, shake - dt * 3);
      while (spare >= 1 / 120 && !card) {
        spare -= 1 / 120;
        for (const e of step(level, g, input, 1 / 120)) {
          if (e === "caught") { shake = 1; say("Caught. Your nerve is going."); }
          if (e === "fall") { shake = 1; say("A long way down. Start this stretch again."); }
          if (e === "broke") say("You lost your nerve. Take a breath and start this stretch again.");
          if (e === "exit") accuse().catch(err => { say(err.message); g.x = level.exit - 4; hide(); });
          if (e === "exit") { card = el("div"); }
          if (e.startsWith("clue")) { const c = level.clues[+e[4]]; show(el("h2", {}, c.at[0].toUpperCase() + c.at.slice(1)), el("p", {}, c.text), el("button", { class: "btn", onclick: hide }, "Take it with you")); }
        }
        input.jump = input.light = false;
      }
    }
    draw(); requestAnimationFrame(frame);
  }
  show(el("h2", {}, title.name), el("p", {}, title.logline),
    el("p", {}, "Find three clues, then name the culprit. Watchers wear you down; your light stops them for a moment."),
    el("p", {}, "Move with the arrow keys or A and D. Jump with Space. Light with E. A controller works too: stick, A and X."),
    el("button", { class: "btn", onclick: () => { hide(); music.play().catch(() => {}); } }, "Start"));
  requestAnimationFrame(frame);
}
