"""The writer: turns a taste profile into a story.

A story is written in two steps. First a *bible*: who, where, what happened,
who did it and why. Then `build` turns the bible into a graph of scenes.

* With a language model connected (any OpenAI-compatible endpoint, such as
  Ollama on your own machine) the model writes the bible.
* Without one, the built-in writer assembles it from worlds.py.

Either way the graph goes through continuity.check before anybody sees it.
"""
from __future__ import annotations

import json
import os
import random
import re
import urllib.request

from . import continuity
from .worlds import FLAWS, NAMES, WORLDS

KINDS = ("film", "interactive", "game")
TONES = ("hopeful", "bleak")
PACES = ("slow", "brisk")


# ------------------------------------------------------------ step 1: a bible

def write_builtin(world: str, tone: str, rng: random.Random, used_titles=()) -> dict:
    w = WORLDS[world]
    options = [(c, t) for c in w["cases"] for t in c["titles"]]
    fresh = [o for o in options if o[1] not in used_titles]
    case, title = rng.choice(fresh or options)
    names = rng.sample(NAMES, 4)
    flaw = rng.choice(FLAWS)
    place = rng.choice(w["place_names"])
    fill = {"hero": names[0].split()[0], "place": place[0].upper() + place[1:]}
    return {
        "title": title, "setting": world, "place": place,
        "opening": w["opening"].format(**fill), "hero_open": w["hero_open"],
        "incident": case["incident"], "deed": case["deed"], "confession": case["confession"],
        "hero": {"name": names[0], "role": rng.choice(w["hero_roles"]), **flaw},
        "suspects": [
            {"name": n, "role": r, "motive": m}
            for n, r, m in zip(names[1:], w["suspect_roles"], case["motives"])
        ],
        "culprit": rng.randrange(3),
        "clues": [{"place": p, "text": t} for p, t in w["clues"]],
        "low": {"place": w["low"][0], "text": w["low"][1]},
        "setback": w["setback"],
        "endings": {k: w[k].format(**fill) for k in ("whole", "broken", "wrong")},
        "writer": "built-in",
    }


PROMPT = """You are the staff writer of a streaming service. Write the story bible for one short mystery.
Setting: {label}. Tone: {tone}. The viewer's idea: {idea}

Plain, concrete, spoken English. Every text is one or two sentences, under 160 characters. Original characters
only: no real people and no characters from existing works. Reply with JSON only, in exactly this shape:
{{"title": "2 to 5 words", "place": "name of the town, ship or district",
"opening": "narrator sets the place", "hero_open": "first line the hero says",
"incident": "what happened, told by a narrator", "deed": "past-tense verb phrase that completes 'You ...', e.g. 'cut the recycler'",
"confession": "what the guilty person says when caught",
"hero": {{"name": "", "role": "", "flaw": "one word", "want": "to ...", "need": "to ...",
  "alone": ["button label for going on alone, 2-4 words", "what the hero says"],
  "help": ["button label for asking for help, 2-4 words", "what the hero says"]}},
"suspects": [three of {{"name": "", "role": "", "motive": "completes 'NAME ...', e.g. 'was three payments from losing the boat'"}}],
"culprit": 0, 1 or 2,
"clues": [two of {{"place": "the ...", "text": "proof that {{who}} cannot have done it; must contain {{who}} once and no suspect's name"}}],
"low": {{"place": "the ...", "text": "a moment of danger"}},
"setback": "why time is running out",
"endings": {{"whole": "solved, hero at peace", "broken": "solved, hero paid for it", "wrong": "the wrong person was blamed"}}}}"""


def llm_config() -> dict | None:
    """BRIANSFLIX_LLM_URL, e.g. http://localhost:11434/v1 for Ollama."""
    url = os.environ.get("BRIANSFLIX_LLM_URL")
    if not url:
        return None
    return {"url": url.rstrip("/"), "model": os.environ.get("BRIANSFLIX_LLM_MODEL", "llama3.1"),
            "key": os.environ.get("BRIANSFLIX_LLM_KEY", "")}


def ask_llm(prompt: str) -> str:
    cfg = llm_config()
    body = {"model": cfg["model"], "messages": [{"role": "user", "content": prompt}], "temperature": 0.9}
    headers = {"Content-Type": "application/json"}
    if cfg["key"]:
        headers["Authorization"] = "Bearer " + cfg["key"]
    req = urllib.request.Request(cfg["url"] + "/chat/completions", json.dumps(body).encode(), headers)
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def write_llm(world: str, tone: str, idea: str) -> dict:
    prompt = PROMPT.format(label=WORLDS[world]["label"], tone=tone, idea=idea or "surprise me")
    problem = ""
    for _ in range(3):
        text = ask_llm(prompt + problem)
        try:
            bible = json.loads(text[text.index("{"): text.rindex("}") + 1])
            bible["setting"] = world
            validate_bible(bible)
            bible["writer"] = llm_config()["model"]
            return bible
        except (ValueError, KeyError, TypeError, IndexError) as e:
            problem = f"\n\nYour last reply could not be used ({e}). Reply again with the complete JSON."
    raise RuntimeError("The language model did not return a usable story after three tries.")


def validate_bible(b: dict) -> None:
    def text(v, where, limit=240):
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{where} is missing")
        if len(v) > limit:
            raise ValueError(f"{where} is longer than {limit} characters")

    for k in ("title", "place", "opening", "hero_open", "incident", "deed", "confession", "setback"):
        text(b.get(k), k, 80 if k in ("title", "place", "deed") else 240)
    for k in ("name", "role", "flaw", "want", "need"):
        text(b["hero"].get(k), "hero." + k, 80)
    for k in ("alone", "help"):
        text(b["hero"][k][0], f"hero.{k} label", 40)
        text(b["hero"][k][1], f"hero.{k} line")
    if len(b["suspects"]) != 3 or len(b["clues"]) != 2:
        raise ValueError("there must be three suspects and two clues")
    for s in b["suspects"]:
        for k in ("name", "role", "motive"):
            text(s.get(k), "suspect " + k, 160)
    if len({s["name"] for s in b["suspects"]} | {b["hero"]["name"]}) != 4:
        raise ValueError("every character needs a different name")
    if b["culprit"] not in (0, 1, 2):
        raise ValueError("culprit must be 0, 1 or 2")
    for c in b["clues"]:
        text(c.get("place"), "clue place", 80)
        text(c.get("text"), "clue text")
        if "{who}" not in c["text"]:
            raise ValueError("each clue text must contain {who}")
    text(b["low"].get("place"), "low.place", 80)
    text(b["low"].get("text"), "low.text")
    for k in ("whole", "broken", "wrong"):
        text(b["endings"].get(k), "endings." + k)


# ------------------------------------------------------ step 2: a scene graph

def build(bible: dict, seed: int) -> dict:
    validate_bible(bible)
    rng = random.Random(seed)
    b, h, sus = bible, bible["hero"], bible["suspects"]
    first = [s["name"].split()[0] for s in sus]
    if len(set(first)) < 3:
        first = [s["name"] for s in sus]
    hero = h["name"].split()[0]
    guilty = b["culprit"]
    innocents = [i for i in range(3) if i != guilty]
    rng.shuffle(innocents)
    ally = innocents[0]

    # Exactly one of the three did it. Everything else follows from clues.
    rules = [[f"guilty_{i}" for i in range(3)]] + [
        [f"!guilty_{i}", f"!guilty_{j}"] for i in range(3) for j in range(i)]

    def who(i):
        return f"s{i}"

    def say(speaker, line):
        return {"who": speaker, "text": line}

    def article(role):
        return role if re.match(r"(the|a|an)\s", role, re.I) else "the " + role

    intros = rng.sample([
        "{name}. I'm {role} here. Ask me whatever you like.",
        "They call me {first}. I'm {role}. I was nowhere near it.",
        "You'll want my name. {name}, {role}.",
        "{name}, {role}. I've been wondering when you'd get to me."], 3)
    shrugs = rng.sample([
        "I told you I had nothing to do with it.", "Now will you leave me out of this?",
        "You could have just asked me."], 2)

    scenes: dict[str, dict] = {}
    scenes["open"] = {
        "at": b["place"], "hour": "dusk", "cast": ["hero"], "severity": 0,
        "lines": [say("", b["opening"]), say("hero", b["hero_open"])],
        "next": [{"to": "incident"}],
    }
    scenes["incident"] = {
        "at": b["place"], "hour": "dusk", "cast": ["hero", "s0", "s1", "s2"], "severity": 2,
        "lines": [say("", b["incident"])] + [
            say(who(i), intros[i].format(name=sus[i]["name"], first=first[i], role=article(sus[i]["role"])))
            for i in range(3)
        ] + [say("hero", "One of you knows. I'll start walking, and I'll find out which.")],
    }
    spots = [
        {"at": c["place"], "clears": innocents[n], "text": c["text"].replace("{who}", first[innocents[n]])}
        for n, c in enumerate(b["clues"])
    ] + [{"at": b["low"]["place"], "clears": None, "text": b["low"]["text"]}]

    def go(prefix, skip=None):
        return [{"to": f"{prefix}_{n}", "label": "Go to " + s["at"]} for n, s in enumerate(spots) if n != skip]

    scenes["incident"]["choices"] = go("first")

    def visit(n, left):
        s = spots[n]
        if s["clears"] is None:
            return {
                "at": s["at"], "hour": "night", "cast": ["hero"], "severity": 1, "trauma": 0.06,
                "lines": [say("", s["text"]),
                          say("hero", "Somebody wants me to stop. That means I'm close."),
                          say("", f"In the dark, one thing comes back: {sus[guilty]['name']} {sus[guilty]['motive']}.")],
            }
        name = first[s["clears"]]
        return {
            "at": s["at"], "hour": "night", "cast": ["hero", who(s["clears"])], "severity": 1,
            "establishes": {f"guilty_{s['clears']}": False},
            "lines": [say("", s["text"]),
                      say(who(s["clears"]), shrugs[n]),
                      say("hero", f"Then it wasn't {name}. That leaves {'two' if left == 2 else 'one'}.")],
        }

    for n in range(3):
        scenes[f"first_{n}"] = {**visit(n, 2), "choices": [
            {"to": f"second_{n}_{m}", "label": "Go to " + s["at"]} for m, s in enumerate(spots) if m != n]}
        for m in range(3):
            if m != n:
                scenes[f"second_{n}_{m}"] = {**visit(m, 2 if n == 2 else 1), "next": [{"to": "setback"}]}

    scenes["setback"] = {
        "at": b["place"], "hour": "night", "cast": ["hero", who(ally)], "severity": 1,
        "lines": [say("", b["setback"]), say(who(ally), "Then it's now or never. What do you want to do?")],
        "choices": [{"to": "alone", "label": h["alone"][0]}, {"to": "help", "label": h["help"][0]}],
    }
    accuse = [{"to": f"confront_{i}", "label": f"Accuse {sus[i]['name']}", "supposes": {f"guilty_{i}": True}}
              for i in range(3)]
    scenes["alone"] = {"at": b["place"], "hour": "night", "cast": ["hero"], "severity": 0.5, "trauma": 0.2,
                       "lines": [say("hero", h["alone"][1])], "choices": accuse}
    scenes["help"] = {"at": b["place"], "hour": "night", "cast": ["hero", who(ally)], "severity": 0,
                      "redemption": 0.35, "choices": accuse,
                      "lines": [say("hero", h["help"][1]), say(who(ally), "I thought you'd never ask.")]}
    for i in range(3):
        right = i == guilty
        scenes[f"confront_{i}"] = {
            "at": b["place"], "hour": "night", "cast": ["hero", who(i)], "severity": 1,
            "establishes": {f"guilty_{i}": right},
            "lines": [say("hero", f"{first[i]}. You {b['deed']}.")] + (
                [say(who(i), b["confession"]),
                 say("", f"{sus[i]['name']} {sus[i]['motive']}.")] if right else
                [say(who(i), "You're wrong. And while you're standing here being wrong, somebody is walking away."),
                 say("hero", "No. No, it has to be you.")]),
            "next": [{"to": "whole", "stability_min": 0.5}, {"to": "broken"}] if right else [{"to": "wrong"}],
        }
    scenes["whole"] = {"at": b["place"], "hour": "dawn", "cast": ["hero", who(ally)], "severity": -4,
                       "lines": [say("", b["endings"]["whole"]), say("hero", "Listen to that.")],
                       "ending": "Solved, and at peace"}
    scenes["broken"] = {"at": b["place"], "hour": "dawn", "cast": ["hero"], "severity": -2,
                        "lines": [say("", b["endings"]["broken"])], "ending": "Solved, at a price"}
    scenes["wrong"] = {"at": b["place"], "hour": "night", "cast": ["hero"], "severity": 0,
                       "lines": [say("", b["endings"]["wrong"])], "ending": "The wrong name"}

    # look = hair + 6 * coat colour + 36 * build; no two people share hair or coat
    hair, coat = rng.sample(range(6), 4), rng.sample(range(6), 4)
    looks = [hr + 6 * c + 36 * rng.randrange(28) for hr, c in zip(hair, coat)]

    return {
        "start": "open", "rules": rules, "scenes": scenes, "culprit": guilty,
        "hero": {"stability": 0.65, "volatility": 0.4, "trauma_multiplier": 1.5, "redemption_multiplier": 0.8},
        "cast": {"hero": {"name": h["name"], "role": h["role"], "look": looks[0]},
                 **{who(i): {"name": s["name"], "role": s["role"], "look": looks[i + 1]}
                    for i, s in enumerate(sus)}},
        # The film cut visits both clue spots, so the solution is earned.
        "spots": spots,
    }


def film_path(story: dict, tone: str) -> list[str]:
    """The director's cut: the path a plain film takes through the graph."""
    want = {"incident": "first_0", "first_0": "second_0_1",
            "setback": "help" if tone == "hopeful" else "alone",
            "help": f"confront_{story['culprit']}", "alone": f"confront_{story['culprit']}"}
    st = continuity.State(stability=story["hero"]["stability"])
    sid = story["start"]
    while sid:
        continuity.enter(story, st, sid)
        allowed = [c["to"] for c in continuity.open_choices(story, st)]
        sid = want[sid] if want.get(sid) in allowed else continuity.next_scene(story, st)
    return st.path


def write(kind: str, world: str, tone: str, pace: str, idea: str = "", seed: int | None = None,
          used_titles=()) -> dict:
    """Write a complete, checked title."""
    if kind not in KINDS or world not in WORLDS or tone not in TONES or pace not in PACES:
        raise ValueError("unknown kind, world, tone or pace")
    seed = random.SystemRandom().randrange(1, 2**31) if seed is None else seed
    rng = random.Random(seed)
    bible = write_llm(world, tone, idea) if llm_config() else write_builtin(world, tone, rng, used_titles)
    story = build(bible, seed)
    report = continuity.check(story)
    return {
        "id": f"{re.sub(r'[^a-z0-9]+', '-', bible['title'].lower()).strip('-')[:40] or 'untitled'}-{seed:x}",
        "kind": kind, "name": bible["title"], "world": world, "tone": tone, "pace": pace, "seed": seed,
        "logline": f"{bible['incident']} {bible['hero']['name']}, {bible['hero']['role']}, wants "
                   f"{bible['hero']['want']}, and needs {bible['hero']['need']}.",
        "writer": bible["writer"], "bible": bible, "story": story, "continuity": report,
    }
