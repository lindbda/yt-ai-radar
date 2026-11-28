"""Daily delta runner: fetch 30-day uploads, analyze new videos via Gemini API, and rebuild outputs."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import build_outputs
import fetch_videos

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

ALLOWED_TOPICS = [
    "claude-code",
    "claude-workspace",
    "ai-agents",
    "skills-and-prompts",
    "automation",
    "mcp-and-tools",
    "app-and-web-building",
    "model-benchmarks",
    "ai-business",
    "ai-news",
    "creative-media",
    "education",
    "antigravity",
    "sponsored-tool",
]

PREFERRED_FLASH_MODELS = [
    "gemini-3-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

RUBRIC_PROMPT = """You are scoring and summarizing a newly uploaded AI YouTube video for a practical, zero-fluff daily radar dashboard.

Use this STRICT tightened 4-part rubric (total 1–10):
1. actionability (0-3):
   - 3: Complete, step-by-step reproducible workflow, prompt system, code/tool setup, or classroom activity the viewer can apply immediately.
   - 2: Useful practical guidance or partial walkthrough, but omits setup steps or implementation details.
   - 1: High-level tips, conceptual commentary, or news recap with no concrete workflow.
   - 0: Pure hype, promo, or off-topic content.
2. signal (0-3):
   - 3: Dense, objective, specific, minimal filler/hype. (IMPORTANT: If sponsored or primarily promoting the creator's paid tool, cap signal at 2 unless rigorous independent benchmarks are shown.)
   - 2: Useful overall, with moderate filler, broad commentary, or promotional framing.
   - 1: Mostly hype, surface-level recap, promo, or off-topic for AI workflows.
   - 0: Pure clickbait/ad.
3. demo_proof (0-2):
   - 2: Real working build, live screen-share test, benchmark data, or actual classroom/student artifact shown.
   - 1: Slides, brief clips, or theoretical walkthrough without full live verification.
   - 0: Talking-head / commentary only.
4. shelf_life (0-2):
   - 2: Evergreen pattern, architecture, teaching framework, or durable skill useful months later.
   - 1: Useful for a few weeks/months (e.g., current tool/model update).
   - 0: Ephemeral weekly news, drama, or time-limited promo.

Calibration targets:
- 8–10 (Must-Watch) should be reserved for genuinely high-leverage builds, tutorials, or rigorous evals (~30-40% of AI uploads).
- 5–7 (Useful Skim) covers solid news roundups, quick feature updates, conceptual talks, or sponsored demos.
- 1–4 (Skip / Light) covers fluff, short teasers, pure market commentary, or non-AI uploads.

Tags:
Choose 1 to 4 concise tags from this list (do NOT invent random tags; platform tags #claude/#chatgpt/#gemini/#antigravity/#grok are also auto-detected, though include "antigravity" or "education" when applicable):
{topics}
Include "sponsored-tool" if the video description indicates a paid sponsor or #ad.
Include "education" if relevant to teachers, students, or schools.

Return valid JSON matching the schema with:
- practical_summary: 1-2 crisp, specific sentences focusing on what the viewer actually learns or gets (no clickbait phrasing).
- practical_takeaways: 1-2 short, concrete bullet strings (with chapter timestamps like "(4:19)" when available).
- tools_mentioned: list of specific AI models/tools/platforms featured.
- tags: list of 1-4 tags from the allowed list.
- rubric: object with integer keys actionability (0-3), signal (0-3), demo_proof (0-2), shelf_life (0-2).
"""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "rubric": {
            "type": "OBJECT",
            "properties": {
                "actionability": {"type": "INTEGER"},
                "signal": {"type": "INTEGER"},
                "demo_proof": {"type": "INTEGER"},
                "shelf_life": {"type": "INTEGER"},
            },
            "required": ["actionability", "signal", "demo_proof", "shelf_life"],
        },
        "practical_summary": {"type": "STRING"},
        "practical_takeaways": {"type": "ARRAY", "items": {"type": "STRING"}},
        "tools_mentioned": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["tags", "rubric", "practical_summary", "practical_takeaways", "tools_mentioned"],
}


def resolve_gemini_model(api_key: str) -> str:
    """Return configured GEMINI_MODEL or auto-pick the best active Flash model."""
    override = os.environ.get("GEMINI_MODEL", "").strip()
    if override:
        return override.removeprefix("models/")

    url = f"https://generativelanguage.googleapis.com/v1beta/models?{urllib.parse.urlencode({'key': api_key})}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        available = {
            m["name"].removeprefix("models/")
            for m in data.get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        }
        for candidate in PREFERRED_FLASH_MODELS:
            if candidate in available:
                return candidate
        flash_models = sorted(
            [m for m in available if "flash" in m and "tts" not in m and "image" not in m and "live" not in m],
            reverse=True,
        )
        if flash_models:
            return flash_models[0]
    except Exception as exc:
        print(f"Warning: could not list Gemini models ({exc}); falling back to gemini-2.5-flash")
    return "gemini-2.5-flash"


def analyze_video_with_gemini(video: dict[str, Any], api_key: str, model: str) -> dict[str, Any]:
    """Call Gemini REST API to score and summarize a single video."""
    chapters = video.get("chapters") or []
    chap_text = "; ".join(f"{c['start_time']}s:{c['title']}" for c in chapters[:25]) or "(none)"
    snippets = video.get("transcript_snippets") or []
    has_transcript = video.get("transcript_status") == "ok" and bool(snippets)
    if has_transcript:
        source_basis = "Transcript + Chapters + Description" if chapters else "Transcript + Description"
        tr_text = " ".join(s.get("text", "") for s in snippets)[:6000]
    elif chapters:
        source_basis = "Chapters + Description"
        tr_text = ""
    else:
        source_basis = "Title + Resource Links"
        tr_text = ""

    user_prompt = (
        f"Channel: {video['channel_handle']} ({video['channel_name']})\n"
        f"Title: {video['title']}\n"
        f"Published: {video['upload_date']} | Duration: {video['duration_seconds']}s | Views: {video['view_count']}\n"
        f"Chapters: {chap_text}\n"
        f"Description:\n{(video.get('description') or '')[:2500]}\n"
    )
    if tr_text:
        user_prompt += f"\nTranscript excerpt:\n{tr_text}\n"

    payload = {
        "systemInstruction": {"parts": [{"text": RUBRIC_PROMPT.format(topics=", ".join(ALLOWED_TOPICS))}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?{urllib.parse.urlencode({'key': api_key})}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            r = parsed["rubric"]
            rubric = {
                "actionability": max(0, min(3, int(r["actionability"]))),
                "signal": max(0, min(3, int(r["signal"]))),
                "demo_proof": max(0, min(2, int(r["demo_proof"]))),
                "shelf_life": max(0, min(2, int(r["shelf_life"]))),
            }
            tags = [t for t in parsed.get("tags", []) if t in ALLOWED_TOPICS] or ["ai-news"]
            return {
                "video_id": video["video_id"],
                "source_basis": source_basis,
                "tags": tags[:4],
                "rubric": rubric,
                "practical_summary": str(parsed["practical_summary"]).strip(),
                "practical_takeaways": [str(x).strip() for x in parsed.get("practical_takeaways", [])[:3] if str(x).strip()],
                "tools_mentioned": [str(x).strip() for x in parsed.get("tools_mentioned", [])[:8] if str(x).strip()],
            }
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            last_err = RuntimeError(f"HTTP {exc.code}: {err_body[:300]}")
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            raise last_err
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(2)
                continue
            raise last_err
    raise RuntimeError(f"Gemini analysis failed: {last_err}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--min-duration", type=int, default=90)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-transcripts", action="store_true")
    args = parser.parse_args()

    fetch_videos.load_env(BASE_DIR / ".env")
    yt_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not yt_key:
        raise SystemExit("YOUTUBE_API_KEY is missing.")

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not args.dry_run and not gemini_key:
        raise SystemExit("GEMINI_API_KEY is missing.")

    channels = json.loads((BASE_DIR / "channels.json").read_text(encoding="utf-8"))
    cutoff_dt = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)
    cutoff_iso = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = DATA_DIR / "raw_videos.json"

    # Load existing analyzed records by video_id per channel
    analyzed_by_slug: dict[str, dict[str, dict[str, Any]]] = {}
    for ch in channels:
        slug = ch["slug"]
        a_path = DATA_DIR / f"analyzed_{slug}.json"
        if a_path.exists():
            a_obj = json.loads(a_path.read_text(encoding="utf-8"))
            analyzed_by_slug[slug] = {v["video_id"]: v for v in a_obj.get("videos", [])}
        else:
            analyzed_by_slug[slug] = {}

    results: list[dict[str, Any]] = []
    for ch in channels:
        results.append(fetch_videos.fetch_channel_uploads(ch, yt_key, cutoff_iso, args.min_duration))

    # Optionally fetch transcripts only for new videos (gracefully skip if package missing or IP blocked)
    blocked = args.skip_transcripts
    new_videos: list[tuple[str, dict[str, Any]]] = []
    for ch_entry in results:
        slug = ch_entry["channel"]["slug"]
        known = analyzed_by_slug[slug]
        for v in ch_entry["videos"]:
            if v["video_id"] not in known:
                if not blocked:
                    try:
                        snippets, status = fetch_videos.fetch_transcript(v["video_id"])
                        v["transcript_snippets"] = snippets
                        v["transcript_status"] = status
                        if status.startswith("blocked:"):
                            blocked = True
                    except Exception:
                        blocked = True
                new_videos.append((slug, v))

    raw_payload = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "cutoff_date": cutoff_dt.strftime("%Y-%m-%d"),
        "days": args.days,
        "channels": results,
    }
    raw_path.write_text(json.dumps(raw_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Found {len(new_videos)} new unanalyzed video(s) across {len(channels)} channels.")
    if args.dry_run:
        for slug, v in new_videos:
            print(f"  [DRY-RUN] {slug} | {v['video_id']} | {v['upload_date']} | {v['title']}")
        return

    if new_videos:
        model = resolve_gemini_model(gemini_key)
        print(f"Analyzing {len(new_videos)} new video(s) using Gemini model: {model}")
        for idx, (slug, v) in enumerate(new_videos, 1):
            print(f"  [{idx}/{len(new_videos)}] {v['channel_handle']} — {v['title'][:70]}", flush=True)
            entry = analyze_video_with_gemini(v, gemini_key, model)
            analyzed_by_slug[slug][v["video_id"]] = entry
            if idx < len(new_videos):
                time.sleep(0.5)

    # Write cleaned analyzed_<slug>.json aligned to current 30-day window
    for ch_entry in results:
        slug = ch_entry["channel"]["slug"]
        active_ids = [v["video_id"] for v in ch_entry["videos"]]
        kept = [analyzed_by_slug[slug][vid] for vid in active_ids if vid in analyzed_by_slug[slug]]
        a_path = DATA_DIR / f"analyzed_{slug}.json"
        a_path.write_text(
            json.dumps({"channel_slug": slug, "videos": kept}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    build_outputs.main()


if __name__ == "__main__":
    main()
