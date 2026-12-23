"""Weekly automated Short/Reel publisher for Tracker FinTech Suite.

Picks the next unpublished episode JSON in `scripts/episodes/`, builds the 9:16
video via `scripts/video_factory.py`, uploads it automatically to YouTube Shorts
via `scripts/youtube_uploader.py`, records it in `credentials/published_episodes.json`,
and leaves the ready-to-post MP4 + caption in `output/` for Instagram Reels & TikTok.

Usage:
    python scripts/weekly_publisher.py --privacy public
    python scripts/weekly_publisher.py --dry-run
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from scripts.video_factory import build_video
from scripts.youtube_uploader import upload_short

EPISODES_DIR = Path("scripts/episodes")
STATE_FILE = Path("credentials/published_episodes.json")
OUTPUT_DIR = Path("output")


def _load_state() -> dict[str, dict[str, str]]:
    if not STATE_FILE.exists():
        return {}
    data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return dict(data) if isinstance(data, dict) else {}


def _save_state(state: dict[str, dict[str, str]]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def find_next_episode(state: dict[str, dict[str, str]]) -> Path | None:
    for ep_file in sorted(EPISODES_DIR.glob("ep*.json")):
        if ep_file.stem not in state:
            return ep_file
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish next weekly Tracker Suite Short/Reel.")
    parser.add_argument(
        "--privacy",
        choices=["public", "unlisted", "private"],
        default="public",
        help="YouTube privacy status (default: public).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Build MP4 without uploading.")
    args = parser.parse_args()

    state = _load_state()
    ep_path = find_next_episode(state)
    if ep_path is None:
        print("NO_PENDING_EPISODES: All episodes in scripts/episodes/ are already published.")
        return 0

    mp4_path, cap_path = build_video(ep_path, OUTPUT_DIR)
    print(f"Built episode {ep_path.stem}: {mp4_path} ({mp4_path.stat().st_size // 1024} KB)")
    if args.dry_run:
        print(f"Dry-run complete. Caption ready at {cap_path}")
        return 0

    video_id = upload_short(
        video_path=mp4_path,
        script_path=ep_path,
        privacy=args.privacy,
    )
    yt_url = f"https://youtube.com/shorts/{video_id}"
    state[ep_path.stem] = {
        "published_at": datetime.now(UTC).isoformat(),
        "youtube_id": video_id,
        "youtube_url": yt_url,
        "mp4_path": str(mp4_path),
        "caption_path": str(cap_path),
    }
    _save_state(state)
    print(f"PUBLISHED_OK: {ep_path.stem} -> {yt_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
