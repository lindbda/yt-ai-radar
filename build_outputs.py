"""Build canonical JSON, per-channel Markdown summaries, executive digest, and interactive HTML dashboard."""

from __future__ import annotations

import datetime as dt
import html
import json
import pathlib
import re
import shutil
from collections import Counter
from typing import Any

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CHANNELS_DIR = BASE_DIR / "Channels"
SUMMARIES_DIR = BASE_DIR / "Summaries"


def fmt_duration(sec: int) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s"


PLATFORM_RULES = [
    ("claude", re.compile(r"\b(claude|anthropic|opus|sonnet|fable)\b", re.I)),
    ("chatgpt", re.compile(r"\b(chatgpt|openai|gpt-[0-9]|astra|codex|custom gpt)\b", re.I)),
    ("gemini", re.compile(r"\b(gemini|notebooklm|lyria|project genie|google ai)\b", re.I)),
    ("antigravity", re.compile(r"\b(antigravity|google antigravity)\b", re.I)),
    ("grok", re.compile(r"\b(grok|xai)\b", re.I)),
]


def normalize_tags(raw_tags: list[str], title: str, summary: str, tools: list[str]) -> list[str]:
    """Attach clean AI platform tags (#claude, #chatgpt, #gemini, #antigravity, #grok) and normalized topic tags."""
    haystack = " ".join([title, summary, " ".join(tools), " ".join(raw_tags)])
    platforms = [name for name, pat in PLATFORM_RULES if pat.search(haystack)]
    remap = {"chatgpt-openai": "chatgpt", "google-gemini": "gemini"}
    ordered: list[str] = []
    for t in platforms + [remap.get(x, x) for x in raw_tags]:
        if t not in ordered:
            ordered.append(t)
    return ordered


GOAL_RULES = [
    ("save-time", "Save Time at Work", {"automation", "ai-agents", "claude-workspace", "mcp-and-tools"}),
    ("build-simple", "Build Without Coding", {"app-and-web-building", "claude-code", "antigravity"}),
    ("prompts", "Everyday Prompts", {"skills-and-prompts", "tutorials"}),
    ("ai-news", "AI News Explained", {"ai-news", "model-benchmarks"}),
    ("business", "Small Business & Side Hustles", {"ai-business", "creative-media"}),
    ("learning", "Learning & School", {"education"}),
]


def goals_for(tags: list[str]) -> list[str]:
    tag_set = set(tags)
    found = [slug for slug, _, triggers in GOAL_RULES if tag_set & triggers]
    return found or ["ai-news"]


def infer_demo_start(video: dict[str, Any], analysis: dict[str, Any]) -> int | None:
    dur = int(video.get("duration_seconds") or 0)
    explicit = analysis.get("demo_start_time")
    basis = analysis.get("source_basis", "")
    if isinstance(explicit, int) and ("Video" in basis or "Chapters" in basis) and 15 <= explicit < max(30, dur - 15):
        return explicit
    chapters = video.get("chapters") or []
    if len(chapters) >= 2 and ("Chapters" in basis or "Video" in basis):
        for ch in chapters:
            t = int(ch.get("start_time") or 0)
            title = str(ch.get("title") or "").lower()
            if 15 <= t < max(30, dur - 15) and not re.search(r"\b(intro|introduction|welcome|hook|overview|agenda|recap|sponsor)\b", title):
                return t
    return None


LAUNCH_PATTERNS = [
    ("claude-sonnet-opus", re.compile(r"\bclaude\s*(4(\.\d)?|5(\.\d)?|sonnet|opus)\b", re.I)),
    ("google-antigravity", re.compile(r"\bantigravity\b", re.I)),
    ("openai-gpt5-codex", re.compile(r"\b(gpt-?5|openai\s+codex|chatgpt\s+agent)\b", re.I)),
    ("gemini-3", re.compile(r"\bgemini\s*(3|2\.5|flash|pro)\b", re.I)),
    ("notebooklm", re.compile(r"\bnotebooklm\b", re.I)),
    ("grok", re.compile(r"\bgrok\s*[0-9]?\b", re.I)),
    ("claude-skills", re.compile(r"\bclaude\s+skills?\b", re.I)),
]


def assign_launch_clusters(videos: list[dict[str, Any]]) -> None:
    """Group 2+ videos covering the same major launch/topic within 48 hours."""
    by_topic: dict[str, list[dict[str, Any]]] = {}
    for v in videos:
        text = f"{v['title']} {v['practical_summary']}"
        for key, pat in LAUNCH_PATTERNS:
            if pat.search(text):
                by_topic.setdefault(key, []).append(v)
                break

    for key, group in by_topic.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda x: x.get("published_at", x["upload_date"]), reverse=True)
        bucket_idx = 0
        prev_dt: dt.datetime | None = None
        cur_bucket: list[dict[str, Any]] = []
        for item in group:
            try:
                cur_dt = dt.datetime.fromisoformat(str(item.get("published_at", item["upload_date"])).replace("Z", "+00:00"))
                if cur_dt.tzinfo is None:
                    cur_dt = cur_dt.replace(tzinfo=dt.timezone.utc)
            except Exception:
                continue
            if prev_dt is None or (prev_dt - cur_dt).total_seconds() <= 48 * 3600:
                cur_bucket.append(item)
                prev_dt = prev_dt or cur_dt
            else:
                if len(cur_bucket) >= 2:
                    cid = f"{key}-{bucket_idx}"
                    for b in cur_bucket:
                        b["cluster_id"] = cid
                bucket_idx += 1
                cur_bucket = [item]
                prev_dt = cur_dt
        if len(cur_bucket) >= 2:
            cid = f"{key}-{bucket_idx}"
            for b in cur_bucket:
                b["cluster_id"] = cid


def load_site_config() -> dict[str, Any]:
    cfg_path = BASE_DIR / "site_config.json"
    if cfg_path.exists():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {
        "brand_name": "First Pour AI",
        "brand_short": "First Pour AI",
        "tagline": "Skip the hype. Watch the AI guides worth your time.",
        "description": "Warm, plain-English reviews of new AI video tutorials plus a two-host Saturday morning podcast recap.",
        "site_url": "https://lindbda.github.io/yt-ai-radar/",
        "clarity_id": "zl47yyvamd",
        "podcast_title": "First Pour AI — Saturday Morning Recap",
        "podcast_hosts": ["Maya", "Sam"],
    }


def verdict_for(score: int) -> str:
    if score >= 8:
        return "Must-Watch"
    if score >= 5:
        return "Useful Skim"
    return "Skip / Light"


def merge_data() -> dict[str, Any]:
    raw = json.loads((DATA_DIR / "raw_videos.json").read_text(encoding="utf-8"))
    analysis_by_id: dict[str, dict[str, Any]] = {}

    for ch in raw["channels"]:
        slug = ch["channel"]["slug"]
        a_path = DATA_DIR / f"analyzed_{slug}.json"
        if not a_path.exists():
            raise FileNotFoundError(f"Missing analysis file: {a_path}")
        a_data = json.loads(a_path.read_text(encoding="utf-8"))
        for v in a_data["videos"]:
            analysis_by_id[v["video_id"]] = v

    merged_channels: list[dict[str, Any]] = []
    all_videos: list[dict[str, Any]] = []
    seen_ids: list[str] = []

    for ch in raw["channels"]:
        ch_meta = dict(ch["channel"])
        ch_videos: list[dict[str, Any]] = []
        for v in ch["videos"]:
            vid = v["video_id"]
            if vid not in analysis_by_id:
                raise KeyError(f"Video {vid} missing from analysis JSON")
            a = analysis_by_id[vid]
            rubric = a["rubric"]
            score = (
                int(rubric["actionability"])
                + int(rubric["signal"])
                + int(rubric["demo_proof"])
                + int(rubric["shelf_life"])
            )
            tags = normalize_tags(a["tags"], v["title"], a["practical_summary"], a.get("tools_mentioned", []))
            record = {
                "video_id": vid,
                "url": v["url"],
                "channel_handle": v["channel_handle"],
                "channel_slug": v["channel_slug"],
                "channel_name": v["channel_name"],
                "title": v["title"],
                "upload_date": v["upload_date"],
                "published_at": v.get("published_at", v["upload_date"]),
                "duration_seconds": v["duration_seconds"],
                "duration_label": fmt_duration(v["duration_seconds"]),
                "view_count": v["view_count"],
                "like_count": v["like_count"],
                "thumbnail": v.get("thumbnail", ""),
                "chapters": v.get("chapters", []),
                "source_basis": a["source_basis"],
                "tags": tags,
                "goals": goals_for(tags),
                "demo_start_time": infer_demo_start(v, a),
                "cluster_id": None,
                "rubric": rubric,
                "score": score,
                "verdict": verdict_for(score),
                "practical_summary": a["practical_summary"],
                "practical_takeaways": a["practical_takeaways"],
                "tools_mentioned": a.get("tools_mentioned", []),
            }
            ch_videos.append(record)
            all_videos.append(record)
            seen_ids.append(vid)

        scores = [x["score"] for x in ch_videos]
        tag_counts = Counter(t for x in ch_videos for t in x["tags"])
        ch_meta["video_count"] = len(ch_videos)
        ch_meta["skipped_shorts"] = ch.get("skipped_shorts", 0)
        ch_meta["avg_score"] = round(sum(scores) / max(1, len(scores)), 2)
        ch_meta["must_watch_count"] = sum(1 for s in scores if s >= 8)
        ch_meta["top_tags"] = [t for t, _ in tag_counts.most_common(5)]
        merged_channels.append({"channel": ch_meta, "videos": ch_videos})

    assign_launch_clusters(all_videos)
    all_videos.sort(key=lambda x: (x["score"], x["published_at"]), reverse=True)
    global_avg = sum(v["score"] for v in all_videos) / max(1, len(all_videos))
    prior_m = 5.0

    top_picks_by_slug: Counter[str] = Counter(v["channel_slug"] for v in all_videos if v["score"] >= 9)
    for ch_block in merged_channels:
        c = ch_block["channel"]
        v_cnt = c["video_count"]
        c["top_pick_count"] = top_picks_by_slug.get(c["slug"], 0)
        c["weighted_score"] = round((v_cnt * c["avg_score"] + prior_m * global_avg) / (v_cnt + prior_m), 2)

    merged_channels.sort(
        key=lambda c: (c["channel"]["weighted_score"], c["channel"]["must_watch_count"], c["channel"]["avg_score"]),
        reverse=True,
    )

    now_utc = dt.datetime.now(dt.timezone.utc)
    tag_counts = Counter(t for v in all_videos for t in v["tags"])
    goal_counts = Counter(g for v in all_videos for g in v.get("goals", []))
    window_counts = {"all": len(all_videos), "today": 0, "48h": 0, "7d": 0, "14d": 0}
    for v in all_videos:
        try:
            pub_dt = dt.datetime.fromisoformat(str(v.get("published_at") or v["upload_date"]).replace("Z", "+00:00"))
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=dt.timezone.utc)
            age_h = (now_utc - pub_dt).total_seconds() / 3600.0
            if age_h <= 24:
                window_counts["today"] += 1
            if age_h <= 48:
                window_counts["48h"] += 1
            if age_h <= 24 * 7:
                window_counts["7d"] += 1
            if age_h <= 24 * 14:
                window_counts["14d"] += 1
        except Exception:
            pass

    podcast_path = DATA_DIR / "podcast.json"
    podcast_meta = json.loads(podcast_path.read_text(encoding="utf-8")) if podcast_path.exists() else None
    hist_path = DATA_DIR / "podcast_history.json"
    podcast_history = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else ([podcast_meta] if podcast_meta else [])
    disc_path = DATA_DIR / "discoveries.json"
    discoveries = json.loads(disc_path.read_text(encoding="utf-8")).get("videos", []) if disc_path.exists() else []
    site_cfg = load_site_config()

    canonical = {
        "site": site_cfg,
        "generated_at": now_utc.isoformat(timespec="seconds"),
        "cutoff_date": raw["cutoff_date"],
        "days": raw["days"],
        "total_videos": len(all_videos),
        "stats": {
            "new_this_week": window_counts["7d"],
            "top_picks": sum(1 for v in all_videos if v["score"] >= 9),
            "creators": len(merged_channels),
        },
        "tag_counts": dict(tag_counts),
        "goal_counts": dict(goal_counts),
        "window_counts": window_counts,
        "goals_catalog": [{"slug": s, "label": l} for s, l, _ in GOAL_RULES],
        "podcast": podcast_meta,
        "podcast_history": podcast_history,
        "discoveries": discoveries,
        "channels": merged_channels,
        "videos": all_videos,
    }
    (DATA_DIR / "videos.json").write_text(
        json.dumps(canonical, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (DATA_DIR / "seen_videos.json").write_text(
        json.dumps({"seen_ids": sorted(set(seen_ids)), "updated_at": canonical["generated_at"]}, indent=2),
        encoding="utf-8",
    )
    return canonical


def write_channel_markdowns(data: dict[str, Any]) -> None:
    active_slugs = {ch_block["channel"]["slug"] for ch_block in data["channels"]}
    if CHANNELS_DIR.exists():
        for existing in CHANNELS_DIR.iterdir():
            if existing.is_dir() and existing.name not in active_slugs:
                shutil.rmtree(existing)

    for ch_block in data["channels"]:
        ch = ch_block["channel"]
        slug = ch["slug"]
        out_dir = CHANNELS_DIR / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        vids = sorted(ch_block["videos"], key=lambda x: x["upload_date"], reverse=True)

        lines = [
            f"# {ch['handle']} ({ch['channel_name']}) — 30-Day AI Practical Summary",
            "",
            f"- **Window:** {data['cutoff_date']} to {data['generated_at'][:10]} ({data['days']} days)",
            f"- **Videos Analyzed:** {ch['video_count']} *(skipped {ch['skipped_shorts']} Shorts <= 90s)*",
            f"- **Average Usefulness Score:** {ch['avg_score']} / 10 | **Must-Watch (8–10):** {ch['must_watch_count']}",
            f"- **Top Tags:** {', '.join('`#' + t + '`' for t in ch['top_tags'])}",
            "",
            "---",
            "",
        ]
        for v in vids:
            r = v["rubric"]
            tags_str = " ".join(f"`#{t}`" for t in v["tags"])
            lines.extend(
                [
                    f"## [{v['title']}]({v['url']})",
                    f"**Score:** {v['score']}/10 ({v['verdict']}) — Actionability {r['actionability']}/3 · Signal {r['signal']}/3 · Demo {r['demo_proof']}/2 · Shelf Life {r['shelf_life']}/2  ",
                    f"**Date:** {v['upload_date']} · **Duration:** {v['duration_label']} · **Views:** {v['view_count']:,} · **Basis:** {v['source_basis']}  ",
                    f"**Tags:** {tags_str}",
                    "",
                    f"**Practical Summary:** {v['practical_summary']}",
                    "",
                    "**Key Takeaways:**",
                ]
            )
            for tk in v["practical_takeaways"]:
                lines.append(f"- {tk}")
            if v["chapters"]:
                ch_links = " · ".join(
                    f"[{fmt_duration(c['start_time']).replace('m ', ':').replace('s', '')} {c['title']}]({v['url']}&t={c['start_time']}s)"
                    for c in v["chapters"][:10]
                )
                lines.extend(["", f"**Key Chapters:** {ch_links}"])
            lines.extend(["", "---", ""])

        (out_dir / f"{slug}-30-day-summary.md").write_text("\n".join(lines), encoding="utf-8")


def write_executive_digest(data: dict[str, Any]) -> None:
    SUMMARIES_DIR.mkdir(parents=True, exist_ok=True)
    vids = data["videos"]
    must_watch = [v for v in vids if v["score"] >= 8]
    tag_counts = Counter(t for v in vids for t in v["tags"])

    lines = [
        "# YT-AI 30-Day Executive Digest",
        "",
        f"- **Generated:** {data['generated_at'][:16].replace('T', ' ')}",
        f"- **Coverage:** {data['cutoff_date']} to {data['generated_at'][:10]} across {len(data['channels'])} channels",
        f"- **Total Full-Length Videos:** {data['total_videos']} | **Must-Watch (8–10):** {len(must_watch)}",
        "",
        "## Channel Comparison",
        "",
        "| Channel | Videos | Must-Watch (8–10) | Weighted | Avg Score | Primary Focus Tags |",
        "| :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for ch_block in data["channels"]:
        ch = ch_block["channel"]
        tags_str = ", ".join(f"`#{t}`" for t in ch["top_tags"][:4])
        lines.append(
            f"| [{ch['handle']}]({ch['channel_url']}) | {ch['video_count']} | {ch['must_watch_count']} | {ch['weighted_score']} | {ch['avg_score']} | {tags_str} |"
        )

    lines.extend(["", "## Top Themes (Tag Frequency)", ""])
    for tag, cnt in tag_counts.most_common():
        lines.append(f"- `#{tag}`: {cnt} videos")

    lines.extend(["", "## Top 15 Highest-Value Must-Watch Videos", ""])
    top15 = sorted(vids, key=lambda x: (x["score"], x["view_count"]), reverse=True)[:15]
    for i, v in enumerate(top15, 1):
        lines.extend(
            [
                f"### {i}. [{v['title']}]({v['url']}) — **{v['score']}/10**",
                f"**{v['channel_handle']}** · {v['upload_date']} · {v['duration_label']} · {', '.join('`#' + t + '`' for t in v['tags'])} *(Basis: {v['source_basis']})*",
                "",
                v["practical_summary"],
                "",
            ]
        )

    (SUMMARIES_DIR / "30-Day-Executive-Digest.md").write_text("\n".join(lines), encoding="utf-8")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__BRAND_NAME__ — Plain-English AI Video Guide</title>
  <meta name="description" content="__DESCRIPTION__" />
  <meta property="og:type" content="website" />
  <meta property="og:title" content="__BRAND_NAME__ — __TAGLINE__" />
  <meta property="og:description" content="__DESCRIPTION__" />
  <meta property="og:url" content="__SITE_URL__" />
  <meta property="og:image" content="__OG_IMAGE__" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="__BRAND_NAME__ — __TAGLINE__" />
  <meta name="twitter:description" content="__DESCRIPTION__" />
  <meta name="twitter:image" content="__OG_IMAGE__" />
  <link rel="alternate" type="application/rss+xml" title="__BRAND_NAME__ Saturday Podcast" href="podcast.xml" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;0,6..72,600;1,6..72,400&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <script type="text/javascript">
    (function(c,l,a,r,i,t,y){
        c[a]=c[a]||function(){(c[a].q=c[a].q||[]).push(arguments)};
        t=l.createElement(r);t.async=1;t.src="https://www.clarity.ms/tag/"+i;
        y=l.getElementsByTagName(r)[0];y.parentNode.insertBefore(t,y);
    })(window, document, "clarity", "script", "__CLARITY_ID__");
  </script>
  <style>
    :root {
      --bg: #faf8f5;
      --paper: #ffffff;
      --tint: #f3efe8;
      --tint-hover: #eae3d8;
      --ink: #1c1917;
      --ink-soft: #44403c;
      --muted: #57534e;
      --line: #e5dfd5;
      --line-strong: #d0c7b8;
      --accent: #c2410c;
      --accent-hover: #9a3412;
      --accent-ink: #ffffff;
      --accent-soft: #fff7ed;
      --accent-line: #fdba74;
      --ok-bg: #ecfdf5;
      --ok-fg: #047857;
      --ok-line: #a7f3d0;
      --low-bg: #f5f5f4;
      --low-fg: #57534e;
      --low-line: #d6d3d1;
      --sp-bg: #fef2f2;
      --sp-fg: #b91c1c;
      --sp-line: #fecaca;
      --shadow: 0 1px 3px rgba(28, 25, 23, 0.04), 0 12px 30px rgba(28, 25, 23, 0.05);
      --serif: 'Newsreader', Georgia, serif;
      --sans: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --mono: 'JetBrains Mono', ui-monospace, monospace;
    }

    body.dark {
      --bg: #111318;
      --paper: #191c24;
      --tint: #212530;
      --tint-hover: #292e3c;
      --ink: #f5f5f4;
      --ink-soft: #d6d3d1;
      --muted: #9ca3af;
      --line: #2c313e;
      --line-strong: #3e4556;
      --accent: #f59e0b;
      --accent-hover: #d97706;
      --accent-ink: #111318;
      --accent-soft: rgba(245, 158, 11, 0.14);
      --accent-line: rgba(245, 158, 11, 0.38);
      --ok-bg: rgba(16, 185, 129, 0.14);
      --ok-fg: #34d399;
      --ok-line: rgba(16, 185, 129, 0.34);
      --low-bg: rgba(148, 163, 184, 0.14);
      --low-fg: #94a3b8;
      --low-line: rgba(148, 163, 184, 0.28);
      --sp-bg: rgba(239, 68, 68, 0.14);
      --sp-fg: #f87171;
      --sp-line: rgba(239, 68, 68, 0.32);
      --shadow: 0 2px 6px rgba(0, 0, 0, 0.28), 0 16px 36px rgba(0, 0, 0, 0.35);
    }

    * { box-sizing: border-box; }
    html, body { max-width: 100%; overflow-x: hidden; scroll-behavior: smooth; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--sans);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }
    .mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
    .serif { font-family: var(--serif); }

    .container { max-width: 1200px; margin: 0 auto; padding: 0 22px 72px; }

    /* Masthead */
    .masthead {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
      padding: 20px 0 18px; border-bottom: 1px solid var(--line);
    }
    .brand-group { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
    .brand {
      font-family: var(--serif); font-size: 1.65rem; font-weight: 600;
      letter-spacing: -0.02em; color: var(--ink); text-decoration: none;
    }
    .brand-dot { color: var(--accent); }
    .update-stamp {
      font-size: 0.78rem; color: var(--muted);
      background: var(--tint); border: 1px solid var(--line);
      padding: 3px 10px; border-radius: 999px;
    }
    .nav-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }

    .btn {
      display: inline-flex; align-items: center; gap: 7px;
      background: var(--paper); color: var(--ink); border: 1px solid var(--line);
      padding: 8px 14px; border-radius: 999px; cursor: pointer;
      font-family: inherit; font-size: 0.84rem; font-weight: 600;
      text-decoration: none; transition: all .15s;
    }
    .btn:hover { border-color: var(--line-strong); background: var(--tint); }
    .btn-primary {
      background: var(--accent); color: var(--accent-ink); border-color: var(--accent);
    }
    .btn-primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); }
    .btn-subtle { background: var(--tint); }

    /* Hero Editorial Lead + Spotlight */
    .hero {
      display: grid; grid-template-columns: 1.05fr 0.95fr; gap: 36px; align-items: center;
      padding: 36px 0 30px; border-bottom: 1px solid var(--line);
    }
    @media (max-width: 900px) { .hero { grid-template-columns: 1fr; gap: 24px; padding: 26px 0; } }
    .eyebrow {
      font-size: 0.75rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
      color: var(--accent); margin-bottom: 10px;
    }
    h1 {
      font-family: var(--serif); font-size: clamp(2.1rem, 4.2vw, 3.1rem);
      font-weight: 500; line-height: 1.08; letter-spacing: -0.025em; margin: 0 0 14px;
    }
    .hero-sub {
      font-size: 1.02rem; color: var(--muted); max-width: 52ch; margin: 0 0 22px; line-height: 1.62;
    }
    .hero-ctas { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }

    /* Spotlight Card */
    .spotlight {
      background: var(--paper); border: 1px solid var(--line); border-radius: 18px;
      overflow: hidden; box-shadow: var(--shadow);
    }
    .spotlight-media {
      position: relative; display: block; width: 100%; aspect-ratio: 16 / 9;
      background: var(--tint); cursor: pointer; overflow: hidden; border: 0; padding: 0;
    }
    .spotlight-media img {
      width: 100%; height: 100%; object-fit: cover; display: block;
      transition: transform .25s ease;
    }
    .spotlight-media:hover img { transform: scale(1.02); }
    .play-chip {
      position: absolute; left: 14px; bottom: 14px;
      display: inline-flex; align-items: center; gap: 8px;
      background: rgba(28, 25, 23, 0.88); color: #ffffff;
      padding: 7px 14px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
      backdrop-filter: blur(8px);
    }
    .dur-pill {
      position: absolute; right: 12px; bottom: 14px;
      background: rgba(28, 25, 23, 0.84); color: #ffffff;
      padding: 3px 8px; border-radius: 6px; font-size: 0.72rem; font-weight: 500;
    }
    .spotlight-body { padding: 16px 18px 18px; }
    .spotlight-kicker {
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      font-size: 0.76rem; color: var(--muted); margin-bottom: 6px;
    }
    .spotlight-title {
      font-family: var(--serif); font-size: 1.24rem; font-weight: 500; line-height: 1.25;
      margin: 0 0 8px; cursor: pointer;
    }
    .spotlight-title:hover { color: var(--accent); }
    .spotlight-summary { font-size: 0.88rem; color: var(--ink-soft); margin: 0; }

    /* Dedicated Dynamic Stats Strip */
    .stats-strip {
      display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px;
      padding: 20px 0; border-bottom: 1px solid var(--line);
    }
    @media (max-width: 680px) { .stats-strip { grid-template-columns: 1fr; } }
    .stat-box {
      background: var(--paper); border: 1px solid var(--line); border-radius: 14px;
      padding: 14px 16px;
    }
    .stat-label { font-size: 0.76rem; color: var(--muted); font-weight: 600; }
    .stat-val {
      font-family: var(--serif); font-size: 1.85rem; font-weight: 500;
      line-height: 1.15; margin-top: 4px; color: var(--ink);
    }
    .stat-sub { font-size: 0.75rem; color: var(--muted); margin-top: 2px; }

    /* Creators Carousel */
    .section-block { padding: 26px 0 8px; }
    .section-head {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end;
      gap: 10px; margin-bottom: 14px;
    }
    .section-head h2 {
      font-family: var(--serif); font-size: 1.5rem; font-weight: 500; margin: 0; letter-spacing: -0.015em;
    }
    .section-hint { font-size: 0.84rem; color: var(--muted); }
    .ch-nav-btns { display: inline-flex; gap: 6px; align-items: center; }
    .ch-arrow {
      width: 32px; height: 32px; border-radius: 999px; display: grid; place-items: center;
      background: var(--paper); border: 1px solid var(--line); color: var(--ink);
      cursor: pointer; font-size: 1rem; transition: all .15s;
    }
    .ch-arrow:hover { border-color: var(--accent); color: var(--accent); }
    .channels-grid {
      display: flex; gap: 12px; overflow-x: auto; scroll-behavior: smooth;
      scroll-snap-type: x mandatory; padding: 2px 2px 6px; scrollbar-width: none;
    }
    .channels-grid::-webkit-scrollbar { display: none; }
    .ch-card {
      flex: 0 0 245px; scroll-snap-align: start; min-width: 0;
      background: var(--paper); border: 1px solid var(--line); border-radius: 14px;
      padding: 13px 15px; cursor: pointer; transition: border-color .15s, transform .15s, background .15s;
    }
    .ch-card:hover { border-color: var(--line-strong); transform: translateY(-2px); }
    .ch-card.active {
      border-color: var(--accent); background: var(--accent-soft);
    }
    .ch-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .ch-handle {
      font-weight: 700; font-size: 0.92rem; color: var(--ink);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .ch-pick-pill {
      font-size: 0.7rem; font-weight: 700; padding: 2px 8px; border-radius: 999px; flex-shrink: 0;
      background: var(--tint); color: var(--muted); border: 1px solid var(--line);
    }
    .ch-card.top-creator .ch-pick-pill {
      background: var(--accent-soft); color: var(--accent); border-color: var(--accent-line);
    }
    .ch-meta { font-size: 0.78rem; color: var(--muted); margin-top: 6px; }
    .ch-topics {
      font-size: 0.75rem; color: var(--ink-soft); margin-top: 4px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }

    /* Filter & Discovery Controls */
    .controls {
      background: var(--paper); border: 1px solid var(--line); border-radius: 18px;
      padding: 16px 18px; margin: 18px 0; box-shadow: var(--shadow);
      display: flex; flex-direction: column; gap: 12px;
    }
    .controls-top { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    .drawer-btn {
      display: inline-flex; align-items: center; gap: 6px;
      background: var(--tint); color: var(--ink); border: 1px solid var(--line);
      border-radius: 999px; padding: 8px 14px; font-family: inherit; font-size: 0.84rem;
      font-weight: 600; cursor: pointer; transition: all .15s; white-space: nowrap;
    }
    .drawer-btn:hover { border-color: var(--line-strong); background: var(--tint-hover); }
    .drawer-btn.has-active {
      background: var(--accent-soft); color: var(--accent); border-color: var(--accent-line);
    }
    .filter-drawer {
      display: none; flex-direction: column; gap: 11px;
      padding-top: 12px; border-top: 1px solid var(--line);
    }
    .filter-drawer.open { display: flex; }
    .clear-link {
      background: var(--sp-bg); color: var(--sp-fg); border: 1px solid var(--sp-line);
      padding: 3px 10px; border-radius: 999px; font-family: inherit; font-size: 0.78rem;
      font-weight: 600; cursor: pointer; transition: opacity .12s;
    }
    .clear-link:hover { opacity: 0.85; }
    .clear-link[hidden] { display: none; }
    .tier-tabs {
      display: inline-flex; flex-wrap: wrap; gap: 6px;
      background: var(--tint); padding: 4px; border-radius: 999px; border: 1px solid var(--line);
    }
    .tier-btn {
      border: 0; background: transparent; color: var(--muted);
      padding: 6px 13px; border-radius: 999px; font-family: inherit;
      font-size: 0.82rem; font-weight: 600; cursor: pointer; transition: all .15s;
    }
    .tier-btn:hover { color: var(--ink); }
    .tier-btn.active {
      background: var(--paper); color: var(--ink);
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
    }
    .tier-btn.tier-top.active { background: var(--accent); color: var(--accent-ink); }

    .search-wrap { position: relative; flex: 1; min-width: 220px; display: flex; align-items: center; }
    input[type="search"], select {
      background: var(--bg); color: var(--ink); border: 1px solid var(--line);
      border-radius: 999px; padding: 8px 14px; font-family: inherit; font-size: 0.86rem; outline: none;
    }
    .search-wrap input[type="search"] { width: 100%; padding-right: 38px; }
    input[type="search"]:focus, select:focus { border-color: var(--accent); }
    .kbd-hint {
      position: absolute; right: 12px; pointer-events: none;
      font-size: 0.72rem; padding: 1px 6px; border-radius: 5px;
      background: var(--tint); color: var(--muted); border: 1px solid var(--line);
    }

    .pill-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .bar-label {
      font-size: 0.73rem; color: var(--muted); font-weight: 700;
      text-transform: uppercase; letter-spacing: 0.06em; margin-right: 4px; min-width: 70px;
    }
    .pill {
      background: var(--tint); color: var(--ink-soft); border: 1px solid var(--line);
      padding: 4px 11px; border-radius: 999px; font-family: inherit; font-size: 0.78rem;
      font-weight: 500; cursor: pointer; transition: all .12s;
    }
    .pill:hover { border-color: var(--line-strong); background: var(--tint-hover); }
    .pill.active {
      background: var(--ink); color: var(--bg); border-color: var(--ink); font-weight: 600;
    }
    .pill.pill-sponsored.active { background: var(--sp-fg); color: #fff; border-color: var(--sp-fg); }

    .results-info {
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
      color: var(--muted); font-size: 0.84rem; margin: 14px 0;
    }

    /* Editorial Video Cards */
    .cards { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
    @media (max-width: 820px) { .cards { grid-template-columns: 1fr; } }

    .card {
      background: var(--paper); border: 1px solid var(--line); border-radius: 16px;
      overflow: hidden; display: flex; flex-direction: column; box-shadow: var(--shadow);
      transition: border-color .15s, transform .15s;
    }
    .card:hover { border-color: var(--line-strong); transform: translateY(-2px); }

    .card-top { display: flex; gap: 14px; padding: 16px 18px 12px; align-items: flex-start; }
    @media (max-width: 480px) { .card-top { flex-direction: column; } }
    .thumb-btn {
      position: relative; flex-shrink: 0; border-radius: 10px; overflow: hidden;
      border: 1px solid var(--line); background: var(--tint); padding: 0; cursor: pointer;
      width: 152px; height: 86px; display: block;
    }
    @media (max-width: 480px) { .thumb-btn { width: 100%; height: auto; aspect-ratio: 16 / 9; } }
    .thumb { width: 100%; height: 100%; object-fit: cover; display: block; }
    .thumb-play {
      position: absolute; left: 6px; top: 6px;
      background: rgba(28, 25, 23, 0.8); color: #fff;
      font-size: 0.68rem; font-weight: 700; padding: 2px 7px; border-radius: 999px;
    }
    .thumb-dur {
      position: absolute; right: 6px; bottom: 6px;
      background: rgba(28, 25, 23, 0.85); color: #fff;
      padding: 2px 6px; border-radius: 5px; font-size: 0.68rem;
    }

    .card-head-right { flex: 1; min-width: 0; }
    .badge-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 6px; }
    .tier-badge {
      font-size: 0.72rem; font-weight: 700; padding: 2px 9px; border-radius: 999px;
      display: inline-flex; align-items: center; gap: 4px;
    }
    .tier-top { background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-line); }
    .tier-worth { background: var(--ok-bg); color: var(--ok-fg); border: 1px solid var(--ok-line); }
    .tier-light { background: var(--low-bg); color: var(--low-fg); border: 1px solid var(--low-line); }
    .tier-sponsored { background: var(--sp-bg); color: var(--sp-fg); border: 1px solid var(--sp-line); }

    .card-title {
      margin: 0; font-family: var(--serif); font-size: 1.14rem; font-weight: 500;
      line-height: 1.26; letter-spacing: -0.01em;
    }
    .card-title button {
      background: none; border: 0; padding: 0; text-align: left; color: var(--ink);
      font: inherit; cursor: pointer;
    }
    .card-title button:hover { color: var(--accent); }

    .card-meta {
      color: var(--muted); font-size: 0.78rem; margin-top: 6px;
      display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
    }
    .card-meta strong { color: var(--ink-soft); font-weight: 600; }

    .card-body { padding: 0 18px 16px; display: flex; flex-direction: column; gap: 11px; flex: 1; }
    .summary { font-size: 0.9rem; margin: 0; color: var(--ink-soft); line-height: 1.56; }
    .takeaways { margin: 0; padding-left: 18px; font-size: 0.84rem; color: var(--muted); }
    .takeaways li { margin-bottom: 4px; }

    .tag-row { display: flex; flex-wrap: wrap; gap: 5px; }
    .tag {
      font-size: 0.74rem; background: var(--tint); border: 1px solid var(--line);
      color: var(--ink-soft); padding: 2px 9px; border-radius: 999px; cursor: pointer;
    }
    .tag:hover { border-color: var(--accent-line); color: var(--accent); }
    .tag.tag-sponsored { background: var(--sp-bg); border-color: var(--sp-line); color: var(--sp-fg); }

    .card-actions {
      margin-top: auto; padding-top: 10px; border-top: 1px solid var(--line);
      display: flex; flex-direction: column; gap: 8px;
    }
    .card-action-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
    .watch-inline-btn {
      background: var(--tint); color: var(--ink); border: 1px solid var(--line);
      padding: 6px 12px; border-radius: 999px; font-family: inherit; font-size: 0.79rem;
      font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
    }
    .watch-inline-btn:hover { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
    .yt-ext-link { font-size: 0.79rem; color: var(--muted); text-decoration: none; font-weight: 500; }
    .yt-ext-link:hover { color: var(--accent); text-decoration: underline; }

    .chap-preview { display: flex; flex-wrap: wrap; gap: 6px; }
    .chap-btn {
      font-size: 0.74rem; color: var(--ink-soft); background: var(--bg);
      border: 1px solid var(--line); padding: 4px 9px; border-radius: 7px;
      cursor: pointer; text-align: left; max-width: 100%; overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; font-family: inherit;
    }
    .chap-btn:hover { border-color: var(--accent); color: var(--accent); }
    .chap-time { font-family: var(--mono); font-size: 0.7rem; color: var(--accent); margin-right: 4px; }

    /* Saturday Two-Host Podcast Bar */
    .podcast-bar {
      margin: 22px 0 4px; padding: 18px 20px; background: var(--paper);
      border: 1px solid var(--accent-line); border-radius: 18px; box-shadow: var(--shadow);
      display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 18px; align-items: center;
    }
    .podcast-bar[hidden] { display: none; }
    @media (max-width: 820px) { .podcast-bar { grid-template-columns: 1fr; } }
    .podcast-kicker {
      font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
      color: var(--accent); margin-bottom: 4px;
    }
    .podcast-title { font-family: var(--serif); font-size: 1.25rem; font-weight: 500; margin: 0 0 4px; }
    .podcast-desc { font-size: 0.85rem; color: var(--muted); margin: 0; }
    .podcast-controls { display: flex; flex-direction: column; gap: 8px; }
    .podcast-controls audio { width: 100%; height: 40px; border-radius: 999px; }
    .podcast-script { font-size: 0.79rem; color: var(--muted); }
    .podcast-script summary { cursor: pointer; font-weight: 600; }
    .podcast-lines {
      margin-top: 8px; max-height: 170px; overflow-y: auto; padding: 10px 12px;
      background: var(--tint); border-radius: 10px; border: 1px solid var(--line);
      line-height: 1.5;
    }

    /* Card Action Chips & Launch Clusters */
    .action-btns-left { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .action-btns-right { display: flex; gap: 6px; align-items: center; }
    .demo-btn {
      background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-line);
      padding: 5px 10px; border-radius: 999px; font-family: inherit; font-size: 0.76rem;
      font-weight: 600; cursor: pointer;
    }
    .demo-btn:hover { background: var(--accent); color: var(--accent-ink); }
    .mini-icon-btn {
      background: var(--bg); color: var(--muted); border: 1px solid var(--line);
      padding: 5px 10px; border-radius: 999px; font-family: inherit; font-size: 0.75rem;
      font-weight: 600; cursor: pointer;
    }
    .mini-icon-btn:hover { border-color: var(--line-strong); color: var(--ink); }
    .mini-icon-btn.saved {
      background: var(--accent-soft); color: var(--accent); border-color: var(--accent-line);
    }
    .cluster-details {
      margin-top: 4px; background: var(--tint); border: 1px solid var(--line);
      border-radius: 10px; padding: 6px 10px; font-size: 0.78rem;
    }
    .cluster-details summary { cursor: pointer; font-weight: 600; color: var(--ink-soft); }
    .cluster-list { display: flex; flex-direction: column; gap: 5px; margin-top: 7px; }
    .cluster-item {
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      background: var(--paper); border: 1px solid var(--line); border-radius: 8px;
      padding: 6px 9px; text-align: left; cursor: pointer; font-family: inherit;
      font-size: 0.77rem; color: var(--ink);
    }
    .cluster-item:hover { border-color: var(--accent); }
    .load-more-wrap { display: flex; justify-content: center; margin-top: 24px; }
    .podcast-meta-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
    .discover-section { margin-top: 34px; padding-top: 24px; border-top: 1px solid var(--line); }
    .discover-section[hidden] { display: none; }
    @media (max-width: 640px) {
      .container { padding: 0 16px 56px; }
      .btn, .drawer-btn, .tier-btn, .pill, .mini-icon-btn, .watch-inline-btn { min-height: 38px; }
      .ch-arrow { width: 40px; height: 40px; }
      .podcast-bar { padding: 15px 16px; }
      .modal-backdrop { padding: 8px; }
      .modal-header { padding: 12px 14px; }
      .modal-body { padding: 16px 14px 20px; }
    }

    /* Inline Video & Chapter Player Modal */
    .modal-backdrop {
      position: fixed; inset: 0; z-index: 1000;
      background: rgba(17, 19, 24, 0.72); backdrop-filter: blur(5px);
      display: none; align-items: center; justify-content: center; padding: 18px;
    }
    .modal-backdrop.open { display: flex; }
    .modal-sheet {
      width: 100%; max-width: 960px; max-height: 92vh; overflow-y: auto;
      background: var(--paper); color: var(--ink); border: 1px solid var(--line);
      border-radius: 20px; box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35);
      display: flex; flex-direction: column;
    }
    .modal-header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
      padding: 14px 20px; border-bottom: 1px solid var(--line); position: sticky; top: 0;
      background: var(--paper); z-index: 2;
    }
    .modal-header-left { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 0.84rem; color: var(--muted); }
    .modal-header-right { display: flex; align-items: center; gap: 8px; }
    .modal-close {
      width: 34px; height: 34px; border-radius: 999px; border: 1px solid var(--line);
      background: var(--tint); color: var(--ink); font-size: 1.15rem; cursor: pointer;
      display: grid; place-items: center;
    }
    .modal-close:hover { border-color: var(--accent); color: var(--accent); }

    .player-stage { background: #000000; aspect-ratio: 16 / 9; width: 100%; }
    .player-stage iframe { width: 100%; height: 100%; border: 0; display: block; }
    .player-note {
      padding: 8px 20px; background: var(--tint); border-bottom: 1px solid var(--line);
      font-size: 0.77rem; color: var(--muted); display: flex; flex-wrap: wrap;
      justify-content: space-between; gap: 8px; align-items: center;
    }

    .modal-body { padding: 20px 22px 24px; display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 24px; }
    @media (max-width: 760px) { .modal-body { grid-template-columns: 1fr; } }
    .modal-title { font-family: var(--serif); font-size: 1.45rem; font-weight: 500; line-height: 1.2; margin: 0 0 10px; }
    .modal-summary { font-size: 0.94rem; color: var(--ink-soft); margin: 0 0 14px; }
    .modal-subhead {
      font-size: 0.76rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em;
      color: var(--muted); margin: 0 0 8px;
    }

    .chapter-rail { display: flex; flex-direction: column; gap: 6px; max-height: 300px; overflow-y: auto; }
    .chapter-item {
      display: flex; align-items: center; gap: 10px; width: 100%; text-align: left;
      background: var(--tint); border: 1px solid var(--line); color: var(--ink);
      padding: 8px 11px; border-radius: 10px; cursor: pointer; font-family: inherit; font-size: 0.83rem;
    }
    .chapter-item:hover { border-color: var(--accent-line); }
    .chapter-item.active {
      background: var(--accent-soft); border-color: var(--accent); font-weight: 600;
    }
    .chapter-ts { font-family: var(--mono); font-size: 0.76rem; color: var(--accent); flex-shrink: 0; }

    /* Footer */
    .editorial-footer {
      margin-top: 38px; padding: 20px 22px; background: var(--paper); border: 1px solid var(--line);
      border-radius: 16px; display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: center; gap: 12px; font-size: 0.84rem; color: var(--muted);
    }
    .empty-state {
      grid-column: 1 / -1; text-align: center; padding: 48px 20px;
      background: var(--paper); border: 1px solid var(--line); border-radius: 16px;
      color: var(--muted);
    }
  </style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div class="brand-group">
      <a class="brand" href="#top">__BRAND_NAME__<span class="brand-dot">.</span></a>
      <span class="update-stamp" id="updateStamp">Last updated</span>
    </div>
    <div class="nav-actions">
      <button class="btn btn-subtle" id="themeBtn" type="button">Charcoal Dark</button>
      <button class="btn btn-primary" id="heroWatchBtn" type="button">▶ Watch a Top Pick</button>
    </div>
  </header>

  <section class="hero" id="top">
    <div>
      <div class="eyebrow">Plain-English AI Guides &amp; Audio Recap</div>
      <h1>Skip the hype. Watch the AI guides worth your time.</h1>
      <p class="hero-sub">
        We review new tutorials from helpful AI builders and educators every day, pull out plain-English takeaways, and brew a short Saturday morning podcast so you only spend time on what works.
      </p>
      <div class="hero-ctas">
        <a class="btn btn-primary" href="#controlsSection">Browse the Picks</a>
        <button class="btn" id="openSpotlightBtn" type="button">Try Chapter Player</button>
      </div>
    </div>
    <aside class="spotlight" id="spotlightCard"></aside>
  </section>

  <section class="stats-strip" id="statsStrip" aria-label="Live Library Statistics"></section>

  <section class="podcast-bar" id="podcastBar" hidden></section>

  <section class="section-block">
    <div class="section-head">
      <div>
        <h2>Creators We Follow</h2>
        <div class="section-hint">Click any creator card to focus on their videos</div>
      </div>
      <div class="ch-nav-btns">
        <button class="ch-arrow" id="chPrev" aria-label="Scroll creators left" type="button">‹</button>
        <button class="ch-arrow" id="chNext" aria-label="Scroll creators right" type="button">›</button>
      </div>
    </div>
    <div class="channels-grid" id="channelsGrid"></div>
  </section>

  <section class="controls" id="controlsSection">
    <div class="controls-top">
      <div class="tier-tabs" id="tierTabs" role="tablist" aria-label="Filter by editorial tier">
        <button class="tier-btn active" data-tier="all" type="button">All Videos</button>
        <button class="tier-btn tier-top" data-tier="top" type="button">★ Top Picks</button>
        <button class="tier-btn" data-tier="worth" type="button">Worth a Look</button>
        <button class="tier-btn" data-tier="saved" id="savedTabBtn" type="button">Saved (0)</button>
      </div>
      <div class="search-wrap">
        <input type="search" id="searchInput" placeholder="Search topics, AI tools, or tutorials..." />
        <kbd class="kbd-hint mono">/</kbd>
      </div>
      <select id="sortSelect" aria-label="Sort videos">
        <option value="newest" selected>Sort: Newest First</option>
        <option value="picks">Sort: Top Picks First</option>
        <option value="views">Sort: Most Popular</option>
        <option value="shortest">Sort: Quickest Watch</option>
      </select>
      <button class="drawer-btn" id="drawerToggleBtn" type="button" aria-expanded="false">Topics &amp; Dates ▾</button>
    </div>
    <div class="filter-drawer" id="filterDrawer">
      <div class="pill-bar" id="goalBar"></div>
      <div class="pill-bar" id="windowBar"></div>
      <div class="pill-bar" id="platformBar"></div>
      <div class="pill-bar" id="tagBar"></div>
    </div>
  </section>

  <div class="results-info">
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
      <span id="resultsCount"></span>
      <button class="clear-link" id="resetBtn" type="button" hidden>Clear filters ×</button>
    </div>
    <span>Click a video thumbnail or chapter timestamp to watch right inside this page</span>
  </div>

  <section class="cards" id="cardsGrid"></section>
  <div class="load-more-wrap" id="loadMoreWrap"></div>

  <section class="discover-section" id="discoverSection" hidden>
    <div class="section-head">
      <div>
        <h2>Worth Discovering</h2>
        <div class="section-hint">Standout guides vetted from creators outside our regular list</div>
      </div>
    </div>
    <div class="cards" id="discoverGrid"></div>
  </section>

  <footer class="editorial-footer">
    <div>
      <strong>How videos are grouped:</strong>
      <strong>Top Picks</strong> are clear, practical walkthroughs you can follow today ·
      <strong>Worth a Look</strong> are solid demos and model breakdowns ·
      <strong>Light / Skip</strong> are brief news clips or teasers.
    </div>
    <div class="mono" id="coverageStamp"></div>
  </footer>
</div>

<!-- Inline Video & Chapter Player Modal -->
<div class="modal-backdrop" id="playerModal" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
  <div class="modal-sheet">
    <div class="modal-header">
      <div class="modal-header-left" id="modalMeta"></div>
      <div class="modal-header-right">
        <button class="btn btn-subtle" id="modalSaveBtn" type="button">☆ Save</button>
        <button class="btn btn-subtle" id="modalShareBtn" type="button">Copy link</button>
        <a class="btn btn-subtle" id="modalYtLink" href="#" target="_blank" rel="noopener">Watch on YouTube ↗</a>
        <button class="modal-close" id="modalCloseBtn" type="button" aria-label="Close video player">×</button>
      </div>
    </div>
    <div class="player-stage">
      <iframe id="playerFrame" title="Video player" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>
    </div>
    <div class="player-note">
      <span>Playing right inside __BRAND_NAME__. Click any chapter below to jump straight to that moment.</span>
      <span>Blocked from embedding by the creator? Use <strong>Watch on YouTube ↗</strong> above.</span>
    </div>
    <div class="modal-body">
      <div>
        <h3 class="modal-title" id="modalTitle"></h3>
        <p class="modal-summary" id="modalSummary"></p>
        <div class="modal-subhead">Key Takeaways</div>
        <ul class="takeaways" id="modalTakeaways"></ul>
      </div>
      <div>
        <div class="modal-subhead" id="modalChaptersHeading">Chapters</div>
        <div class="chapter-rail" id="modalChapters"></div>
      </div>
    </div>
  </div>
</div>

<script id="ytData" type="application/json">__DATA_JSON__</script>
<script>
const DATA = JSON.parse(document.getElementById("ytData").textContent);

const state = {
  channel: "all",
  tags: new Set(),
  goal: "all",
  search: "",
  tier: "all",
  sort: "newest",
  window: "all",
  visibleLimit: 12
};

const savedIds = new Set(JSON.parse(localStorage.getItem("dailycut-saved") || "[]"));
let activeModalVideo = null;
let activeModalStart = 0;
let spotlightVideo = null;

function ptDateStr(d) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(d);
}

const NOW_MS = Date.now();
const TODAY_PT = ptDateStr(new Date(NOW_MS));

function inTimeWindow(v, win) {
  if (win === "all") return true;
  const pubMs = Date.parse(v.published_at || v.upload_date);
  if (Number.isNaN(pubMs)) return true;
  const ageHrs = (NOW_MS - pubMs) / 3600000;
  if (win === "today") return ptDateStr(new Date(pubMs)) === TODAY_PT || ageHrs <= 24;
  if (win === "48h") return ageHrs <= 48;
  if (win === "7d") return ageHrs <= 24 * 7;
  if (win === "14d") return ageHrs <= 24 * 14;
  return true;
}

function tierFor(v) {
  if (v.score >= 9) return { key: "top", label: "★ Top Pick", cls: "tier-top" };
  if (v.score >= 6) return { key: "worth", label: "Worth a Look", cls: "tier-worth" };
  return { key: "light", label: "Light / Skip", cls: "tier-light" };
}

function fmtTime(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}` : `${m}:${String(s).padStart(2,'0')}`;
}

function fmtViews(n) {
  if (n >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, '') + "M";
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, '') + "K";
  return String(n);
}

function prettyTag(t) {
  const map = {
    "claude": "Claude",
    "chatgpt": "ChatGPT",
    "gemini": "Gemini",
    "antigravity": "Antigravity",
    "grok": "Grok",
    "sponsored-tool": "Sponsored",
    "app-and-web-building": "App Building",
    "ai-agents": "AI Agents",
    "skills-and-prompts": "Prompts & Skills",
    "mcp-and-tools": "Tools & Plugins",
    "model-benchmarks": "Model Tests",
    "ai-news": "AI News",
    "automation": "Automation",
    "tutorials": "Tutorials"
  };
  if (map[t]) return map[t];
  return t.replace(/-/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

function esc(str) {
  return String(str).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

let fullFeedLoaded = false;
let fullFeedPromise = null;

function ensureFullFeed() {
  if (fullFeedLoaded) return Promise.resolve();
  if (fullFeedPromise) return fullFeedPromise;
  fullFeedPromise = fetch("data/feed.json")
    .then(r => r.ok ? r.json() : null)
    .then(allList => {
      if (Array.isArray(allList) && allList.length > DATA.videos.length) {
        DATA.videos = allList;
        fullFeedLoaded = true;
        renderCards();
      } else {
        fullFeedLoaded = true;
      }
    })
    .catch(() => { fullFeedLoaded = true; });
  return fullFeedPromise;
}

function videoById(id) {
  return DATA.videos.find(v => v.video_id === id) || (DATA.discoveries || []).find(v => v.video_id === id);
}

function updateSavedTab() {
  const btn = document.getElementById("savedTabBtn");
  if (btn) btn.textContent = `Saved (${savedIds.size})`;
}

function toggleSave(vid) {
  if (savedIds.has(vid)) savedIds.delete(vid);
  else savedIds.add(vid);
  localStorage.setItem("dailycut-saved", JSON.stringify([...savedIds]));
  updateSavedTab();
  syncModalSaveBtn();
  renderCards();
}

function syncModalSaveBtn() {
  const btn = document.getElementById("modalSaveBtn");
  if (!btn || !activeModalVideo) return;
  const isSaved = savedIds.has(activeModalVideo.video_id);
  btn.textContent = isSaved ? "★ Saved" : "☆ Save";
}

function shareUrlFor(vid, sec = 0) {
  const u = new URL(window.location.href);
  u.search = "";
  u.hash = "";
  u.searchParams.set("v", vid);
  if (sec > 0) u.searchParams.set("t", String(Math.floor(sec)));
  return u.toString();
}

function copyShareLink(vid, sec, btnEl) {
  const link = shareUrlFor(vid, sec);
  const done = () => {
    if (!btnEl) return;
    const orig = btnEl.textContent;
    btnEl.textContent = "Copied!";
    setTimeout(() => { btnEl.textContent = orig; }, 1600);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(link).then(done).catch(done);
  } else {
    done();
  }
}

function openPlayer(videoId, startSec = 0) {
  const v = videoById(videoId);
  if (!v) return;
  activeModalVideo = v;
  const tier = tierFor(v);
  const isSponsored = v.tags.includes("sponsored-tool");

  document.getElementById("modalMeta").innerHTML = `
    <span class="tier-badge ${tier.cls}">${tier.label}</span>
    ${isSponsored ? '<span class="tier-badge tier-sponsored">Sponsored</span>' : ''}
    <strong>${esc(v.channel_handle)}</strong>
    <span>· ${esc(v.upload_date)}</span>
    <span>· ${fmtViews(v.view_count)} views</span>
  `;
  document.getElementById("modalTitle").textContent = v.title;
  document.getElementById("modalSummary").textContent = v.practical_summary;
  document.getElementById("modalTakeaways").innerHTML =
    v.practical_takeaways.map(t => `<li>${esc(t)}</li>`).join("");

  syncModalSaveBtn();
  setPlayerStart(startSec);

  const chaps = v.chapters || [];
  const chapBox = document.getElementById("modalChapters");
  const chapHeading = document.getElementById("modalChaptersHeading");
  if (chaps.length > 0) {
    chapHeading.textContent = `Jump to a Chapter (${chaps.length})`;
    chapBox.innerHTML = chaps.map((c, idx) => `
      <button class="chapter-item ${c.start_time === startSec || (startSec === 0 && idx === 0) ? 'active' : ''}" data-start="${c.start_time}" type="button">
        <span class="chapter-ts">${fmtTime(c.start_time)}</span>
        <span>${esc(c.title)}</span>
      </button>
    `).join("");
    chapBox.querySelectorAll(".chapter-item").forEach(btn => {
      btn.addEventListener("click", () => {
        chapBox.querySelectorAll(".chapter-item").forEach(x => x.classList.remove("active"));
        btn.classList.add("active");
        setPlayerStart(Number(btn.dataset.start));
      });
    });
  } else {
    chapHeading.textContent = "Chapters";
    chapBox.innerHTML = `<div style="font-size:0.84rem;color:var(--muted);padding:10px 12px;background:var(--tint);border-radius:10px;border:1px solid var(--line);">This creator did not add YouTube chapters, so the full video plays from the start.</div>`;
  }

  document.getElementById("playerModal").classList.add("open");
  document.body.style.overflow = "hidden";
}

function setPlayerStart(sec) {
  if (!activeModalVideo) return;
  const start = Math.max(0, Math.floor(sec || 0));
  activeModalStart = start;
  const frame = document.getElementById("playerFrame");
  frame.src = `https://www.youtube.com/embed/${encodeURIComponent(activeModalVideo.video_id)}?start=${start}&autoplay=1&rel=0`;
  const ytUrl = start > 0 ? `${activeModalVideo.url}&t=${start}s` : activeModalVideo.url;
  document.getElementById("modalYtLink").href = ytUrl;
  try {
    const u = new URL(window.location.href);
    u.searchParams.set("v", activeModalVideo.video_id);
    if (start > 0) u.searchParams.set("t", String(start));
    else u.searchParams.delete("t");
    history.replaceState(null, "", u.pathname + u.search);
  } catch (_) {}
}

function closePlayer() {
  document.getElementById("playerModal").classList.remove("open");
  document.getElementById("playerFrame").src = "";
  document.body.style.overflow = "";
  activeModalVideo = null;
  activeModalStart = 0;
  try {
    const u = new URL(window.location.href);
    u.searchParams.delete("v");
    u.searchParams.delete("t");
    history.replaceState(null, "", u.pathname + u.search);
  } catch (_) {}
}

function formatLastUpdated(iso) {
  if (!iso) return "Last updated recently";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return `Last updated: ${iso}`;
  const datePart = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    month: "short", day: "numeric", year: "numeric"
  }).format(d);
  const timePart = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    hour: "numeric", minute: "2-digit", timeZoneName: "short"
  }).format(d);
  return `Last updated: ${datePart} | ${timePart}`;
}

function pickRandomSpotlight(excludeId = null) {
  let pool = DATA.videos.filter(v => v.score >= 9 && !v.tags.includes("sponsored-tool") && inTimeWindow(v, "14d"));
  if (pool.length < 3) pool = DATA.videos.filter(v => v.score >= 9 && !v.tags.includes("sponsored-tool"));
  if (!pool.length) pool = DATA.videos;
  const filtered = pool.length > 1 && excludeId ? pool.filter(v => v.video_id !== excludeId) : pool;
  return filtered[Math.floor(Math.random() * filtered.length)];
}

function renderSpotlight(excludeId = null) {
  spotlightVideo = pickRandomSpotlight(excludeId);
  if (!spotlightVideo) return;
  const chapsCount = (spotlightVideo.chapters || []).length;
  document.getElementById("spotlightCard").innerHTML = `
    <button class="spotlight-media" id="spotlightPlayTrigger" type="button" aria-label="Watch spotlight video">
      <img src="${esc(spotlightVideo.thumbnail)}" alt="${esc(spotlightVideo.title)}" />
      <span class="play-chip">▶ Watch Here${chapsCount ? ` · ${chapsCount} Chapters` : ''}</span>
      <span class="dur-pill mono">${fmtTime(spotlightVideo.duration_seconds)}</span>
    </button>
    <div class="spotlight-body">
      <div class="spotlight-kicker">
        <span class="tier-badge tier-top">★ Spotlight Pick</span>
        <div style="display:flex;align-items:center;gap:8px;">
          <span>${esc(spotlightVideo.channel_handle)} · ${esc(spotlightVideo.upload_date)}</span>
          <button class="mini-icon-btn" id="shuffleSpotlightBtn" type="button" title="Show a different Top Pick">↻ Another</button>
        </div>
      </div>
      <h3 class="spotlight-title" id="spotlightTitleBtn">${esc(spotlightVideo.title)}</h3>
      <p class="spotlight-summary">${esc(spotlightVideo.practical_summary)}</p>
    </div>
  `;
  document.getElementById("spotlightPlayTrigger").addEventListener("click", () => openPlayer(spotlightVideo.video_id, 0));
  document.getElementById("spotlightTitleBtn").addEventListener("click", () => openPlayer(spotlightVideo.video_id, 0));
  document.getElementById("shuffleSpotlightBtn").addEventListener("click", () => renderSpotlight(spotlightVideo.video_id));
}

function renderHeroAndStats() {
  document.getElementById("updateStamp").textContent = formatLastUpdated(DATA.generated_at);
  document.getElementById("coverageStamp").textContent = `Window: ${DATA.cutoff_date} → ${DATA.generated_at.slice(0, 10)}`;

  renderSpotlight();

  const s = DATA.stats || {};
  const newThisWeek = s.new_this_week ?? DATA.videos.filter(v => inTimeWindow(v, "7d")).length;
  const topCount = s.top_picks ?? DATA.videos.filter(v => v.score >= 9).length;
  const creatorsCount = s.creators ?? DATA.channels.length;

  document.getElementById("statsStrip").innerHTML = `
    <div class="stat-box">
      <div class="stat-label">New This Week</div>
      <div class="stat-val">${newThisWeek}</div>
      <div class="stat-sub">Published in last 7 days</div>
    </div>
    <div class="stat-box">
      <div class="stat-label">Top Picks</div>
      <div class="stat-val" style="color:var(--accent);">${topCount}</div>
      <div class="stat-sub">Standout, hands-on guides</div>
    </div>
    <div class="stat-box">
      <div class="stat-label">Creators Tracked</div>
      <div class="stat-val">${creatorsCount}</div>
      <div class="stat-sub">Builders &amp; everyday teachers</div>
    </div>
  `;
}

function renderChannels() {
  const el = document.getElementById("channelsGrid");
  const ranked = [...DATA.channels].sort((a, b) =>
    (b.channel.weighted_score ?? b.channel.avg_score) - (a.channel.weighted_score ?? a.channel.avg_score) ||
    (b.channel.top_pick_count || 0) - (a.channel.top_pick_count || 0)
  );

  el.innerHTML = ranked.map(block => {
    const c = block.channel;
    const picks = c.top_pick_count ?? 0;
    const active = state.channel === c.slug ? "active" : "";
    const topCls = picks >= 3 ? "top-creator" : "";
    const vidWord = c.video_count === 1 ? "video" : "videos";
    const pickText = picks === 1 ? "1 Top Pick" : `${picks} Top Picks`;
    return `
      <div class="ch-card ${topCls} ${active}" data-slug="${esc(c.slug)}">
        <div class="ch-head">
          <span class="ch-handle">${esc(c.handle)}</span>
          <span class="ch-pick-pill">${pickText}</span>
        </div>
        <div class="ch-meta">${c.video_count} recent ${vidWord}</div>
        <div class="ch-topics">${c.top_tags.slice(0, 3).map(prettyTag).join(" · ")}</div>
      </div>
    `;
  }).join("");

  el.querySelectorAll(".ch-card").forEach(card => {
    card.addEventListener("click", () => {
      const slug = card.dataset.slug;
      state.channel = state.channel === slug ? "all" : slug;
      state.visibleLimit = 12;
      renderChannels();
      renderCards();
    });
  });
}

const PLATFORM_TAGS = ["claude", "chatgpt", "gemini", "antigravity", "grok"];

const WINDOWS = [
  ["all", "All (30d)"],
  ["today", "Today"],
  ["48h", "Last 48h"],
  ["7d", "This Week"],
  ["14d", "Last 2 Weeks"]
];

let selectedEpisodeIdx = 0;

function renderPodcastBar() {
  const bar = document.getElementById("podcastBar");
  const hist = (DATA.podcast_history && DATA.podcast_history.length)
    ? DATA.podcast_history
    : (DATA.podcast ? [DATA.podcast] : []);
  const pod = hist[selectedEpisodeIdx] || hist[0];
  if (!pod || !pod.audio_path) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;
  const dur = fmtTime(pod.duration_seconds || 0);
  const linesHtml = (pod.script_lines || []).map(line => `<div style="margin-bottom:5px;">${esc(line)}</div>`).join("");
  const epSelectHtml = hist.length > 1 ? `
    <select id="podcastEpSelect" aria-label="Choose podcast episode" style="padding:5px 10px;font-size:0.78rem;">
      ${hist.map((ep, idx) => `<option value="${idx}" ${idx === selectedEpisodeIdx ? 'selected' : ''}>${esc(ep.date_label || '')} · ${esc(ep.episode_title)}</option>`).join("")}
    </select>` : "";

  bar.innerHTML = `
    <div>
      <div class="podcast-kicker">Saturday Audio Recap · ${esc((pod.hosts || ["Maya", "Sam"]).join(" & "))} · ${dur}</div>
      <h2 class="podcast-title">${esc(pod.episode_title || "Saturday Recap")}</h2>
      <p class="podcast-desc">${esc(pod.episode_summary || "")}</p>
    </div>
    <div class="podcast-controls">
      <audio controls preload="none" src="${esc(pod.audio_path)}"></audio>
      <div class="podcast-meta-row">
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <a class="mini-icon-btn" href="podcast.xml" target="_blank" rel="noopener" style="text-decoration:none;">RSS / Podcast Feed ↗</a>
          <button class="mini-icon-btn" id="copyRssBtn" type="button">Copy RSS URL</button>
          ${epSelectHtml}
        </div>
        ${linesHtml ? `<details class="podcast-script"><summary>Read script</summary><div class="podcast-lines">${linesHtml}</div></details>` : ""}
      </div>
    </div>
  `;

  document.getElementById("copyRssBtn").addEventListener("click", e => {
    const rssUrl = new URL("podcast.xml", window.location.href).toString();
    const btn = e.currentTarget;
    const done = () => { btn.textContent = "RSS Copied!"; setTimeout(() => { btn.textContent = "Copy RSS URL"; }, 1600); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(rssUrl).then(done).catch(done);
    else done();
  });
  const sel = document.getElementById("podcastEpSelect");
  if (sel) {
    sel.addEventListener("change", e => {
      selectedEpisodeIdx = Number(e.target.value);
      renderPodcastBar();
    });
  }
}

function renderDiscoveries() {
  const sec = document.getElementById("discoverSection");
  const grid = document.getElementById("discoverGrid");
  const list = DATA.discoveries || [];
  if (!list.length) {
    sec.hidden = true;
    return;
  }
  sec.hidden = false;
  grid.innerHTML = list.map(v => {
    const isSaved = savedIds.has(v.video_id);
    const subs = v.subscriber_count ? `${fmtViews(v.subscriber_count)} subs` : "";
    const demoBtn = v.demo_start_time
      ? `<button class="demo-btn" data-vid="${esc(v.video_id)}" data-start="${v.demo_start_time}" type="button">⚡ Jump to Demo (${fmtTime(v.demo_start_time)})</button>`
      : "";
    return `
      <article class="card">
        <div class="card-top">
          <button class="thumb-btn" data-vid="${esc(v.video_id)}" data-start="0" type="button" aria-label="Play ${esc(v.title)}">
            <img class="thumb" src="${esc(v.thumbnail)}" alt="" loading="lazy" />
            <span class="thumb-play">▶ Play</span>
            <span class="thumb-dur mono">${fmtTime(v.duration_seconds)}</span>
          </button>
          <div class="card-head-right">
            <div class="badge-row">
              <span class="tier-badge tier-top">★ Outside Gem</span>
              ${subs ? `<span class="tier-badge tier-worth">${esc(subs)}</span>` : ""}
            </div>
            <h3 class="card-title"><button data-vid="${esc(v.video_id)}" data-start="0" type="button">${esc(v.title)}</button></h3>
            <div class="card-meta">
              <strong>${esc(v.channel_handle)}</strong>
              <span>· ${esc(v.upload_date)}</span>
              <span>· ${fmtViews(v.view_count)} views</span>
            </div>
          </div>
        </div>
        <div class="card-body">
          <p class="summary">${esc(v.practical_summary)}</p>
          <ul class="takeaways">${(v.practical_takeaways || []).map(t => `<li>${esc(t)}</li>`).join("")}</ul>
          <div class="card-actions">
            <div class="card-action-row">
              <div class="action-btns-left">
                <button class="watch-inline-btn" data-vid="${esc(v.video_id)}" data-start="0" type="button">▶ Watch Here</button>
                ${demoBtn}
              </div>
              <div class="action-btns-right">
                <button class="mini-icon-btn ${isSaved ? 'saved' : ''}" data-save-vid="${esc(v.video_id)}" type="button">${isSaved ? "★ Saved" : "☆ Save"}</button>
                <button class="mini-icon-btn" data-share-vid="${esc(v.video_id)}" type="button">Share</button>
                <a class="yt-ext-link" href="${esc(v.url)}" target="_blank" rel="noopener">YouTube ↗</a>
              </div>
            </div>
          </div>
        </div>
      </article>
    `;
  }).join("");

  grid.querySelectorAll("[data-vid]").forEach(b => b.addEventListener("click", () => openPlayer(b.dataset.vid, Number(b.dataset.start || 0))));
  grid.querySelectorAll("[data-save-vid]").forEach(b => b.addEventListener("click", () => { toggleSave(b.dataset.saveVid); renderDiscoveries(); }));
  grid.querySelectorAll("[data-share-vid]").forEach(b => b.addEventListener("click", () => copyShareLink(b.dataset.shareVid, 0, b)));
}

function renderGoals() {
  const bar = document.getElementById("goalBar");
  const catalog = DATA.goals_catalog || [];
  if (!catalog.length) { bar.innerHTML = ""; return; }
  const counts = DATA.goal_counts || {};
  bar.innerHTML = `<span class="bar-label">Your Goal</span>` +
    catalog.filter(g => counts[g.slug]).map(g => {
      const active = state.goal === g.slug ? "active" : "";
      return `<button class="pill ${active}" data-goal="${esc(g.slug)}" type="button">${esc(g.label)} (${counts[g.slug]})</button>`;
    }).join("");

  bar.querySelectorAll(".pill").forEach(btn => {
    btn.addEventListener("click", () => {
      const g = btn.dataset.goal;
      state.goal = state.goal === g ? "all" : g;
      state.visibleLimit = 12;
      renderGoals();
      renderCards();
    });
  });
}

function renderWindowBar() {
  const bar = document.getElementById("windowBar");
  const wc = DATA.window_counts || {};
  bar.innerHTML = `<span class="bar-label">Published</span>` +
    WINDOWS.map(([key, label]) => {
      const cnt = wc[key] ?? DATA.videos.filter(v => inTimeWindow(v, key)).length;
      const active = state.window === key ? "active" : "";
      return `<button class="pill ${active}" data-win="${key}" type="button">${label} (${cnt})</button>`;
    }).join("");

  bar.querySelectorAll(".pill").forEach(btn => {
    btn.addEventListener("click", () => {
      state.window = btn.dataset.win;
      state.visibleLimit = 12;
      renderWindowBar();
      renderCards();
    });
  });
}

function renderTags() {
  const counts = DATA.tag_counts || {};

  const pBar = document.getElementById("platformBar");
  pBar.innerHTML = `<span class="bar-label">AI Tools</span>` +
    PLATFORM_TAGS.filter(t => counts[t]).map(tag => {
      const active = state.tags.has(tag) ? "active" : "";
      return `<button class="pill ${active}" data-tag="${esc(tag)}" type="button">${esc(prettyTag(tag))} (${counts[tag]})</button>`;
    }).join("");

  const topicSorted = Object.entries(counts)
    .filter(([t]) => !PLATFORM_TAGS.includes(t))
    .sort((a, b) => b[1] - a[1]);

  const bar = document.getElementById("tagBar");
  bar.innerHTML = `<span class="bar-label">Topics</span>` +
    topicSorted.map(([tag, cnt]) => {
      const active = state.tags.has(tag) ? "active" : "";
      const spCls = tag === "sponsored-tool" ? "pill-sponsored" : "";
      return `<button class="pill ${spCls} ${active}" data-tag="${esc(tag)}" type="button">${esc(prettyTag(tag))} (${cnt})</button>`;
    }).join("");

  [pBar, bar].forEach(container => {
    container.querySelectorAll(".pill").forEach(btn => {
      btn.addEventListener("click", () => {
        const t = btn.dataset.tag;
        if (state.tags.has(t)) state.tags.delete(t);
        else state.tags.add(t);
        state.visibleLimit = 12;
        renderTags();
        renderCards();
      });
    });
  });
}

function renderCards() {
  const q = state.search.trim().toLowerCase();
  let list = DATA.videos.filter(v => {
    if (!inTimeWindow(v, state.window)) return false;
    if (state.channel !== "all" && v.channel_slug !== state.channel) return false;
    if (state.goal !== "all" && !(v.goals || []).includes(state.goal)) return false;
    if (state.tier === "saved") {
      if (!savedIds.has(v.video_id)) return false;
    } else if (state.tier !== "all" && tierFor(v).key !== state.tier) {
      return false;
    }
    if (state.tags.size > 0 && ![...state.tags].every(t => v.tags.includes(t))) return false;
    if (q) {
      const hay = [v.title, v.channel_handle, v.practical_summary, ...v.practical_takeaways, ...v.tools_mentioned, ...v.tags].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (state.sort === "picks") list.sort((a, b) => b.score - a.score || b.published_at.localeCompare(a.published_at));
  else if (state.sort === "newest") list.sort((a, b) => b.published_at.localeCompare(a.published_at));
  else if (state.sort === "views") list.sort((a, b) => b.view_count - a.view_count);
  else if (state.sort === "shortest") list.sort((a, b) => a.duration_seconds - b.duration_seconds);

  // Cluster duplicate 48h launch coverage when browsing the full stream without creator/search/saved focus
  const siblingsByLead = {};
  const shouldCluster = state.channel === "all" && state.tier !== "saved" && !q && (state.sort === "newest" || state.sort === "picks");
  if (shouldCluster) {
    const clusterGroups = {};
    list.forEach(v => {
      if (v.cluster_id) (clusterGroups[v.cluster_id] ||= []).push(v);
    });
    const dropIds = new Set();
    Object.values(clusterGroups).forEach(group => {
      if (group.length < 2) return;
      const sorted = [...group].sort((a, b) => b.score - a.score || b.published_at.localeCompare(a.published_at));
      const lead = sorted[0];
      const others = sorted.slice(1);
      siblingsByLead[lead.video_id] = others;
      others.forEach(o => dropIds.add(o.video_id));
    });
    list = list.filter(v => !dropIds.has(v.video_id));
  }

  const drawerCount = state.tags.size + (state.window !== "all" ? 1 : 0) + (state.goal !== "all" ? 1 : 0);
  const drawerBtn = document.getElementById("drawerToggleBtn");
  const isDrawerOpen = document.getElementById("filterDrawer").classList.contains("open");
  drawerBtn.classList.toggle("has-active", drawerCount > 0);
  drawerBtn.textContent = drawerCount > 0
    ? `Topics & Dates (${drawerCount}) ${isDrawerOpen ? "▴" : "▾"}`
    : `Topics & Dates ${isDrawerOpen ? "▴" : "▾"}`;

  const hasFilters = state.channel !== "all" || state.tier !== "all" || state.goal !== "all" || state.window !== "all" || state.tags.size > 0 || q !== "";
  document.getElementById("resetBtn").hidden = !hasFilters;

  const shown = list.slice(0, state.visibleLimit);
  const effectiveTotal = (!fullFeedLoaded && !hasFilters) ? DATA.total_videos : list.length;
  document.getElementById("resultsCount").textContent = effectiveTotal > shown.length
    ? `Showing ${shown.length} of ${effectiveTotal} videos`
    : `Showing ${list.length} of ${DATA.total_videos} videos`;

  const grid = document.getElementById("cardsGrid");
  const loadWrap = document.getElementById("loadMoreWrap");
  if (list.length === 0) {
    grid.innerHTML = `<div class="empty-state">${state.tier === "saved" ? "No saved videos yet. Click ☆ Save on any card to build your weekend watchlist." : "No videos match these filters yet. Try clearing a topic or changing the timeframe."}</div>`;
    loadWrap.innerHTML = "";
    return;
  }

  grid.innerHTML = shown.map(v => {
    const tier = tierFor(v);
    const isSponsored = v.tags.includes("sponsored-tool");
    const isSaved = savedIds.has(v.video_id);
    const chaps = v.chapters || [];
    const previewChaps = chaps.slice(0, 3);
    const chapsHtml = previewChaps.length ? `
      <div class="chap-preview">
        ${previewChaps.map(c => `
          <button class="chap-btn" data-vid="${esc(v.video_id)}" data-start="${c.start_time}" type="button" title="Jump to ${fmtTime(c.start_time)} · ${esc(c.title)}">
            <span class="chap-time">${fmtTime(c.start_time)}</span>${esc(c.title)}
          </button>
        `).join("")}
      </div>` : "";
    const demoBtnHtml = v.demo_start_time
      ? `<button class="demo-btn" data-vid="${esc(v.video_id)}" data-start="${v.demo_start_time}" type="button" title="Skip intro and jump straight to demo">⚡ Jump to Demo (${fmtTime(v.demo_start_time)})</button>`
      : "";
    const sibs = siblingsByLead[v.video_id] || [];
    const clusterHtml = sibs.length ? `
      <details class="cluster-details">
        <summary>+ ${sibs.length} more creator${sibs.length > 1 ? "s" : ""} covering this release</summary>
        <div class="cluster-list">
          ${sibs.map(s => `
            <button class="cluster-item" data-vid="${esc(s.video_id)}" data-start="0" type="button">
              <span><strong>${esc(s.channel_handle)}</strong> · ${esc(s.title)}</span>
              <span class="mono" style="color:var(--muted);flex-shrink:0;">${fmtTime(s.duration_seconds)}</span>
            </button>
          `).join("")}
        </div>
      </details>` : "";

    return `
      <article class="card">
        <div class="card-top">
          <button class="thumb-btn" data-vid="${esc(v.video_id)}" data-start="0" type="button" aria-label="Play ${esc(v.title)}">
            <img class="thumb" src="${esc(v.thumbnail)}" alt="" loading="lazy" />
            <span class="thumb-play">▶ Play</span>
            <span class="thumb-dur mono">${fmtTime(v.duration_seconds)}</span>
          </button>
          <div class="card-head-right">
            <div class="badge-row">
              <span class="tier-badge ${tier.cls}">${tier.label}</span>
              ${isSponsored ? '<span class="tier-badge tier-sponsored">Sponsored</span>' : ''}
            </div>
            <h3 class="card-title"><button data-vid="${esc(v.video_id)}" data-start="0" type="button">${esc(v.title)}</button></h3>
            <div class="card-meta">
              <strong>${esc(v.channel_handle)}</strong>
              <span>· ${esc(v.upload_date)}</span>
              <span>· ${fmtViews(v.view_count)} views</span>
            </div>
          </div>
        </div>
        <div class="card-body">
          <p class="summary">${esc(v.practical_summary)}</p>
          <ul class="takeaways">
            ${v.practical_takeaways.map(t => `<li>${esc(t)}</li>`).join("")}
          </ul>
          <div class="tag-row">
            ${v.tags.filter(t => t !== "sponsored-tool").map(t => `<span class="tag" data-tag="${esc(t)}">${esc(prettyTag(t))}</span>`).join("")}
          </div>
          <div class="card-actions">
            <div class="card-action-row">
              <div class="action-btns-left">
                <button class="watch-inline-btn" data-vid="${esc(v.video_id)}" data-start="0" type="button">
                  ▶ Watch Here${chaps.length ? ` (${chaps.length})` : ''}
                </button>
                ${demoBtnHtml}
              </div>
              <div class="action-btns-right">
                <button class="mini-icon-btn ${isSaved ? 'saved' : ''}" data-save-vid="${esc(v.video_id)}" type="button">${isSaved ? "★ Saved" : "☆ Save"}</button>
                <button class="mini-icon-btn" data-share-vid="${esc(v.video_id)}" type="button">Share</button>
                <a class="yt-ext-link" href="${esc(v.url)}" target="_blank" rel="noopener">YouTube ↗</a>
              </div>
            </div>
            ${chapsHtml}
            ${clusterHtml}
          </div>
        </div>
      </article>
    `;
  }).join("");

  const remaining = effectiveTotal - shown.length;
  loadWrap.innerHTML = remaining > 0
    ? `<button class="btn" id="loadMoreBtn" type="button">Show ${Math.min(12, remaining)} more (${remaining} left)</button>`
    : "";
  const lmBtn = document.getElementById("loadMoreBtn");
  if (lmBtn) {
    lmBtn.addEventListener("click", () => {
      state.visibleLimit += 12;
      renderCards();
    });
  }

  grid.querySelectorAll("[data-vid]").forEach(btn => {
    btn.addEventListener("click", () => {
      openPlayer(btn.dataset.vid, Number(btn.dataset.start || 0));
    });
  });

  grid.querySelectorAll("[data-save-vid]").forEach(btn => {
    btn.addEventListener("click", () => toggleSave(btn.dataset.saveVid));
  });

  grid.querySelectorAll("[data-share-vid]").forEach(btn => {
    btn.addEventListener("click", () => copyShareLink(btn.dataset.shareVid, 0, btn));
  });

  grid.querySelectorAll(".tag").forEach(el => {
    el.addEventListener("click", () => {
      const t = el.dataset.tag;
      if (state.tags.has(t)) state.tags.delete(t);
      else state.tags.add(t);
      state.visibleLimit = 12;
      renderTags();
      renderCards();
    });
  });
}

// Tier tabs
document.getElementById("tierTabs").querySelectorAll(".tier-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    state.tier = btn.dataset.tier;
    state.visibleLimit = 12;
    document.getElementById("tierTabs").querySelectorAll(".tier-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    renderCards();
  });
});

// Controls
const searchEl = document.getElementById("searchInput");
searchEl.addEventListener("input", e => { state.search = e.target.value; state.visibleLimit = 12; renderCards(); });
document.getElementById("sortSelect").addEventListener("change", e => { state.sort = e.target.value; state.visibleLimit = 12; renderCards(); });
document.getElementById("drawerToggleBtn").addEventListener("click", () => {
  const drawer = document.getElementById("filterDrawer");
  const open = drawer.classList.toggle("open");
  document.getElementById("drawerToggleBtn").setAttribute("aria-expanded", String(open));
  renderCards();
});
document.getElementById("resetBtn").addEventListener("click", () => {
  state.channel = "all"; state.tags.clear(); state.goal = "all"; state.search = ""; state.tier = "all"; state.sort = "newest"; state.window = "all"; state.visibleLimit = 12;
  searchEl.value = "";
  document.getElementById("sortSelect").value = "newest";
  document.getElementById("tierTabs").querySelectorAll(".tier-btn").forEach(b => {
    b.classList.toggle("active", b.dataset.tier === "all");
  });
  renderChannels(); renderGoals(); renderWindowBar(); renderTags(); renderCards();
});

document.getElementById("modalSaveBtn").addEventListener("click", () => {
  if (activeModalVideo) toggleSave(activeModalVideo.video_id);
});
document.getElementById("modalShareBtn").addEventListener("click", e => {
  if (activeModalVideo) copyShareLink(activeModalVideo.video_id, activeModalStart, e.currentTarget);
});

// Theme toggle (Warm Paper Editorial vs Charcoal & Gold)
const themeBtn = document.getElementById("themeBtn");
function applyTheme(isDark) {
  document.body.classList.toggle("dark", isDark);
  themeBtn.textContent = isDark ? "Warm Paper" : "Charcoal Dark";
}
const savedTheme = localStorage.getItem("dailycut-theme") === "dark";
applyTheme(savedTheme);
themeBtn.addEventListener("click", () => {
  const nextDark = !document.body.classList.contains("dark");
  localStorage.setItem("dailycut-theme", nextDark ? "dark" : "light");
  applyTheme(nextDark);
});

// Creators carousel arrows
document.getElementById("chPrev").addEventListener("click", () => {
  document.getElementById("channelsGrid").scrollBy({ left: -500, behavior: "smooth" });
});
document.getElementById("chNext").addEventListener("click", () => {
  document.getElementById("channelsGrid").scrollBy({ left: 500, behavior: "smooth" });
});

// Spotlight / CTA player hooks
document.getElementById("heroWatchBtn").addEventListener("click", () => {
  if (spotlightVideo) openPlayer(spotlightVideo.video_id, 0);
});
document.getElementById("openSpotlightBtn").addEventListener("click", () => {
  if (spotlightVideo) {
    const startSec = spotlightVideo.chapters && spotlightVideo.chapters.length > 1
      ? spotlightVideo.chapters[1].start_time : 0;
    openPlayer(spotlightVideo.video_id, startSec);
  }
});

// Modal close events
document.getElementById("modalCloseBtn").addEventListener("click", closePlayer);
document.getElementById("playerModal").addEventListener("click", e => {
  if (e.target.id === "playerModal") closePlayer();
});

document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    if (document.getElementById("playerModal").classList.contains("open")) {
      closePlayer();
      return;
    }
    if (document.activeElement === searchEl) {
      if (searchEl.value) { searchEl.value = ""; state.search = ""; renderCards(); }
      searchEl.blur();
    }
  } else if (e.key === "/" && document.activeElement !== searchEl && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
    e.preventDefault();
    searchEl.focus();
  }
});

renderHeroAndStats();
renderPodcastBar();
renderChannels();
renderGoals();
renderWindowBar();
renderTags();
updateSavedTab();
renderCards();
renderDiscoveries();
ensureFullFeed();

// Open shared ?v=VIDEO_ID deep links cleanly on load (awaiting full feed if needed)
try {
  const params = new URLSearchParams(window.location.search);
  const deepVid = params.get("v");
  const deepStart = Number(params.get("t") || 0);
  if (deepVid) {
    if (videoById(deepVid)) openPlayer(deepVid, deepStart);
    else ensureFullFeed().then(() => { if (videoById(deepVid)) openPlayer(deepVid, deepStart); });
  }
} catch (_) {}
</script>
</body>
</html>
"""


def trim_video_for_web(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "video_id": v["video_id"],
        "url": v["url"],
        "channel_handle": v["channel_handle"],
        "channel_slug": v["channel_slug"],
        "title": v["title"],
        "upload_date": v["upload_date"],
        "published_at": v["published_at"],
        "duration_seconds": v["duration_seconds"],
        "view_count": v["view_count"],
        "thumbnail": v["thumbnail"],
        "chapters": v.get("chapters", []),
        "tags": v["tags"],
        "goals": v.get("goals", []),
        "demo_start_time": v.get("demo_start_time"),
        "cluster_id": v.get("cluster_id"),
        "score": v["score"],
        "practical_summary": v["practical_summary"],
        "practical_takeaways": v["practical_takeaways"],
        "tools_mentioned": v.get("tools_mentioned", []),
    }


def write_html_dashboard(data: dict[str, Any]) -> None:
    trimmed = [trim_video_for_web(v) for v in data["videos"]]
    (DATA_DIR / "feed.json").write_text(
        json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    newest = sorted(trimmed, key=lambda x: x.get("published_at", x["upload_date"]), reverse=True)[:15]
    top_pool = [v for v in trimmed if v["score"] >= 9 and "sponsored-tool" not in v["tags"]][:10]
    boot_map: dict[str, dict[str, Any]] = {}
    for item in newest + top_pool:
        boot_map.setdefault(item["video_id"], item)

    boot_data = dict(data)
    boot_data["channels"] = [{"channel": b["channel"]} for b in data.get("channels", [])]
    boot_data["videos"] = list(boot_map.values())

    site = data.get("site") or load_site_config()
    site_url = str(site.get("site_url", "https://lindbda.github.io/yt-ai-radar/")).rstrip("/") + "/"
    embedded = json.dumps(boot_data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    page = HTML_TEMPLATE.replace("__DATA_JSON__", embedded)
    page = page.replace("__BRAND_NAME__", html.escape(site.get("brand_name", "First Pour AI")))
    page = page.replace("__TAGLINE__", html.escape(site.get("tagline", "")))
    page = page.replace("__DESCRIPTION__", html.escape(site.get("description", "")))
    page = page.replace("__SITE_URL__", html.escape(site_url))
    page = page.replace("__OG_IMAGE__", html.escape(site_url + "assets/og-preview.jpg"))
    page = page.replace("__CLARITY_ID__", html.escape(site.get("clarity_id", "zl47yyvamd")))
    (BASE_DIR / "index.html").write_text(page, encoding="utf-8")


def main() -> None:
    data = merge_data()
    write_channel_markdowns(data)
    write_executive_digest(data)
    write_html_dashboard(data)
    print(
        f"Built outputs for {data['total_videos']} videos across {len(data['channels'])} channels.\n"
        f"- Dashboard: {BASE_DIR / 'index.html'}\n"
        f"- Digest: {SUMMARIES_DIR / '30-Day-Executive-Digest.md'}\n"
        f"- Channels: {CHANNELS_DIR}"
    )


if __name__ == "__main__":
    main()
