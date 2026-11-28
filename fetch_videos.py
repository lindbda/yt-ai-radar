"""Fetch recent YouTube videos (last N days) via YouTube Data API v3 and optional transcripts."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

YT_API_BASE = "https://www.googleapis.com/youtube/v3"


def load_env(env_path: pathlib.Path) -> None:
    """Load simple KEY=VALUE pairs from a local .env file if not already in os.environ."""
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def yt_api_get(endpoint: str, params: dict[str, Any], api_key: str) -> dict[str, Any]:
    """Call a YouTube Data API v3 endpoint and return parsed JSON."""
    query = dict(params)
    query["key"] = api_key
    url = f"{YT_API_BASE}/{endpoint}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_iso8601_duration(dur: str) -> int:
    """Convert ISO-8601 duration like PT1H2M34S to total seconds."""
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_chapters_from_description(description: str) -> list[dict[str, Any]]:
    """Extract timestamped chapters (e.g., 0:00 Intro or 12:34 Demo) from description."""
    chapters: list[dict[str, Any]] = []
    pattern = re.compile(r"^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+[-–—|]?\s*(.+?)\s*$")
    for line in (description or "").splitlines():
        m = pattern.match(line)
        if not m:
            continue
        h = int(m.group(1) or 0)
        mins = int(m.group(2))
        secs = int(m.group(3))
        if mins >= 60 or secs >= 60:
            continue
        total_sec = h * 3600 + mins * 60 + secs
        title = m.group(4).strip()
        if title:
            chapters.append({"start_time": total_sec, "title": title})
    return chapters


def fetch_channel_uploads(
    channel_cfg: dict[str, str],
    api_key: str,
    cutoff_iso: str,
    min_duration_sec: int,
) -> dict[str, Any]:
    """Fetch channel metadata and all videos published since cutoff_iso via YouTube Data API v3."""
    handle = channel_cfg["handle"]
    slug = channel_cfg["slug"]

    ch_resp = yt_api_get(
        "channels",
        {"part": "snippet,contentDetails,statistics", "forHandle": handle.lstrip("@")},
        api_key,
    )
    items = ch_resp.get("items") or []
    if not items:
        raise RuntimeError(f"Channel not found for handle {handle}")

    ch_item = items[0]
    snippet = ch_item.get("snippet", {})
    uploads_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]
    channel_meta = {
        "handle": handle,
        "slug": slug,
        "channel_id": ch_item["id"],
        "channel_name": snippet.get("title") or handle,
        "channel_url": f"https://www.youtube.com/{handle}",
        "subscriber_count": int(ch_item.get("statistics", {}).get("subscriberCount") or 0),
    }

    candidate_ids: list[str] = []
    page_token: str | None = None
    done = False

    while not done:
        pl_params: dict[str, Any] = {
            "part": "snippet,contentDetails",
            "playlistId": uploads_id,
            "maxResults": 50,
        }
        if page_token:
            pl_params["pageToken"] = page_token
        pl_resp = yt_api_get("playlistItems", pl_params, api_key)
        pl_items = pl_resp.get("items") or []
        if not pl_items:
            break

        for item in pl_items:
            pub = item.get("contentDetails", {}).get("videoPublishedAt") or item.get("snippet", {}).get("publishedAt") or ""
            vid = item.get("contentDetails", {}).get("videoId")
            if not vid:
                continue
            if pub and pub < cutoff_iso:
                done = True
                break
            candidate_ids.append(vid)

        page_token = pl_resp.get("nextPageToken")
        if not page_token:
            break

    videos: list[dict[str, Any]] = []
    skipped_shorts = 0

    for i in range(0, len(candidate_ids), 50):
        batch = candidate_ids[i : i + 50]
        v_resp = yt_api_get(
            "videos",
            {"part": "snippet,contentDetails,statistics,liveStreamingDetails", "id": ",".join(batch)},
            api_key,
        )
        for v_item in v_resp.get("items") or []:
            v_snip = v_item.get("snippet", {})
            v_stats = v_item.get("statistics", {})
            v_content = v_item.get("contentDetails", {})

            if v_snip.get("liveBroadcastContent") in {"live", "upcoming"}:
                continue

            duration = parse_iso8601_duration(v_content.get("duration", ""))
            if duration <= min_duration_sec:
                skipped_shorts += 1
                continue

            pub_at = v_snip.get("publishedAt") or ""
            upload_date = pub_at[:10]
            thumbs = v_snip.get("thumbnails") or {}
            thumb_url = (
                thumbs.get("maxres", {}).get("url")
                or thumbs.get("high", {}).get("url")
                or thumbs.get("medium", {}).get("url")
                or ""
            )
            desc = v_snip.get("description") or ""
            vid = v_item["id"]

            videos.append(
                {
                    "video_id": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "channel_handle": handle,
                    "channel_slug": slug,
                    "channel_name": channel_meta["channel_name"],
                    "channel_id": channel_meta["channel_id"],
                    "title": v_snip.get("title") or "",
                    "published_at": pub_at,
                    "upload_date": upload_date,
                    "duration_seconds": duration,
                    "view_count": int(v_stats.get("viewCount") or 0),
                    "like_count": int(v_stats.get("likeCount") or 0),
                    "description": desc,
                    "chapters": parse_chapters_from_description(desc),
                    "tags_youtube": v_snip.get("tags") or [],
                    "thumbnail": thumb_url,
                    "transcript_status": "pending",
                    "transcript_snippets": [],
                }
            )

    videos.sort(key=lambda v: v["published_at"], reverse=True)
    print(
        f"[{handle}] {len(videos)} videos in window (skipped {skipped_shorts} <= {min_duration_sec}s)",
        flush=True,
    )
    return {
        "channel": channel_meta,
        "skipped_shorts": skipped_shorts,
        "videos": videos,
    }


def fetch_transcript(video_id: str) -> tuple[list[dict[str, Any]], str]:
    """Fetch English transcript snippets once; return ('blocked', ...) immediately if IP/bot blocked."""
    from youtube_transcript_api import YouTubeTranscriptApi

    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        chosen = None
        try:
            chosen = transcript_list.find_manually_created_transcript(["en", "en-US", "en-GB"])
        except Exception:
            try:
                chosen = transcript_list.find_generated_transcript(["en", "en-US", "en-GB"])
            except Exception:
                for tr in transcript_list:
                    chosen = tr
                    break
        if chosen is None:
            return [], "no_transcript"
        fetched = chosen.fetch()
        snippets = []
        for item in fetched:
            start = item.get("start", 0.0) if isinstance(item, dict) else getattr(item, "start", 0.0)
            duration = item.get("duration", 0.0) if isinstance(item, dict) else getattr(item, "duration", 0.0)
            text = item.get("text", "") if isinstance(item, dict) else getattr(item, "text", "")
            text = str(text).strip()
            if text:
                snippets.append(
                    {
                        "start": round(float(start), 1),
                        "duration": round(float(duration), 1),
                        "text": text,
                    }
                )
        return snippets, "ok"
    except Exception as exc:
        name = type(exc).__name__
        if "IpBlocked" in name or "RequestBlocked" in name:
            return [], f"blocked:{name}"
        return [], f"error:{name}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--min-duration", type=int, default=90)
    parser.add_argument("--skip-transcripts", action="store_true")
    parser.add_argument(
        "--base-dir",
        default=str(pathlib.Path(__file__).resolve().parent),
    )
    args = parser.parse_args()

    base_dir = pathlib.Path(args.base_dir)
    load_env(base_dir / ".env")
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("YOUTUBE_API_KEY missing in environment or .env")

    channels = json.loads((base_dir / "channels.json").read_text(encoding="utf-8"))
    cutoff_dt = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)
    cutoff_iso = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    results: list[dict[str, Any]] = []
    for ch in channels:
        results.append(fetch_channel_uploads(ch, api_key, cutoff_iso, args.min_duration))

    data_dir = base_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_path = data_dir / "raw_videos.json"

    # Preserve any already-fetched transcripts from a previous run
    existing_transcripts: dict[str, tuple[list[dict[str, Any]], str]] = {}
    if out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            for ch_entry in old.get("channels", []):
                for vid_entry in ch_entry.get("videos", []):
                    if vid_entry.get("transcript_status") == "ok" and vid_entry.get("transcript_snippets"):
                        existing_transcripts[vid_entry["video_id"]] = (
                            vid_entry["transcript_snippets"],
                            "ok",
                        )
        except Exception:
            pass

    blocked = False
    ok_count = 0
    blocked_count = 0
    processed_new = 0

    def save_payload() -> None:
        payload = {
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "cutoff_date": cutoff_dt.strftime("%Y-%m-%d"),
            "days": args.days,
            "channels": results,
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    for ch_entry in results:
        for v in ch_entry["videos"]:
            vid = v["video_id"]
            if vid in existing_transcripts:
                v["transcript_snippets"], v["transcript_status"] = existing_transcripts[vid]
                ok_count += 1
                continue
            if args.skip_transcripts or blocked:
                v["transcript_status"] = "skipped_blocked" if blocked else "skipped"
                if blocked:
                    blocked_count += 1
                continue

            if processed_new > 0:
                time.sleep(0.4)
            snippets, status = fetch_transcript(vid)
            processed_new += 1
            v["transcript_snippets"] = snippets
            v["transcript_status"] = status
            if status == "ok":
                ok_count += 1
                if ok_count % 10 == 0:
                    save_payload()
            elif status.startswith("blocked:"):
                blocked = True
                blocked_count += 1
                print(f"Transcript fetch blocked at {vid} ({status}); stopping further transcript requests.", flush=True)

    save_payload()

    total_videos = sum(len(r["videos"]) for r in results)
    print(
        f"\nSaved {total_videos} videos across {len(results)} channels -> {out_path}\n"
        f"Transcripts ok={ok_count}, blocked/skipped={blocked_count}"
    )


if __name__ == "__main__":
    main()
