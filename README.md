# Deckbound

Self-hosted trading card collection, deck builder, and tabletop sandbox for households and friends.

Every physical copy lives in a shared household or personal workspace binder and can be allocated to Owned decks.
Riftbound and Magic: The Gathering are both supported (and individually toggleable): Riftbound decks are validated
against the Riftbound Core Rules (section 103) and Standard ban list, with suggestions, autobuild, and an optional
Claude deck coach; Magic supports Commander and 60-card constructed deck lists. An interactive multiplayer tabletop
sandbox lets seated players test decks in real time over WebSockets.

| Part | Where |
| --- | --- |
| API (FastAPI + SQLite) | `server/` |
| Web app (Vite + React) | `web/` — built into the API image and served from `/` |
| iPhone app (SwiftUI) | `ios/` |

## Quick start (Docker Compose)

```sh
cp .env.example .env
# Edit .env and set SIGNUP_CODE (e.g. `openssl rand -base64 32`)
docker compose up -d --build
```

Open `http://localhost:8000`, create your first account using `SIGNUP_CODE` (the first household account automatically
becomes site admin), and then unset `SIGNUP_CODE` once your household accounts exist.

### Running behind a reverse proxy (HTTPS + iOS)

Card image URLs are returned as absolute URLs so iOS clients can load them directly. The container ignores forwarded
headers by default (`--no-proxy-headers`). When running behind an HTTPS reverse proxy (Caddy, Nginx, Traefik), keep
port `8000` private to the proxy, configure the proxy to strip client-supplied `X-Forwarded-*` headers, and uncomment
the `command:` block in `docker-compose.yml` with `--proxy-headers` and `--forwarded-allow-ips` set to your trusted
proxy IP/subnet.

Run a single Uvicorn worker for tabletop WebSocket broadcasts; no external broker is required.

## Backups and updates

Accounts, collections, decks, and tables all live in one SQLite file, `/data/deckbound.db`, in the `deckbound-data`
Docker volume. Card images beside it are downloaded again when missing, so only the database needs backing up. Keep a
copy of your `.env` too.

**Back up** (safe while Deckbound is running):

```sh
docker compose exec deckbound python -c "import sqlite3; sqlite3.connect('/data/deckbound.db').execute('VACUUM INTO \'/data/backup.db\'')"
docker compose cp deckbound:/data/backup.db "./deckbound-$(date +%F).db"
docker compose exec deckbound rm /data/backup.db
```

Store the copy on another machine. It contains password hashes and private collections.

**Restore** (replaces everything currently in Deckbound; use your backup's file name):

```sh
docker compose stop
docker compose cp ./deckbound-2026-01-31.db deckbound:/data/restore.db
docker compose run --rm deckbound sh -c 'test -s /data/restore.db && rm -f /data/deckbound.db* && mv /data/restore.db /data/deckbound.db'
docker compose start
```

**Update:** back up first, then:

```sh
git pull
docker compose up -d --build
```

Database changes apply automatically on startup. To go back to an older version, check out the previous commit, rebuild,
and restore the backup you took before updating.

> `docker compose down -v` deletes the volume and all of your data. Plain `docker compose down` keeps it.

## Feature toggles

Server features can be turned on or off via environment variables (truthy: `1`, `true`, `yes`, `on`; falsy: `0`,
`false`, `no`, `off`). Active flags are exposed on `GET /api/features` and in `GET /api/me` (`capabilities`) so the
web app automatically adapts its UI.

| Variable | Default | Effect when disabled (`0`) |
| --- | --- | --- |
| `FEATURE_RIFTBOUND` | `1` | Hides Riftbound tabs/tables and skips RiftHunt catalog sync |
| `FEATURE_MAGIC` | `1` | Hides Magic tabs/tables and skips Scryfall bulk catalog sync (saves disk/RAM) |
| `FEATURE_TABLETOP` | `1` | Disables `/api/tables*` REST routes, `/ws/tables/{id}`, and hides the Tabletop lobby |
| `FEATURE_AI_COACH` | `1` | Disables `/api/decks/{id}/coach*` server-wide and hides the Coach UI |
| `FEATURE_INVITES` | `1` | Disables invite creation/management and invite-code redemption (`SIGNUP_CODE` still works) |
| `FEATURE_OIDC` | `1` | Disables OpenID Connect SSO even if `OIDC_*` variables are set |

> If both `FEATURE_RIFTBOUND` and `FEATURE_MAGIC` are disabled, the server falls back to `riftbound`.

## Server settings

| Variable | Default | Description |
| --- | --- | --- |
| `SIGNUP_CODE` | (none: bootstrap signup off) | Reusable primary-household bootstrap code; unset after initial accounts exist |
| `HOUSEHOLD_USERNAMES` | (all legacy accounts) | Comma-separated, case-insensitive allowlist for initial household migration |
| `ADMIN_USERNAMES` | (first household user) | Comma-separated, case-insensitive usernames granted site admin on startup/bootstrap |
| `DECKBOUND_DB` | `/data/deckbound.db` | SQLite database path (card images cache in `card-images/` beside it) |
| `CATALOG_SYNC` | `1` | Enable background catalog & price sync (`0` to disable) |
| `CATALOG_SYNC_HOURS` | `24` | Hours between background catalog refreshes |
| `WARM_CARD_IMAGES` | matches `CATALOG_SYNC` | Pre-warm local card image cache in the background (`0` to download only on demand) |
| `WARM_MAGIC_IMAGES` | `owned` | Magic background image cache scope: `owned` (only cards in collections/decks), `unique` (~3 GB, one printing per card), or `all` (~10 GB, every printing) |
| `ANTHROPIC_API_KEY` | (none) | Required to activate the Claude deck coach |
| `CLAUDE_MODEL_SMART` | `claude-sonnet-5-5` | Claude model for the deck coach |
| `AI_CALLS_PER_HOUR` | `60` | Per-user hourly deck coach cap |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | (off) | Optional OpenID Connect SSO (Authorization Code + PKCE) alongside local logins |
| `OIDC_DISPLAY_NAME` | `SSO` | Button label shown on the login screen |
| `OIDC_USER_MAP` | (direct match) | Optional comma-separated `oidc_username=deckbound_username` mapping |
| `OIDC_REDIRECT_URI` | (auto from request URL) | Explicit OIDC callback URL override |

## Workspaces, decks & tabletop

- **Workspaces & invites:** Invited friends get their own private collection and decks on the same server. A solo user
  can create a partner invite from the account menu to upgrade their personal workspace into a shared household. Site
  admins can also issue single-use **New shared household** invites and toggle the AI deck coach per workspace at
  `/admin`.
- **Theory vs. Owned decks:** New decks start as **Theory** (honor-system lists). Marking a deck **Owned** enforces
  unreserved workspace collection copies and computes its collection-verified badge live.
- **Catalogs & images:** Riftbound data and prices sync from RiftHunt (`https://api.rifthunt.com/bulk/cards`,
  `/bulk/prices`); Magic data syncs from Scryfall's free bulk data (`default_cards`, paper printings only) with SQLite
  FTS5 full-text search. Zero card images are stored in git — images are downloaded on demand (or pre-warmed via
  `WARM_CARD_IMAGES` / `WARM_MAGIC_IMAGES=owned|unique|all`) into `card-images/` beside the SQLite database and served
  by Deckbound.
- **Discover & official precons:** Browse and one-click import official Riftbound and Magic preconstructed decks or
  clone decks shared on your server from the **Decks → Discover & Precons** view.
- **Tabletop sandbox:** Hosts can create 2–4 seat tables for Riftbound (`standard`) or Magic (`commander`,
  `constructed`) and share a table invite code with any signed-in player on the server without granting workspace access.
  Includes spatial playmats, hover-to-enlarge card previews, turn/phase tracking, Stack/Chain, and Undo/Redo with
  hidden-information guardrails.

## Local development

```sh
cd server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest -q
SIGNUP_CODE="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'Local sign-up code: %s\n' "$SIGNUP_CODE"
SIGNUP_CODE="$SIGNUP_CODE" DECKBOUND_DB=./dev.db .venv/bin/uvicorn app.main:app --port 8013 --no-proxy-headers

cd ../web && npm install && npm run dev   # proxies /api to :8013
```

Docker image (from repo root): `docker build -t deckbound-api:local .`

## iOS

```sh
cd ios && xcodegen generate && open Deckbound.xcodeproj
```

In the app (or an existing Deckbound TestFlight build), enter your server's HTTPS API URL (for example,
`https://deckbound.example.com/api`). There is no hardcoded default server in this repository. For building to a
physical device or distribution, configure your own bundle identifier and signing team in Xcode.

## License

The code is available under the [MIT License](LICENSE). Card images, names, and text belong to their owners and are not
covered by it.

## Legal Jibber Jabber

Deckbound is a non-commercial fan project for Riftbound. Deckbound was created under Riot Games'
["Legal Jibber Jabber" policy](https://www.riotgames.com/en/legal) using assets owned by Riot Games.
Riot Games does not endorse or sponsor this project.
