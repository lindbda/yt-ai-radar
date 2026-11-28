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

    all_videos.sort(key=lambda x: (x["score"], x["published_at"]), reverse=True)
    global_avg = sum(v["score"] for v in all_videos) / max(1, len(all_videos))
    prior_m = 5.0
    for ch_block in merged_channels:
        c = ch_block["channel"]
        v_cnt = c["video_count"]
        c["weighted_score"] = round((v_cnt * c["avg_score"] + prior_m * global_avg) / (v_cnt + prior_m), 2)

    merged_channels.sort(
        key=lambda c: (c["channel"]["weighted_score"], c["channel"]["must_watch_count"], c["channel"]["avg_score"]),
        reverse=True,
    )

    canonical = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "cutoff_date": raw["cutoff_date"],
        "days": raw["days"],
        "total_videos": len(all_videos),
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
  <title>YT-AI Radar — Practical AI Video Intelligence</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Geist+Mono:wght@400;500;600&family=Geist:wght@300;400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #000a06;
      --surface: #0a1a14;
      --surface-2: #10241c;
      --surface-3: #161818;
      --border: #183328;
      --border-strong: #275240;
      --text: #ffffff;
      --text-soft: #d9d9d9;
      --muted: #828282;
      --accent: #7affb4;
      --accent-dim: rgba(122, 255, 180, 0.13);
      --accent-border: rgba(122, 255, 180, 0.36);
      --accent-ink: #001a10;
      --coral: #ff6363;
      --coral-dim: rgba(255, 99, 99, 0.13);
      --coral-border: rgba(255, 99, 99, 0.38);
      --amber: #fbbf24;
      --amber-dim: rgba(251, 191, 36, 0.14);
      --amber-border: rgba(251, 191, 36, 0.38);
      --slate: #94a3b8;
      --slate-dim: rgba(148, 163, 184, 0.14);
      --slate-border: rgba(148, 163, 184, 0.32);
      --dock-bg: rgba(10, 26, 20, 0.84);
      --keycap-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08), 0 0 0 1px rgba(255, 255, 255, 0.08), inset 0 -1px 0 rgba(0, 0, 0, 0.45);
      --card-shadow: 0 0 0 1px rgba(122, 255, 180, 0.05) inset, 0 14px 34px rgba(0, 0, 0, 0.48);
      --bloom: radial-gradient(ellipse 80% 420px at 50% -40px, rgba(16, 94, 66, 0.42) 0%, rgba(10, 58, 43, 0.18) 45%, rgba(0, 10, 6, 0) 78%);
    }
    body.light {
      --bg: #f4f5f4;
      --surface: #ffffff;
      --surface-2: #edf2ef;
      --surface-3: #e4ece7;
      --border: #d8e2dc;
      --border-strong: #9cc4b0;
      --text: #18181b;
      --text-soft: #3f3f46;
      --muted: #52525b;
      --accent: #059669;
      --accent-dim: rgba(5, 150, 105, 0.11);
      --accent-border: rgba(5, 150, 105, 0.35);
      --accent-ink: #ffffff;
      --coral: #dc2626;
      --coral-dim: rgba(220, 38, 38, 0.09);
      --coral-border: rgba(220, 38, 38, 0.3);
      --amber: #d97706;
      --amber-dim: rgba(217, 119, 6, 0.11);
      --amber-border: rgba(217, 119, 6, 0.32);
      --slate: #64748b;
      --slate-dim: rgba(100, 116, 139, 0.1);
      --slate-border: rgba(100, 116, 139, 0.28);
      --dock-bg: rgba(255, 255, 255, 0.88);
      --keycap-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 0 0 1px rgba(24, 24, 27, 0.08), 0 1px 2px rgba(0, 0, 0, 0.06);
      --card-shadow: 0 1px 2px rgba(0, 0, 0, 0.05), 0 10px 24px rgba(15, 23, 42, 0.05);
      --bloom: radial-gradient(ellipse 80% 340px at 50% -40px, rgba(16, 185, 129, 0.12) 0%, rgba(236, 253, 245, 0) 75%);
    }

    * { box-sizing: border-box; }
    html, body { max-width: 100%; overflow-x: hidden; }
    body {
      margin: 0;
      font-family: 'Geist', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background-color: var(--bg);
      background-image: var(--bloom);
      background-repeat: no-repeat;
      color: var(--text);
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }
    .mono {
      font-family: 'Geist Mono', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-variant-numeric: tabular-nums;
    }

    .container { max-width: 1360px; margin: 0 auto; padding: 28px 20px 64px; }

    /* Hero Command Header */
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 16px;
      margin-bottom: 24px; padding-bottom: 20px; border-bottom: 1px solid var(--border);
    }
    .eyebrow {
      display: inline-flex; align-items: center; gap: 8px;
      font-size: 0.72rem; font-weight: 500; text-transform: uppercase; letter-spacing: 0.09em;
      color: var(--accent); margin-bottom: 8px;
    }
    .radar-dot {
      width: 8px; height: 8px; border-radius: 999px; background: var(--accent);
      box-shadow: 0 0 0 0 var(--accent-border);
      animation: radarPulse 2.4s infinite;
    }
    @keyframes radarPulse {
      0% { box-shadow: 0 0 0 0 rgba(122, 255, 180, 0.55); }
      70% { box-shadow: 0 0 0 8px rgba(122, 255, 180, 0); }
      100% { box-shadow: 0 0 0 0 rgba(122, 255, 180, 0); }
    }
    h1 {
      margin: 0; font-size: clamp(1.65rem, 2.8vw, 2.25rem); font-weight: 600;
      letter-spacing: -0.035em; line-height: 1.1;
    }
    .subtitle { color: var(--muted); font-size: 0.88rem; margin-top: 8px; }
    .header-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }

    /* Raycast Tactile Keycap Buttons */
    .btn {
      display: inline-flex; align-items: center; gap: 6px;
      background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
      padding: 8px 13px; border-radius: 8px; cursor: pointer;
      font-family: inherit; font-size: 0.82rem; font-weight: 500;
      box-shadow: var(--keycap-shadow); transition: border-color .15s, transform .12s, color .15s;
    }
    .btn:hover { border-color: var(--accent-border); transform: translateY(-1px); }
    .btn-coral:hover { border-color: var(--coral-border); color: var(--coral); }
    .btn-mint {
      background: var(--accent); color: var(--accent-ink); border-color: var(--accent);
      font-weight: 600;
    }
    .btn-mint:hover { opacity: 0.92; border-color: var(--accent); }

    /* Telemetry KPI Strip */
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px;
      margin-bottom: 26px;
    }
    .kpi {
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 15px 17px; box-shadow: var(--card-shadow); position: relative; overflow: hidden;
    }
    .kpi-label {
      color: var(--muted); font-size: 0.7rem; text-transform: uppercase;
      letter-spacing: 0.08em; font-weight: 500;
    }
    .kpi-row { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin-top: 6px; }
    .kpi-val { font-size: 1.65rem; font-weight: 600; letter-spacing: -0.02em; }
    .kpi-sub { font-size: 0.75rem; color: var(--muted); }
    .kpi-bar {
      height: 3px; width: 100%; background: var(--surface-2); border-radius: 999px;
      margin-top: 10px; overflow: hidden;
    }
    .kpi-bar > span { display: block; height: 100%; background: var(--accent); border-radius: 999px; }

    /* Top Channels Leaderboard */
    .section-head {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline;
      gap: 8px; margin-bottom: 12px;
    }
    .section-head h2 {
      margin: 0; font-size: 0.96rem; font-weight: 600; letter-spacing: -0.01em;
      display: flex; align-items: center; gap: 8px;
    }
    .section-head span { font-size: 0.78rem; color: var(--muted); }
    .channels-wrap { position: relative; margin-bottom: 18px; }
    .channels-grid {
      display: flex; gap: 10px; overflow-x: auto; scroll-behavior: smooth;
      scroll-snap-type: x mandatory; padding: 2px 2px 8px;
      scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent;
    }
    .channels-grid::-webkit-scrollbar { height: 5px; }
    .channels-grid::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 999px; }
    .ch-card {
      flex: 0 0 228px; scroll-snap-align: start;
      background: var(--surface); border: 1px solid var(--border); border-radius: 11px;
      padding: 10px 12px 12px; cursor: pointer; position: relative; overflow: hidden; min-width: 0;
      box-shadow: var(--card-shadow);
      transition: border-color .15s, transform .15s;
    }
    .ch-nav-btns { display: inline-flex; gap: 6px; align-items: center; }
    .ch-arrow {
      width: 28px; height: 28px; border-radius: 7px; display: grid; place-items: center;
      background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
      cursor: pointer; font-size: 0.9rem; box-shadow: var(--keycap-shadow);
    }
    .ch-arrow:hover { border-color: var(--accent-border); color: var(--accent); }
    .ch-card:hover { border-color: var(--border-strong); transform: translateY(-2px); }
    .ch-card.active {
      border-color: var(--accent); background: var(--surface-2);
      box-shadow: 0 0 0 1px var(--accent-border), 0 12px 26px rgba(0, 0, 0, 0.35);
    }
    .ch-card.rank-1 { border-color: var(--amber-border); }
    .ch-head {
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      font-weight: 600; font-size: 0.9rem; min-width: 0;
    }
    .ch-name { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }
    .ch-handle-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .ch-rank {
      display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
      font-size: 0.68rem; font-weight: 600; padding: 2px 6px; border-radius: 6px;
      background: var(--surface-2); color: var(--muted); border: 1px solid var(--border);
    }
    .rank-1 .ch-rank { background: var(--amber-dim); color: var(--amber); border-color: var(--amber-border); }
    .rank-2 .ch-rank { background: var(--accent-dim); color: var(--accent); border-color: var(--accent-border); }
    .rank-3 .ch-rank { background: var(--slate-dim); color: var(--text-soft); border-color: var(--slate-border); }
    .ch-meta { color: var(--muted); font-size: 0.72rem; margin-top: 5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ch-tags { color: var(--text-soft); opacity: 0.8; font-size: 0.72rem; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ch-meter {
      position: absolute; left: 0; right: 0; bottom: 0; height: 2px; background: var(--surface-2);
    }
    .ch-meter > span { display: block; height: 100%; background: var(--accent); opacity: 0.75; }

    /* Frosted Glass Command Dock */
    .controls {
      background: var(--dock-bg);
      backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--border); border-radius: 16px;
      padding: 16px; margin-bottom: 18px;
      display: flex; flex-direction: column; gap: 12px;
      box-shadow: var(--card-shadow);
    }
    .controls-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    .search-wrap {
      position: relative; flex: 1; min-width: 220px; display: flex; align-items: center;
    }
    .search-wrap input[type="search"] {
      width: 100%; padding-right: 42px;
    }
    .kbd-hint {
      position: absolute; right: 10px; pointer-events: none;
      font-size: 0.7rem; padding: 1px 6px; border-radius: 5px;
      background: var(--surface); color: var(--muted); border: 1px solid var(--border);
      box-shadow: var(--keycap-shadow);
    }
    input[type="search"], select {
      background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 9px 12px; font-family: inherit; font-size: 0.86rem; outline: none;
      box-shadow: var(--keycap-shadow);
    }
    input[type="search"]:focus, select:focus { border-color: var(--accent-border); }
    .slider-wrap {
      display: inline-flex; align-items: center; gap: 8px; font-size: 0.8rem; color: var(--muted);
      background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px;
      padding: 7px 11px; box-shadow: var(--keycap-shadow);
    }
    .slider-wrap input[type="range"] { accent-color: var(--accent); cursor: pointer; }

    .pill-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .bar-label {
      font-size: 0.7rem; color: var(--muted); font-weight: 500;
      text-transform: uppercase; letter-spacing: 0.08em; margin-right: 4px;
    }
    .pill {
      background: var(--surface-2); color: var(--text-soft); border: 1px solid var(--border);
      padding: 4px 10px; border-radius: 999px; font-family: inherit; font-size: 0.75rem;
      cursor: pointer; font-weight: 500; transition: all .12s;
    }
    .pill:hover { border-color: var(--border-strong); color: var(--text); }
    .pill.active {
      background: var(--accent); color: var(--accent-ink); border-color: var(--accent);
      font-weight: 600;
    }
    .pill.pill-coral.active { background: var(--coral); color: #fff; border-color: var(--coral); }

    .results-info {
      color: var(--muted); font-size: 0.82rem; margin-bottom: 14px;
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    }

    /* Video Signal Cards */
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(410px, 1fr)); gap: 16px; }
    @media (max-width: 520px) { .cards { grid-template-columns: 1fr; } }
    .card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
      overflow: hidden; display: flex; flex-direction: column; box-shadow: var(--card-shadow);
      transition: border-color .15s, transform .15s;
    }
    .card:hover { border-color: var(--border-strong); transform: translateY(-2px); }
    .card-top { display: flex; gap: 13px; padding: 15px 16px 12px; align-items: flex-start; }
    .thumb-wrap { position: relative; flex-shrink: 0; display: block; border-radius: 9px; overflow: hidden; }
    .thumb {
      display: block; width: 132px; height: 74px; object-fit: cover;
      border: 1px solid var(--border); background: var(--surface-2); border-radius: 9px;
    }
    .dur-pill {
      position: absolute; right: 5px; bottom: 5px;
      background: rgba(0, 10, 6, 0.84); color: #ffffff;
      padding: 1px 6px; border-radius: 5px; font-size: 0.67rem; font-weight: 500;
      border: 1px solid rgba(255, 255, 255, 0.14);
    }
    .card-title { margin: 0; font-size: 0.98rem; font-weight: 600; line-height: 1.3; letter-spacing: -0.02em; }
    .card-title a { color: var(--text); text-decoration: none; }
    .card-title a:hover { color: var(--accent); }
    .card-meta {
      color: var(--muted); font-size: 0.73rem; margin-top: 6px;
      display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
    }
    .card-meta strong { color: var(--text-soft); font-weight: 500; }

    .score-badge {
      padding: 3px 8px; border-radius: 6px; font-weight: 600; font-size: 0.74rem;
      display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
    }
    .score-apex { background: var(--accent); color: var(--accent-ink); border: 1px solid var(--accent); }
    .score-high { background: var(--accent-dim); color: var(--accent); border: 1px solid var(--accent-border); }
    .score-mid { background: var(--amber-dim); color: var(--amber); border: 1px solid var(--amber-border); }
    .score-low { background: var(--slate-dim); color: var(--slate); border: 1px solid var(--slate-border); }

    .card-body { padding: 0 16px 16px; display: flex; flex-direction: column; gap: 11px; flex: 1; }

    /* Visual 4-part Rubric Telemetry Strip */
    .rubric-bar {
      display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
      font-size: 0.7rem; color: var(--muted);
      background: var(--surface-2); border: 1px solid var(--border);
      padding: 7px 10px; border-radius: 8px;
    }
    .rubric-metric { display: inline-flex; align-items: center; gap: 5px; }
    .pips { display: inline-flex; gap: 2px; }
    .pip { width: 6px; height: 6px; border-radius: 2px; background: var(--border-strong); }
    .pip.on { background: var(--accent); }
    .basis-tag {
      margin-left: auto; font-weight: 500; color: var(--accent);
      font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.04em;
    }
    .basis-meta { color: var(--muted); }

    .summary { font-size: 0.87rem; margin: 0; color: var(--text-soft); line-height: 1.52; }
    .takeaways { margin: 0; padding-left: 17px; font-size: 0.81rem; color: var(--muted); }
    .takeaways li { margin-bottom: 4px; }
    .tag-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: auto; }
    .tag {
      font-size: 0.71rem; background: var(--surface-2); border: 1px solid var(--border);
      color: var(--text-soft); padding: 2px 8px; border-radius: 999px; cursor: pointer;
      transition: border-color .12s, color .12s;
    }
    .tag:hover { border-color: var(--accent-border); color: var(--accent); }
    .tag.tag-sponsored {
      background: var(--coral-dim); border-color: var(--coral-border); color: var(--coral);
    }

    .chapters { border-top: 1px solid var(--border); padding-top: 9px; }
    .chapters summary { cursor: pointer; font-size: 0.76rem; color: var(--muted); font-weight: 500; }
    .chapters summary:hover { color: var(--accent); }
    .chap-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .chap-link {
      font-size: 0.72rem; text-decoration: none; color: var(--text-soft);
      background: var(--surface-2); border: 1px solid var(--border); padding: 3px 8px; border-radius: 6px;
    }
    .chap-link:hover { border-color: var(--accent-border); color: var(--accent); }

    .rubric-legend {
      margin-top: 28px; padding: 15px 18px; background: var(--surface); border: 1px solid var(--border);
      border-radius: 14px; font-size: 0.82rem; color: var(--muted);
      display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px;
    }
    .rubric-legend strong { color: var(--text-soft); }
    .design-stamp { font-size: 0.72rem; color: var(--muted); opacity: 0.85; }
  </style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <div class="eyebrow mono" id="eyebrowLine"><span class="radar-dot"></span><span>SIGNAL STREAM // LOADING</span></div>
      <h1>YT-AI Practical Video Radar</h1>
      <div class="subtitle" id="metaLine"></div>
    </div>
    <div class="header-actions">
      <a class="btn" href="./landing-v1.html" style="text-decoration:none;">Landing Concepts</a>
      <button class="btn btn-coral" id="resetBtn">Reset Filters</button>
      <button class="btn" id="themeBtn">Light / Dark</button>
    </div>
  </header>

  <section class="kpis" id="kpis"></section>

  <div class="section-head">
    <h2>Top Channels <span class="mono" style="font-size:0.72rem;color:var(--accent);font-weight:500;">BAYESIAN M=5</span></h2>
    <div style="display:flex;align-items:center;gap:10px;">
      <span>Scroll or click a creator to filter</span>
      <div class="ch-nav-btns">
        <button class="ch-arrow" id="chPrev" aria-label="Scroll channels left">‹</button>
        <button class="ch-arrow" id="chNext" aria-label="Scroll channels right">›</button>
      </div>
    </div>
  </div>
  <div class="channels-wrap">
    <section class="channels-grid" id="channelsGrid"></section>
  </div>

  <section class="controls">
    <div class="controls-row">
      <div class="search-wrap">
        <input type="search" id="searchInput" placeholder="Search titles, summaries, tools, prompts..." />
        <kbd class="kbd-hint mono">/</kbd>
      </div>
      <select id="verdictSelect">
        <option value="all">All Verdicts</option>
        <option value="Must-Watch">Must-Watch (8–10)</option>
        <option value="Useful Skim">Useful Skim (5–7)</option>
        <option value="Skip / Light">Skip / Light (1–4)</option>
      </select>
      <select id="sortSelect">
        <option value="score">Sort: Highest Score</option>
        <option value="newest">Sort: Newest First</option>
        <option value="views">Sort: Most Views</option>
        <option value="shortest">Sort: Shortest Duration</option>
      </select>
      <label class="slider-wrap mono">
        MIN <strong id="minScoreVal" style="color:var(--accent);">1</strong>
        <input type="range" id="minScoreRange" min="1" max="10" value="1" />
      </label>
    </div>
    <div class="pill-bar" id="windowBar"></div>
    <div class="pill-bar" id="platformBar"></div>
    <div class="pill-bar" id="tagBar"></div>
  </section>

  <div class="results-info">
    <span class="mono" id="resultsCount"></span>
    <span>Click any channel card or #tag pill to filter</span>
  </div>

  <section class="cards" id="cardsGrid"></section>

  <section class="rubric-legend">
    <div>
      <strong>Tightened Rubric (1–10):</strong>
      Actionability (0–3) + Signal (0–3; sponsored capped at 2) + Live Proof (0–2) + Shelf Life (0–2).
      <strong>8–10 Must-Watch</strong> · <strong>5–7 Useful Skim</strong> · <strong>1–4 Skip / Light</strong>.
    </div>
    <div class="design-stamp mono">Bioluminescent Command Radar · Geist + Metaview + Raycast</div>
  </section>
</div>

<script id="ytData" type="application/json">__DATA_JSON__</script>
<script>
const DATA = JSON.parse(document.getElementById("ytData").textContent);

const state = {
  channel: "all",
  tags: new Set(),
  search: "",
  verdict: "all",
  minScore: 1,
  sort: "score",
  window: "all"
};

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

function esc(str) {
  return String(str).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function pipsHtml(val, max) {
  let out = '<span class="pips">';
  for (let i = 1; i <= max; i++) out += `<span class="pip ${i <= val ? 'on' : ''}"></span>`;
  return out + '</span>';
}

function renderHeader() {
  document.getElementById("eyebrowLine").innerHTML =
    `<span class="radar-dot"></span><span>SIGNAL STREAM // ${DATA.channels.length} CHANNELS · ${DATA.total_videos} VIDEOS · ${DATA.days}D WINDOW</span>`;
  document.getElementById("metaLine").textContent =
    `Coverage ${DATA.cutoff_date} → ${DATA.generated_at.slice(0,10)} · Daily 5:00 PM PT automated cloud sync`;

  const mustWatch = DATA.videos.filter(v => v.score >= 8).length;
  const mwPct = Math.round((mustWatch / Math.max(1, DATA.total_videos)) * 100);
  const avg = (DATA.videos.reduce((a,b) => a + b.score, 0) / Math.max(1, DATA.total_videos)).toFixed(1);
  const deepAnalyzed = DATA.videos.filter(v => v.source_basis.includes("Video") || v.source_basis.includes("Chapters") || v.source_basis.includes("Transcript")).length;
  const deepPct = Math.round((deepAnalyzed / Math.max(1, DATA.total_videos)) * 100);

  document.getElementById("kpis").innerHTML = `
    <div class="kpi">
      <div class="kpi-label mono">Videos Analyzed</div>
      <div class="kpi-row"><div class="kpi-val mono">${DATA.total_videos}</div><span class="kpi-sub mono">${DATA.channels.length} channels</span></div>
      <div class="kpi-bar"><span style="width:100%"></span></div>
    </div>
    <div class="kpi">
      <div class="kpi-label mono">Must-Watch (8–10)</div>
      <div class="kpi-row"><div class="kpi-val mono" style="color:var(--accent)">${mustWatch}</div><span class="kpi-sub mono">${mwPct}% of stream</span></div>
      <div class="kpi-bar"><span style="width:${mwPct}%"></span></div>
    </div>
    <div class="kpi">
      <div class="kpi-label mono">Avg Usefulness</div>
      <div class="kpi-row"><div class="kpi-val mono">${avg}</div><span class="kpi-sub mono">/ 10.0 rubric</span></div>
      <div class="kpi-bar"><span style="width:${Math.round(Number(avg) * 10)}%"></span></div>
    </div>
    <div class="kpi">
      <div class="kpi-label mono">Deep Video / Chapters</div>
      <div class="kpi-row"><div class="kpi-val mono">${deepAnalyzed}</div><span class="kpi-sub mono">${deepPct}% verified</span></div>
      <div class="kpi-bar"><span style="width:${deepPct}%"></span></div>
    </div>
  `;
}

function renderChannels() {
  const el = document.getElementById("channelsGrid");
  const ranked = [...DATA.channels].sort((a, b) =>
    (b.channel.weighted_score ?? b.channel.avg_score) - (a.channel.weighted_score ?? a.channel.avg_score) ||
    b.channel.must_watch_count - a.channel.must_watch_count ||
    b.channel.avg_score - a.channel.avg_score
  );
  el.innerHTML = ranked.map((block, idx) => {
    const rank = idx + 1;
    const rankPad = String(rank).padStart(2, "0");
    const c = block.channel;
    const wScore = c.weighted_score ?? c.avg_score;
    const chCls = wScore >= 7.7 ? "score-high" : (wScore >= 5.5 ? "score-mid" : "score-low");
    const active = state.channel === c.slug ? "active" : "";
    const rankCls = rank <= 3 ? `rank-${rank}` : "";
    const vidWord = c.video_count === 1 ? "vid" : "vids";
    const mwRatio = Math.round((c.must_watch_count / Math.max(1, c.video_count)) * 100);
    return `
      <div class="ch-card ${rankCls} ${active}" data-slug="${esc(c.slug)}" title="${esc(c.handle)} · Weighted ${wScore.toFixed(2)} (Raw avg ${c.avg_score.toFixed(2)}/10)">
        <div class="ch-head">
          <span class="ch-name"><span class="ch-rank mono">${rankPad}</span><span class="ch-handle-text">${esc(c.handle)}</span></span>
          <span class="score-badge mono ${chCls}">${wScore.toFixed(2)}</span>
        </div>
        <div class="ch-meta mono">${c.video_count} ${vidWord} · ${c.must_watch_count} Must-Watch · avg ${c.avg_score.toFixed(2)}</div>
        <div class="ch-tags mono">${c.top_tags.slice(0,3).map(t => '#'+t).join(' ')}</div>
        <div class="ch-meter"><span style="width:${mwRatio}%"></span></div>
      </div>
    `;
  }).join("");

  el.querySelectorAll(".ch-card").forEach(card => {
    card.addEventListener("click", () => {
      const slug = card.dataset.slug;
      state.channel = state.channel === slug ? "all" : slug;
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
  ["7d", "Last 7 Days"],
  ["14d", "Last 14 Days"]
];

function renderWindowBar() {
  const bar = document.getElementById("windowBar");
  bar.innerHTML = `<span class="bar-label mono">Published</span>` +
    WINDOWS.map(([key, label]) => {
      const cnt = DATA.videos.filter(v => inTimeWindow(v, key)).length;
      const active = state.window === key ? "active" : "";
      return `<button class="pill mono ${active}" data-win="${key}">${label} (${cnt})</button>`;
    }).join("");

  bar.querySelectorAll(".pill").forEach(btn => {
    btn.addEventListener("click", () => {
      state.window = btn.dataset.win;
      renderWindowBar();
      renderCards();
    });
  });
}

function renderTags() {
  const counts = {};
  DATA.videos.forEach(v => v.tags.forEach(t => counts[t] = (counts[t] || 0) + 1));

  const pBar = document.getElementById("platformBar");
  pBar.innerHTML = `<span class="bar-label mono">Platforms</span>` +
    PLATFORM_TAGS.filter(t => counts[t]).map(tag => {
      const active = state.tags.has(tag) ? "active" : "";
      return `<button class="pill mono ${active}" data-tag="${esc(tag)}">#${esc(tag)} (${counts[tag]})</button>`;
    }).join("");

  const topicSorted = Object.entries(counts)
    .filter(([t]) => !PLATFORM_TAGS.includes(t))
    .sort((a,b) => b[1] - a[1]);

  const bar = document.getElementById("tagBar");
  bar.innerHTML = `<span class="bar-label mono">Topics</span>` +
    topicSorted.map(([tag, cnt]) => {
      const active = state.tags.has(tag) ? "active" : "";
      const coralCls = tag === "sponsored-tool" ? "pill-coral" : "";
      return `<button class="pill mono ${coralCls} ${active}" data-tag="${esc(tag)}">#${esc(tag)} (${cnt})</button>`;
    }).join("");

  [pBar, bar].forEach(container => {
    container.querySelectorAll(".pill").forEach(btn => {
      btn.addEventListener("click", () => {
        const t = btn.dataset.tag;
        if (state.tags.has(t)) state.tags.delete(t);
        else state.tags.add(t);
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
    if (state.verdict !== "all" && v.verdict !== state.verdict) return false;
    if (v.score < state.minScore) return false;
    if (state.tags.size > 0 && ![...state.tags].every(t => v.tags.includes(t))) return false;
    if (q) {
      const hay = [v.title, v.channel_handle, v.practical_summary, ...v.practical_takeaways, ...v.tools_mentioned, ...v.tags].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (state.sort === "score") list.sort((a,b) => b.score - a.score || b.published_at.localeCompare(a.published_at));
  else if (state.sort === "newest") list.sort((a,b) => b.published_at.localeCompare(a.published_at));
  else if (state.sort === "views") list.sort((a,b) => b.view_count - a.view_count);
  else if (state.sort === "shortest") list.sort((a,b) => a.duration_seconds - b.duration_seconds);

  document.getElementById("resultsCount").textContent = `SHOWING ${list.length} OF ${DATA.total_videos} SIGNALS`;

  const grid = document.getElementById("cardsGrid");
  grid.innerHTML = list.map(v => {
    const scoreCls = v.score === 10 ? "score-apex" : (v.score >= 8 ? "score-high" : (v.score >= 5 ? "score-mid" : "score-low"));
    const r = v.rubric;
    const isMetaOnly = v.source_basis === "Title + Resource Links";
    const chaptersHtml = v.chapters && v.chapters.length ? `
      <details class="chapters">
        <summary class="mono">Chapters (${v.chapters.length})</summary>
        <div class="chap-list">
          ${v.chapters.map(c => `<a class="chap-link mono" href="${esc(v.url)}&t=${c.start_time}s" target="_blank" rel="noopener">${fmtTime(c.start_time)} · ${esc(c.title)}</a>`).join("")}
        </div>
      </details>` : "";

    return `
      <article class="card">
        <div class="card-top">
          <a class="thumb-wrap" href="${esc(v.url)}" target="_blank" rel="noopener">
            <img class="thumb" src="${esc(v.thumbnail)}" alt="" loading="lazy" />
            <span class="dur-pill mono">${fmtTime(v.duration_seconds)}</span>
          </a>
          <div style="flex:1;min-width:0;">
            <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;">
              <h3 class="card-title"><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a></h3>
              <span class="score-badge mono ${scoreCls}">${v.score}/10</span>
            </div>
            <div class="card-meta mono">
              <strong>${esc(v.channel_handle)}</strong>
              <span>· ${esc(v.upload_date)}</span>
              <span>· ${fmtViews(v.view_count)} views</span>
            </div>
          </div>
        </div>
        <div class="card-body">
          <div class="rubric-bar mono">
            <span class="rubric-metric">ACT ${pipsHtml(r.actionability, 3)} ${r.actionability}/3</span>
            <span class="rubric-metric">SIG ${pipsHtml(r.signal, 3)} ${r.signal}/3</span>
            <span class="rubric-metric">DEMO ${pipsHtml(r.demo_proof, 2)} ${r.demo_proof}/2</span>
            <span class="rubric-metric">SHELF ${pipsHtml(r.shelf_life, 2)} ${r.shelf_life}/2</span>
            <span class="basis-tag ${isMetaOnly ? 'basis-meta' : ''}">${esc(v.source_basis)}</span>
          </div>
          <p class="summary">${esc(v.practical_summary)}</p>
          <ul class="takeaways">
            ${v.practical_takeaways.map(t => `<li>${esc(t)}</li>`).join("")}
          </ul>
          <div class="tag-row">
            ${v.tags.map(t => `<span class="tag mono ${t === 'sponsored-tool' ? 'tag-sponsored' : ''}" data-tag="${esc(t)}">#${esc(t)}</span>`).join("")}
          </div>
          ${chaptersHtml}
        </div>
      </article>
    `;
  }).join("");

  grid.querySelectorAll(".tag").forEach(el => {
    el.addEventListener("click", () => {
      const t = el.dataset.tag;
      if (state.tags.has(t)) state.tags.delete(t);
      else state.tags.add(t);
      renderTags();
      renderCards();
    });
  });
}

const searchEl = document.getElementById("searchInput");
searchEl.addEventListener("input", e => { state.search = e.target.value; renderCards(); });
document.getElementById("verdictSelect").addEventListener("change", e => { state.verdict = e.target.value; renderCards(); });
document.getElementById("sortSelect").addEventListener("change", e => { state.sort = e.target.value; renderCards(); });
document.getElementById("minScoreRange").addEventListener("input", e => {
  state.minScore = Number(e.target.value);
  document.getElementById("minScoreVal").textContent = e.target.value;
  renderCards();
});
document.getElementById("resetBtn").addEventListener("click", () => {
  state.channel = "all"; state.tags.clear(); state.search = ""; state.verdict = "all"; state.minScore = 1; state.sort = "score"; state.window = "all";
  searchEl.value = "";
  document.getElementById("verdictSelect").value = "all";
  document.getElementById("sortSelect").value = "score";
  document.getElementById("minScoreRange").value = "1";
  document.getElementById("minScoreVal").textContent = "1";
  renderChannels(); renderWindowBar(); renderTags(); renderCards();
});
document.getElementById("themeBtn").addEventListener("click", () => document.body.classList.toggle("light"));
document.getElementById("chPrev").addEventListener("click", () => {
  document.getElementById("channelsGrid").scrollBy({ left: -480, behavior: "smooth" });
});
document.getElementById("chNext").addEventListener("click", () => {
  document.getElementById("channelsGrid").scrollBy({ left: 480, behavior: "smooth" });
});
document.addEventListener("keydown", e => {
  if (e.key === "/" && document.activeElement !== searchEl && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
    e.preventDefault();
    searchEl.focus();
  } else if (e.key === "Escape" && document.activeElement === searchEl) {
    if (searchEl.value) { searchEl.value = ""; state.search = ""; renderCards(); }
    searchEl.blur();
  }
});

renderHeader();
renderChannels();
renderWindowBar();
renderTags();
renderCards();
</script>
</body>
</html>
"""


def write_html_dashboard(data: dict[str, Any]) -> None:
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = HTML_TEMPLATE.replace("__DATA_JSON__", embedded)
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
