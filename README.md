# Deckbound

Shared trading card collection for one household: every physical copy is tagged with its owner and, if it's sleeved,
the deck it's in. Passing a card to the other person or into a deck is a "move". Decks are checked against the
Riftbound Core Rules (section 103) and the Standard ban list, show what's missing from the collection, and have a
Claude deck coach that only suggests cards you own (or marks them "to buy").

Riftbound is the only game for now; cards, sets, copies and decks carry a `game` column so Magic (Commander) can be
added with its own catalog sync and rules module.

| Part | Where |
| --- | --- |
| API (FastAPI + SQLite) | `server/` |
| Web app (Vite + React) | `web/` — built into the API image and served from `/` |
| iPhone app (SwiftUI) | `ios/` |

Card data, images and daily prices come from RiftHunt's free bulk export (`https://api.rifthunt.com/bulk/cards`,
`/bulk/prices`), synced on start and every `CATALOG_SYNC_HOURS` (24).

## Develop

```sh
cd server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest -q
SIGNUP_CODE="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'Local sign-up code: %s\n' "$SIGNUP_CODE"
SIGNUP_CODE="$SIGNUP_CODE" DECKBOUND_DB=./dev.db .venv/bin/uvicorn app.main:app --port 8013 --no-proxy-headers

cd ../web && npm install && npm run dev   # proxies /api to :8013
```

Docker image (from the repo root): `docker build -t deckbound-api:local .`

## Server settings

| Variable | Default | |
| --- | --- | --- |
| `SIGNUP_CODE` | (none: sign-up off) | Code needed to create an account |
| `DECKBOUND_DB` | `/data/deckbound.db` | SQLite file |
| `ANTHROPIC_API_KEY` | | Deck coach |
| `CLAUDE_MODEL_SMART` | `claude-sonnet-5-5` | Coach model |
| `AI_CALLS_PER_HOUR` | `60` | Per-user coach cap |
| `CATALOG_SYNC` / `CATALOG_SYNC_HOURS` | `1` / `24` | Background card + price sync |

Deckbound is for one trusted household. Accounts share collection and deck access; ownership labels do not isolate data.
The Docker image ignores forwarded headers by default. Behind a reverse proxy, the API then sees the proxy's IP and
its IP-based sign-in and sign-up limits are shared by users behind it. If you need per-client IPs, override the
container command with `--proxy-headers` and set `--forwarded-allow-ips` to only your trusted proxy. Keep direct API
access blocked and configure the proxy to strip incoming client-supplied forwarding headers before setting its own.

## iOS

```sh
cd ios && xcodegen generate && open Deckbound.xcodeproj
```

In the app, enter your server's HTTPS API URL (for example, `https://deckbound.example.com/api`). There is no default server.
For a physical device or distribution, configure your own bundle identifier and signing team in Xcode. This snapshot
does not include distribution signing or TestFlight deployment configuration.

## Legal Jibber Jabber

Deckbound is a non-commercial fan project for Riftbound. Deckbound was created under Riot Games'
["Legal Jibber Jabber" policy](https://www.riotgames.com/en/legal) using assets owned by Riot Games.
Riot Games does not endorse or sponsor this project.
