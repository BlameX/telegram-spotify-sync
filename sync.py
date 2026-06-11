"""
telegram_spotify_sync/sync.py
─────────────────────────────────────────────────────────────────────────────
Syncs music from a Telegram channel to a Spotify account's Liked Songs.

Dependencies:
    pip install telethon spotipy python-dotenv

Usage:
    1. Copy .env.example to .env and fill in your credentials.
    2. Run:  python sync.py
    3. On first run, Spotipy will open a browser for OAuth login.
─────────────────────────────────────────────────────────────────────────────
"""

import asyncio
import logging
import os
import re
import time
from typing import Optional

from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from telethon import TelegramClient
from telethon.tl.types import (
    DocumentAttributeAudio,
    MessageMediaDocument,
)

load_dotenv()

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION  (loaded from .env — fallback to hard-coded values below)
# ─────────────────────────────────────────────────────────────────────────────

TELEGRAM_API_ID:   int = int(os.getenv("TELEGRAM_API_ID", "0"))
TELEGRAM_API_HASH: str = os.getenv("TELEGRAM_API_HASH", "")
TELEGRAM_SESSION:  str = "tg_session"
TELEGRAM_CHANNEL:  str = os.getenv("TELEGRAM_CHANNEL", "")

SPOTIFY_CLIENT_ID:     str = os.getenv("SPOTIFY_CLIENT_ID", "")
SPOTIFY_CLIENT_SECRET: str = os.getenv("SPOTIFY_CLIENT_SECRET", "")
SPOTIFY_REDIRECT_URI:  str = os.getenv("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")

# ─────────────────────────────────────────────────────────────────────────────
# TUNING
# ─────────────────────────────────────────────────────────────────────────────

SPOTIFY_REQUEST_DELAY: float = 0.5
MESSAGE_LIMIT: Optional[int] = None
MIN_TEXT_LENGTH: int = 3

# ─────────────────────────────────────────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def build_spotify_client() -> spotipy.Spotify:
    scopes = "user-library-read user-library-modify"
    auth_manager = SpotifyOAuth(
        client_id=SPOTIFY_CLIENT_ID,
        client_secret=SPOTIFY_CLIENT_SECRET,
        redirect_uri=SPOTIFY_REDIRECT_URI,
        scope=scopes,
        cache_path=".spotify_token_cache",
        open_browser=True,
    )
    return spotipy.Spotify(auth_manager=auth_manager)


def extract_audio_query(message) -> Optional[tuple[str, str]]:
    if not isinstance(message.media, MessageMediaDocument):
        return None
    doc = message.media.document
    if doc is None:
        return None
    for attr in doc.attributes:
        if isinstance(attr, DocumentAttributeAudio):
            performer = (attr.performer or "").strip()
            title     = (attr.title     or "").strip()
            if performer or title:
                return (performer, title)
    return None


def clean_text_query(raw_text: str) -> str:
    text = re.sub(r"https?://\S+", "", raw_text)
    text = re.sub(r"[@#]\w+", "", text)
    text = re.sub(r"[^\w\s\-–—:,.&'\"()/]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def search_spotify(sp: spotipy.Spotify, query: str, limit: int = 1) -> Optional[str]:
    try:
        results = sp.search(q=query, type="track", limit=limit)
        items = results.get("tracks", {}).get("items", [])
        if items:
            track = items[0]
            log.debug(
                "  Found: %s – %s  [%s]",
                track["artists"][0]["name"],
                track["name"],
                track["id"],
            )
            return track["id"]
    except spotipy.SpotifyException as exc:
        log.warning("  Spotify search error: %s", exc)
    return None


def is_already_liked(sp: spotipy.Spotify, track_id: str) -> bool:
    try:
        result = sp.current_user_saved_tracks_contains([track_id])
        return result[0] if result else False
    except spotipy.SpotifyException as exc:
        log.warning("  Error checking saved status: %s", exc)
        return False


def like_track(sp: spotipy.Spotify, track_id: str) -> bool:
    try:
        sp.current_user_saved_tracks_add([track_id])
        return True
    except spotipy.SpotifyException as exc:
        log.warning("  Error liking track: %s", exc)
        return False


# ─────────────────────────────────────────────────────────────────────────────
# MAIN ASYNC LOGIC
# ─────────────────────────────────────────────────────────────────────────────

async def sync(sp: spotipy.Spotify) -> None:
    async with TelegramClient(
        TELEGRAM_SESSION,
        TELEGRAM_API_ID,
        TELEGRAM_API_HASH,
    ) as client:

        log.info("Connected to Telegram. Resolving channel: %s", TELEGRAM_CHANNEL)

        try:
            entity = await client.get_entity(TELEGRAM_CHANNEL)
        except Exception as exc:
            log.error("Cannot resolve channel '%s': %s", TELEGRAM_CHANNEL, exc)
            return

        log.info("Starting message scan…")

        stats = {
            "total": 0, "skipped": 0, "not_found": 0,
            "already_liked": 0, "liked": 0, "errors": 0,
        }

        async for message in client.iter_messages(entity, limit=MESSAGE_LIMIT, reverse=True):
            stats["total"] += 1
            query: Optional[str] = None
            query_label: str = ""

            # 1. Audio file → extract performer / title
            audio_info = extract_audio_query(message)
            if audio_info:
                performer, title = audio_info
                if performer and title:
                    query = f"artist:{performer} track:{title}"
                    query_label = f"{performer} – {title}"
                elif title:
                    query = title
                    query_label = title
                elif performer:
                    query = performer
                    query_label = performer

            # 2. Plain text → clean and use as query
            elif message.text:
                cleaned = clean_text_query(message.text)
                if len(cleaned) >= MIN_TEXT_LENGTH:
                    query = cleaned
                    query_label = cleaned[:80]

            # 3. Nothing usable
            if not query:
                log.debug("MSG #%d: no usable data – skipping.", message.id)
                stats["skipped"] += 1
                continue

            log.info("MSG #%d | Query: %s", message.id, query_label)

            # 4. Search Spotify
            time.sleep(SPOTIFY_REQUEST_DELAY)
            track_id = search_spotify(sp, query)
            if not track_id:
                log.warning("  ✗ Not found on Spotify.")
                stats["not_found"] += 1
                continue

            # 5. Already liked?
            time.sleep(SPOTIFY_REQUEST_DELAY)
            if is_already_liked(sp, track_id):
                log.info("  ✓ Already in Liked Songs – skipping.")
                stats["already_liked"] += 1
                continue

            # 6. Like it
            time.sleep(SPOTIFY_REQUEST_DELAY)
            if like_track(sp, track_id):
                log.info("  ♥ Added to Liked Songs!")
                stats["liked"] += 1
            else:
                stats["errors"] += 1

        log.info(
            "\n"
            "════════════════════════════════════\n"
            "  Sync complete!\n"
            "  Messages processed  : %d\n"
            "  Skipped (no data)   : %d\n"
            "  Not found on Spotify: %d\n"
            "  Already liked       : %d\n"
            "  Newly liked         : %d\n"
            "  Errors              : %d\n"
            "════════════════════════════════════",
            stats["total"], stats["skipped"], stats["not_found"],
            stats["already_liked"], stats["liked"], stats["errors"],
        )


def main() -> None:
    missing: list[str] = []
    if not TELEGRAM_API_ID:
        missing.append("TELEGRAM_API_ID")
    if not TELEGRAM_API_HASH:
        missing.append("TELEGRAM_API_HASH")
    if not TELEGRAM_CHANNEL:
        missing.append("TELEGRAM_CHANNEL")
    if not SPOTIFY_CLIENT_ID:
        missing.append("SPOTIFY_CLIENT_ID")
    if not SPOTIFY_CLIENT_SECRET:
        missing.append("SPOTIFY_CLIENT_SECRET")
    if missing:
        log.error(
            "Missing values in .env: %s\n"
            "Copy .env.example → .env and fill them in.",
            ", ".join(missing),
        )
        return

    log.info("Authenticating with Spotify…")
    try:
        sp = build_spotify_client()
        me = sp.current_user()
        log.info("Spotify: %s (%s)", me["display_name"], me["id"])
    except Exception as exc:
        log.error("Spotify authentication failed: %s", exc)
        return

    asyncio.run(sync(sp))


if __name__ == "__main__":
    main()
