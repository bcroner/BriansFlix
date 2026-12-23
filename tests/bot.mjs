// Plays levels from stdin (one JSON level per line) and fails if any of them
// cannot be finished, with every clue, under the real physics.
import { newGame, step } from "../web/physics.js";
import { readFileSync } from "node:fs";

const DT = 1 / 120;
const copy = g => ({ ...g, found: [...g.found], watchers: g.watchers.map(w => ({ ...w })) });

// Try a move from here: does it land safely, and where?
function attempt(level, g, move, jump, hold) {
  const s = copy(g), falls = g.falls; s.safe = 9;
  for (let t = 0; t < 1.1; t += DT) {
    step(level, s, { move, jump: jump && t === 0, held: t < hold }, DT);
    if (s.falls > falls) return null;
    if (s.grounded && t > 0.12) return s;
  }
  return null;
}

function play(level) {
  const g = newGame(level); let plan = null, stuck = 0, best = 0;
  for (let t = 0; t < 240; t += DT) {
    const clue = level.clues.find((c, i) => !g.found[i] && g.x > c.x - 6.5 && g.x < c.x + 5);
    const near = g.watchers.find(w => w.stunned <= 0.4 && Math.abs(w.y - g.y) < 2.5 && w.x > g.x && w.x - g.x < 5);
    let input = { move: 1, jump: false, held: false, light: !!near };
    if (g.grounded) {
      plan = null;
      const dir = clue ? Math.sign(clue.x - g.x) || 1 : 1;
      const wall = (level.ground[Math.floor(g.x + dir * 0.9)] ?? 99) > g.y + 0.1;
      const options = [0.4, 0.12, 0.02].flatMap(h => [dir, -dir, 0].map(m => ({ move: m, hold: h, end: attempt(level, g, m, true, h) }))).filter(o => o.end);
      const climb = clue && options.filter(o => o.end.y > g.y + 0.5 && o.end.y <= clue.y).sort((a, b) => b.end.y - a.end.y)[0];
      const risky = !attempt(level, g, dir, false, 0) || !attempt(level, { ...g, x: g.x + dir * 0.35 }, dir, false, 0);
      if (climb) plan = climb;
      else if (risky || wall) plan = options.filter(o => o.move === dir).sort((a, b) => dir * (b.end.x - a.end.x))[0] || null;
      if (plan) plan.at = t;
      input.move = near && g.lightWait && !plan ? 0 : dir;
    }
    if (plan) input = { ...input, move: plan.move, jump: plan.at === t, held: t - plan.at < plan.hold };
    const events = step(level, g, input, DT);
    if (events.includes("exit")) return { ok: g.found.every(Boolean), clues: g.found.filter(Boolean).length, time: g.time, caught: g.caught, falls: g.falls, nerve: g.stability };
  }
  return { ok: false, x: g.x, y: g.y, found: g.found.join() };
}

const all = readFileSync(0, "utf8").trim().split("\n").map(l => play(JSON.parse(l)));
const bad = all.filter(r => !r.ok), mean = k => +(all.reduce((a, r) => a + (r[k] || 0), 0) / all.length).toFixed(2);
console.log(JSON.stringify({ levels: all.length, unfinished: bad.length, clues: mean("clues"), seconds: mean("time"), caught: mean("caught"), falls: mean("falls"), nerve: mean("nerve"), example: bad[0] }));
process.exit(bad.length ? 1 : 0);
