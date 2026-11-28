# YT-AI Radar — Project Handoff

Previous setup conversation: [Setup & v1 Build](conversation://587fe8ff-77dd-486a-ac43-43ec930525b0)

## What Is Already Built & Verified (v1)

- **Workspace Path:** `C:\Users\lindbda\.gemini\antigravity\scratch\yt-ai`
- **Google Cloud Project:** `SignalStream AI` (`thermal-slice-516021-u2`), **YouTube Data API v3** enabled, API key restricted to YouTube Data API v3 and stored locally in `.env` (`YOUTUBE_API_KEY`) — **never upload `.env` to Drive or Git**.
- **Google Drive Sync (`YT-AI`):** Connected as `lindberg1343@gmail.com` via the `gdrive` plugin. Folder IDs are saved in `drive_folders.json`:
  - Root `YT-AI`: `1IQ0aSA7oMvB_tC9c_ZxvuRQS3DAM7ugj`
  - `Channels/`: `1Ze6B90bKjdBBHous0C_bm9UMVWoIt0uI` (subfolders: `RoboNuggets`, `wearenocode`, `princeeliot`, `dylandavisAI`, `PaulJLipsky`, `nateherk`)
  - `Summaries/`: `1lnxcFDZQ1ZK13qWHecPO214WfdYR2vpX`
  - `Data/`: `1fsSahzQtD85QDDE_DDOnumXheYYJi_8n`

### Key Files
- `channels.json` — Monitored YouTube channels (`@RoboNuggets`, `@wearenocode`, `@princeeliot`, `@dylandavisAI`, `@PaulJLipsky`, `@nateherk`).
- `fetch_videos.py` — Pulls uploads via **YouTube Data API v3** (`channels.list`, `playlistItems.list`, `videos.list`), parses durations and description chapters, skips Shorts (`<= 90s`), and saves `data/raw_videos.json`.
- `data/analyzed_<slug>.json` — Structured practical summaries, takeaways, tools, tags, and 4-part rubric scores for all **89 videos** (`2026-10-28` to `2026-11-27`).
- `build_outputs.py` — Merges raw + analyzed data into:
  - `data/videos.json` and `data/seen_videos.json`
  - `index.html` — Interactive dashboard (MySpace-style **Top Channels** ranked highest-to-lowest, **AI Platforms** bar `#claude` / `#chatgpt` / `#gemini` / `#grok`, **Topics** filter bar, score slider, verdict filter, search, and clickable timestamped chapters)
  - `Summaries/30-Day-Executive-Digest.md`
  - `Channels/<slug>/<slug>-30-day-summary.md`
- `Summaries/Recommended-Similar-Channels.md` — Verified similar AI YouTube channels (`@nicksaraev`, `@ColeMedin`, `@Corbin_Brown`, `@intheworldofai`, `@JeffSu`, `@LiamOttley`, `@GregIsenberg`, `@mreflow`, `@matthew_berman`, `@aiexplained-official`, `@daveebbelaar`).
- `sync_to_drive.py` — Helper to sync files to Drive (note: bare `gdrive` commands in shell receive plugin OAuth credentials).

### Usefulness Rubric (1–10)
- **Practical Actionability (0–3)** + **Signal-to-Noise (0–3)** + **Live Proof / Demo (0–2)** + **Shelf Life / Reuse (0–2)**
- **8–10:** Must-Watch · **5–7:** Useful Skim · **1–4:** Skip / Light

### Known Context / Constraints
- YouTube Data API v3 does not allow downloading third-party video transcripts; unauthenticated `youtube-transcript-api` hit a temporary IP/bot rate limit during the initial 89-video backfill, and Windows Chrome/Edge cookies use DPAPI App-Bound Encryption.
- Video `7cX9Jqgi7_I` has a verified transcript extracted; the remaining 88 videos were summarized using official API metadata, descriptions, and 54 timestamped chapter outlines (`source_basis` is displayed on every card).
- User preference: **prefer the in-app browser** over external browsers when browser interaction is needed.

---

## Pending Next Steps (Discuss With User)
1. **Channel expansion:** Help user choose additions from `Summaries/Recommended-Similar-Channels.md` and/or discover brand-new AI channels by topic.
2. **Refinements:** Any tweaks to the rubric weights, tag taxonomy, or `index.html` dashboard UI.
3. **Daily 5:00 PM PT Automation (Option A):** Package the daily delta runner for **GitHub Actions + Gemini API + GitHub Pages + Google Drive sync** so it runs every day at **5:00 PM `America/Los_Angeles`** even when the user's computer is closed (using `data/seen_videos.json` so only new uploads are processed).
