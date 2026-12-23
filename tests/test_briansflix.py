"""Run with: python3 -m unittest discover tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp(prefix="briansflix-test-")
os.environ["BRIANSFLIX_DATA"] = TMP
for k in ("BRIANSFLIX_LLM_URL", "BRIANSFLIX_CLIP_CMD"):
    os.environ.pop(k, None)

from briansflix import arcade, continuity, server, studio, writer  # noqa: E402
from briansflix.worlds import WORLDS  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


class Continuity(unittest.TestCase):
    def test_solver_against_brute_force(self):
        import itertools
        import random
        rng = random.Random(1)
        for _ in range(400):
            n = rng.randint(1, 6)
            clauses = [[rng.choice([-1, 1]) * rng.randint(1, n) for _ in range(rng.randint(1, 3))]
                       for _ in range(rng.randint(1, 26))]
            truth = any(all(any(v[abs(x) - 1] == (x > 0) for x in c) for c in clauses)
                        for v in itertools.product([False, True], repeat=n))
            model = continuity.solve(clauses)
            self.assertEqual(model is not None, truth)
            if model is not None:
                self.assertTrue(all(any(model.get(abs(x), False) == (x > 0) for x in c) for c in clauses))

    def test_acts_and_stability(self):
        s = continuity.State()
        s.feel(2)
        self.assertEqual((s.act, s.tension), (2, 0.4))
        s.feel(3)
        self.assertEqual(s.act, 3)
        s.shift(0.1, 0, {"volatility": 0.4, "trauma_multiplier": 1.5, "redemption_multiplier": 0.8})
        self.assertAlmostEqual(s.stability, 0.65 - 0.1 * 1.4 * 1.5)

    def test_plot_holes_are_caught(self):
        t = writer.write("film", "city", "hopeful", "slow", seed=3)["story"]
        broken = json.loads(json.dumps(t))
        broken["scenes"][f"confront_{t['culprit']}"]["establishes"][f"guilty_{(t['culprit'] + 1) % 3}"] = True
        with self.assertRaises(ValueError):
            continuity.check(broken)
        broken = json.loads(json.dumps(t))
        broken["scenes"]["setback"]["choices"] = []
        with self.assertRaisesRegex(ValueError, "dead end"):
            continuity.check(broken)


class Writing(unittest.TestCase):
    def test_every_world_writes_sound_stories(self):
        for world in WORLDS:
            for tone in writer.TONES:
                for seed in range(30):
                    t = writer.write("film", world, tone, "slow", seed=seed)
                    self.assertNotIn("{", json.dumps(t["bible"]["opening"] + t["logline"]))
                    path = writer.film_path(t["story"], tone)
                    self.assertEqual(path[-1], "whole" if tone == "hopeful" else "broken")

    def test_ruled_out_names_cannot_be_accused(self):
        story = writer.write("interactive", "coast", "bleak", "slow", seed=9)["story"]
        s = continuity.State(stability=0.65)
        for sid in ("open", "incident", "first_0", "second_0_1", "setback", "alone"):
            continuity.enter(story, s, sid)
        self.assertEqual([c["to"] for c in continuity.open_choices(story, s)], [f"confront_{story['culprit']}"])

    def test_language_model(self):
        good = writer.write_builtin("coast", "bleak", __import__("random").Random(1))
        good["clues"][0]["text"] = "{who} was on the ferry, and <b>nobody</b> else was."
        replies, asked = ["Sure! Here it is: {not json", "```json\n" + json.dumps(good) + "\n```"], []

        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body = json.dumps({"choices": [{"message": {"content": replies.pop(0)}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        fake = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        os.environ["BRIANSFLIX_LLM_URL"] = f"http://127.0.0.1:{fake.server_port}/v1"
        try:
            t = writer.write("film", "coast", "bleak", "slow", idea="a missing piano", seed=1)
        finally:
            del os.environ["BRIANSFLIX_LLM_URL"]
            fake.shutdown()
            fake.server_close()
        self.assertEqual(t["writer"], "llama3.1")
        self.assertEqual(len(asked), 2)  # the unusable first reply was sent back
        self.assertIn("a missing piano", asked[0]["messages"][0]["content"])


class Games(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_a_bot_finishes_every_level(self):
        levels = [arcade.make_level(writer.write("game", w, "hopeful", "slow", seed=s)) for w in WORLDS for s in range(5)]
        p = subprocess.run(["node", ROOT / "tests" / "bot.mjs"], input="\n".join(map(json.dumps, levels)),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Screening(unittest.TestCase):
    """Makes real titles, small ones, and fetches them over HTTP."""

    @classmethod
    def setUpClass(cls):
        cls.old = studio.W, studio.H
        studio.W, studio.H = 320, 134
        cls.service = server.Service(Path(TMP))
        cls.http = server.Server(("127.0.0.1", 0), server.make_handler(cls.service, False))
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.http.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        studio.W, studio.H = cls.old

    def call(self, path, body=None, headers=None):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None,
                                     {"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req) as r:
            return json.load(r)

    def make(self, kind):
        tid = self.call("/api/make", {"viewer": 1, "kind": kind, "world": "desert"})["id"]
        for _ in range(600):
            t = self.call("/api/title/" + tid)
            if t["status"] == "failed":
                self.fail(t["note"])
            if t["status"] == "ready":
                return t
            time.sleep(0.2)
        self.fail("took too long")

    def test_film(self):
        t = self.make("film")
        req = urllib.request.Request(self.base + t["media"]["src"], headers={"Range": "bytes=4-7"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual((r.status, r.read()), (206, b"ftyp"))
        for name in ("master", "full", "small", "captions"):
            with urllib.request.urlopen(self.base + t["media"]["hls"].replace("master", name)) as r:
                self.assertTrue(r.read().startswith(b"#EXTM3U"))
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0",
                                studio.DATA / "media" / t["id"] / "film.mp4"], capture_output=True, text=True).stdout.split()
        for d in probe:  # picture and sound end together, where the captions expect
            self.assertAlmostEqual(float(d), t["media"]["seconds"], delta=0.3)
        self.call("/api/delete", {"title": t["id"]})
        self.assertFalse((studio.DATA / "media" / t["id"]).exists())

    def test_interactive(self):
        t = self.make("interactive")
        r = self.call("/api/play", {"viewer": 1, "title": t["id"]})
        with self.assertRaises(urllib.error.HTTPError):  # no jumping ahead
            self.call("/api/choose", {"session": r["session"], "to": "whole"})
        for _ in range(12):
            if "ending" in r:
                break
            r = self.call("/api/choose", {"session": r["session"], "to": r["next"] or r["choices"][-1]["to"]})
        self.assertEqual(r["found"], 1)

    def test_game(self):
        t = self.make("game")
        s = self.call("/api/suspects", {"title": t["id"], "facts": {"guilty_0": False, "guilty_1": False}})
        self.assertIn([p["possible"] for p in s], ([False, False, True],))

    def test_outside_video_model(self):
        os.environ["BRIANSFLIX_CLIP_CMD"] = f"{sys.executable} {ROOT / 'tests' / 'fake_video_model.py'}"
        try:
            t = writer.write("film", "forest", "bleak", "brisk", seed=2)
            c = studio.clip(t, "open", continuity.State())
        finally:
            del os.environ["BRIANSFLIX_CLIP_CMD"]
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                              "stream=width,height,duration", "-of", "csv=p=0", TMP + c["src"].replace("/media", "/media", 1)],
                             capture_output=True, text=True).stdout.strip().split(",")
        self.assertEqual(out[:2], ["320", "134"])
        self.assertAlmostEqual(float(out[2]), c["seconds"], delta=0.1)

    def test_only_this_machine(self):
        for path, headers in (("/", {"Host": "evil.example"}), ("/media/../library.db", {}), ("/../README.md", {})):
            with self.assertRaises(urllib.error.HTTPError):
                self.call(path, headers=headers)


if __name__ == "__main__":
    unittest.main()
