"""Continuity: keeps a story consistent with itself, and tracks how it feels.

Two parts, both taken from the design of the sibling repos:

* GenerativeCinema's "narrative consistency bridge": plot facts become
  propositional variables, and a SAT solver decides whether any version of
  events can still explain everything the viewer has been shown.
* GenerativeCinematicContinuity's formulas: tension drives the three acts and
  the look and sound of a scene; trauma and redemption move a character's
  stability.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------- SAT (DPLL)


def solve(clauses: list[list[int]]) -> dict[int, bool] | None:
    """Return a satisfying assignment, or None. Literals are +n / -n."""
    model: dict[int, bool] = {}
    stack = [([list(dict.fromkeys(c)) for c in clauses], model)]
    while stack:
        cl, m = stack.pop()
        m = dict(m)
        conflict = False
        while True:
            if any(not c for c in cl):
                conflict = True
                break
            unit = next((c[0] for c in cl if len(c) == 1), None)
            if unit is None:
                break
            m[abs(unit)] = unit > 0
            cl = [[x for x in c if x != -unit] for c in cl if unit not in c]
        if conflict:
            continue
        if not cl:
            return m
        lit = min(cl, key=len)[0]
        stack.append((cl + [[-lit]], m))
        stack.append((cl + [[lit]], m))
    return None


class World:
    """Named facts, plus rules (clauses of "fact" / "!fact") that always hold."""

    def __init__(self, rules: list[list[str]]):
        self.rules = rules
        self.ids: dict[str, int] = {}

    def _lit(self, s: str) -> int:
        neg = s.startswith("!")
        name = s[1:] if neg else s
        n = self.ids.setdefault(name, len(self.ids) + 1)
        return -n if neg else n

    def consistent(self, *fact_sets: dict[str, bool]) -> bool:
        clauses = [[self._lit(x) for x in r] for r in self.rules]
        for facts in fact_sets:
            for k, v in facts.items():
                clauses.append([self._lit(k if v else "!" + k)])
        return solve(clauses) is not None

    def possible(self, name: str, facts: dict[str, bool]) -> bool:
        """Could `name` be true, given what is known?"""
        return self.consistent(facts, {name: True})

    def certain(self, name: str, facts: dict[str, bool]) -> bool:
        return not self.consistent(facts, {name: False})


# ------------------------------------------------------------- GCC formulas

def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


@dataclass
class State:
    """Where one viewing has got to."""

    scene: str = ""
    facts: dict[str, bool] = field(default_factory=dict)
    path: list[str] = field(default_factory=list)
    tension: float = 0.1
    act: int = 1
    stability: float = 0.65

    def feel(self, severity: float) -> None:
        """Three-act progression: acts turn at 0.4 and 0.8 tension."""
        self.tension = round(clamp(self.tension + severity * 0.15), 4)
        if self.act == 1 and self.tension >= 0.4:
            self.act = 2
        if self.act == 2 and self.tension >= 0.8:
            self.act = 3

    def shift(self, trauma: float, redemption: float, hero: dict) -> None:
        """The Big Arc formula, with volatility amplifying trauma."""
        hurt = trauma * (1 + hero["volatility"]) * hero["trauma_multiplier"]
        heal = redemption * hero["redemption_multiplier"]
        self.stability = round(clamp(self.stability - hurt + heal), 4)

    def look(self) -> dict:
        """GCC's render_parameters, consumed by the renderer."""
        t = self.tension
        return {
            "tension": t,
            "lighting": max(0.2, 1.0 - t * 0.8),
            "fog": min(0.08, 0.01 + t * 0.07),
            "cutoff": max(1200.0, 22000.0 - t * 18000.0),
        }

    def to_json(self) -> dict:
        return dict(self.__dict__)


# ------------------------------------------------------- walking a story graph

def enter(story: dict, state: State, scene_id: str) -> dict:
    """Move into a scene. Raises ValueError if that would contradict the past."""
    scene = story["scenes"][scene_id]
    new = scene.get("establishes", {})
    if not World(story["rules"]).consistent(state.facts, new):
        raise ValueError(f"scene '{scene_id}' contradicts what has already happened")
    state.facts.update(new)
    state.scene = scene_id
    state.path.append(scene_id)
    state.feel(scene.get("severity", 0))
    state.shift(scene.get("trauma", 0), scene.get("redemption", 0), story["hero"])
    return scene


def open_choices(story: dict, state: State) -> list[dict]:
    """The choices that some consistent version of events still allows."""
    world = World(story["rules"])
    out = []
    for c in story["scenes"][state.scene].get("choices", []):
        target = story["scenes"][c["to"]]
        if world.consistent(state.facts, c.get("supposes", {})) and world.consistent(
            state.facts, target.get("establishes", {})
        ):
            out.append(c)
    return out


def next_scene(story: dict, state: State) -> str | None:
    """Follow an automatic cut, if this scene has one."""
    for n in story["scenes"][state.scene].get("next", []):
        if state.stability >= n.get("stability_min", 0.0):
            return n["to"]
    return None


def check(story: dict) -> dict:
    """Walk every path a viewer could take. Raises ValueError on a plot hole."""
    paths, seen, blocked = 0, set(), 0
    stack = [(State(stability=story["hero"]["stability"]), story["start"])]
    while stack:
        prev, sid = stack.pop()
        st = State(**{**prev.__dict__, "facts": dict(prev.facts), "path": list(prev.path)})
        if sid in st.path:
            raise ValueError(f"story loops back to '{sid}'")
        scene = enter(story, st, sid)
        seen.add(sid)
        if scene.get("ending"):
            paths += 1
            continue
        options = [c["to"] for c in open_choices(story, st)]
        blocked += len(scene.get("choices", [])) - len(options)
        auto = next_scene(story, st)
        if auto:
            options.append(auto)
        if not options:
            raise ValueError(f"dead end at '{sid}' after {' > '.join(st.path)}")
        stack += [(st, o) for o in options]
    return {"paths": paths, "scenes": len(seen), "choices_ruled_out": blocked}
