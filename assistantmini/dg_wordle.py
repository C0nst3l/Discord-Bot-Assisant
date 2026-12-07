import asyncio
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from io import BytesIO
import json
import re
import sqlite3
from pathlib import Path
from typing import Awaitable, Callable, Optional, Union
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from PIL import Image, ImageDraw, ImageFilter, ImageFont


DATA_DIRECTORY = Path(__file__).resolve().parent.parent / "assistantminidata"
WORD_LIST_FILE = DATA_DIRECTORY / "dg_wordle_words.json"
DATABASE_FILE = DATA_DIRECTORY / "dg_wordle.db"
LONDON_TIMEZONE = ZoneInfo("Europe/London")

WORD_LENGTH = 5
MAX_GUESSES = 6
WORD_LIST_FILENAME = "dg_wordle_words.json"
IMAGE_WIDTH = 340
BACKGROUND = "#0b1118"
PANEL = "#111b26"
PANEL_BORDER = "#334454"
PANEL_INNER_BORDER = "#243240"
EMPTY_TILE = "#182532"
EMPTY_BORDER = "#364859"
CORRECT = "#369169"
PRESENT = "#be9138"
ABSENT = "#374554"
KEYBOARD = "#4a5b6c"

_user_locks: dict[int, asyncio.Lock] = {}
_pending_invalid_notices: dict[int, discord.Message] = {}


class WordListError(ValueError):
    pass


def _word_list_candidates() -> list[Path]:
    module_directory = Path(__file__).resolve().parent
    working_directory = Path.cwd()
    candidates = [
        DATA_DIRECTORY / WORD_LIST_FILENAME,
        module_directory / "assistantminidata" / WORD_LIST_FILENAME,
        working_directory / "assistantminidata" / WORD_LIST_FILENAME,
        module_directory / WORD_LIST_FILENAME,
        module_directory / "assistantmini" / "assistantminidata" / WORD_LIST_FILENAME,
        working_directory / "assistantmini" / "assistantminidata" / WORD_LIST_FILENAME,
    ]
    return list(dict.fromkeys(candidates))


def _word_list_path() -> Path:
    candidates = _word_list_candidates()
    return next(
        (path for path in candidates if path.is_file()),
        candidates[0],
    )


def _database_file_path() -> Path:
    word_list_path = _word_list_path()
    if word_list_path.is_file():
        return word_list_path.with_name("dg_wordle.db")
    return DATABASE_FILE


def _log_missing_word_list() -> None:
    print(
        f"[WORDLE] Runtime cwd: {Path.cwd()}; module: "
        f"{Path(__file__).resolve()}"
    )
    for path in _word_list_candidates():
        try:
            wordle_entries = sorted(
                entry.name
                for entry in path.parent.iterdir()
                if "wordle" in entry.name.casefold()
            )
            print(
                f"[WORDLE] Directory {path.parent} exists="
                f"{path.parent.is_dir()}; Wordle entries={wordle_entries}"
            )
        except OSError as error:
            print(
                f"[WORDLE] Could not inspect {path.parent}: {error}"
            )


def normalize_word_list(data: object) -> list[str]:
    if not isinstance(data, list):
        raise WordListError(
            "The Wordle word file must contain a JSON list of 5-letter words."
        )

    words = []
    seen = set()
    for word in data:
        if (
            not isinstance(word, str)
            or re.fullmatch(r"[a-zA-Z]{5}", word.strip(), flags=re.ASCII) is None
        ):
            raise WordListError(
                "The Wordle word file must contain only 5-letter English words."
            )
        normalized = word.strip().lower()
        if normalized not in seen:
            seen.add(normalized)
            words.append(normalized)

    if not words:
        raise WordListError(
            "The Wordle word list is empty. Add 5-letter words to "
            "`assistantminidata/dg_wordle_words.json`."
        )
    return words


def load_words() -> list[str]:
    word_list_path = _word_list_path()
    try:
        with word_list_path.open("r", encoding="utf-8") as file:
            return normalize_word_list(json.load(file))
    except FileNotFoundError as error:
        checked_paths = ", ".join(
            str(path) for path in _word_list_candidates()
        )
        print(f"[WORDLE] Word list not found. Checked: {checked_paths}")
        _log_missing_word_list()
        raise WordListError(
            "The Wordle word list is missing. Add 5-letter words to "
            "`assistantminidata/dg_wordle_words.json`."
        ) from error
    except json.JSONDecodeError as error:
        raise WordListError(
            "The Wordle word list contains invalid JSON. Please fix "
            "`assistantminidata/dg_wordle_words.json`."
        ) from error
    except OSError as error:
        raise WordListError(
            "The Wordle word list could not be read. Please contact an "
            "administrator."
        ) from error


def select_daily_word(words: list[str], london_day: date) -> str:
    return words[london_day.toordinal() % len(words)]


def score_guess(guess: str, answer: str) -> list[str]:
    result = ["absent"] * WORD_LENGTH
    remaining = Counter(answer)

    for index, letter in enumerate(guess):
        if letter == answer[index]:
            result[index] = "correct"
            remaining[letter] -= 1

    for index, letter in enumerate(guess):
        if result[index] == "correct":
            continue
        if remaining[letter] > 0:
            result[index] = "present"
            remaining[letter] -= 1

    return result


def _database_connection() -> sqlite3.Connection:
    database_file = _database_file_path()
    database_file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_file, timeout=10)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dg_wordle_daily_answers (
            london_day TEXT PRIMARY KEY,
            answer TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dg_wordle_games (
            user_id TEXT NOT NULL,
            london_day TEXT NOT NULL,
            answer TEXT NOT NULL,
            guesses TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'won', 'lost')),
            board_message_id TEXT,
            PRIMARY KEY (user_id, london_day)
        )
        """
    )
    connection.commit()
    return connection


def get_daily_answer(words: list[str], london_day: date) -> str:
    day_key = london_day.isoformat()
    with closing(_database_connection()) as connection:
        row = connection.execute(
            "SELECT answer FROM dg_wordle_daily_answers WHERE london_day = ?",
            (day_key,)
        ).fetchone()
        if row is not None:
            answer = row[0]
            if answer not in words:
                raise WordListError(
                    "Today's saved answer is missing from the current word "
                    "list. Restore it to `assistantminidata/dg_wordle_words.json` "
                    "or contact an administrator."
                )
            return answer

        answer = select_daily_word(words, london_day)
        connection.execute(
            "INSERT INTO dg_wordle_daily_answers (london_day, answer) "
            "VALUES (?, ?)",
            (day_key, answer)
        )
        connection.commit()
        return answer


def _load_game(user_id: int, london_day: date) -> Optional[dict]:
    with closing(_database_connection()) as connection:
        row = connection.execute(
            """
            SELECT answer, guesses, status, board_message_id
            FROM dg_wordle_games
            WHERE user_id = ? AND london_day = ?
            """,
            (str(user_id), london_day.isoformat())
        ).fetchone()

    if row is None:
        return None

    try:
        guesses = json.loads(row[1])
    except json.JSONDecodeError as error:
        raise sqlite3.DatabaseError(
            f"Saved Wordle guesses are invalid for user {user_id}."
        ) from error
    if (
        not isinstance(guesses, list)
        or any(
            not isinstance(guess, str)
            or re.fullmatch(r"[a-z]{5}", guess, flags=re.ASCII) is None
            for guess in guesses
        )
        or row[2] not in {"active", "won", "lost"}
    ):
        raise sqlite3.DatabaseError(
            f"Saved Wordle game is invalid for user {user_id}."
        )

    return {
        "answer": row[0],
        "guesses": guesses,
        "status": row[2],
        "board_message_id": row[3],
    }


def _create_game(user_id: int, london_day: date, answer: str) -> dict:
    game = {
        "answer": answer,
        "guesses": [],
        "status": "active",
        "board_message_id": None,
    }
    with closing(_database_connection()) as connection:
        connection.execute(
            """
            INSERT INTO dg_wordle_games (
                user_id, london_day, answer, guesses, status, board_message_id
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(user_id),
                london_day.isoformat(),
                answer,
                "[]",
                "active",
                None,
            )
        )
        connection.commit()
    return game


def _save_game(user_id: int, london_day: date, game: dict) -> None:
    with closing(_database_connection()) as connection:
        cursor = connection.execute(
            """
            UPDATE dg_wordle_games
            SET guesses = ?, status = ?, board_message_id = ?
            WHERE user_id = ? AND london_day = ?
            """,
            (
                json.dumps(game["guesses"]),
                game["status"],
                game["board_message_id"],
                str(user_id),
                london_day.isoformat(),
            )
        )
        if cursor.rowcount != 1:
            raise sqlite3.DatabaseError(
                f"Could not save Wordle game for user {user_id}."
            )
        connection.commit()


def _font(size: int) -> Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]:
    try:
        return ImageFont.truetype("arialbd.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def render_board(guesses: list[str], answer: str) -> Image.Image:
    tile_size = 44
    tile_gap = 5
    side_margin = (IMAGE_WIDTH - (WORD_LENGTH * tile_size + (WORD_LENGTH - 1) * tile_gap)) // 2
    board_top = 75
    board_height = MAX_GUESSES * tile_size + (MAX_GUESSES - 1) * tile_gap
    keyboard_top = board_top + board_height + 16
    key_height = 28
    key_gap = 5
    image_height = keyboard_top + 3 * key_height + 2 * key_gap + 43

    image = Image.new("RGB", (IMAGE_WIDTH, image_height), BACKGROUND)
    shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        (10, 13, IMAGE_WIDTH - 10, image_height - 7),
        radius=18,
        fill=(0, 0, 0, 145),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    image = Image.alpha_composite(image.convert("RGBA"), shadow)
    draw = ImageDraw.Draw(image)
    card = (9, 8, IMAGE_WIDTH - 9, image_height - 9)
    draw.rounded_rectangle(card, radius=18, fill=PANEL, outline=PANEL_BORDER, width=2)
    draw.rounded_rectangle(
        (13, 12, IMAGE_WIDTH - 13, image_height - 13),
        radius=15,
        outline=PANEL_INNER_BORDER,
        width=1,
    )

    draw.text(
        (IMAGE_WIDTH // 2, 29),
        "WORDLE",
        fill="#f0f5f9",
        font=_font(20),
        anchor="mm",
    )
    draw.text(
        (IMAGE_WIDTH // 2, 49),
        "DAILY PUZZLE",
        fill="#91a2b2",
        font=_font(8),
        anchor="mm",
    )
    draw.line((34, 63, IMAGE_WIDTH - 34, 63), fill="#2b3a49", width=1)

    tile_font = _font(26)
    key_font = _font(12)
    keyboard_states: dict[str, str] = {}
    priority = {"absent": 0, "present": 1, "correct": 2}

    for row_index in range(MAX_GUESSES):
        guess = guesses[row_index] if row_index < len(guesses) else None
        statuses = score_guess(guess, answer) if guess is not None else []
        for column_index in range(WORD_LENGTH):
            left = side_margin + column_index * (tile_size + tile_gap)
            top = board_top + row_index * (tile_size + tile_gap)
            if guess is None:
                fill = EMPTY_TILE
                outline = EMPTY_BORDER
            else:
                status = statuses[column_index]
                fill = {
                    "correct": CORRECT,
                    "present": PRESENT,
                    "absent": ABSENT,
                }[status]
                outline = fill
                letter = guess[column_index]
                if (
                    letter not in keyboard_states
                    or priority[status] > priority[keyboard_states[letter]]
                ):
                    keyboard_states[letter] = status

            draw.rounded_rectangle(
                (left, top + 2, left + tile_size, top + tile_size + 2),
                radius=6,
                fill="#0b121a",
            )
            draw.rounded_rectangle(
                (left, top, left + tile_size, top + tile_size),
                radius=6,
                fill=fill,
                outline=outline,
                width=1,
            )
            if guess is not None:
                draw.text(
                    (left + tile_size // 2, top + tile_size // 2),
                    guess[column_index].upper(),
                    fill="white",
                    font=tile_font,
                    anchor="mm",
                )

    keyboard_rows = ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM")
    key_width = 27
    keyboard_row_widths = (
        len(keyboard_rows[0]) * key_width + (len(keyboard_rows[0]) - 1) * 3,
        len(keyboard_rows[1]) * key_width + (len(keyboard_rows[1]) - 1) * 3,
        len(keyboard_rows[2]) * key_width + (len(keyboard_rows[2]) - 1) * 3,
    )

    for row_index, keys in enumerate(keyboard_rows):
        row_width = keyboard_row_widths[row_index]
        left_start = (IMAGE_WIDTH - row_width) // 2
        for key_index, letter in enumerate(keys):
            left = left_start + key_index * (key_width + 3)
            top = keyboard_top + row_index * (key_height + key_gap)
            status = keyboard_states.get(letter.lower())
            fill = (
                CORRECT if status == "correct"
                else PRESENT if status == "present"
                else ABSENT if status == "absent"
                else KEYBOARD
            )
            draw.rounded_rectangle(
                (left, top + 2, left + key_width, top + key_height + 2),
                radius=4,
                fill="#0b121a",
            )
            draw.rounded_rectangle(
                (left, top, left + key_width, top + key_height),
                radius=4,
                fill=fill,
            )
            draw.text(
                (left + key_width // 2, top + key_height // 2),
                letter,
                fill="white",
                font=key_font,
                anchor="mm",
            )

    return image.convert("RGB")


def _game_content(game: dict) -> str:
    attempts = len(game["guesses"])
    if game["status"] == "won":
        return f"Wordle solved in {attempts}/{MAX_GUESSES} guesses."
    if game["status"] == "lost":
        return (
            f"Game over. Today's word was **{game['answer'].upper()}**."
        )
    return (
        f"Wordle · {attempts}/{MAX_GUESSES} guesses\n"
        "Send a 5-letter guess in this DM."
    )


def _board_file(game: dict) -> discord.File:
    image = render_board(game["guesses"], game["answer"])
    output = BytesIO()
    image.save(output, format="PNG")
    output.seek(0)
    return discord.File(output, filename="dg_wordle_board.png")


def _current_london_day() -> date:
    return datetime.now(LONDON_TIMEZONE).date()


def _user_lock(user_id: int) -> asyncio.Lock:
    if user_id not in _user_locks:
        _user_locks[user_id] = asyncio.Lock()
    return _user_locks[user_id]


async def _edit_or_send_board(
    channel: discord.DMChannel,
    user_id: int,
    london_day: date,
    game: dict,
) -> None:
    board_message = None
    message_id = game["board_message_id"]
    if message_id is not None:
        try:
            board_message = await channel.fetch_message(int(message_id))
        except discord.NotFound:
            board_message = None

    if board_message is None:
        board_message = await channel.send(
            content=_game_content(game),
            file=_board_file(game),
        )
        game["board_message_id"] = str(board_message.id)
        _save_game(user_id, london_day, game)
        return

    await board_message.edit(
        content=_game_content(game),
        attachments=[_board_file(game)],
    )


def register_wordle(
    tree: app_commands.CommandTree,
) -> Callable[[discord.Message], Awaitable[None]]:
    @tree.command(
        name="wordle",
        description="Start today's private Wordle game in your DMs."
    )
    @app_commands.guild_only()
    async def wordle_command(interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        user = interaction.user
        london_day = _current_london_day()

        try:
            words = load_words()
            async with _user_lock(user.id):
                game = _load_game(user.id, london_day)
                if game is None:
                    answer = get_daily_answer(words, london_day)
                    game = _create_game(user.id, london_day, answer)
                elif game["status"] != "active":
                    await interaction.followup.send(
                        "You've already completed today's Wordle.",
                        ephemeral=True,
                    )
                    return

                dm_channel = await user.create_dm()
                await _edit_or_send_board(
                    dm_channel,
                    user.id,
                    london_day,
                    game,
                )
        except WordListError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.followup.send(
                "I couldn't DM you. Enable direct messages from server "
                "members, then run `/wordle` again.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as error:
            print(f"[WORDLE] Could not send the board to user {user.id}: {error}")
            await interaction.followup.send(
                "I couldn't send or update your Wordle board. Please try "
                "again later.",
                ephemeral=True,
            )
            return
        except sqlite3.Error as error:
            print(f"[WORDLE] Could not load or save user {user.id}'s game: {error}")
            await interaction.followup.send(
                "Your Wordle game couldn't be saved. Please try again later.",
                ephemeral=True,
            )
            return
        except OSError as error:
            print(f"[WORDLE] Could not access game storage: {error}")
            await interaction.followup.send(
                "Wordle game storage is unavailable. Please try again later.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            "Today's Wordle board is in your DMs. Send your guesses there.",
            ephemeral=True,
        )

    async def on_wordle_dm_message(message: discord.Message) -> None:
        if (
            message.guild is not None
            or not isinstance(message.channel, discord.DMChannel)
            or message.author.bot
        ):
            return

        user_id = message.author.id
        london_day = _current_london_day()
        try:
            async with _user_lock(user_id):
                game = _load_game(user_id, london_day)
                if game is None or game["status"] != "active":
                    return

                previous_notice = _pending_invalid_notices.pop(user_id, None)
                if previous_notice is not None:
                    try:
                        await previous_notice.delete()
                    except discord.NotFound:
                        pass
                    except discord.HTTPException as error:
                        print(
                            f"[WORDLE] Could not delete the invalid-word "
                            f"notice for user {user_id}: {error}"
                        )

                try:
                    words = load_words()
                except WordListError as error:
                    print(f"[WORDLE] Could not validate a guess: {error}")
                    await message.channel.send(str(error))
                    return

                guess = message.content.strip().lower()
                if re.fullmatch(r"[a-z]{5}", guess, flags=re.ASCII) is None:
                    await message.channel.send(
                        "Please send a 5-letter word."
                    )
                    return
                if guess not in words:
                    _pending_invalid_notices[user_id] = (
                        await message.channel.send(
                            f"{guess} is not in our list of Valid Words"
                        )
                    )
                    return

                game["guesses"].append(guess)
                if guess == game["answer"]:
                    game["status"] = "won"
                elif len(game["guesses"]) == MAX_GUESSES:
                    game["status"] = "lost"
                _save_game(user_id, london_day, game)
                await _edit_or_send_board(
                    message.channel,
                    user_id,
                    london_day,
                    game,
                )
        except discord.HTTPException as error:
            print(
                f"[WORDLE] Could not update the board for user {user_id}: {error}"
            )
            try:
                await message.channel.send(
                    "Your guess was recorded, but I couldn't update the board. "
                    "Run `/wordle` in a server to try again."
                )
            except discord.HTTPException as send_error:
                print(
                    f"[WORDLE] Could not notify user {user_id} about the "
                    f"board error: {send_error}"
                )
        except sqlite3.Error as error:
            print(f"[WORDLE] Could not save a guess for user {user_id}: {error}")
            await message.channel.send(
                "Your guess couldn't be saved. Please try again."
            )
        except OSError as error:
            print(f"[WORDLE] Could not access game storage: {error}")
            await message.channel.send(
                "Wordle game storage is unavailable. Please try again later."
            )

    return on_wordle_dm_message
