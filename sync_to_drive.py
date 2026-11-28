"""Sync YT-AI dashboard, digests, data JSONs, and channel summaries to Google Drive (idempotent update/upload)."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = pathlib.Path(r"C:\Users\lindbda\.gemini\antigravity\scratch\yt-ai")
GDRIVE_BIN = shutil.which("gdrive.cmd") or shutil.which("gdrive") or r"C:\Users\lindbda\.gemini\antigravity\bin\gdrive.cmd"


def list_folder(folder_id: str) -> dict[str, str]:
    """Return {filename: file_id} for existing non-trashed items in a Drive folder."""
    proc = subprocess.run(
        [GDRIVE_BIN, "--json", "readonly", "ls", folder_id],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gdrive ls failed ({proc.returncode}): {proc.stderr.strip()} | {proc.stdout.strip()}")
    items = json.loads(proc.stdout or "[]")
    if isinstance(items, dict):
        items = items.get("files") or items.get("items") or []
    return {item["name"]: item["id"] for item in items if "name" in item and "id" in item}


def upsert_file(local_path: pathlib.Path, parent_id: str, existing: dict[str, str]) -> None:
    if not local_path.exists():
        raise FileNotFoundError(local_path)
    name = local_path.name
    if name in existing:
        fid = existing[name]
        cmd = [GDRIVE_BIN, "mutate", "update", fid, str(local_path)]
        action = "Updated"
    else:
        cmd = [GDRIVE_BIN, "mutate", "upload", str(local_path), "--parent", parent_id]
        action = "Uploaded"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"gdrive {action} failed ({proc.returncode}): {proc.stderr.strip()} | {proc.stdout.strip()}")
    print(f"{action} {name} -> parent {parent_id}: {proc.stdout.strip()}")


def main() -> None:
    folders = json.loads((BASE_DIR / "drive_folders.json").read_text(encoding="utf-8"))

    root_existing = list_folder(folders["root_id"])
    upsert_file(BASE_DIR / "index.html", folders["root_id"], root_existing)

    summaries_existing = list_folder(folders["summaries_folder_id"])
    for md in sorted((BASE_DIR / "Summaries").glob("*.md")):
        upsert_file(md, folders["summaries_folder_id"], summaries_existing)

    data_existing = list_folder(folders["data_folder_id"])
    for fname in ("videos.json", "seen_videos.json", "channels.json"):
        fpath = BASE_DIR / ("data/" + fname if fname != "channels.json" else fname)
        upsert_file(fpath, folders["data_folder_id"], data_existing)

    for slug, folder_id in folders["channel_folders"].items():
        ch_existing = list_folder(folder_id)
        ch_dir = BASE_DIR / "Channels" / slug
        for md in sorted(ch_dir.glob("*.md")):
            upsert_file(md, folder_id, ch_existing)

    print("Google Drive sync complete.")


if __name__ == "__main__":
    main()
