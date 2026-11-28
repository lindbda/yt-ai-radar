# YT-AI Practical Video Radar

Automated 30-day YouTube AI radar that filters out Shorts (`<= 90s`), scores uploads on a tightened 10-point practical usefulness rubric, generates per-channel Markdown digests, and builds a static interactive dashboard (`index.html`) hosted on GitHub Pages.

## Daily Cloud Automation (5:00 PM PT)

- Workflow: `.github/workflows/daily-radar.yml`
- Runs automatically every day at **5:00 PM `America/Los_Angeles`** (handles PST/PDT transitions cleanly via dual UTC cron + PT hour check) and via manual `workflow_dispatch`.
- Required GitHub Repository Secrets:
  - `YOUTUBE_API_KEY` — YouTube Data API v3 key
  - `GEMINI_API_KEY` — Gemini API key for scoring newly uploaded videos

## Local Commands

```bash
# Dry-run check for new uploads
python daily_update.py --dry-run

# Full delta fetch + Gemini analysis + rebuild outputs
python daily_update.py

# Rebuild dashboard and Markdown summaries from existing data
python build_outputs.py
```
