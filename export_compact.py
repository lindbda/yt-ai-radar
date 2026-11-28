import json
import pathlib

base = pathlib.Path(__file__).resolve().parent
raw_path = base / "data" / "raw_videos.json"
raw = json.loads(raw_path.read_text(encoding="utf-8"))

# Note: 7cX9Jqgi7_I transcript was already read into context from step_23.json

lines = []
for ch in raw["channels"]:
    c = ch["channel"]
    lines.append(f"=== {c['handle']} | {c['channel_name']} | subs={c['subscriber_count']} | videos={len(ch['videos'])} ===")
    for v in ch["videos"]:
        chaps = " ; ".join(f"{x['start_time']}s:{x['title']}" for x in v.get("chapters", []))
        desc = " ".join((v.get("description") or "").split())[:900]
        tr_flag = " [TRANSCRIPT_OK]" if v.get("transcript_status") == "ok" else ""
        lines.append(
            f"[{v['video_id']}] {v['upload_date']} | {v['duration_seconds']}s | views={v['view_count']} | likes={v['like_count']}{tr_flag}\n"
            f"  TITLE: {v['title']}\n"
            f"  CHAPS: {chaps or '(none)'}\n"
            f"  DESC: {desc}"
        )
    lines.append("")

out = base / "data" / "compact_for_analysis.txt"
out.write_text("\n".join(lines), encoding="utf-8")
print("Wrote", out, "lines:", len(lines))
