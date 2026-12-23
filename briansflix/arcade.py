"""The game maker: turns the same story into a side-scrolling investigation.

Three stretches of ground, one per place in the story. Each hides a clue.
Watchers patrol; being caught costs stability, by the same formula the films
use. At the far end you name someone, and the continuity engine only offers
names that your clues have not ruled out.
"""
from __future__ import annotations

import random
from collections import deque

# Shared with web/physics.js, which reads them from the level.
PHYSICS = {"run": 7.0, "jump": 14.5, "gravity": 38.0, "width": 0.7, "height": 1.7}
REACH_X, REACH_UP = 4, 2  # what a jump safely covers, in tiles
STRETCH = 92


def make_level(title: dict) -> dict:
    rng = random.Random(title["seed"] * 31 + 7)
    for _ in range(50):
        level = _draft(title, rng)
        if finishable(level):
            return level
    raise RuntimeError("could not build a level that can be finished")


def _draft(title: dict, rng: random.Random) -> dict:
    story, bible = title["story"], title["bible"]
    guilty = story["culprit"]
    ground, ledges, watchers, clues, signs = [], [], [], [], []
    height = 2
    for n, spot in enumerate(story["spots"]):
        x0 = len(ground)
        signs.append({"x": x0 + 3, "text": spot["at"]})
        ground += [height] * 8
        while len(ground) - x0 < STRETCH - 22:
            feature = rng.choice(["gap", "step", "watch", "step", "watch", "ledge"])
            if feature == "gap":
                ground += [0] * rng.randint(2, 3) + [height] * rng.randint(4, 6)
            elif feature == "step":
                height = max(1, min(5, height + rng.choice([-2, -1, 1, 2])))
                ground += [height] * rng.randint(4, 7)
            elif feature == "watch":
                a = len(ground)
                ground += [height] * 10
                watchers.append({"from": a + 1, "to": a + 9, "y": height, "speed": round(rng.uniform(1.6, 2.6), 2)})
            else:
                a = len(ground)
                ground += [height] * 4 + [0] * 6 + [height] * 5
                ledges.append({"from": a + 6, "to": a + 9, "y": height + rng.randint(0, 1)})
        # The clue sits at the top of a short climb.
        a = len(ground)
        ground += [height] * 14
        ledges += [{"from": a + 2, "to": a + 5, "y": height + 2}, {"from": a + 6, "to": a + 9, "y": height + 4}]
        if spot["clears"] is None:
            text = f"{spot['text']} In the dirt afterwards, a note: {bible['suspects'][guilty]['name']} " \
                   f"{bible['suspects'][guilty]['motive']}."
            fact = None
        else:
            text, fact = spot["text"], {f"guilty_{spot['clears']}": False}
        clues.append({"x": a + 7.5, "y": height + 4, "at": spot["at"], "text": text, "establishes": fact})
        height = max(1, min(4, height))
    ground += [height] * 14
    return {"physics": PHYSICS, "ground": ground, "ledges": ledges, "watchers": watchers, "clues": clues,
            "signs": signs, "exit": len(ground) - 6, "start": {"x": 2, "y": 2},
            "checkpoints": [s["x"] - 1 for s in signs],
            "trauma": {"watcher": 0.06, "fall": 0.04}, "hero": story["hero"]}


def finishable(level: dict) -> bool:
    """Search every surface to confirm that each clue and the exit can be reached."""
    surfaces = {(x, h) for x, h in enumerate(level["ground"]) if h > 0}
    surfaces |= {(x, l["y"]) for l in level["ledges"] for x in range(l["from"], l["to"])}
    columns: dict[int, list[int]] = {}
    for x, y in surfaces:
        columns.setdefault(x, []).append(y)
    start = (int(level["start"]["x"]), level["ground"][int(level["start"]["x"])])
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for dx in range(-REACH_X, REACH_X + 1):
            for y2 in columns.get(x + dx, []):
                if y2 - y <= REACH_UP and (x + dx, y2) not in seen:
                    # a taller wall in between would stop the jump
                    between = range(min(x, x + dx) + 1, max(x, x + dx))
                    if all(level["ground"][c] <= y + REACH_UP for c in between):
                        seen.add((x + dx, y2))
                        queue.append((x + dx, y2))
    goals = [(int(c["x"]), c["y"]) for c in level["clues"]] + [(level["exit"], level["ground"][level["exit"]])]
    return all(g in seen for g in goals)
