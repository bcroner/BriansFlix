// The screening room: plays films, and interactive films with their choices.
import { api, el } from "./app.js";

const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function room(stage, name, leave) {
  const video = el("video", { playsinline: true, autoplay: true }), bar = el("div", { class: "controls" });
  let timer, captions = localStorage.getItem("captions") !== "off";
  const wake = () => { stage.classList.remove("idle"); clearTimeout(timer); timer = setTimeout(() => !video.paused && stage.classList.add("idle"), 2600); };
  const toggle = () => video.paused ? video.play().catch(() => {}) : video.pause();
  const playBtn = el("button", { onclick: toggle }, "Pause");
  const capBtn = el("button", { onclick: () => { captions = !captions; localStorage.setItem("captions", captions ? "on" : "off"); show(); } });
  const show = () => { capBtn.textContent = captions ? "Captions on" : "Captions off"; for (const t of video.textTracks) t.mode = captions ? "showing" : "disabled"; };
  const full = el("button", { onclick: () => document.fullscreenElement ? document.exitFullscreen() : stage.requestFullscreen?.() }, "Full screen");
  const quit = el("button", { onclick: () => close() }, "Leave");
  video.addEventListener("play", () => { playBtn.textContent = "Pause"; wake(); });
  video.addEventListener("pause", () => { playBtn.textContent = "Play"; wake(); });
  video.addEventListener("click", toggle);
  const key = e => {
    wake();
    if (e.target.matches?.("button, input") && e.code === "Space") return;
    if (e.code === "Space" || e.code === "KeyK") { e.preventDefault(); toggle(); }
    if (e.code === "KeyC") capBtn.click(); if (e.code === "KeyF") full.click();
    if (e.code === "Escape" && !document.fullscreenElement) close();
  };
  addEventListener("keydown", key); stage.addEventListener("pointermove", wake);
  const closers = [];
  function close() { clearTimeout(timer); const saved = Promise.all(closers.map(f => f())); removeEventListener("keydown", key); stage.removeEventListener("pointermove", wake); video.pause(); video.removeAttribute("src"); video.load(); stage.classList.remove("idle"); if (document.fullscreenElement) document.exitFullscreen(); saved.then(leave); }
  function load(src, vtt) {
    video.replaceChildren(el("track", { kind: "captions", label: "English", srclang: "en", src: vtt, default: true }));
    video.src = src; show(); setTimeout(show, 200); video.play().catch(() => stage.classList.remove("idle"));
  }
  stage.replaceChildren(video, bar);
  return { video, bar, buttons: { playBtn, capBtn, full, quit }, load, close, onClose: f => closers.push(f), title: el("span", { class: "name" }, name) };
}

export function playFilm(title, stage, viewer, from, leave) {
  const r = room(stage, title.name, leave), v = r.video;
  const seek = el("input", { type: "range", min: 0, max: title.media.seconds, step: 0.1, value: from, "aria-label": "Position", oninput: () => { v.currentTime = +seek.value; } });
  const time = el("time"), save = () => v.duration && api("/api/progress", { viewer, title: title.id, at: v.currentTime, length: v.duration }).catch(() => {});
  r.bar.append(r.buttons.playBtn, seek, time, r.buttons.capBtn, r.buttons.full, r.buttons.quit);
  v.addEventListener("loadedmetadata", () => { if (from > 2 && from < v.duration * 0.95) v.currentTime = from; }, { once: true });
  v.addEventListener("timeupdate", () => { seek.value = v.currentTime; time.textContent = `${clock(v.currentTime)} of ${clock(v.duration || 0)}`; });
  const beat = setInterval(() => !v.paused && save(), 5000);
  r.onClose(() => { clearInterval(beat); return save(); }); v.addEventListener("ended", r.close);
  r.load(title.media.src, title.media.captions);
}

export async function playInteractive(title, stage, viewer, leave) {
  const r = room(stage, title.name, leave), v = r.video; let here = null, layer = null, open = true;
  r.onClose(() => { open = false; });
  r.bar.append(r.buttons.playBtn, r.title, r.buttons.capBtn, r.buttons.full, r.buttons.quit);
  const cover = (...parts) => { layer?.remove(); layer = parts.length ? el("div", { class: "choose" }, ...parts) : null; if (layer) { stage.append(layer); r.bar.before(layer); layer.querySelector("button")?.focus({ preventScroll: true }); } };
  async function go(call) {
    cover(); const wait = el("div", { class: "wait" }, "Shooting the next scene…"), slow = setTimeout(() => stage.append(wait), 500);
    try { here = await call; if (open) r.load(here.clip.src, here.clip.captions); }
    catch (e) { cover(el("h2", {}, "The projector stopped"), el("p", {}, e.message), el("button", { class: "btn", onclick: r.close }, "Back to the lobby")); }
    finally { clearTimeout(slow); wait.remove(); }
  }
  const choose = to => go(api("/api/choose", { session: here.session, to })), begin = () => go(api("/api/play", { viewer, title: title.id }));
  v.addEventListener("ended", () => {
    if (!open || !here) return;
    if (here.ending) return cover(el("h2", {}, here.ending), el("p", {}, `${here.found} of ${here.endings} endings found.`),
      el("button", { class: "btn", onclick: begin }, "Watch again, differently"), el("button", { class: "btn", onclick: r.close }, "Back to the lobby"));
    if (here.next) return choose(here.next);
    const naming = here.choices.every(c => c.to.startsWith("confront"));
    cover(el("h2", {}, naming ? "Who did it?" : here.scene === "setback" ? "What do you do?" : "Where to?"),
      here.ruledOut ? el("p", {}, `${here.ruledOut === 1 ? "One name is" : "Two names are"} ruled out by what you have seen.`) : "",
      ...here.choices.map(c => el("button", { class: "btn", onclick: () => choose(c.to) }, c.label)));
  });
  await begin();
}
