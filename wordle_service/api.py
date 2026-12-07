import base64
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import time

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.staticfiles import StaticFiles

from .wordle_words import ANSWER_WORDS, VALID_GUESSES


SERVICE_DIR = Path(__file__).resolve().parent
REPOSITORY_DIR = SERVICE_DIR.parent
load_dotenv(REPOSITORY_DIR / "assistantmini" / ".env")

DATA_DIR = REPOSITORY_DIR / "assistantminidata"
DATABASE_PATH = Path(
    os.getenv("WORDLE_DB_PATH", str(DATA_DIR / "wordle.db"))
)
DISCORD_API_URL = "https://discord.com/api/v10"
SESSION_TTL_SECONDS = 60 * 60


class AuthPayload(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    guild_id: str = Field(pattern=r"^[0-9]{1,22}$")


class GuessPayload(BaseModel):
    guess: str = Field(min_length=1, max_length=32)


class Identity(BaseModel):
    user_id: str
    guild_id: str
    display_name: str


def _secret_key() -> bytes:
    value = os.getenv("WORDLE_SECRET_KEY")
    if not value:
        raise HTTPException(
            status_code=503,
            detail="Wordle server secret is not configured.",
        )
    return value.encode("utf-8")


def _required_environment(*names: str) -> dict[str, str]:
    values = {name: os.getenv(name) for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise HTTPException(
            status_code=503,
            detail=(
                "Wordle authentication is not configured. Missing server "
                f"settings: {', '.join(missing)}."
            ),
        )
    return {name: value for name, value in values.items() if value is not None}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _encode_token(payload: dict) -> str:
    body = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ).rstrip(b"=")
    signature = hmac.new(_secret_key(), body, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=")
    return f"{body.decode()}.{encoded_signature.decode()}"


def _decode_token(token: str) -> dict:
    try:
        body_part, signature_part = token.split(".", 1)
        body = body_part.encode()
        provided_signature = base64.urlsafe_b64decode(
            signature_part + "=" * (-len(signature_part) % 4)
        )
        expected_signature = hmac.new(
            _secret_key(), body, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(provided_signature, expected_signature):
            raise ValueError("Invalid signature")
        payload = json.loads(
            base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4))
        )
        if not isinstance(payload, dict) or payload.get("exp", 0) <= time.time():
            raise ValueError("Expired session")
        if not all(
            isinstance(payload.get(key), str)
            for key in ("user_id", "guild_id", "display_name")
        ):
            raise ValueError("Invalid session")
        return payload
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=401,
            detail="Your Wordle session is invalid or expired. Reopen the Activity.",
        ) from error


def get_current_identity(
    authorization: str | None = Header(default=None),
) -> Identity:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sign in to play Wordle.")
    payload = _decode_token(authorization[7:])
    return Identity(
        user_id=payload["user_id"],
        guild_id=payload["guild_id"],
        display_name=payload["display_name"],
    )


def get_connection() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def database_session():
    connection = get_connection()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database() -> None:
    with database_session() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS wordle_games (
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                puzzle_date TEXT NOT NULL,
                guesses TEXT NOT NULL DEFAULT '[]',
                attempts INTEGER NOT NULL DEFAULT 0,
                won INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                PRIMARY KEY (guild_id, user_id, puzzle_date)
            );

            CREATE TABLE IF NOT EXISTS wordle_members (
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );

            CREATE INDEX IF NOT EXISTS wordle_games_leaderboard
                ON wordle_games (guild_id, completed, won, attempts);
            """
        )


def check_guess(guess: str, answer: str) -> list[str]:
    result = ["absent"] * 5
    remaining = list(answer)

    for index, letter in enumerate(guess):
        if letter == answer[index]:
            result[index] = "correct"
            remaining[index] = ""

    for index, letter in enumerate(guess):
        if result[index] == "correct":
            continue
        if letter in remaining:
            result[index] = "present"
            remaining[remaining.index(letter)] = ""

    return result


def get_daily_word(puzzle_date: str, secret: bytes | None = None) -> str:
    key = secret if secret is not None else _secret_key()
    digest = hmac.new(
        key,
        f"wordle-answer:{puzzle_date}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    return ANSWER_WORDS[int.from_bytes(digest[:8], "big") % len(ANSWER_WORDS)]


def _today() -> str:
    return _utc_now().date().isoformat()


def _ensure_game(
    connection: sqlite3.Connection,
    identity: Identity,
    puzzle_date: str,
) -> sqlite3.Row:
    connection.execute(
        """
        INSERT OR IGNORE INTO wordle_games
            (guild_id, user_id, puzzle_date, started_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            identity.guild_id,
            identity.user_id,
            puzzle_date,
            _utc_now().isoformat(),
        ),
    )
    row = connection.execute(
        """
        SELECT * FROM wordle_games
        WHERE guild_id = ? AND user_id = ? AND puzzle_date = ?
        """,
        (identity.guild_id, identity.user_id, puzzle_date),
    ).fetchone()
    if row is None:
        raise RuntimeError("The daily Wordle game could not be loaded.")
    return row


def _game_response(row: sqlite3.Row) -> dict:
    response = {
        "date": row["puzzle_date"],
        "attempts": row["attempts"],
        "guesses": json.loads(row["guesses"]),
        "completed": bool(row["completed"]),
        "won": bool(row["won"]),
    }
    if row["completed"]:
        response["answer"] = get_daily_word(row["puzzle_date"])
    return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="AssistantMini Wordle API", lifespan=lifespan)

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "WORDLE_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
client_id = os.getenv("DISCORD_CLIENT_ID")
if client_id:
    activity_origin = f"https://{client_id}.discordsays.com"
    if activity_origin not in allowed_origins:
        allowed_origins.append(activity_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth")
async def authenticate(payload: AuthPayload):
    config = _required_environment(
        "DISCORD_CLIENT_ID",
        "DISCORD_CLIENT_SECRET",
        "DISCORD_TOKEN",
        "WORDLE_SECRET_KEY",
    )
    async with httpx.AsyncClient(
        base_url=f"{DISCORD_API_URL}/", timeout=10
    ) as discord_api:
        try:
            token_response = await discord_api.post(
                "oauth2/token",
                data={
                    "client_id": config["DISCORD_CLIENT_ID"],
                    "client_secret": config["DISCORD_CLIENT_SECRET"],
                    "grant_type": "authorization_code",
                    "code": payload.code,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as error:
            print(f"[WORDLE AUTH] Discord OAuth request failed: {error}")
            raise HTTPException(
                status_code=502,
                detail="Discord authorization is temporarily unavailable.",
            ) from error

        if token_response.status_code != 200:
            raise HTTPException(
                status_code=401,
                detail="Discord authorization failed. Reopen the Activity and try again.",
            )
        oauth_token = token_response.json().get("access_token")
        if not isinstance(oauth_token, str) or not oauth_token:
            raise HTTPException(
                status_code=502,
                detail="Discord authorization returned no access token.",
            )

        try:
            user_response = await discord_api.get(
                "users/@me",
                headers={"Authorization": f"Bearer {oauth_token}"},
            )
        except httpx.HTTPError as error:
            print(f"[WORDLE AUTH] Discord user lookup failed: {error}")
            raise HTTPException(
                status_code=502,
                detail="Discord user verification is temporarily unavailable.",
            ) from error

        if user_response.status_code != 200:
            raise HTTPException(
                status_code=401,
                detail="Discord could not verify your account.",
            )
        user = user_response.json()
        user_id = user.get("id")
        if not isinstance(user_id, str) or not user_id.isdigit():
            raise HTTPException(
                status_code=502,
                detail="Discord returned an invalid account identity.",
            )

        try:
            member_response = await discord_api.get(
                f"guilds/{payload.guild_id}/members/{user_id}",
                headers={"Authorization": f"Bot {config['DISCORD_TOKEN']}"},
            )
        except httpx.HTTPError as error:
            print(f"[WORDLE AUTH] Discord guild membership check failed: {error}")
            raise HTTPException(
                status_code=502,
                detail="Guild membership could not be verified right now.",
            ) from error

        if member_response.status_code == 404:
            raise HTTPException(
                status_code=403,
                detail="You must be a member of this server to play its Wordle.",
            )
        if member_response.status_code != 200:
            print(
                "[WORDLE AUTH] Guild membership check returned "
                f"HTTP {member_response.status_code}."
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    "The bot could not verify membership. Confirm it is in this "
                    "server and that its token is configured."
                ),
            )

    member = member_response.json()
    discord_user = member.get("user", user)
    display_name = (
        member.get("nick")
        or discord_user.get("global_name")
        or discord_user.get("username")
        or "Discord user"
    )
    identity = Identity(
        user_id=user_id,
        guild_id=payload.guild_id,
        display_name=str(display_name)[:100],
    )

    with database_session() as connection:
        connection.execute(
            """
            INSERT INTO wordle_members (guild_id, user_id, display_name, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                display_name = excluded.display_name,
                updated_at = excluded.updated_at
            """,
            (
                identity.guild_id,
                identity.user_id,
                identity.display_name,
                _utc_now().isoformat(),
            ),
        )

    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    session_token = _encode_token(
        {
            "user_id": identity.user_id,
            "guild_id": identity.guild_id,
            "display_name": identity.display_name,
            "exp": expires_at,
        }
    )
    return {
        "session_token": session_token,
        "discord_access_token": oauth_token,
        "expires_at": expires_at,
        "user_id": identity.user_id,
        "guild_id": identity.guild_id,
        "display_name": identity.display_name,
    }


@app.get("/api/game")
def get_game(identity: Identity = Depends(get_current_identity)):
    puzzle_date = _today()
    with database_session() as connection:
        row = _ensure_game(connection, identity, puzzle_date)
        return _game_response(row)


@app.post("/api/game/guess")
def submit_guess(
    payload: GuessPayload,
    identity: Identity = Depends(get_current_identity),
):
    guess = payload.guess.strip().upper()
    if len(guess) != 5 or not guess.isascii() or not guess.isalpha():
        raise HTTPException(status_code=400, detail="Enter a five-letter word.")
    if guess not in VALID_GUESSES:
        raise HTTPException(status_code=400, detail="That word is not in the game dictionary.")

    puzzle_date = _today()
    answer = get_daily_word(puzzle_date)
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = _ensure_game(connection, identity, puzzle_date)
        if row["completed"]:
            raise HTTPException(status_code=409, detail="Today's game is already complete.")

        guesses = json.loads(row["guesses"])
        results = check_guess(guess, answer)
        guesses.append({"word": guess, "results": results})
        attempts = row["attempts"] + 1
        won = guess == answer
        completed = won or attempts >= 6
        completed_at = _utc_now().isoformat() if completed else None

        connection.execute(
            """
            UPDATE wordle_games
            SET guesses = ?, attempts = ?, won = ?, completed = ?, completed_at = ?
            WHERE guild_id = ? AND user_id = ? AND puzzle_date = ?
            """,
            (
                json.dumps(guesses),
                attempts,
                int(won),
                int(completed),
                completed_at,
                identity.guild_id,
                identity.user_id,
                puzzle_date,
            ),
        )
        connection.commit()
        response = {
            "guess": guess,
            "results": results,
            "attempts": attempts,
            "completed": completed,
            "won": won,
        }
        if completed:
            response["answer"] = answer
        return response
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


@app.get("/api/leaderboard")
def get_leaderboard(
    identity: Identity = Depends(get_current_identity),
    limit: int = Query(default=10, ge=1, le=25),
):
    with database_session() as connection:
        rows = connection.execute(
            """
            SELECT
                games.user_id,
                members.display_name,
                COUNT(CASE WHEN games.completed = 1 THEN 1 END) AS games_played,
                COUNT(CASE WHEN games.won = 1 THEN 1 END) AS wins,
                AVG(CASE WHEN games.won = 1 THEN games.attempts END) AS average_winning_attempts
            FROM wordle_games AS games
            LEFT JOIN wordle_members AS members
                ON members.guild_id = games.guild_id
                AND members.user_id = games.user_id
            WHERE games.guild_id = ?
            GROUP BY games.user_id, members.display_name
            HAVING COUNT(CASE WHEN games.won = 1 THEN 1 END) > 0
            ORDER BY wins DESC, average_winning_attempts ASC, games.user_id ASC
            LIMIT ?
            """,
            (identity.guild_id, limit),
        ).fetchall()
    return {
        "guild_id": identity.guild_id,
        "entries": [
            {
                "rank": rank,
                "user_id": row["user_id"],
                "display_name": row["display_name"] or "Discord user",
                "games_played": row["games_played"],
                "wins": row["wins"],
                "average_winning_attempts": round(
                    row["average_winning_attempts"], 2
                ),
            }
            for rank, row in enumerate(rows, start=1)
        ],
    }


frontend_dist = (
    REPOSITORY_DIR / "assistantmini" / "wordle_activity" / "dist"
)
if frontend_dist.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=str(frontend_dist), html=True),
        name="wordle-activity",
    )
