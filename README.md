# BriansFlix

An open-source streaming service that makes what it streams. You ask for a film, an interactive film or a game; it writes the story, shoots it, and shows it to you, all on your own computer.

It brings together three projects:

| Project | Its part in BriansFlix |
| --- | --- |
| [GenerativeCinema](https://github.com/bcroner/GenerativeCinema) | **Films.** Taste goes in, a story comes out, a SAT solver checks it, and it is rendered and packaged as HLS. |
| [GenerativeCinematicContinuity](https://github.com/bcroner/GenerativeCinematicContinuity) | **Interactive films.** Its tension and stability formulas drive the acts, the light, the fog, the score and the ending. |
| [GenerativeGaming](https://github.com/bcroner/GenerativeGaming) | **Games.** The same stories, played on a flat screen with a keyboard or controller. |

## Run it

You need Python 3.10 or newer, ffmpeg and a C++ compiler. There are no Python or npm packages to install.

```sh
# Mac
xcode-select --install
brew install ffmpeg

python3 -m briansflix
```

Open <http://localhost:8400>. The first run makes one title of each kind. Titles are kept in `~/.briansflix`.

On Linux, install `ffmpeg g++ espeak-ng`. Voices come from `say` on a Mac and `espeak-ng` on Linux; with neither, films have captions only.

## Connect AI models

Out of the box, stories come from a built-in writer (five worlds, two cases each, shuffled) and pictures from the built-in renderer. Neither is an AI model. Connect your own to replace either one.

**A language model writes the stories.** Any OpenAI-compatible endpoint works, including [Ollama](https://ollama.com) on the same machine:

```sh
export BRIANSFLIX_LLM_URL=http://localhost:11434/v1
export BRIANSFLIX_LLM_MODEL=llama3.1
export BRIANSFLIX_LLM_KEY=...        # only if the endpoint needs one
```

The home screen then lets you type an idea. A reply that does not fit the story format is sent back with the reason, up to three times.

**A video model shoots the pictures.** Give a command that takes a scene description and writes an MP4:

```sh
export BRIANSFLIX_CLIP_CMD="python3 my_video_model.py"   # is run as: ... scene.json out.mp4
```

`scene.json` has the place, hour, tone, cast, lines with timings, length and frame size. BriansFlix trims or loops the result to length and adds voices, score and captions.

## How a title is made

1. **Writing** (`writer.py`). A story bible becomes a graph of scenes: an incident, three suspects, clues, a hard choice, three endings.
2. **Continuity** (`continuity.py`). Facts are propositional variables; "exactly one of them did it" is a set of clauses. A DPLL solver walks every path. A story with a contradiction or a dead end is rejected, and you can never accuse someone that your evidence has cleared.
3. **Shooting** (`studio.py`, `render/render.cpp`). Each scene is drawn, scored, voiced and captioned. Tension darkens the light, thickens the fog and closes the score's filter.
4. **Release.** Films become an MP4 plus HLS at two sizes with captions. Interactive films are shot scene by scene, playable once the opening is ready.
5. **Games** (`arcade.py`, `web/game.js`). A level is built from the story's places and searched to confirm that every clue and the exit can be reached.

What you finish, like and dislike shifts the order of the shelves and what "Surprise me" makes.

## Other screens

`python3 -m briansflix --host 0.0.0.0` lets other devices on your network watch. There is no login, so only do that on a network you trust. Each film's HLS stream is at `/media/<title id>/hls/master.m3u8`, for TV apps and players.

## Other commands

```sh
python3 -m briansflix --write coast > story.json   # write a story without shooting it
python3 -m briansflix --check story.json           # look for plot holes
python3 -m unittest discover tests                 # about a minute; Node is used for the game bot
```

## Not there yet

- Films run about two minutes and are always mysteries.
- Sound is stereo. GenerativeCinema's 9.1 audio and Android player are not connected.
- No accounts, payments, downloads or copy protection.

## License

GNU Affero General Public License v3. See [LICENSE](LICENSE). If you run a changed version for other people, you must offer them its source.
