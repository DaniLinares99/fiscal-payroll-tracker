"""Official YouTube Data API v3 Shorts Uploader (OAuth 2.0).

Prerequisites (one-time setup):
    pip install google-api-python-client google-auth-oauthlib
    Place OAuth Desktop JSON in: credentials/client_secret.json

Usage:
    python scripts/youtube_uploader.py \
        --video output/ep01_dos_pagadores.mp4 \
        --script scripts/episodes/ep01_dos_pagadores.json \
        --privacy unlisted
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
DEFAULT_CLIENT_SECRET = Path("credentials/client_secret.json")
DEFAULT_TOKEN_FILE = Path("credentials/youtube_token.json")


def _get_youtube_service(client_secret: Path, token_file: Path) -> Any:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not client_secret.exists():
                raise FileNotFoundError(
                    f"Falta {client_secret}. Descárgalo en Google Cloud Console -> "
                    "APIs y servicios -> Credenciales -> ID de cliente OAuth (App de escritorio)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def upload_short(
    *,
    video_path: Path,
    script_path: Path,
    privacy: str = "unlisted",
    publish_at: str | None = None,
    client_secret: Path = DEFAULT_CLIENT_SECRET,
    token_file: Path = DEFAULT_TOKEN_FILE,
) -> str:
    from googleapiclient.http import MediaFileUpload

    spec = json.loads(script_path.read_text(encoding="utf-8"))
    hashtags = " ".join(spec.get("hashtags", []))
    description = f"{spec['description']}\n\n{hashtags}".strip()
    tags = [h.lstrip("#") for h in spec.get("hashtags", [])]

    status_block: dict[str, Any] = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at:
        status_block["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": str(spec["title"])[:100],
            "description": description[:5000],
            "tags": tags,
            "categoryId": "27",  # Education
            "defaultLanguage": "es",
            "defaultAudioLanguage": "es",
        },
        "status": status_block,
    }

    youtube = _get_youtube_service(client_secret, token_file)
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    return str(response["id"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload a Tracker Suite Short to YouTube.")
    parser.add_argument("--video", type=Path, required=True, help="Path to 9:16 .mp4 file.")
    parser.add_argument("--script", type=Path, required=True, help="Path to episode JSON.")
    parser.add_argument(
        "--privacy",
        choices=["public", "unlisted", "private"],
        default="unlisted",
        help="Initial privacy status (default: unlisted for review).",
    )
    parser.add_argument(
        "--publish-at",
        default=None,
        help="Optional RFC3339 schedule timestamp (e.g. 2026-12-25T18:00:00Z).",
    )
    args = parser.parse_args()
    vid = upload_short(
        video_path=args.video,
        script_path=args.script,
        privacy=args.privacy,
        publish_at=args.publish_at,
    )
    print(f"Uploaded Short successfully: https://youtube.com/shorts/{vid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
