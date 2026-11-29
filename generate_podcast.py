"""Generate the weekly two-host Saturday audio recap via Free-tier Gemini + TTS."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import pathlib
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import wave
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
        if pub >= cutoff and v["score"] >= 8:
            recent.append(v)

    recent.sort(key=lambda x: (x["score"], x.get("published_at", "")), reverse=True)
    # Keep variety across creators (max 2 per creator)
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


def generate_two_host_script(videos: list[dict[str, Any]], api_key: str, opening: bool) -> dict[str, Any]:
    bullets = []
    for v in videos:
        spoken_name = PHONETIC_NAMES.get(v["channel_handle"], v["channel_handle"].lstrip("@"))
        bullets.append(
            f"- Creator (pronounce as '{spoken_name}'): {v['title']}\n"
            f"  Summary: {v['practical_summary']}\n"
            f"  Takeaways: {' | '.join(v.get('practical_takeaways', [])[:2])}"
        )

    opener_note = (
        "This is the VERY FIRST premiere Saturday episode, so spend the first ~25 seconds warmly welcoming listeners, "
        "explaining why this site & weekend briefing exist (watching new AI YouTube tutorials so regular people don't waste time on hype), "
        "and inviting them to click any card or chapter below to watch the demos themselves."
        if opening
        else "Open warmly for a Saturday morning coffee catch-up and connect this week's themes right away."
    )

    prompt = f"""Write a natural, engaging two-host podcast episode script (~550–680 words total, roughly 3.5–4.5 minutes spoken) between Maya (warm, sharp, curious host) and Sam (grounded, slightly skeptical everyday-person co-host who loves practical shortcuts).

{opener_note}

Rules:
- Alternate strictly as `Maya: ...` and `Sam: ...` lines with short conversational turns (1–3 sentences per turn), natural back-and-forth reactions, and zero robotic bullet-reading.
- Spell any tricky creator names phonetically exactly as provided in parentheses (e.g., "Ben A. I.", "Nick Saray-ev", "Jeff Soo") so text-to-speech pronounces them cleanly.
- Explain every AI concept in plain everyday English (no unexplained acronyms like MCP or CLI).
- Group connected ideas naturally, cover the standout guides below, and end with one quick "try this over the weekend" takeaway.

This week's Top Picks to weave naturally into the conversation:
{chr(10).join(bullets)}

Return valid JSON matching the schema with:
- episode_title: concise warm episode headline (e.g. "Saturday Cut: Simple AI Habits That Actually Save Time")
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
            return daily_update._call_gemini(payload, api_key, model, timeout=90)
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--opening", action="store_true", help="Include premiere intro welcome")
    args = parser.parse_args()

    fetch_videos.load_env(BASE_DIR / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is missing.")

    videos = pick_weekly_top_videos(days=args.days, limit=7)
    if not videos:
        print("No high-signal videos found in window; skipping podcast build.")
        return

    print(f"Drafting 2-host Saturday podcast script from {len(videos)} Top Picks...")
    ep = generate_two_host_script(videos, api_key, opening=args.opening)
    print(f"Episode title: {ep['episode_title']} ({len(ep['script_lines'])} turns)")

    pcm_bytes = synthesize_two_host_audio(ep["script_lines"], api_key)
    duration_sec = round(len(pcm_bytes) / (24000 * 2))

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    wav_path = AUDIO_DIR / "weekly-recap.wav"
    mp3_path = AUDIO_DIR / "weekly-recap.mp3"

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm_bytes)

    audio_rel = "audio/weekly-recap.wav"
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        res = subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-b:a", "96k", str(mp3_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and mp3_path.exists():
            wav_path.unlink(missing_ok=True)
            audio_rel = "audio/weekly-recap.mp3"

    meta = {
        "episode_title": ep["episode_title"],
        "episode_summary": ep["episode_summary"],
        "published_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "duration_seconds": duration_sec,
        "audio_path": audio_rel,
        "hosts": ["Maya", "Sam"],
        "featured_video_ids": [v["video_id"] for v in videos],
        "script_lines": ep["script_lines"],
    }
    (DATA_DIR / "podcast.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved podcast episode -> {audio_rel} ({duration_sec}s)")


if __name__ == "__main__":
    main()
