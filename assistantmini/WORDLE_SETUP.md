# AssistantMini Wordle Activity

The Wordle feature has three parts: the existing Discord bot, a Vite Activity
frontend, and a FastAPI service backed by SQLite. The Activity and API use the
same persistent SQLite file by default. Scores are scoped by both guild and
user. The leaderboard ranks wins first and averages attempts over winning games
only.

## Requirements

- Python dependencies from `assistantmini/requirements.txt`
- Node.js 20 or newer and npm
- The bot's existing `DISCORD_TOKEN`
- The Client ID and Client Secret for the existing AssistantMini Discord app

## Configure server secrets

Copy the variables in `assistantmini/wordle.env.example` into the existing
`assistantmini/.env`. Do not replace the bot's existing `DISCORD_TOKEN`.
Generate a secret for `WORDLE_SECRET_KEY` with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep that value unchanged between restarts. It signs Activity sessions and
selects the daily answer; changing it invalidates active sessions and changes
the answer selection.

The app's Client ID must be the same application ID used by the bot.
`DISCORD_CLIENT_SECRET` is server-only and must never be placed in the
frontend's `VITE_*` variables.
The Activity is configured on the existing bot application; `/am-wordle`
cannot launch an Activity registered to a separate application.

## Run locally

From the repository root, open four terminals: one for the bot, one for the API,
one for the frontend, and one for the HTTPS tunnel.

Terminal 1 — start the API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn wordle_service.api:app --host 127.0.0.1 --port 8000
```

Terminal 2 — install and start the frontend:

```powershell
Set-Location assistantmini\wordle_activity
npm install
npm run dev
```

The frontend proxies `/api` requests to the local API. The Activity must be
opened inside Discord; opening the local Vite page in a normal browser will not
complete the Embedded App SDK handshake.

Terminal 3 — start the HTTPS tunnel for port 5173. For example, with
Cloudflare Tunnel installed:

```powershell
cloudflared tunnel --url http://127.0.0.1:5173
```

The tunnel command prints a public HTTPS URL. In the Discord Developer Portal,
open the existing AssistantMini application and:

1. Add the URL as the `/` Activity URL mapping.
2. Enable Activities.
3. Add `https://127.0.0.1` as the OAuth2 redirect URI required for the
   Embedded App SDK authorization flow.
4. Ensure the bot is installed in the test server.

Create `assistantmini/wordle_activity/.env.local` from `.env.example`, and set
`VITE_DISCORD_CLIENT_ID` to the same app ID. The Vite server only accepts the
configured tunnel host. If Discord reports a host-not-allowed error, set
`VITE_ALLOWED_HOST` to the tunnel hostname in `.env.local` and restart Vite:

```powershell
$env:VITE_ALLOWED_HOST = "your-tunnel-host.example"
npm run dev
```

In the bot terminal, start the bot using your normal startup command. It syncs
slash commands at startup; allow time for the global command `/am-wordle` to
appear. Use that command in a server text channel to launch the Activity.

## API behavior and data

- The API exchanges the Embedded App SDK authorization code with Discord.
- It verifies the user through Discord OAuth and checks guild membership using
  the bot token. The frontend cannot choose another user's ID.
- A unique `(guild_id, user_id, puzzle_date)` key prevents duplicate daily
  games. The API limits games to six guesses and stores attempts/results.
- The answer is not returned until the game is complete.
- The leaderboard is all-time for the current guild; it only lists players
  with at least one win. It displays completed games, wins, and average guesses
  over wins.
- SQLite is stored at `assistantminidata/wordle.db` by default. Back it up and
  ensure the host keeps this file across deployments. Set `WORDLE_DB_PATH` to
  a persistent path if needed.

The word list in `wordle_service/wordle_words.py` is a small, original starter
dictionary. Expand it with a properly licensed five-letter word list before
public launch. Keep the answer list and its order stable after launch so a
deployment does not change that day's answer.

Run the API tests from the repository root with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s assistantmini -p test_wordle_api.py -v
```

## Production deployment

Build the frontend with `npm run build`, then restart the FastAPI service; it
serves the `dist` folder automatically when it exists. Deploy that service
behind a public HTTPS reverse proxy and preserve the
`assistantminidata/wordle.db` file. The application URL mapping should point
`/` at this service. The Activity calls the API with same-origin `/api` paths.
Add the exact Activity origin,
`https://<application-id>.discordsays.com`, to `WORDLE_ALLOWED_ORIGINS` if it
is not already allowed. Store `DISCORD_TOKEN`, `DISCORD_CLIENT_SECRET`, and
`WORDLE_SECRET_KEY` in the host's secret manager, not in source control.

If the bot and API are deployed separately, ensure the API's data directory is
persistent. The bot itself does not read the Wordle database; the Activity
leaderboard is served by the API. Separate ephemeral SQLite files will lose
scores on redeploy.
