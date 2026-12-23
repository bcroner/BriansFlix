import argparse
import json
import sys

from . import continuity, server, writer


def main() -> None:
    ap = argparse.ArgumentParser(prog="briansflix", description="A streaming service that makes what it streams.")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets other devices at home watch (there is no login)")
    ap.add_argument("--port", type=int, default=8400)
    ap.add_argument("--empty", action="store_true", help="do not make three opening titles on first run")
    ap.add_argument("--check", metavar="STORY.json", help="check a title or story file for plot holes, then exit")
    ap.add_argument("--write", metavar="WORLD", help="write one title as JSON to stdout, then exit")
    a = ap.parse_args()
    try:
        if a.check:
            with open(a.check, encoding="utf-8") as f:
                data = json.load(f)
            print(json.dumps(continuity.check(data.get("story", data))))
        elif a.write:
            print(json.dumps(writer.write("film", a.write, "hopeful", "slow"), indent=1))
        else:
            server.serve(a.host, a.port, premiere=not a.empty)
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(f"briansflix: {e}")


if __name__ == "__main__":
    main()
