"""Weekly $0 cross-channel discovery: find 1-3 vetted Top Picks outside tracked creators."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import sys
import time
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

import daily_update
import fetch_videos

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

DISCOVERY_QUERIES = [
    "ChatGPT practical workflow tutorial",
    "Google Gemini NotebookLM guide",
    "AI productivity automate everyday work",
    "Claude tutorial beginners step by step",
]


def count_links(text: str) -> int:
    return len(re.findall(r"https?://", text or ""))


def main() -> None:
    fetch_videos.load_env(BASE_DIR / ".env")
    yt_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not yt_key or not gemini_key:
        raise SystemExit("YOUTUBE_API_KEY and GEMINI_API_KEY are required.")

    raw = json.loads((DATA_DIR / "raw_videos.json").read_text(encoding="utf-8"))
    tracked_channel_ids = {ch["channel"]["channel_id"] for ch in raw.get("channels", [])}
    tracked_video_ids = {v["video_id"] for ch in raw.get("channels", []) for v in ch.get("videos", [])}

    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cand_ids: list[str] = []
    seen_cands: set[str] = set()

    for q in DISCOVERY_QUERIES:
        resp = fetch_videos.yt_api_get(
            "search",
            {
                "part": "snippet",
                "type": "video",
                "q": q,
                "order": "relevance",
                "publishedAfter": cutoff,
                "videoDuration": "medium",
                "relevanceLanguage": "en",
                "maxResults": 8,
            },
            yt_key,
        )
        for item in resp.get("items", []):
            vid = item.get("id", {}).get("videoId")
            cid = item.get("snippet", {}).get("channelId")
            if not vid or not cid:
                continue
            if cid in tracked_channel_ids or vid in tracked_video_ids or vid in seen_cands:
                continue
            seen_cands.add(vid)
            cand_ids.append(vid)

    if not cand_ids:
        print("No outside candidates found.")
        return

    # Fetch video details + channel stats cheaply
    v_resp = fetch_videos.yt_api_get(
        "videos",
        {"part": "snippet,contentDetails,statistics", "id": ",".join(cand_ids[:40])},
        yt_key,
    )
    video_items = v_resp.get("items", [])
    ch_ids = sorted({v["snippet"]["channelId"] for v in video_items})
    ch_subs: dict[str, int] = {}
    ch_handles: dict[str, str] = {}
    if ch_ids:
        c_resp = fetch_videos.yt_api_get(
            "channels",
            {"part": "snippet,statistics", "id": ",".join(ch_ids[:40])},
            yt_key,
        )
        for c in c_resp.get("items", []):
            cid = c["id"]
            ch_subs[cid] = int(c.get("statistics", {}).get("subscriberCount") or 0)
            custom = c.get("snippet", {}).get("customUrl") or c.get("snippet", {}).get("title", "")
            ch_handles[cid] = custom if str(custom).startswith("@") else f"@{custom}"

    filtered: list[dict[str, Any]] = []
    for item in video_items:
        snip = item.get("snippet", {})
        stats = item.get("statistics", {})
        cid = snip.get("channelId", "")
        subs = ch_subs.get(cid, 0)
        dur = fetch_videos.parse_iso8601_duration(item.get("contentDetails", {}).get("duration", ""))
        views = int(stats.get("viewCount") or 0)
        desc = snip.get("description", "")
        if subs < 5000 or dur < 240 or dur > 2700 or views < 1000 or count_links(desc) > 8:
            continue
        thumbs = snip.get("thumbnails", {})
        thumb = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
        vid = item["id"]
        pub = snip.get("publishedAt", "")
        filtered.append({
            "video_id": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "channel_id": cid,
            "channel_handle": ch_handles.get(cid, snip.get("channelTitle", "")),
            "channel_name": snip.get("channelTitle", ""),
            "subscriber_count": subs,
            "title": snip.get("title", ""),
            "published_at": pub,
            "upload_date": pub[:10],
            "duration_seconds": dur,
            "view_count": views,
            "like_count": int(stats.get("likeCount") or 0),
            "thumbnail": thumb,
            "description": desc,
            "chapters": fetch_videos.parse_chapters_from_description(desc),
            "transcript_snippets": [],
            "transcript_status": "skipped",
        })

    # Score top 5 finalists by view momentum
    filtered.sort(key=lambda x: x["view_count"] / max(1, x["subscriber_count"]), reverse=True)
    finalists = filtered[:5]
    print(f"Screened {len(cand_ids)} search hits -> {len(filtered)} passed Gate 2 -> scoring {len(finalists)} finalists...")

    models = daily_update.resolve_gemini_model_chain(gemini_key)
    model_idx = 0
    winners: list[dict[str, Any]] = []

    for idx, v in enumerate(finalists, 1):
        print(f"  [{idx}/{len(finalists)}] {v['channel_handle']} — {v['title'][:60]}", flush=True)
        entry = None
        while model_idx < len(models):
            cur_model = models[model_idx]
            try:
                entry = daily_update.analyze_video_with_gemini(v, gemini_key, cur_model)
                break
            except Exception as exc:
                err_s = str(exc)
                if any(k in err_s for k in ("HTTP 400", "HTTP 404", "HTTP 429", "HTTP 503", "timed out", "TimeoutError")) and model_idx + 1 < len(models):
                    model_idx += 1
                    print(f"    Switching from {cur_model} -> {models[model_idx]}", flush=True)
                    continue
                print(f"    Skipping {v['video_id']}: {err_s[:80]}", flush=True)
                break
        if not entry:
            continue
        r = entry["rubric"]
        score = int(r["actionability"]) + int(r["signal"]) + int(r["demo_proof"]) + int(r["shelf_life"])
        if score >= 9 and "sponsored-tool" not in entry.get("tags", []):
            winners.append({
                "video_id": v["video_id"],
                "url": v["url"],
                "channel_handle": v["channel_handle"],
                "channel_name": v["channel_name"],
                "subscriber_count": v["subscriber_count"],
                "title": v["title"],
                "upload_date": v["upload_date"],
                "published_at": v["published_at"],
                "duration_seconds": v["duration_seconds"],
                "view_count": v["view_count"],
                "thumbnail": v["thumbnail"],
                "chapters": v["chapters"],
                "source_basis": entry["source_basis"],
                "tags": entry["tags"],
                "demo_start_time": entry.get("demo_start_time"),
                "score": score,
                "practical_summary": entry["practical_summary"],
                "practical_takeaways": entry["practical_takeaways"],
            })
        time.sleep(1.5)

    winners.sort(key=lambda x: (x["score"], x["view_count"]), reverse=True)
    payload = {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "videos": winners[:3],
    }
    (DATA_DIR / "discoveries.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {len(payload['videos'])} Worth Discovering gem(s) -> data/discoveries.json")


if __name__ == "__main__":
    main()
