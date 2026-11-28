# YT-AI Radar — Project Handoff

Previous setup conversation: [Setup & v1 Build](conversation://587fe8ff-77dd-486a-ac43-43ec930525b0)

## What Is Built & Live (v2)

- **GitHub Repository (Public):** [lindbda/yt-ai-radar](https://github.com/lindbda/yt-ai-radar)
- **Live GitHub Pages Dashboard:** https://lindbda.github.io/yt-ai-radar/
- **Daily Cloud Automation:** `.github/workflows/daily-radar.yml` runs `daily_update.py --skip-transcripts` every day at **5:00 PM `America/Los_Angeles`** (dual `0 0 * * *` and `0 1 * * *` UTC cron + PT hour gate, plus manual `workflow_dispatch`) and commits updated `data/`, `Channels/`, `Summaries/`, and `index.html` back to `main`.
- **Secrets Configured:**
  - `YOUTUBE_API_KEY` — YouTube Data API v3 (`SignalStream AI` / `thermal-slice-516021-u2`)
  - `GEMINI_API_KEY` — Free-tier Gemini API key (`atticus-party` / `gen-lang-client-0094525476`, auto-resolving `gemini-3-flash-preview` or active Flash model)
  - Stored locally in `.env` (gitignored) and as encrypted GitHub Actions Secrets — **never commit `.env`**.
- **Google Drive Sync (`YT-AI`):** Folder IDs remain in `drive_folders.json` for optional local backups via `sync_to_drive.py`; daily cloud delivery targets GitHub Pages (`index.html`).

### Monitored Channels (14)
- **Original 6:** `@RoboNuggets`, `@wearenocode`, `@princeeliot`, `@dylandavisAI`, `@PaulJLipsky`, `@nateherk`
- **Starter Picks:** `@nicksaraev`, `@JeffSu`, `@aiexplained-official`
- **Google Antigravity:** `@googleantigravity`, `@jamesnocode`
- **AI in Education:** `@EricCurts`, `@ShareMyLesson`, `@ItsTheAIEducator`

### Key Files
- `channels.json` — Monitored channel handles and slugs.
- `fetch_videos.py` — Pulls uploads via YouTube Data API v3 (`channels.list`, `playlistItems.list`, `videos.list`), parses durations and description chapters, skips Shorts (`<= 90s`), and saves `data/raw_videos.json`.
- `daily_update.py` — Delta runner: fetches 30-day window, finds videos missing from `data/analyzed_<slug>.json`, analyzes & scores new uploads via Gemini REST API (`responseSchema` JSON), trims to the active 30-day window, and calls `build_outputs.main()`.
- `build_outputs.py` — Portable (`Path(__file__).resolve().parent`) generator producing `data/videos.json`, `data/seen_videos.json`, `Channels/<slug>/<slug>-30-day-summary.md`, `Summaries/30-Day-Executive-Digest.md`, and `index.html` (with Top Channels ranking, AI Platforms bar `#claude` / `#chatgpt` / `#gemini` / `#antigravity` / `#grok`, Published time-window pills `All / Today / Last 48h / Last 7 Days / Last 14 Days`, Watched / Hide Watched `localStorage` toggle, score slider, verdict filter, search, and clickable chapters).

### Tightened Usefulness Rubric (1–10)
- **Practical Actionability (0–3)** + **Signal-to-Noise (0–3; sponsored demos capped at 2)** + **Live Proof / Demo (0–2)** + **Shelf Life / Reuse (0–2)**
- **8–10:** Must-Watch · **5–7:** Useful Skim · **1–4:** Skip / Light
