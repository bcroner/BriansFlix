"""The server: a small JSON API, the web app, and media with byte ranges."""
from __future__ import annotations

import json
import mimetypes
import queue
import re
import secrets
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import arcade, continuity, studio, writer
from .library import Library
from .worlds import WORLDS

WEB = studio.ROOT / "web"
TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".m4s": "video/iso.segment", ".vtt": "text/vtt; charset=utf-8",
         ".mp4": "video/mp4", ".m4a": "audio/mp4", ".js": "text/javascript; charset=utf-8"}
ENDINGS = {"whole", "broken", "wrong"}


class Service:
    """Everything the API does, separate from HTTP so that it can be tested."""

    def __init__(self, data: Path = studio.DATA):
        self.data = data
        self.lib = Library(data / "library.db")
        self.jobs: queue.Queue = queue.Queue()
        for title in self.lib.unfinished():  # pick up where the last run stopped
            self.jobs.put(title)
        threading.Thread(target=self._work, daemon=True).start()

    # --- making titles
    def make(self, viewer: int, kind: str, world="", tone="", pace="", idea="") -> dict:
        guess = self.lib.suggest(viewer)
        title = writer.write(kind, world or guess["world"], tone or guess["tone"], pace or guess["pace"],
                             idea=str(idea)[:400], used_titles=self.lib.names())
        self.lib.add(title)
        self.lib.note(title["id"], "Waiting for the studio")
        self.jobs.put(title)
        return {"id": title["id"], "name": title["name"]}

    def retry(self, tid: str) -> dict:
        if self.lib.title(tid)["status"] != "failed":
            raise ValueError("this title has not failed")
        self.lib.set(tid, "making", "Waiting for the studio")
        self.jobs.put(next(t for t in self.lib.unfinished() if t["id"] == tid))
        return {"ok": True}

    def _work(self) -> None:
        while True:
            title = self.jobs.get()
            tid = title["id"]
            try:
                self._produce(title)
            except KeyError:
                pass  # deleted while it was being made
            except Exception as e:  # the reason is shown on the title's card
                traceback.print_exc()
                self.lib.set(tid, "failed", str(e)[:300])

    def _produce(self, title: dict) -> None:
        tid, lib = title["id"], self.lib

        def step(done, total):
            lib.title(tid)  # raises KeyError if it was deleted
            lib.note(tid, f"Shooting scene {done + 1} of {total - 1}" if done < total - 1 else "Printing the film")
        lib.note(tid, "Painting the poster")
        studio.poster(title)
        if title["kind"] == "film":
            media = studio.film(title, writer.film_path(title["story"], title["tone"]), step)
            lib.set(tid, "ready", media=media)
        elif title["kind"] == "game":
            lib.note(tid, "Building the level")
            media = {**studio.game_art(title), "level": arcade.make_level(title)}
            lib.set(tid, "ready", media=media)
        else:
            def shoot(done, total):
                lib.title(tid)
                note = f"Shooting scene {done + 1} of {total}"
                # Playable once the opening is in the can; the rest is shot while you watch.
                lib.set(tid, "making" if done < 2 else "ready", note)
            studio.shoot_everything(title, shoot)
            lib.set(tid, "ready")

    # --- interactive films
    def _clip_reply(self, sid: str, title: dict, state: continuity.State, viewer: int) -> dict:
        story, scene = title["story"], title["story"]["scenes"][state.scene]
        clip = studio.clip(title, state.scene, state)
        total = len(scene.get("choices", []))
        choices = continuity.open_choices(story, state)
        reply = {"session": sid, "clip": clip, "scene": state.scene, "at": scene["at"], "act": state.act,
                 "tension": state.tension, "stability": state.stability,
                 "choices": [{"to": c["to"], "label": c["label"]} for c in choices],
                 "ruledOut": total - len(choices), "next": continuity.next_scene(story, state)}
        if scene.get("ending"):
            reply["ending"] = scene["ending"]
            reply["found"] = self.lib.found(viewer, title, state.scene)
            reply["endings"] = len(ENDINGS)
        return reply

    def start(self, viewer: int, tid: str) -> dict:
        title = self.lib.title(tid)
        if title["kind"] != "interactive" or title["status"] != "ready":
            raise ValueError("this title cannot be played yet")
        state = continuity.State(stability=title["story"]["hero"]["stability"])
        continuity.enter(title["story"], state, title["story"]["start"])
        sid = secrets.token_urlsafe(12)
        self.lib.q("insert into sessions values(?,?,?,?,?)", sid, viewer, tid, json.dumps(state.to_json()), time.time())
        self.lib.save_progress(viewer, title, 0, 1)
        return self._clip_reply(sid, title, state, viewer)

    def go(self, sid: str, to: str) -> dict:
        rows = self.lib.q("select * from sessions where id=?", sid)
        if not rows:
            raise KeyError(sid)
        title = self.lib.title(rows[0]["title"])
        state = continuity.State(**json.loads(rows[0]["state"]))
        allowed = [c["to"] for c in continuity.open_choices(title["story"], state)]
        allowed.append(continuity.next_scene(title["story"], state))
        if to not in allowed or not to:
            raise ValueError("that choice is not open")
        continuity.enter(title["story"], state, to)
        self.lib.q("update sessions set state=?, updated=? where id=?", json.dumps(state.to_json()), time.time(), sid)
        return self._clip_reply(sid, title, state, rows[0]["viewer"])

    # --- games
    def suspects(self, tid: str, facts: dict) -> list[dict]:
        """Who could still have done it, given the clues found."""
        story = self.lib.title(tid)["story"]
        world = continuity.World(story["rules"])
        known = {k: v for k, v in facts.items() if re.fullmatch(r"guilty_[0-2]", k) and isinstance(v, bool)}
        return [{"id": i, "name": story["cast"][f"s{i}"]["name"], "role": story["cast"][f"s{i}"]["role"],
                 "possible": world.possible(f"guilty_{i}", known)} for i in range(3)]

    def accuse(self, viewer: int, tid: str, who: int, stability: float) -> dict:
        title = self.lib.title(tid)
        story = title["story"]
        ending = "wrong" if who != story["culprit"] else "whole" if stability >= 0.5 else "broken"
        scene, confront = story["scenes"][ending], story["scenes"][f"confront_{who}"]
        return {"ending": scene["ending"], "found": self.lib.found(viewer, title, ending), "endings": len(ENDINGS),
                "lines": [{"name": story["cast"][q["who"]]["name"].split()[0] if q["who"] else "", "text": q["text"]}
                          for q in confront["lines"] + scene["lines"][:1]]}

    def detail(self, tid: str) -> dict:
        t = self.lib.title(tid)
        out = {k: t[k] for k in ("id", "kind", "name", "world", "tone", "pace", "logline", "writer", "status", "note",
                                 "continuity", "media")}
        out["cast"] = [{"name": c["name"], "role": c["role"]} for c in t["story"]["cast"].values()]
        out["place"] = t["bible"]["place"]
        return out

    def remove(self, tid: str) -> dict:
        self.lib.title(tid)
        self.lib.delete(tid)
        shutil.rmtree(self.data / "media" / tid, ignore_errors=True)
        return {"ok": True}


def make_handler(service: Service, open_to_network: bool):
    lib = service.lib

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "BriansFlix"

        def log_message(self, *a):
            pass

        def reply(self, data, code=200):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def local(self) -> bool:
            """On a home machine, answer only to this machine's own names (no DNS rebinding)."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return open_to_network or host in ("localhost", "127.0.0.1", "[::1]")

        def guarded(self, fn):
            try:
                if not self.local():
                    return self.reply({"error": "unknown host"}, 403)
                fn()
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except KeyError:
                self.reply({"error": "Not found."}, 404)
            except (ValueError, TypeError) as e:
                self.reply({"error": str(e)}, 400)
            except Exception as e:
                traceback.print_exc()
                self.reply({"error": str(e)[:300]}, 500)

        def do_GET(self):
            self.guarded(self.get)

        def do_HEAD(self):
            self.guarded(self.get)

        def do_POST(self):
            self.guarded(self.post)

        def get(self):
            url = urlsplit(self.path)
            path, args = unquote(url.path), parse_qs(url.query)
            if path == "/api/start":
                return self.reply({
                    "viewers": lib.viewers(), "model": (writer.llm_config() or {}).get("model"),
                    "voices": studio.voice_engine(), "worlds": {k: w["label"] for k, w in WORLDS.items()}})
            if path == "/api/shelf":
                viewer = int(args.get("viewer", ["0"])[0])
                return self.reply({"titles": lib.shelf(viewer)})
            if path.startswith("/api/title/"):
                return self.reply(service.detail(path.removeprefix("/api/title/")))
            if path.startswith("/media/"):
                return self.file(service.data / "media", path.removeprefix("/media/"))
            self.file(WEB, path.lstrip("/") or "index.html")

        def post(self):
            size = int(self.headers.get("Content-Length") or 0)
            if self.headers.get_content_type() != "application/json" or size > 100_000:
                self.close_connection = True
                raise ValueError("send JSON")
            b = json.loads(self.rfile.read(size) or b"{}")
            path = self.path
            viewer = int(b.get("viewer") or 0)
            if path == "/api/viewer":
                return self.reply(lib.add_viewer(str(b.get("name", ""))))
            if path == "/api/make":
                return self.reply(service.make(viewer, *(str(b.get(k, "")) for k in ("kind", "world", "tone", "pace", "idea"))))
            if path == "/api/progress":
                lib.save_progress(viewer, lib.title(b["title"]), float(b["at"]), float(b["length"]))
                return self.reply({"ok": True})
            if path == "/api/rate":
                lib.rate(viewer, lib.title(b["title"]), max(-1, min(1, int(b["rating"]))))
                return self.reply({"ok": True})
            if path == "/api/retry":
                return self.reply(service.retry(b["title"]))
            if path == "/api/delete":
                return self.reply(service.remove(b["title"]))
            if path == "/api/play":
                return self.reply(service.start(viewer, b["title"]))
            if path == "/api/choose":
                return self.reply(service.go(b["session"], str(b["to"])))
            if path == "/api/suspects":
                return self.reply(service.suspects(b["title"], dict(b["facts"])))
            if path == "/api/accuse":
                return self.reply(service.accuse(viewer, b["title"], int(b["who"]), float(b["stability"])))
            raise KeyError(path)

        def file(self, root: Path, rel: str):
            f = (root / rel).resolve()
            if not f.is_relative_to(root.resolve()) or not f.is_file():
                raise KeyError(rel)
            size = f.stat().st_size
            a, z, code = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m[1] or m[2]) and size:
                a = int(m[1]) if m[1] else max(0, size - int(m[2]))
                z = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
                if a > z:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", TYPES.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(z - a + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-cache")
            if code == 206:
                self.send_header("Content-Range", f"bytes {a}-{z}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            left = z - a + 1
            with open(f, "rb") as fh:
                fh.seek(a)
                while left > 0 and (chunk := fh.read(min(left, 1 << 18))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # viewers hang up all the time
            super().handle_error(request, client_address)


def serve(host="127.0.0.1", port=8400, premiere=True) -> None:
    studio.require_tools()
    service = Service()
    if premiere and not service.lib.names():
        for kind in ("film", "interactive", "game"):
            service.make(0, kind)
    server = Server((host, port), make_handler(service, host not in ("127.0.0.1", "localhost", "::1")))
    print(f"BriansFlix is showing at http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nHouse lights up.")
