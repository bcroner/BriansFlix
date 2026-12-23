"""Stands in for a video model: reads scene.json, writes a two-second MP4."""
import json
import subprocess
import sys

scene = json.load(open(sys.argv[1], encoding="utf-8"))
assert scene["seconds"] > 0 and scene["lines"] and scene["place"]
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x480:d=2:r=30",
                "-pix_fmt", "yuv420p", sys.argv[2]], check=True)
