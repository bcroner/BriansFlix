// Movement and collisions for the games. No drawing and no DOM, so that
// tests/bot.mjs can play whole levels in Node.

export function newGame(level) {
  return {
    x: level.start.x, y: level.ground[level.start.x], vx: 0, vy: 0, face: 1, grounded: true,
    coyote: 0, wantJump: 0, safe: 0, light: 0, lightWait: 0, stability: level.hero.stability,
    checkpoint: level.start.x, found: level.clues.map(() => false), time: 0, caught: 0, falls: 0, walked: 0,
    watchers: level.watchers.map(w => ({ ...w, x: (w.from + w.to) / 2, face: 1, stunned: 0 })),
  };
}

// The Big Arc formula from GenerativeCinematicContinuity, as in continuity.py.
export function shift(g, hero, trauma, redemption) {
  const hurt = trauma * (1 + hero.volatility) * hero.trauma_multiplier;
  g.stability = Math.min(1, Math.max(0, g.stability - hurt + redemption * hero.redemption_multiplier));
}

const groundAt = (level, x) => level.ground[Math.floor(x)] ?? 99;

function floorUnder(level, x, half) {
  let top = 0;
  for (let c = Math.floor(x - half); c <= Math.floor(x + half); c++) top = Math.max(top, level.ground[c] ?? 99);
  return top;
}

// Advance by dt seconds. input: {move: -1..1, jump: pressed this frame, held, light, down}. Returns what happened.
export function step(level, g, input, dt) {
  const P = level.physics, half = P.width / 2, events = [];
  g.time += dt;
  for (const k of ["safe", "light", "lightWait", "coyote", "wantJump"]) g[k] = Math.max(0, g[k] - dt);

  const goal = input.move * P.run;
  g.vx += Math.max(-60 * dt, Math.min(60 * dt, goal - g.vx));
  if (input.move) g.face = Math.sign(input.move);
  if (input.jump) g.wantJump = 0.12;
  if (g.wantJump && g.coyote) { g.vy = P.jump; g.wantJump = g.coyote = 0; g.grounded = false; events.push("jump"); }
  if (!input.held && g.vy > 6) g.vy = 6; // let go early for a short hop

  let nx = g.x + g.vx * dt;
  const lead = nx + Math.sign(g.vx) * half;
  if (g.vx && groundAt(level, lead) > g.y + 0.05) { // a wall
    nx = g.vx > 0 ? Math.floor(lead) - half - 0.001 : Math.floor(lead) + 1 + half + 0.001;
    g.vx = 0;
  }
  g.walked += Math.abs(nx - g.x);
  g.x = Math.max(half, Math.min(level.ground.length - half - 0.01, nx));

  g.vy = Math.max(-24, g.vy - P.gravity * dt);
  const ny = g.y + g.vy * dt;
  let floor = floorUnder(level, g.x, half - 0.02);
  if (g.vy <= 0 && !input.down)
    for (const l of level.ledges)
      if (g.x + half > l.from && g.x - half < l.to && g.y >= l.y - 0.001 && l.y > floor) floor = l.y;
  g.grounded = floor > 0 && ny <= floor && g.vy <= 0;
  if (g.grounded) { g.y = floor; g.vy = 0; g.coyote = 0.09; } else g.y = ny;

  const mark = level.checkpoints.filter(c => c <= g.x).pop();
  if (mark > g.checkpoint) g.checkpoint = mark;
  const back = () => { g.x = g.checkpoint; g.y = level.ground[Math.floor(g.checkpoint)]; g.vx = g.vy = 0; g.safe = 1.5; };

  if (g.y < -3) {
    g.falls++; shift(g, level.hero, level.trauma.fall, 0); events.push("fall"); back();
  }
  if (input.light && !g.lightWait) { g.light = 0.5; g.lightWait = 3; events.push("light"); }
  for (const w of g.watchers) {
    if (w.stunned > 0) { w.stunned -= dt; continue; }
    w.x += w.face * w.speed * dt;
    if (w.x > w.to) w.face = -1; else if (w.x < w.from) w.face = 1;
    const dx = w.x - g.x;
    if (g.light && Math.sign(dx) === g.face && Math.abs(dx) < 7 && Math.abs(w.y - g.y) < 2.5) w.stunned = 2.6;
    else if (!g.safe && Math.abs(dx) < 0.62 && g.y < w.y + 1.5 && g.y > w.y - 1.5) {
      g.caught++; g.safe = 1.6; g.vx = -Math.sign(dx || g.face) * 9; g.vy = 7;
      shift(g, level.hero, level.trauma.watcher, 0); events.push("caught");
    }
  }
  level.clues.forEach((c, i) => {
    if (!g.found[i] && Math.abs(c.x - g.x) < 0.9 && Math.abs(c.y - g.y) < 1.3) {
      g.found[i] = true; shift(g, level.hero, 0, 0.15); events.push("clue" + i);
    }
  });
  if (g.stability <= 0) { g.stability = 0.35; events.push("broke"); back(); }
  if (g.x >= level.exit && g.grounded) events.push("exit");
  return events;
}
