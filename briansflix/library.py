"""The library: titles, viewers, what they like, and how far they have got."""
from __future__ import annotations

import json
import random
import sqlite3
import threading
import time
from pathlib import Path

from .worlds import WORLDS

SCHEMA = """
create table if not exists viewers(id integer primary key, name text unique not null);
create table if not exists titles(id text primary key, status text not null, note text not null default '',
    created real not null, json text not null, media text not null default '{}');
create table if not exists taste(viewer integer, trait text, weight real, primary key(viewer, trait));
create table if not exists progress(viewer integer, title text, at real, length real, updated real,
    rating integer not null default 0, primary key(viewer, title));
create table if not exists endings(viewer integer, title text, ending text, primary key(viewer, title, ending));
create table if not exists sessions(id text primary key, viewer integer, title text, state text, updated real);
"""


class Library:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.media = path.parent / "media"
        self.db.executescript(SCHEMA)

    def q(self, sql: str, *args) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # viewers
    def viewers(self) -> list[dict]:
        return [dict(r) for r in self.q("select id, name from viewers order by id")]

    def add_viewer(self, name: str) -> dict:
        name = " ".join(name.split())[:24]
        if not name:
            raise ValueError("a viewer needs a name")
        self.q("insert or ignore into viewers(name) values(?)", name)
        return dict(self.q("select id, name from viewers where name=?", name)[0])

    # titles
    def unfinished(self) -> list[dict]:
        return [json.loads(r["json"]) for r in self.q("select json from titles where status='making' order by created")]

    def add(self, title: dict) -> None:
        self.q("insert into titles(id,status,created,json) values(?,?,?,?)", title["id"], "making", time.time(),
               json.dumps(title))

    def set(self, tid: str, status: str, note: str = "", media: dict | None = None) -> None:
        self.q("update titles set status=?, note=? where id=?", status, note, tid)
        if media is not None:
            self.q("update titles set media=? where id=?", json.dumps(media), tid)

    def note(self, tid: str, note: str) -> None:
        self.q("update titles set note=? where id=?", note, tid)

    def title(self, tid: str) -> dict:
        rows = self.q("select * from titles where id=?", tid)
        if not rows:
            raise KeyError(tid)
        r = rows[0]
        return {**json.loads(r["json"]), "status": r["status"], "note": r["note"], "media": json.loads(r["media"])}

    def delete(self, tid: str) -> None:
        for t, c in (("titles", "id"), ("progress", "title"), ("endings", "title"), ("sessions", "title")):
            self.q(f"delete from {t} where {c}=?", tid)

    def names(self) -> set[str]:
        return {json.loads(r["json"])["name"] for r in self.q("select json from titles")}

    # taste
    def learn(self, viewer: int, title: dict, amount: float) -> None:
        for trait in (title["world"], title["tone"], title["pace"], title["kind"]):
            self.q("insert into taste values(?,?,?) on conflict(viewer,trait) do update set weight=weight+excluded.weight",
                   viewer, trait, amount)

    def taste(self, viewer: int) -> dict[str, float]:
        return {r["trait"]: r["weight"] for r in self.q("select trait, weight from taste where viewer=?", viewer)}

    def suggest(self, viewer: int, rng=random) -> dict:
        """What to make next for this viewer: mostly what they like, sometimes something else."""
        taste = self.taste(viewer)

        def pick(options):
            options = list(options)
            rng.shuffle(options)
            return options[0] if rng.random() < 0.2 else max(options, key=lambda o: taste.get(o, 0))
        return {"world": pick(WORLDS), "tone": pick(["hopeful", "bleak"]), "pace": pick(["slow", "brisk"])}

    def shelf(self, viewer: int) -> list[dict]:
        """Every title as a card, best match for this viewer first."""
        taste = self.taste(viewer)
        seen = {r["title"]: r for r in self.q("select * from progress where viewer=?", viewer)}
        ends: dict[str, int] = {}
        for r in self.q("select title, count(*) n from endings where viewer=? group by title", viewer):
            ends[r["title"]] = r["n"]
        out = []
        for r in self.q("select * from titles"):
            t, p = json.loads(r["json"]), seen.get(r["id"])
            out.append({k: t[k] for k in ("id", "kind", "name", "world", "tone", "pace", "logline", "writer")} | {
                "status": r["status"], "note": r["note"], "created": r["created"],
                "seconds": json.loads(r["media"]).get("seconds"), "poster": f"/media/{r['id']}/poster.jpg" if (self.media / r["id"] / "poster.jpg").exists() else None,
                "at": p["at"] if p else 0, "length": p["length"] if p else 0, "rating": p["rating"] if p else 0,
                "updated": p["updated"] if p else 0, "endings": ends.get(r["id"], 0),
                "match": sum(taste.get(t[k], 0) for k in ("world", "tone", "pace", "kind"))})
        return sorted(out, key=lambda t: (-t["match"], -t["created"]))

    # viewing
    def save_progress(self, viewer: int, title: dict, at: float, length: float) -> None:
        before = self.q("select at, length from progress where viewer=? and title=?", viewer, title["id"])
        self.q("insert into progress(viewer,title,at,length,updated) values(?,?,?,?,?) on conflict(viewer,title) "
               "do update set at=excluded.at, length=excluded.length, updated=excluded.updated",
               viewer, title["id"], at, length, time.time())
        finished = length > 0 and at >= length * 0.95
        was = bool(before) and before[0]["length"] > 0 and before[0]["at"] >= before[0]["length"] * 0.95
        if finished and not was:
            self.learn(viewer, title, 0.5)

    def rate(self, viewer: int, title: dict, rating: int) -> None:
        old = self.q("select rating from progress where viewer=? and title=?", viewer, title["id"])
        self.q("insert into progress(viewer,title,at,length,updated,rating) values(?,?,0,0,?,?) "
               "on conflict(viewer,title) do update set rating=excluded.rating", viewer, title["id"], 0, rating)
        self.learn(viewer, title, rating - (old[0]["rating"] if old else 0))

    def found(self, viewer: int, title: dict, ending: str) -> int:
        self.q("insert or ignore into endings values(?,?,?)", viewer, title["id"], ending)
        self.save_progress(viewer, title, 1, 1)
        return self.q("select count(*) n from endings where viewer=? and title=?", viewer, title["id"])[0]["n"]
