# YT-AI Radar — Project Handoff

Previous setup conversation: [Setup & v1 Build](conversation://587fe8ff-77dd-486a-ac43-43ec930525b0)

## What Is Built & Live (v2.1)

- **GitHub Repository (Public):** [lindbda/yt-ai-radar](https://github.com/lindbda/yt-ai-radar)
- **Live GitHub Pages Dashboard:** https://lindbda.github.io/yt-ai-radar/
- **Product Landing Page:** https://lindbda.github.io/yt-ai-radar/landing.html (`landing.html`, built with `DESIGN.md` + `lapa.ninja` [Basedash · Checkly · DataVendor] + `21st.dev` hero, dynamically hydrated from `data/videos.json`)
- **Daily Cloud Automation:** `.github/workflows/daily-radar.yml` runs `daily_update.py --skip-transcripts` every day at **5:00 PM `America/Los_Angeles`** (dual `0 0 * * *` and `0 1 * * *` UTC cron + PT hour gate, plus manual `workflow_dispatch`) and commits updated `data/`, `Channels/`, `Summaries/`, and `index.html` back to `main`.
- **Video-Level Ingestion:** `daily_update.py` passes each newly uploaded YouTube URL directly to the Gemini API (`file_data` / `file_uri`) so Gemini watches/listens to the actual video (with model rotation across `gemini-3-flash-preview`, `gemini-4-hydrogen`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, etc. and metadata fallback for >75-minute videos).
- **Secrets Configured:**
  - `YOUTUBE_API_KEY` — YouTube Data API v3 (`SignalStream AI` / `thermal-slice-516021-u2`)
  - `GEMINI_API_KEY` — Dedicated Free-tier Gemini API key (`YT-AI-Radar` / `gen-lang-client-0217212891`)
  - Stored locally in `.env` (gitignored) and as encrypted GitHub Actions Secrets — **never commit `.env`**.
- **Google Drive Sync (`YT-AI`):** Folder IDs remain in `drive_folders.json` for optional local backups via `sync_to_drive.py`; daily cloud delivery targets GitHub Pages (`index.html`).

### Monitored Channels (13)
- **Original 6:** `@RoboNuggets`, `@wearenocode`, `@princeeliot`, `@dylandavisAI`, `@PaulJLipsky`, `@nateherk`
- **Starter Picks & Additions:** `@nicksaraev`, `@JeffSu`, `@aiexplained-official`, `@BenAI92`
- **Google Antigravity:** `@googleantigravity`, `@jamesnocode`
- **AI in Education:** `@EricCurts`

### Key Files
- `channels.json` — Monitored channel handles and slugs.
- `fetch_videos.py` — Pulls uploads via YouTube Data API v3 (`channels.list`, `playlistItems.list`, `videos.list`), parses durations and description chapters, skips Shorts (`<= 90s`), and saves `data/raw_videos.json`.
- `daily_update.py` — Delta runner: fetches 30-day window, detects new uploads, runs Gemini native YouTube video comprehension + tightened rubric scoring, trims to the active 30-day window, and calls `build_outputs.main()`.
- `build_outputs.py` — Portable (`Path(__file__).resolve().parent`) generator producing `data/videos.json`, `data/seen_videos.json`, `Channels/<slug>/<slug>-30-day-summary.md`, `Summaries/30-Day-Executive-Digest.md`, and `index.html` (styled with the custom **Bioluminescent Command Radar** design system in `DESIGN.md`: Factory `Geist`/`Geist Mono` typography × Metaview bioluminescent palette × Raycast keycap controls; Bayesian Top Channels ranking `m=5`, AI Platforms bar `#claude` / `#chatgpt` / `#gemini` / `#antigravity` / `#grok`, Published time-window pills, score slider, verdict filter, search, and clickable chapters).
- `DESIGN.md` — Custom remixed UI design system specification saved from [styles.refero.design](https://styles.refero.design) (**Factory** + **Metaview** + **Raycast**).

### Tightened Usefulness Rubric (1–10)
- **Practical Actionability (0–3)** + **Signal-to-Noise (0–3; sponsored demos capped at 2)** + **Live Proof / Demo (0–2)** + **Shelf Life / Reuse (0–2)**
- **8–10:** Must-Watch · **5–7:** Useful Skim · **1–4:** Skip / Light
