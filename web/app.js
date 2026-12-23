// The lobby.
import { playFilm, playInteractive } from "./player.js";
import { play as playGame } from "./game.js";

export function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k.startsWith("on") ? n.addEventListener(k.slice(2), v) : v === true ? n.setAttribute(k, "") : v !== false && v != null && n.setAttribute(k, v);
  n.append(...kids.filter(k => k !== "" && k != null)); return n;
}
export async function api(path, body) {
  let r;
  try { r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}); }
  catch { throw new Error("BriansFlix is not running. Start it again, then reload this page."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
const $ = id => document.getElementById(id), main = $("main"), sheet = $("sheet"), stage = $("stage");
const KIND = { film: "Film", interactive: "Interactive film", game: "Game" };
let info, viewer = 0, titles = [], timer, seenShelf = "", busy = false;
const toast = t => { $("toast").textContent = t; $("toast").classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => $("toast").classList.remove("on"), 4500); };

function viewers() {
  $("viewer").replaceChildren(...info.viewers.map(v => el("option", { value: v.id, selected: v.id === viewer }, v.name)), el("option", { value: "new" }, "Someone new…"));
}
$("viewer").addEventListener("change", async e => {
  if (e.target.value === "new") {
    const name = prompt("Who is watching?"); viewers(); if (!name?.trim()) return;
    try { const v = await api("/api/viewer", { name }); if (!info.viewers.some(q => q.id === v.id)) info.viewers.push(v); viewer = v.id; } catch (err) { return toast(err.message); }
  } else viewer = +e.target.value;
  localStorage.setItem("viewer", viewer); viewers(); refresh(true);
});

const tie = (...parts) => el("span", { class: "tie" }, ...parts); // keeps punctuation on the same line

function maker() {
  const pick = (label, options) => el("select", { "aria-label": label }, ...Object.entries(options).map(([v, t]) => el("option", { value: v }, t)));
  const kind = pick("Kind", { film: "a film", interactive: "an interactive film", game: "a game" }), world = pick("Setting", info.worlds);
  const tone = pick("Mood", { hopeful: "hopeful", bleak: "bleak" }), pace = pick("Pace", { slow: "slow", brisk: "brisk" });
  const idea = info.model ? el("input", { "aria-label": "Your idea", placeholder: "anything you like", maxlength: 200 }) : null;
  const make = async (body, btn) => {
    if (busy) return; busy = true; const was = btn.textContent; btn.textContent = "Writing…"; btn.disabled = true;
    try { const t = await api("/api/make", { viewer, kind: kind.value, ...body }); toast(`“${t.name}” is written and waiting for the studio.`); await refresh(true); }
    catch (e) { toast(e.message); } finally { busy = false; btn.textContent = was; btn.disabled = false; }
  };
  return el("section", { class: "maker" },
    el("h1", {}, "Make me ", kind, " set in ", tie(world, idea ? "" : ","), ...(idea ? [" about ", tie(idea, ",")] : []), " ", tone, " and ", tie(pace, ".")),
    el("div", { class: "actions" },
      el("button", { class: "btn main", onclick: e => make({ world: world.value, tone: tone.value, pace: pace.value, idea: idea?.value || "" }, e.currentTarget) }, "Make it"),
      el("button", { class: "btn", onclick: e => make({}, e.currentTarget) }, "Surprise me")),
    el("p", {}, info.model ? `Stories are written by ${info.model}. ` : "Stories come from the built-in writer. Connect a language model to give it your own ideas. ",
      "Surprise me goes by what you have finished and liked."));
}

function card(t) {
  const share = t.length ? Math.min(1, t.at / t.length) : 0;
  const pic = el("span", { class: "shot" }, t.poster ? el("img", { src: t.poster, alt: "" }) : "");
  if (t.status !== "ready") pic.append(el("span", { class: "busy" }, t.status === "failed" ? "Could not be made" : t.note || "In the studio"));
  else if (t.kind === "film" && share > 0.02) { const b = el("span", { class: "bar" }); b.style.width = share * 100 + "%"; pic.append(b); }
  const extra = t.kind === "film" ? (t.seconds ? `, ${Math.max(1, Math.round(t.seconds / 60))} min` : "") : t.endings ? `, ${t.endings} of 3 endings found` : "";
  return el("button", { class: "card", onclick: () => { location.hash = "#/title/" + t.id; } }, pic, el("strong", {}, t.name), el("small", {}, KIND[t.kind] + extra));
}
const row = (name, list) => list.length ? el("section", { class: "row" }, el("h2", {}, name), el("div", { class: "cards" }, ...list.map(card))) : "";

async function refresh(force) {
  clearTimeout(timer);
  try {
    titles = (await api("/api/shelf?viewer=" + viewer)).titles; const now = JSON.stringify(titles);
    if (force || now !== seenShelf) {
      const shown = sheet.open && titles.find(t => t.id === sheet.dataset.id); if (shown && shown.status + shown.note !== sheet.dataset.state) open(shown.id);
      seenShelf = now; const shelves = $("shelves"), focus = [...shelves.querySelectorAll(".card")].indexOf(document.activeElement);
      const going = titles.filter(t => t.kind === "film" && t.at > 2 && t.at < t.length * 0.95).sort((a, b) => b.updated - a.updated);
      shelves.replaceChildren(row("Carry on watching", going), row("Films", titles.filter(t => t.kind === "film")), row("Interactive films", titles.filter(t => t.kind === "interactive")), row("Games", titles.filter(t => t.kind === "game")));
      if (focus >= 0) shelves.querySelectorAll(".card")[focus]?.focus({ preventScroll: true });
      if (!titles.length) shelves.append(el("p", {}, "Nothing here yet. Make the first one above."));
    }
  } catch (e) { toast(e.message); }
  timer = setTimeout(refresh, titles.some(t => t.status === "making" || t.note) ? 2000 : 15000);
}

const leave = async () => { stage.hidden = true; stage.replaceChildren(); await refresh(true); if (location.hash.startsWith("#/title/")) open(location.hash.slice(8)); };
async function start(t, from) {
  sheet.close("play"); stage.hidden = false; stage.replaceChildren(el("div", { class: "wait" }, "Lights down…"));
  try {
    if (t.kind === "film") playFilm(t, stage, viewer, from, leave);
    else if (t.kind === "interactive") await playInteractive(t, stage, viewer, leave);
    else await playGame(t, stage, viewer, leave);
  } catch (e) { leave(); toast(e.message); }
}

async function open(id) {
  let t; try { t = await api("/api/title/" + encodeURIComponent(id)); } catch (e) { toast(e.message); location.hash = "#/"; return; }
  if (!titles.length) await refresh();
  const mine = titles.find(q => q.id === id) || { at: 0, length: 0, rating: 0 }, ready = t.status === "ready", carry = t.kind === "film" && mine.at > 2 && mine.at < mine.length * 0.95;
  const rate = (label, value) => el("button", { class: "btn", "aria-pressed": String(mine.rating === value), onclick: async () => {
    const r = mine.rating === value ? 0 : value; try { await api("/api/rate", { viewer, title: id, rating: r }); await refresh(true); open(id); } catch (e) { toast(e.message); } } }, label);
  const remove = async () => { if (confirm(`Delete “${t.name}” for good?`)) { try { await api("/api/delete", { title: id }); sheet.close(); refresh(true); } catch (e) { toast(e.message); } } };
  const c = t.continuity;
  sheet.dataset.id = id; sheet.dataset.state = t.status + t.note;
  sheet.replaceChildren(el("button", { class: "close", "aria-label": "Close", onclick: () => sheet.close() }, "×"),
    el("span", { class: "shot" }, mine.poster ? el("img", { src: mine.poster, alt: "" }) : ""),
    el("div", { class: "sheet" }, el("h2", {}, t.name), el("p", {}, t.logline),
      ready ? "" : el("p", {}, t.status === "failed" ? "This title could not be made: " + t.note : t.note || "In the studio."),
      el("div", { class: "actions" },
        t.status === "failed" ? el("button", { class: "btn main", onclick: async () => { try { await api("/api/retry", { title: id }); await refresh(true); } catch (e) { toast(e.message); } } }, "Try again") :
        el("button", { class: "btn main", disabled: !ready, onclick: () => start(t, carry ? mine.at : 0) }, carry ? "Carry on" : t.kind === "game" ? "Play" : "Watch"),
        carry ? el("button", { class: "btn", onclick: () => start(t, 0) }, "From the start") : "", rate("Like", 1), rate("Not for me", -1)),
      el("ul", { class: "cast" }, ...t.cast.map(p => el("li", {}, el("b", {}, p.name), el("span", {}, p.role)))),
      el("p", { class: "fine" }, `${KIND[t.kind]}, ${t.tone} and ${t.pace}. Written by ${t.writer === "built-in" ? "the built-in writer" : t.writer}. `,
        t.kind === "interactive" ? `${c.paths} ways through, all checked for contradictions.` : ""),
      el("button", { class: "btn", onclick: remove }, "Delete")));
  if (!sheet.open) sheet.showModal();
}
sheet.addEventListener("close", () => { if (sheet.returnValue !== "play" && location.hash.startsWith("#/title/")) history.pushState(null, "", "#/"); sheet.returnValue = ""; });
sheet.addEventListener("click", e => { if (e.target === sheet) sheet.close(); });
const route = () => { if (location.hash.startsWith("#/title/")) open(decodeURIComponent(location.hash.slice(8))); else if (sheet.open) sheet.close(); };
addEventListener("hashchange", route);

(async () => {
  try {
    info = await api("/api/start");
    if (!info.viewers.length) info.viewers = [await api("/api/viewer", { name: "Me" })];
    viewer = +localStorage.getItem("viewer"); if (!info.viewers.some(v => v.id === viewer)) viewer = info.viewers[0].id;
    viewers(); main.replaceChildren(maker(), el("div", { id: "shelves" })); await refresh(true); route();
  } catch (e) { main.replaceChildren(el("p", {}, e.message)); }
})();
