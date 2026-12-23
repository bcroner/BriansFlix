"""The studio: shoots scenes. Picture and score come from render/render.cpp,
voices from whatever speech engine the machine has, and ffmpeg puts them
together into MP4 and HLS.

Clips are cached by content, so a scene is only ever shot once for a given
story state.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from . import continuity
from .worlds import HIGH_VOICES, WORLDS

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("BRIANSFLIX_DATA", Path.home() / ".briansflix"))
W, H, FPS = 1280, 536, 24

_shoot = threading.Lock()  # one scene at a time: each already uses every core
_keys: dict[str, threading.Lock] = {}
_keys_guard = threading.Lock()


def run(cmd, **kw):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, **kw)
    if p.returncode:
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed: {p.stderr.decode(errors='replace')[-600:]}")
    return p.stdout


def renderer() -> Path:
    """Compile the renderer the first time, and again whenever it changes."""
    src = ROOT / "render" / "render.cpp"
    out = DATA / "bin" / ("render-" + hashlib.sha256(src.read_bytes()).hexdigest()[:12])
    if not out.exists():
        cxx = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        if not cxx:
            raise RuntimeError("A C++ compiler is needed. On a Mac: xcode-select --install")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        base = [cxx, "-O3", "-ffast-math", "-std=c++17", "-pthread", src, "-o", tmp]
        try:
            run([*base, "-march=native"])
        except RuntimeError:  # some Apple compilers do not know that flag
            run(base)
        tmp.rename(out)
    return out


def require_tools() -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is needed. On a Mac: brew install ffmpeg")
    renderer()


# ----------------------------------------------------------------- voices

def _mac_voices() -> tuple[list[str], list[str]]:
    have = {line.split("  ")[0].strip() for line in run(["say", "-v", "?"]).decode(errors="replace").splitlines()}
    high = [v for v in ("Samantha", "Karen", "Moira", "Tessa", "Kathy") if v in have]
    low = [v for v in ("Daniel", "Rishi", "Fred", "Ralph", "Aman") if v in have]
    return high or low, low or high


def voice_engine() -> str:
    if os.environ.get("BRIANSFLIX_VOICES") == "off":
        return ""
    return "say" if shutil.which("say") else "espeak-ng" if shutil.which("espeak-ng") else ""


def speak(text: str, person: dict | None, out: Path) -> float:
    """Speak one line into `out` (wav). Returns its length in seconds, or 0."""
    engine = voice_engine()
    if not engine:
        return 0.0
    look = person["look"] if person else 0
    is_high = bool(person) and person["name"].split()[0] in HIGH_VOICES
    raw = out.with_suffix(".aiff" if engine == "say" else ".raw.wav")
    try:
        if engine == "say":
            high, low = _mac_voices()
            pool = high if is_high else low
            cmd = ["say", "-o", raw, "-r", "165"]
            if pool:
                cmd += ["-v", pool[look % len(pool)]]
            run(cmd + ["-f", "-"], input=text.encode())
        else:
            voice = ("en-us+f%d" % (1 + look % 4)) if is_high else ("en-gb+m%d" % (1 + look % 7))
            run(["espeak-ng", "-v", voice, "-s", "145", "-p", str(35 + look % 25), "-w", raw, "--stdin"],
                input=text.encode())
        run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-ar", "44100", "-ac", "1", out])
        with wave.open(str(out)) as w:
            return w.getnframes() / w.getframerate()
    except RuntimeError as e:
        print(f"[studio] no voice for this line, captions only: {e}")
        return 0.0
    finally:
        raw.unlink(missing_ok=True)


# ----------------------------------------------------------------- scenes

def _place_seed(title: dict, place: str) -> int:
    return int(hashlib.sha256(f"{title['seed']}/{place}".encode()).hexdigest()[:6], 16)


def _stage(cast: list[str]) -> list[tuple[float, int]]:
    """Where people stand: the hero on the left, facing everyone else."""
    if len(cast) == 1:
        return [(-0.2, 1)]
    if len(cast) == 2:
        return [(-0.24, 1), (0.24, -1)]
    gap = 0.3
    return [(-0.55, 1)] + [(-0.05 + gap * i, -1) for i in range(len(cast) - 1)]


def scene_file(title: dict, scene: dict, look: dict, frames=1, extra=(), size=None) -> str:
    cast = title["story"]["cast"]
    w, h = size or (W, H)
    rows = [
        f"size {w} {h}", f"fps {FPS}", f"frames {frames}", f"seed {_place_seed(title, scene['at'])}",
        f"set {title['world']}", f"hour {scene['hour']}", f"hope {int(title['tone'] == 'hopeful')}",
        f"brisk {int(title['pace'] == 'brisk')}",
        *(f"{k} {look[k]:.4f}" for k in ("tension", "lighting", "fog", "cutoff")),
        *(f"figure {x} {cast[c]['look']} {face}" for c, (x, face) in zip(scene["cast"], _stage(scene["cast"]))),
        *extra,
    ]
    return "\n".join(rows) + "\n"


def _stamp(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def write_vtt(cues: list[dict], path: Path) -> None:
    def esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out = ["WEBVTT", ""]
    for c in cues:
        text = esc(c["text"])
        out += [f"{_stamp(c['start'])} --> {_stamp(c['end'])} line:78%",
                f"<b>{esc(c['name'])}</b>: {text}" if c["name"] else f"<i>{text}</i>", ""]
    path.write_text("\n".join(out), encoding="utf-8")


def clip(title: dict, scene_id: str, state: continuity.State) -> dict:
    """Shoot one scene as it looks in this state. Returns clip metadata."""
    scene, look = title["story"]["scenes"][scene_id], state.look()
    basis = json.dumps([scene, title["story"]["cast"], scene_file(title, scene, look), voice_engine(),
                        renderer().name, os.environ.get("BRIANSFLIX_CLIP_CMD", "")], sort_keys=True)
    key = hashlib.sha256(basis.encode()).hexdigest()[:20]
    folder = DATA / "media" / title["id"] / "clips"
    meta = folder / f"{key}.json"
    with _keys_guard:
        lock = _keys.setdefault(key, threading.Lock())
    with lock:
        if not meta.exists():
            folder.mkdir(parents=True, exist_ok=True)
            with _shoot, tempfile.TemporaryDirectory(dir=folder) as tmp:
                info = _shoot_scene(title, scene, look, Path(tmp), folder / key)
            meta.write_text(json.dumps(info))
        return json.loads(meta.read_text())


def _shoot_scene(title, scene, look, tmp: Path, out: Path) -> dict:
    cast = title["story"]["cast"]
    pause = 0.35 if title["pace"] == "brisk" else 0.8
    t, cues, voices, extra = 1.2, [], [], []
    for n, line in enumerate(scene["lines"]):
        person = cast.get(line["who"])
        wav = tmp / f"voice{n}.wav"
        spoken = speak(line["text"], person, wav)
        length = max(spoken + 0.3, 1.2 + 0.052 * len(line["text"]))
        cues.append({"start": t, "end": t + length, "name": person["name"].split()[0] if person else "",
                     "text": line["text"]})
        if spoken:
            voices.append((t + 0.1, wav))
        if person and line["who"] in scene["cast"]:
            i, a, b = scene["cast"].index(line["who"]), round(t * FPS), round((t + length) * FPS)
            # Cut in on whoever is speaking; hold the shot through the pause.
            extra += [f"shot {max(0, a - 4)} {b + round(pause * FPS) - 4} close {i}", f"talk {a} {b - 6} {i}"]
        t += length + pause
    frames = round((t + 0.6) * FPS)
    if scene.get("choices"):
        extra.append("hold 1")
    music = tmp / "music.wav"
    (tmp / "scene.txt").write_text(scene_file(title, scene, look, frames, [*extra, f"wav {music}"]))

    video, mp4 = tmp / "video.mp4", tmp / "clip.mp4"
    encode = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-g", "48", "-r", FPS]
    hook = os.environ.get("BRIANSFLIX_CLIP_CMD")
    if hook:  # let an outside video model shoot the picture
        run([renderer(), tmp / "scene.txt", "--score"])
        raw = tmp / "outside.mp4"
        (tmp / "scene.json").write_text(json.dumps({
            "seconds": frames / FPS, "width": W, "height": H, "fps": FPS, "world": WORLDS[title["world"]]["label"],
            "place": scene["at"], "hour": scene["hour"], "tone": title["tone"], "look": look, "lines": cues,
            "cast": [cast[c] for c in scene["cast"]]}))
        run([*shlex.split(hook), tmp / "scene.json", raw])
        run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", raw, "-an", "-vf",
             f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}",
             "-frames:v", frames, *encode, video])
    else:
        with open(tmp / "render.log", "wb") as log:
            draw = subprocess.Popen([renderer(), tmp / "scene.txt"], stdout=subprocess.PIPE, stderr=log)
            try:
                run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                     "-r", FPS, "-i", "-", *encode, video], stdin=draw.stdout)
            finally:
                draw.stdout.close()
                code = draw.wait()
        if code:
            raise RuntimeError("the renderer failed: " + (tmp / "render.log").read_text()[-400:])

    inputs, chain = [], ["[1:a]volume=0.55[m]"]
    for n, (at, wav) in enumerate(voices):
        inputs += ["-i", wav]
        chain.append(f"[{n + 2}:a]volume=1.5,adelay={round(at * 1000)}:all=1[v{n}]")
    mixed = "[m]" + "".join(f"[v{n}]" for n in range(len(voices)))
    chain.append(f"{mixed}amix=inputs={len(voices) + 1}:duration=first:normalize=0,alimiter=limit=0.95[a]")
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", music, *inputs, "-filter_complex", ";".join(chain),
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
         "-t", f"{frames / FPS:.4f}", "-movflags", "+faststart", mp4])
    write_vtt(cues, tmp / "clip.vtt")
    (tmp / "clip.vtt").rename(out.with_suffix(".vtt"))
    mp4.rename(out.with_suffix(".mp4"))
    base = f"/media/{title['id']}/clips/{out.name}"
    return {"src": base + ".mp4", "captions": base + ".vtt", "seconds": frames / FPS, "cues": cues}


# ------------------------------------------------------------ whole titles

def poster(title: dict) -> None:
    folder = DATA / "media" / title["id"]
    folder.mkdir(parents=True, exist_ok=True)
    scene = {"at": title["bible"]["place"], "hour": ["dusk", "night", "dawn"][title["seed"] % 3],
             "cast": ["hero"] if title["seed"] % 2 else ["hero", "s0"]}
    look = continuity.State(tension=0.3).look()
    size = (960, 540)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        f = Path(tmp) / "scene.txt"
        f.write_text(scene_file(title, scene, look, size=size))
        frame = run([renderer(), f])
    run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % size, "-i", "-",
         "-q:v", "3", folder / "poster.jpg"], input=frame)


def film(title: dict, path: list[str], progress=lambda done, total: None) -> dict:
    """Shoot the director's cut and package it: one MP4, and HLS at two sizes."""
    story, folder = title["story"], DATA / "media" / title["id"]
    state = continuity.State(stability=story["hero"]["stability"])
    clips, cues, at = [], [], 0.0
    for n, sid in enumerate(path):
        progress(n, len(path) + 1)
        continuity.enter(story, state, sid)
        c = clip(title, sid, state)
        clips.append(c)
        cues += [{**q, "start": q["start"] + at, "end": q["end"] + at} for q in c["cues"]]
        at += c["seconds"]
    progress(len(path), len(path) + 1)
    listing = folder / "reel.txt"
    listing.write_text("".join(f"file 'clips/{Path(c['src']).name}'\n" for c in clips))
    # Audio is re-encoded here so that AAC padding cannot pile up between scenes.
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", listing, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
         "-af", "aresample=async=1", "-movflags", "+faststart", folder / "film.mp4"])
    write_vtt(cues, folder / "film.vtt")

    hls = folder / "hls"
    hls.mkdir(exist_ok=True)
    for name, video in (("full", ["-c:v", "copy"]),
                        ("small", ["-vf", "scale=640:268", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                                   "-pix_fmt", "yuv420p", "-g", "48"])):
        run(["ffmpeg", "-v", "error", "-y", "-i", folder / "film.mp4", *video, "-c:a", "copy", "-f", "hls",
             "-hls_time", "4", "-hls_playlist_type", "vod", "-hls_segment_type", "fmp4",
             "-hls_fmp4_init_filename", f"{name}_init.mp4", "-hls_segment_filename", hls / f"{name}_%03d.m4s",
             hls / f"{name}.m3u8"])
    shutil.copy(folder / "film.vtt", hls / "film.vtt")
    (hls / "captions.m3u8").write_text(
        f"#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:{int(at) + 1}\n#EXT-X-PLAYLIST-TYPE:VOD\n"
        f"#EXTINF:{at:.3f},\nfilm.vtt\n#EXT-X-ENDLIST\n")

    def rate(name):  # measured peak bits per second
        segs = [s.stat().st_size for s in hls.glob(f"{name}_*.m4s")]
        return int(max(segs) * 8 / 4 * 1.1)
    codecs = 'CODECS="avc1.64001f,mp4a.40.2"'
    (hls / "master.m3u8").write_text(
        "#EXTM3U\n#EXT-X-VERSION:7\n"
        '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",DEFAULT=YES,AUTOSELECT=YES,'
        'URI="captions.m3u8"\n'
        f'#EXT-X-STREAM-INF:BANDWIDTH={rate("full")},RESOLUTION={W}x{H},{codecs},SUBTITLES="subs"\nfull.m3u8\n'
        f'#EXT-X-STREAM-INF:BANDWIDTH={rate("small")},RESOLUTION=640x268,{codecs},SUBTITLES="subs"\nsmall.m3u8\n')
    progress(len(path) + 1, len(path) + 1)
    base = f"/media/{title['id']}"
    return {"src": base + "/film.mp4", "captions": base + "/film.vtt", "hls": base + "/hls/master.m3u8",
            "seconds": round(at, 2)}


def shoot_everything(title: dict, progress=lambda done, total: None) -> None:
    """Shoot every scene an interactive film can reach, breadth first."""
    story = title["story"]
    queue, seen = [(continuity.State(stability=story["hero"]["stability"]), story["start"])], set()
    done = 0
    while queue:
        prev, sid = queue.pop(0)
        st = continuity.State(**{**prev.to_json(), "facts": dict(prev.facts), "path": list(prev.path)})
        continuity.enter(story, st, sid)
        look = (sid, st.tension)
        if look not in seen:
            seen.add(look)
            progress(done, title["continuity"]["scenes"])
            clip(title, sid, st)
            done += 1
        nxt = continuity.next_scene(story, st)
        queue += [(st, o) for o in ([nxt] if nxt else [c["to"] for c in continuity.open_choices(story, st)])]


def game_art(title: dict) -> dict:
    """The painted set as parallax layers, and a loop of the score."""
    folder = DATA / "media" / title["id"] / "game"
    folder.mkdir(parents=True, exist_ok=True)
    scene = {"at": title["bible"]["place"], "hour": "dusk", "cast": []}
    look = continuity.State(tension=0.35).look()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        f, wav = Path(tmp) / "scene.txt", Path(tmp) / "loop.wav"
        f.write_text(scene_file(title, scene, look, size=(1280, 720)))
        w, h, *colours = run([renderer(), f, "--layers", tmp]).decode().split()
        for k in range(3):
            run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
                 "-i", Path(tmp) / f"{k}.rgba", folder / f"{k}.png"])
        f.write_text(scene_file(title, scene, look, frames=FPS * 74, extra=[f"wav {wav}"]))
        run([renderer(), f, "--score"])
        run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-c:a", "aac", "-b:a", "128k", folder / "score.m4a"])
    base = f"/media/{title['id']}/game"
    return {"layers": [f"{base}/{k}.png" for k in range(3)], "music": base + "/score.m4a",
            "colours": dict(zip(("top", "low", "light", "far", "near"), colours))}
