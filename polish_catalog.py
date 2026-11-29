"""One-time / on-demand plain-English polish for existing back-catalog summaries."""

from __future__ import annotations

import json
import os
import pathlib
import re
import time
from typing import Any

import daily_update
import fetch_videos

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

JARGON_RE = re.compile(r"\b(MCP|CLI|CLAUDE\.md|JSON|SDK|API|webhook|webhooks|harness|harnesses|IDE|repo|terminal)\b")

POLISH_PROMPT = """Rewrite these video summaries and takeaways so a smart, non-technical everyday person (not a programmer) understands them immediately.

Rules:
- Preserve exact factual meaning, tools mentioned, and any timestamps like (4:19).
- Replace or plainly translate unexplained tech jargon:
  - "MCP" -> "direct tool connections" or "plug-ins"
  - "CLI" / "terminal" -> "command tool" or "text window" (or focus on what task it automates)
  - "CLAUDE.md" -> "saved instruction note"
  - "agent harness" -> "custom bot setup"
  - "JSON" / "SDK" / "API" -> "structured format" / "direct connection" / "app link"
- Keep practical_summary to 1-2 crisp, warm, natural sentences. Keep practical_takeaways to 1-2 concrete bullets.
"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "video_id": {"type": "STRING"},
                    "practical_summary": {"type": "STRING"},
                    "practical_takeaways": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["video_id", "practical_summary", "practical_takeaways"],
            },
        }
    },
    "required": ["items"],
}


def main() -> None:
    fetch_videos.load_env(BASE_DIR / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is missing.")

    targets: list[tuple[pathlib.Path, dict[str, Any], dict[str, Any]]] = []
    for p in sorted(DATA_DIR.glob("analyzed_*.json")):
        obj = json.loads(p.read_text(encoding="utf-8"))
        for v in obj.get("videos", []):
            blob = v.get("practical_summary", "") + " " + " ".join(v.get("practical_takeaways", []))
            if JARGON_RE.search(blob):
                targets.append((p, obj, v))

    print(f"Found {len(targets)} catalog summaries with tech jargon to polish.")
    if not targets:
        return

    models = daily_update.resolve_gemini_model_chain(api_key)
    model_idx = 0
    batch_size = 15
    touched_files: dict[pathlib.Path, dict[str, Any]] = {}

    for i in range(0, len(targets), batch_size):
        batch = targets[i : i + batch_size]
        items_in = [
            {
                "video_id": v["video_id"],
                "practical_summary": v["practical_summary"],
                "practical_takeaways": v["practical_takeaways"],
            }
            for _, _, v in batch
        ]
        payload = {
            "contents": [{"role": "user", "parts": [{"text": f"{POLISH_PROMPT}\n\nItems:\n{json.dumps(items_in, ensure_ascii=False)}"}]}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
                "responseSchema": SCHEMA,
            },
        }
        res = None
        while model_idx < len(models):
            try:
                res = daily_update._call_gemini(payload, api_key, models[model_idx], timeout=60)
                break
            except Exception as exc:
                err_s = str(exc)
                if any(k in err_s for k in ("HTTP 400", "HTTP 404", "HTTP 429", "HTTP 503")) and model_idx + 1 < len(models):
                    model_idx += 1
                    continue
                raise
        if res:
            by_id = {it["video_id"]: it for it in res.get("items", [])}
            for p, obj, v in batch:
                if v["video_id"] in by_id:
                    v["practical_summary"] = by_id[v["video_id"]]["practical_summary"].strip()
                    v["practical_takeaways"] = [t.strip() for t in by_id[v["video_id"]]["practical_takeaways"] if t.strip()]
                    touched_files[p] = obj
        print(f"  Polished batch {i // batch_size + 1} ({len(batch)} items)")
        time.sleep(1.0)

    for p, obj in touched_files.items():
        p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated {len(touched_files)} analyzed files cleanly.")


if __name__ == "__main__":
    main()
