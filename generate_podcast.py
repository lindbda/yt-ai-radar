"""Generate weekly two-host Saturday audio recap, dated MP3 archive, and Spotify/Apple podcast.xml."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import email.utils
import json
import os
import pathlib
import shutil
import subprocess
import urllib.parse
import urllib.request
import wave
import xml.etree.ElementTree as ET
from typing import Any

import daily_update
import fetch_videos

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AUDIO_DIR = BASE_DIR / "audio"

TTS_MODELS = [
    "gemini-2.5-flash-preview-tts",
    "gemini-3.8-flash-tts",
]

PHONETIC_NAMES = {
    "@BenAI92": "Ben A. I.",
    "@nicksaraev": "Nick Saray-ev",
    "@RoboNuggets": "Robo-Nuggets",
    "@JeffSu": "Jeff Soo",
    "@nateherk": "Nate Herk",
    "@jamesnocode": "James No-Code",
    "@dylandavisAI": "Dylan Davis",
    "@wearenocode": "We Are No-Code",
    "@princeeliot": "Prince Eliot",
    "@PaulJLipsky": "Paul Lipsky",
    "@EricCurts": "Eric Curts",
    "@aiexplained-official": "A. I. Explained",
    "@googleantigravity": "Google Antigravity",
    "@simpletivity": "Simpletivity",
    "@KevinStratvert": "Kevin Stratvert",
    "@TeachersTech": "Teachers Tech",
    "@SkillLeapAI": "Skill Leap A. I.",
}


def load_site_config() -> dict[str, Any]:
    cfg_path = BASE_DIR / "site_config.json"
    if cfg_path.exists():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {
        "brand_name": "First Pour AI",
        "site_url": "https://lindbda.github.io/yt-ai-radar/",
        "podcast_title": "First Pour AI — Saturday Morning Recap",
        "podcast_description": "A cozy 4-minute weekend catch-up on practical AI tutorials, without tech jargon or hype.",
        "podcast_author": "First Pour AI (Maya & Sam)",
        "podcast_hosts": ["Maya", "Sam"],
    }


def pick_weekly_top_videos(days: int = 7, limit: int = 7) -> list[dict[str, Any]]:
    data = json.loads((DATA_DIR / "videos.json").read_text(encoding="utf-8"))
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    recent: list[dict[str, Any]] = []
    for v in data["videos"]:
        ts = v.get("published_at") or v.get("upload_date")
        try:
            pub = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=dt.timezone.utc)
        except Exception:
            continue
        if pub >= cutoff and v["score"] >= 8 and "sponsored-tool" not in v.get("tags", []):
            recent.append(v)

    recent.sort(key=lambda x: (x["score"], x.get("published_at", "")), reverse=True)
    chosen: list[dict[str, Any]] = []
    per_creator: dict[str, int] = {}
    for v in recent:
        h = v["channel_handle"]
        if per_creator.get(h, 0) >= 2:
            continue
        chosen.append(v)
        per_creator[h] = per_creator.get(h, 0) + 1
        if len(chosen) >= limit:
            break
    return chosen


def generate_two_host_script(
    videos: list[dict[str, Any]], api_key: str, brand_name: str, opening: bool
) -> dict[str, Any]:
    bullets = []
    for v in videos:
        spoken_name = PHONETIC_NAMES.get(v["channel_handle"], v["channel_handle"].lstrip("@"))
        bullets.append(
            f"- Creator: {spoken_name} | Video: {v['title']}\n"
            f"  Summary: {v['practical_summary']}\n"
            f"  Takeaways: {' | '.join(v.get('practical_takeaways', [])[:2])}"
        )

    opener_note = (
        f"This is the VERY FIRST premiere episode of '{brand_name}', so spend the first ~25 seconds warmly welcoming listeners over Saturday coffee, "
        f"explaining why '{brand_name}' exists (watching new AI YouTube tutorials so regular people don't waste time on hype), "
        "and inviting them to click any guide or chapter on the page to watch the demos themselves."
        if opening
        else f"Open warmly for '{brand_name}' over Saturday morning coffee and connect this week's themes right away."
    )

    prompt = f"""Write a natural, engaging two-host podcast episode script (~550–680 words total, roughly 3.5–4.5 minutes spoken) between Maya (warm, sharp, curious host) and Sam (grounded, slightly skeptical everyday-person co-host who loves practical shortcuts).

{opener_note}

Rules:
- Mention the show name "{brand_name}" naturally once at the start and once at sign-off.
- Alternate strictly as `Maya: ...` and `Sam: ...` lines with short conversational turns (1–3 sentences per turn), natural reactions, and zero robotic bullet-reading.
- Write each creator's name ONCE cleanly just as listed after `Creator:` above — NEVER add `@handles`, parentheses, or repeated pronunciation notes inside the dialogue!
- Explain every AI concept in plain everyday English (no unexplained acronyms like MCP or CLI).
- End with one quick "try this over the weekend" takeaway.

This week's Top Picks to weave naturally into the conversation:
{chr(10).join(bullets)}

Return valid JSON matching the schema with:
- episode_title: warm, concise episode headline (no cringey hype)
- episode_summary: 1 plain-English sentence summarizing what this episode covers
- script_lines: array of strings, each starting with "Maya: " or "Sam: "
"""

    schema = {
        "type": "OBJECT",
        "properties": {
            "episode_title": {"type": "STRING"},
            "episode_summary": {"type": "STRING"},
            "script_lines": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["episode_title", "episode_summary", "script_lines"],
    }

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.65,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }

    for model in daily_update.resolve_gemini_model_chain(api_key):
        try:
            res = daily_update._call_gemini(payload, api_key, model, timeout=90)
            # Strip accidental parenthetical name echoes like "Simpletivity (Simpletivity)"
            import re
            clean_lines = []
            for ln in res.get("script_lines", []):
                ln = re.sub(r"\b([A-Z][\w .'-]{1,40})\s*\(\s*\1\s*\)", r"\1", ln)
                ln = re.sub(r"\s*\(@[A-Za-z0-9_-]+\)", "", ln)
                clean_lines.append(ln.strip())
            res["script_lines"] = [x for x in clean_lines if x]
            return res
        except Exception as exc:
            print(f"Scriptwriter fallback from {model}: {exc}")
    raise RuntimeError("All Flash models failed while writing podcast script")


def synthesize_two_host_audio(script_lines: list[str], api_key: str) -> bytes:
    tts_text = (
        "TTS the following lively, warm Saturday morning two-host podcast conversation:\n\n"
        + "\n".join(script_lines)
    )
    payload = {
        "contents": [{"parts": [{"text": tts_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "multiSpeakerVoiceConfig": {
                    "speakerVoiceConfigs": [
                        {"speaker": "Maya", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Aoede"}}},
                        {"speaker": "Sam", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Puck"}}},
                    ]
                }
            },
        },
    }
    last_err = None
    for model in TTS_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?{urllib.parse.urlencode({'key': api_key})}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            inline = next(p["inlineData"] for p in parts if "inlineData" in p)
            return base64.b64decode(inline["data"])
        except Exception as exc:
            last_err = exc
            print(f"TTS fallback from {model}: {exc}")
    raise RuntimeError(f"All TTS models failed: {last_err}")


def write_podcast_rss(history: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
    """Write Spotify / Apple Podcasts compliant RSS 2.0 + iTunes podcast.xml."""
    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")
    ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
    ATOM = "{http://www.w3.org/2005/Atom}"

    site_url = cfg["site_url"].rstrip("/") + "/"
    rss_url = site_url + "podcast.xml"
    cover_url = site_url + "assets/podcast-cover.jpg"

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = cfg["podcast_title"]
    ET.SubElement(channel, "link").text = site_url
    ET.SubElement(channel, "description").text = cfg["podcast_description"]
    ET.SubElement(channel, "language").text = "en-us"
    ET.SubElement(channel, f"{ATOM}link", {"href": rss_url, "rel": "self", "type": "application/rss+xml"})
    ET.SubElement(channel, f"{ITUNES}author").text = cfg["podcast_author"]
    ET.SubElement(channel, f"{ITUNES}summary").text = cfg["podcast_description"]
    ET.SubElement(channel, f"{ITUNES}explicit").text = "false"
    ET.SubElement(channel, f"{ITUNES}type").text = "episodic"
    if cfg.get("podcast_owner_email"):
        owner = ET.SubElement(channel, f"{ITUNES}owner")
        ET.SubElement(owner, f"{ITUNES}name").text = cfg.get("podcast_owner_name", cfg["brand_name"])
        ET.SubElement(owner, f"{ITUNES}email").text = cfg["podcast_owner_email"]
    ET.SubElement(channel, f"{ITUNES}image", {"href": cover_url})
    cat = ET.SubElement(channel, f"{ITUNES}category", {"text": "Technology"})
    ET.SubElement(cat, f"{ITUNES}category", {"text": "Tech News"})

    for ep in history:
        item = ET.SubElement(channel, "item")
        ep_url = site_url + ep["audio_path"].lstrip("/")
        ET.SubElement(item, "title").text = ep["episode_title"]
        ET.SubElement(item, "description").text = ep["episode_summary"]
        ET.SubElement(item, f"{ITUNES}summary").text = ep["episode_summary"]
        ET.SubElement(item, "link").text = site_url
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = ep["guid"]
        try:
            pub_dt = dt.datetime.fromisoformat(ep["published_at"].replace("Z", "+00:00"))
        except Exception:
            pub_dt = dt.datetime.now(dt.timezone.utc)
        ET.SubElement(item, "pubDate").text = email.utils.format_datetime(pub_dt)
        mime = "audio/mpeg" if ep["audio_path"].endswith(".mp3") else "audio/wav"
        ET.SubElement(
            item,
            "enclosure",
            {"url": ep_url, "length": str(ep.get("audio_bytes", 0)), "type": mime},
        )
        ET.SubElement(item, f"{ITUNES}duration").text = str(ep.get("duration_seconds", 0))
        ET.SubElement(item, f"{ITUNES}explicit").text = "false"

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(BASE_DIR / "podcast.xml", encoding="utf-8", xml_declaration=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--opening", action="store_true", help="Include premiere intro welcome")
    args = parser.parse_args()

    fetch_videos.load_env(BASE_DIR / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is missing.")

    cfg = load_site_config()
    videos = pick_weekly_top_videos(days=args.days, limit=7)
    if not videos:
        print("No high-signal videos found in window; skipping podcast build.")
        return

    print(f"Drafting 2-host podcast script for {cfg['brand_name']} from {len(videos)} Top Picks...")
    ep = generate_two_host_script(videos, api_key, brand_name=cfg["brand_name"], opening=args.opening)
    print(f"Episode title: {ep['episode_title']} ({len(ep['script_lines'])} turns)")

    pcm_bytes = synthesize_two_host_audio(ep["script_lines"], api_key)
    duration_sec = round(len(pcm_bytes) / (24000 * 2))

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    # Remove old un-dated weekly-recap.mp3 if present so audio/ stays tidy
    (AUDIO_DIR / "weekly-recap.mp3").unlink(missing_ok=True)

    date_slug = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    wav_path = AUDIO_DIR / f"{date_slug}.wav"
    mp3_path = AUDIO_DIR / f"{date_slug}.mp3"

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm_bytes)

    final_path = wav_path
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        res = subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-b:a", "96k", str(mp3_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and mp3_path.exists():
            wav_path.unlink(missing_ok=True)
            final_path = mp3_path

    audio_rel = f"audio/{final_path.name}"
    audio_bytes = final_path.stat().st_size

    meta = {
        "guid": f"{cfg['brand_name'].lower().replace(' ', '-')}-{date_slug}",
        "episode_title": ep["episode_title"],
        "episode_summary": ep["episode_summary"],
        "published_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "date_label": date_slug,
        "duration_seconds": duration_sec,
        "audio_path": audio_rel,
        "audio_bytes": audio_bytes,
        "hosts": cfg.get("podcast_hosts", ["Maya", "Sam"]),
        "featured_video_ids": [v["video_id"] for v in videos],
        "script_lines": ep["script_lines"],
    }

    hist_path = DATA_DIR / "podcast_history.json"
    history: list[dict[str, Any]] = []
    if hist_path.exists():
        history = json.loads(hist_path.read_text(encoding="utf-8"))
    history = [meta] + [h for h in history if h.get("date_label") != date_slug]
    # Keep latest 8 episodes and clean older files
    kept, removed = history[:8], history[8:]
    for old in removed:
        old_file = BASE_DIR / old.get("audio_path", "")
        if old_file.exists():
            old_file.unlink(missing_ok=True)

    hist_path.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (DATA_DIR / "podcast.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_podcast_rss(kept, cfg)
    print(f"Saved podcast episode -> {audio_rel} ({duration_sec}s, {audio_bytes} bytes) + podcast.xml")


if __name__ == "__main__":
    main()
