"""Verify candidate similar AI YouTube channels via YouTube Data API v3."""

import json
import os
import pathlib
import urllib.parse
import urllib.request

base = pathlib.Path(r"C:\Users\lindbda\.gemini\antigravity\scratch\yt-ai")
for line in (base / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

api_key = os.environ["YOUTUBE_API_KEY"]

candidates = [
    "@nicksaraev",
    "@SabrinaRamonov",
    "@JeffSu",
    "@mreflow",       # Matt Wolfe
    "@matthew_berman",
    "@TheAIAdvantage",
    "@JackRobertsAI",
    "@LiamOttley",
    "@Corbin_Brown",
    "@daveebbelaar",
    "@aiexplained-official",
    "@GregIsenberg",
    "@ColeMedin",
    "@intheworldofai",
]

for handle in candidates:
    url = (
        "https://www.googleapis.com/youtube/v3/channels?"
        + urllib.parse.urlencode({"part": "snippet,statistics", "forHandle": handle.lstrip("@"), "key": api_key})
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
        items = d.get("items") or []
        if items:
            it = items[0]
            s = it["snippet"]
            st = it["statistics"]
            print(f"OK {handle} | {s['title']} | subs={int(st.get('subscriberCount', 0)):,} | {s['description'][:120].replace(chr(10), ' ')}")
        else:
            print(f"MISS {handle}")
    except Exception as e:
        print(f"ERR {handle}: {e}")
