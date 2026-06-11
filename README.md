# Telegram → Spotify Sync

Automatically syncs music from a Telegram channel to your Spotify Liked Songs.

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your credentials:
   ```bash
   cp .env.example .env
   ```

3. Run:
   ```bash
   python sync.py
   # or on Windows:
   run.bat
   ```

## Credentials

### Telegram
- Get `API_ID` and `API_HASH` from [my.telegram.org/apps](https://my.telegram.org/apps)
- Set `TELEGRAM_CHANNEL` to the channel username (without `@`)

### Spotify
- Create an app at [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard)
- Set Redirect URI to `http://127.0.0.1:8888/callback`
- Copy Client ID and Client Secret into `.env`

## Notes
- `.env` is gitignored — your credentials are never committed
- On first run, a browser window opens for Spotify OAuth
- Telegram session is cached locally in `tg_session.session`
