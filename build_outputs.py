"""Build canonical JSON, per-channel Markdown summaries, executive digest, and interactive HTML dashboard."""

from __future__ import annotations

import datetime as dt
import html
import json
import pathlib
import re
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
    """Attach clean AI platform tags (#claude, #chatgpt, #gemini, #grok) and normalized topic tags."""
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
    merged_channels.sort(
        key=lambda c: (c["channel"]["avg_score"], c["channel"]["must_watch_count"], c["channel"]["video_count"]),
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
        "| Channel | Videos | Must-Watch (8–10) | Avg Score | Primary Focus Tags |",
        "| :--- | :---: | :---: | :---: | :--- |",
    ]
    for ch_block in data["channels"]:
        ch = ch_block["channel"]
        tags_str = ", ".join(f"`#{t}`" for t in ch["top_tags"][:4])
        lines.append(
            f"| [{ch['handle']}]({ch['channel_url']}) | {ch['video_count']} | {ch['must_watch_count']} | {ch['avg_score']} | {tags_str} |"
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
  <title>YT-AI Radar — 30-Day Practical AI Video Dashboard</title>
  <style>
    :root {
      --bg: #0b0f17;
      --surface: #121826;
      --surface-2: #192235;
      --border: #25314a;
      --text: #e8eefc;
      --muted: #98a6c4;
      --accent: #60a5fa;
      --accent-2: #a78bfa;
      --good: #34d399;
      --mid: #fbbf24;
      --low: #94a3b8;
      --shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
    }
    body.light {
      --bg: #f4f6fb;
      --surface: #ffffff;
      --surface-2: #eef2fa;
      --border: #d7dfef;
      --text: #0f172a;
      --muted: #475569;
      --accent: #2563eb;
      --accent-2: #7c3aed;
      --good: #059669;
      --mid: #d97706;
      --low: #64748b;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container { max-width: 1360px; margin: 0 auto; padding: 24px 20px 60px; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 16px;
      margin-bottom: 22px; padding-bottom: 18px; border-bottom: 1px solid var(--border);
    }
    h1 { margin: 0; font-size: 1.65rem; letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); font-size: 0.92rem; margin-top: 4px; }
    .btn {
      background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
      padding: 8px 14px; border-radius: 10px; cursor: pointer; font-size: 0.86rem; font-weight: 600;
    }
    .btn:hover { border-color: var(--accent); }
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px;
      margin-bottom: 22px;
    }
    .kpi {
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 14px 16px; box-shadow: var(--shadow);
    }
    .kpi-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.06em; }
    .kpi-val { font-size: 1.55rem; font-weight: 700; margin-top: 4px; }
    .channels-section-head {
      display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 10px;
    }
    .channels-section-head h2 { margin: 0; font-size: 1rem; letter-spacing: 0.02em; }
    .channels-section-head span { font-size: 0.8rem; color: var(--muted); }
    .channels-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px;
      margin-bottom: 22px;
    }
    .ch-card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
      padding: 12px 14px; cursor: pointer; transition: border-color .15s, transform .15s;
      position: relative;
    }
    .ch-card:hover { border-color: var(--accent); transform: translateY(-1px); }
    .ch-card.active { border-color: var(--accent); background: var(--surface-2); }
    .ch-card.rank-1 { border-color: rgba(251, 191, 36, 0.55); }
    .ch-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-weight: 700; font-size: 0.95rem; }
    .ch-rank {
      display: inline-flex; align-items: center; justify-content: center;
      font-size: 0.72rem; font-weight: 800; padding: 2px 7px; border-radius: 999px;
      background: var(--surface-2); color: var(--muted); border: 1px solid var(--border);
      margin-right: 4px;
    }
    .rank-1 .ch-rank { background: rgba(251, 191, 36, 0.2); color: #fbbf24; border-color: rgba(251, 191, 36, 0.5); }
    .rank-2 .ch-rank { background: rgba(148, 163, 184, 0.2); color: #cbd5e1; border-color: rgba(148, 163, 184, 0.5); }
    .rank-3 .ch-rank { background: rgba(217, 119, 6, 0.2); color: #f59e0b; border-color: rgba(217, 119, 6, 0.5); }
    .ch-meta { color: var(--muted); font-size: 0.8rem; margin-top: 4px; }
    .controls {
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 16px; margin-bottom: 20px; display: flex; flex-direction: column; gap: 12px;
    }
    .controls-row { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
    input[type="search"], select {
      background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 10px; padding: 9px 12px; font-size: 0.9rem; outline: none;
    }
    input[type="search"] { flex: 1; min-width: 240px; }
    .slider-wrap { display: flex; align-items: center; gap: 8px; font-size: 0.86rem; color: var(--muted); }
    .pill-bar { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
    .pill {
      background: var(--surface-2); color: var(--muted); border: 1px solid var(--border);
      padding: 5px 11px; border-radius: 999px; font-size: 0.78rem; cursor: pointer; font-weight: 600;
    }
    .pill.active { background: var(--accent); color: #fff; border-color: var(--accent); }
    .results-info { color: var(--muted); font-size: 0.88rem; margin-bottom: 12px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(410px, 1fr)); gap: 16px; }
    @media (max-width: 520px) { .cards { grid-template-columns: 1fr; } }
    .card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
      overflow: hidden; display: flex; flex-direction: column; box-shadow: var(--shadow);
    }
    .card.is-watched { opacity: 0.58; }
    .watch-btn {
      background: var(--surface-2); color: var(--muted); border: 1px solid var(--border);
      padding: 2px 8px; border-radius: 999px; font-size: 0.72rem; cursor: pointer; font-weight: 600;
    }
    .watch-btn.watched { background: rgba(52, 211, 153, 0.16); color: var(--good); border-color: rgba(52, 211, 153, 0.45); }
    .card-top { display: flex; gap: 12px; padding: 14px 16px 10px; align-items: flex-start; }
    .thumb {
      width: 126px; height: 72px; object-fit: cover; border-radius: 8px; flex-shrink: 0;
      border: 1px solid var(--border); background: var(--surface-2);
    }
    .card-title { margin: 0; font-size: 1rem; line-height: 1.32; }
    .card-title a { color: var(--text); text-decoration: none; }
    .card-title a:hover { color: var(--accent); text-decoration: underline; }
    .card-meta { color: var(--muted); font-size: 0.78rem; margin-top: 5px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .score-badge {
      padding: 3px 9px; border-radius: 999px; font-weight: 800; font-size: 0.78rem;
      display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
    }
    .score-high { background: rgba(52, 211, 153, 0.16); color: var(--good); border: 1px solid rgba(52, 211, 153, 0.4); }
    .score-mid { background: rgba(251, 191, 36, 0.16); color: var(--mid); border: 1px solid rgba(251, 191, 36, 0.4); }
    .score-low { background: rgba(148, 163, 184, 0.16); color: var(--low); border: 1px solid rgba(148, 163, 184, 0.35); }
    .card-body { padding: 0 16px 16px; display: flex; flex-direction: column; gap: 10px; flex: 1; }
    .rubric-bar {
      display: flex; flex-wrap: wrap; gap: 8px; font-size: 0.74rem; color: var(--muted);
      background: var(--surface-2); padding: 6px 10px; border-radius: 8px;
    }
    .basis-tag { margin-left: auto; font-weight: 600; color: var(--accent-2); }
    .summary { font-size: 0.89rem; margin: 0; color: var(--text); }
    .takeaways { margin: 0; padding-left: 18px; font-size: 0.84rem; color: var(--muted); }
    .takeaways li { margin-bottom: 3px; }
    .tag-row { display: flex; flex-wrap: wrap; gap: 6px; }
    .tag { font-size: 0.74rem; background: var(--surface-2); border: 1px solid var(--border); color: var(--accent); padding: 2px 8px; border-radius: 999px; cursor: pointer; }
    .chapters { border-top: 1px solid var(--border); padding-top: 8px; }
    .chapters summary { cursor: pointer; font-size: 0.8rem; color: var(--muted); font-weight: 600; }
    .chap-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .chap-link {
      font-size: 0.74rem; text-decoration: none; color: var(--text);
      background: var(--surface-2); border: 1px solid var(--border); padding: 3px 8px; border-radius: 7px;
    }
    .chap-link:hover { border-color: var(--accent); color: var(--accent); }
    .rubric-legend {
      margin-top: 26px; padding: 14px 16px; background: var(--surface); border: 1px solid var(--border);
      border-radius: 12px; font-size: 0.84rem; color: var(--muted);
    }
  </style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>YT-AI Practical Video Radar</h1>
      <div class="subtitle" id="metaLine"></div>
    </div>
    <div style="display:flex;gap:8px;align-items:center;">
      <button class="btn" id="resetBtn">Reset Filters</button>
      <button class="btn" id="themeBtn">Toggle Light/Dark</button>
    </div>
  </header>

  <section class="kpis" id="kpis"></section>
  <div class="channels-section-head">
    <h2>Top Channels</h2>
    <span>Ranked highest to lowest by average usefulness rating</span>
  </div>
  <section class="channels-grid" id="channelsGrid"></section>

  <section class="controls">
    <div class="controls-row">
      <input type="search" id="searchInput" placeholder="Search titles, summaries, takeaways, tools (e.g. Claude Code, Grok Bot, MCP, Skills)..." />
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
      <label class="slider-wrap">
        Min Score: <strong id="minScoreVal">1</strong>
        <input type="range" id="minScoreRange" min="1" max="10" value="1" />
      </label>
      <label class="slider-wrap" style="cursor:pointer;">
        <input type="checkbox" id="hideWatchedChk" />
        Hide Watched
      </label>
    </div>
    <div class="pill-bar" id="windowBar"></div>
    <div class="pill-bar" id="platformBar"></div>
    <div class="pill-bar" id="tagBar"></div>
  </section>

  <div class="results-info">
    <span id="resultsCount"></span>
    <span>Click any channel card or tag pill to filter</span>
  </div>

  <section class="cards" id="cardsGrid"></section>

  <section class="rubric-legend">
    <strong>Usefulness Rubric (1–10, Tightened):</strong>
    Practical Actionability (0–3: 3 = complete copyable workflow) + Signal-to-Noise (0–3: sponsored demos capped at 2) + Live Proof / Demo (0–2) + Shelf Life / Reuse (0–2).
    <strong>8–10 Must-Watch</strong> · <strong>5–7 Useful Skim</strong> · <strong>1–4 Skip / Light</strong>.
  </section>
</div>

<script id="ytData" type="application/json">__DATA_JSON__</script>
<script>
const DATA = JSON.parse(document.getElementById("ytData").textContent);

const WATCHED_KEY = "yt_ai_watched_v1";
const watchedSet = new Set(JSON.parse(localStorage.getItem(WATCHED_KEY) || "[]"));

const state = {
  channel: "all",
  tags: new Set(),
  search: "",
  verdict: "all",
  minScore: 1,
  sort: "score",
  window: "all",
  hideWatched: false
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

function esc(str) {
  return String(str).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function renderHeader() {
  document.getElementById("metaLine").textContent =
    `Window: ${DATA.cutoff_date} to ${DATA.generated_at.slice(0,10)} (${DATA.days} days) · ${DATA.total_videos} full-length videos across ${DATA.channels.length} channels`;

  const mustWatch = DATA.videos.filter(v => v.score >= 8).length;
  const avg = (DATA.videos.reduce((a,b) => a + b.score, 0) / DATA.videos.length).toFixed(1);
  const withTranscriptOrChaps = DATA.videos.filter(v => v.source_basis.includes("Chapters") || v.source_basis.includes("Transcript")).length;

  document.getElementById("kpis").innerHTML = `
    <div class="kpi"><div class="kpi-label">Videos Analyzed</div><div class="kpi-val">${DATA.total_videos}</div></div>
    <div class="kpi"><div class="kpi-label">Must-Watch (8–10)</div><div class="kpi-val" style="color:var(--good)">${mustWatch}</div></div>
    <div class="kpi"><div class="kpi-label">Avg Usefulness</div><div class="kpi-val">${avg} / 10</div></div>
    <div class="kpi"><div class="kpi-label">With Chapters / Transcript</div><div class="kpi-val">${withTranscriptOrChaps} / ${DATA.total_videos}</div></div>
  `;
}

function renderChannels() {
  const el = document.getElementById("channelsGrid");
  const ranked = [...DATA.channels].sort((a, b) =>
    b.channel.avg_score - a.channel.avg_score ||
    b.channel.must_watch_count - a.channel.must_watch_count ||
    b.channel.video_count - a.channel.video_count
  );
  el.innerHTML = ranked.map((block, idx) => {
    const rank = idx + 1;
    const c = block.channel;
    const active = state.channel === c.slug ? "active" : "";
    const rankCls = rank <= 3 ? `rank-${rank}` : "";
    return `
      <div class="ch-card ${rankCls} ${active}" data-slug="${esc(c.slug)}">
        <div class="ch-head">
          <span><span class="ch-rank">#${rank}</span>${esc(c.handle)}</span>
          <span class="score-badge score-high">${c.avg_score.toFixed(2)}/10</span>
        </div>
        <div class="ch-meta">${c.video_count} videos · ${c.must_watch_count} Must-Watch</div>
        <div class="ch-meta">${c.top_tags.slice(0,3).map(t => '#'+t).join(' ')}</div>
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
  bar.innerHTML = `<span style="font-size:0.8rem;color:var(--muted);font-weight:600;">Published:</span>` +
    WINDOWS.map(([key, label]) => {
      const cnt = DATA.videos.filter(v => inTimeWindow(v, key)).length;
      const active = state.window === key ? "active" : "";
      return `<button class="pill ${active}" data-win="${key}">${label} (${cnt})</button>`;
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
  pBar.innerHTML = `<span style="font-size:0.8rem;color:var(--muted);font-weight:600;">AI Platforms:</span>` +
    PLATFORM_TAGS.filter(t => counts[t]).map(tag => {
      const active = state.tags.has(tag) ? "active" : "";
      return `<button class="pill ${active}" data-tag="${esc(tag)}">#${esc(tag)} (${counts[tag]})</button>`;
    }).join("");

  const topicSorted = Object.entries(counts)
    .filter(([t]) => !PLATFORM_TAGS.includes(t))
    .sort((a,b) => b[1] - a[1]);

  const bar = document.getElementById("tagBar");
  bar.innerHTML = `<span style="font-size:0.8rem;color:var(--muted);font-weight:600;">Topics:</span>` +
    topicSorted.map(([tag, cnt]) => {
      const active = state.tags.has(tag) ? "active" : "";
      return `<button class="pill ${active}" data-tag="${esc(tag)}">#${esc(tag)} (${cnt})</button>`;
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
    if (state.hideWatched && watchedSet.has(v.video_id)) return false;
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

  document.getElementById("resultsCount").textContent = `Showing ${list.length} of ${DATA.total_videos} videos`;

  const grid = document.getElementById("cardsGrid");
  grid.innerHTML = list.map(v => {
    const scoreCls = v.score >= 8 ? "score-high" : (v.score >= 5 ? "score-mid" : "score-low");
    const r = v.rubric;
    const chaptersHtml = v.chapters && v.chapters.length ? `
      <details class="chapters">
        <summary>Jump to Chapters (${v.chapters.length})</summary>
        <div class="chap-list">
          ${v.chapters.map(c => `<a class="chap-link" href="${esc(v.url)}&t=${c.start_time}s" target="_blank" rel="noopener">${fmtTime(c.start_time)} · ${esc(c.title)}</a>`).join("")}
        </div>
      </details>` : "";

    const isWatched = watchedSet.has(v.video_id);
    return `
      <article class="card ${isWatched ? "is-watched" : ""}">
        <div class="card-top">
          <a href="${esc(v.url)}" target="_blank" rel="noopener">
            <img class="thumb" src="${esc(v.thumbnail)}" alt="" loading="lazy" />
          </a>
          <div style="flex:1;min-width:0;">
            <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;">
              <h3 class="card-title"><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a></h3>
              <span class="score-badge ${scoreCls}">${v.score}/10</span>
            </div>
            <div class="card-meta">
              <strong>${esc(v.channel_handle)}</strong>
              <span>· ${esc(v.upload_date)}</span>
              <span>· ${esc(v.duration_label)}</span>
              <span>· ${v.view_count.toLocaleString()} views</span>
              <button class="watch-btn ${isWatched ? "watched" : ""}" data-vid="${esc(v.video_id)}">${isWatched ? "✓ Watched" : "Mark Watched"}</button>
            </div>
          </div>
        </div>
        <div class="card-body">
          <div class="rubric-bar">
            <span>Act ${r.actionability}/3</span>
            <span>Sig ${r.signal}/3</span>
            <span>Demo ${r.demo_proof}/2</span>
            <span>Shelf ${r.shelf_life}/2</span>
            <span class="basis-tag">${esc(v.source_basis)}</span>
          </div>
          <p class="summary">${esc(v.practical_summary)}</p>
          <ul class="takeaways">
            ${v.practical_takeaways.map(t => `<li>${esc(t)}</li>`).join("")}
          </ul>
          <div class="tag-row">
            ${v.tags.map(t => `<span class="tag" data-tag="${esc(t)}">#${esc(t)}</span>`).join("")}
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
  grid.querySelectorAll(".watch-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const vid = btn.dataset.vid;
      if (watchedSet.has(vid)) watchedSet.delete(vid);
      else watchedSet.add(vid);
      localStorage.setItem(WATCHED_KEY, JSON.stringify([...watchedSet]));
      renderCards();
    });
  });
}

document.getElementById("searchInput").addEventListener("input", e => { state.search = e.target.value; renderCards(); });
document.getElementById("verdictSelect").addEventListener("change", e => { state.verdict = e.target.value; renderCards(); });
document.getElementById("sortSelect").addEventListener("change", e => { state.sort = e.target.value; renderCards(); });
document.getElementById("hideWatchedChk").addEventListener("change", e => { state.hideWatched = e.target.checked; renderCards(); });
document.getElementById("minScoreRange").addEventListener("input", e => {
  state.minScore = Number(e.target.value);
  document.getElementById("minScoreVal").textContent = e.target.value;
  renderCards();
});
document.getElementById("resetBtn").addEventListener("click", () => {
  state.channel = "all"; state.tags.clear(); state.search = ""; state.verdict = "all"; state.minScore = 1; state.sort = "score"; state.window = "all"; state.hideWatched = false;
  document.getElementById("searchInput").value = "";
  document.getElementById("verdictSelect").value = "all";
  document.getElementById("sortSelect").value = "score";
  document.getElementById("minScoreRange").value = "1";
  document.getElementById("minScoreVal").textContent = "1";
  document.getElementById("hideWatchedChk").checked = false;
  renderChannels(); renderWindowBar(); renderTags(); renderCards();
});
document.getElementById("themeBtn").addEventListener("click", () => document.body.classList.toggle("light"));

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
