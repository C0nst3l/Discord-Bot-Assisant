import asyncio
from datetime import date, datetime, timedelta
from io import BytesIO
import json
import math
import os
import random
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from typing import cast

import discord
from discord import app_commands
from discord.types.command import ApplicationCommand as ApplicationCommandPayload
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont


# ============================================================
# CONFIGURATION
# ============================================================

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")

if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN was not found. "
        "Make sure it is set in your .env file."
    )

SETTINGS_FILE = Path("server_settings.json")
GIVEAWAY_FILE = Path("active_giveaways.json")
ECONOMY_USERDATA_FILE = Path("economymini_userdata.json")
GUILD_LEVELING_USERDATA_FILE = Path("guildlevelling_userdata.json")
MESSAGE_LOG_CACHE_FILE = Path("message_log_cache.sqlite3")

MAX_FIELD_VALUE_LENGTH = 1024
MAX_REACTION_ROLE_MESSAGES = 10
PREMIUM_MAX_REACTION_ROLE_MESSAGES = 20
MAX_LEVEL_ROLE_REWARDS = 10
PREMIUM_MAX_LEVEL_ROLE_REWARDS = 20
MAX_REACTIONS_PER_MESSAGE = 20
MAX_GIVEAWAY_DURATION = 30 * 24 * 60 * 60
COMPLETED_GIVEAWAY_RETENTION = 48 * 60 * 60
MESSAGE_LOG_CACHE_RETENTION = 48 * 60 * 60
PREMIUM_SKU_NAME = "AssistantMini Premium"
COIN_CRATE_SKU_NAME = "MiniEconomy $1M Coins Crate"
COIN_CRATE_REWARD = 1_000_000
PREMIUM_SYNC_INTERVAL = 30 * 60
CURRENCY_NAME = "<:EMCoin:1558283161354506241> Coins"
CURRENCY_SYMBOL = "<:EMCoin:1558283161354506241>"
BANK_DAILY_INTEREST_RATE = 0.10
STARTING_BALANCE = 1000
DAILY_REWARD = 500
DAILY_COOLDOWN = 24 * 60 * 60
WEEKLY_REWARD = 5000
WEEKLY_COOLDOWN = 7 * 24 * 60 * 60
AUTOMOD_ENTRY_SPLIT_PATTERN = re.compile(r"[,./|]+")
LEVEL_UP_EXPERIENCE = 100
LEVEL_REWARD_EXPERIENCE = 5
GUILD_LEVEL_XP_MIN = 15
GUILD_LEVEL_XP_MAX = 30
GUILD_LEVEL_XP_COOLDOWN = 60
CAPTCHA_LENGTH = 6
CAPTCHA_MAX_ATTEMPTS = 5
CAPTCHA_EXPIRY_SECONDS = 5 * 60
CAPTCHA_CHARACTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PRIVATE_ECONOMY_EMBED_COMMANDS = {
    "economy-coin-flip",
    "economy-daily",
    "economy-weekly",
    "economy-wallet",
    "economy-bank",
    "economy-bank-deposit",
    "economy-bank-withdraw",
    "economy-job-apply",
    "economy-job-work",
    "economy-work-shift",
    "economy-job-quit",
    "economy-leaderboard",
}
MODULE_LABELS = {
    "giveaways": "Giveaways",
    "levelling": "Levelling",
    "economy": "Economy",
    "logging": "Logging",
    "counting": "Counting",
    "automod": "AutoMod",
    "reaction_roles": "Reaction Roles",
    "autorole": "AutoRole",
    "verification": "Verification",
}
MODULE_COMMANDS = {
    "giveaways": {
        "giveaway-create",
        "giveaway-list",
        "giveaway-end",
        "giveaway-reroll",
        "giveaway-role-entry",
        "giveaway-role-entry-remove",
        "giveaway-role-entry-list",
    },
    "levelling": {
        "level",
        "level-leaderboard",
        "level-set",
        "level-xp-add",
        "level-xp-remove",
        "level-role-add",
        "level-role-list",
        "level-role-remove",
        "level-channel-exclude",
        "level-channel-exclude-remove",
        "level-channel-exclude-list",
    },
    "economy": {
        "economy-daily",
        "economy-weekly",
        "economy-wallet",
        "economy-bank-deposit",
        "economy-bank-withdraw",
        "economy-bank",
        "economy-coin-flip",
        "economy-pay",
        "economy-job-apply",
        "economy-work-shift",
        "economy-job-quit",
        "economy-profile",
        "economy-leaderboard",
    },
    "counting": {
        "counting-channel",
        "counting-channel-remove",
    },
    "logging": {
        "log-role-ignore",
        "log-role-list",
        "log-role-remove",
    },
    "automod": {
        "automod-phrases-add",
        "automod-phrases-remove",
        "automod-phrases-list",
        "automod-log-channel",
    },
    "reaction_roles": {
        "reaction-role-new",
        "reaction-role-list",
        "reaction-role-remove",
    },
    "autorole": {
        "autorole-add",
        "autorole-list",
        "autorole-remove",
    },
    "verification": {
        "verification-setup",
    },
}
COMMAND_MODULES = {
    command_name: module_name
    for module_name, command_names in MODULE_COMMANDS.items()
    for command_name in command_names
}
VERIFICATION_TYPES = {
    "button": "Verify button",
    "captcha": "Visual CAPTCHA",
}
captcha_challenges = {}

# How often failed giveaway completions are retried.
RETRY_DELAY = 30
# ============================================================
# Job Configuration
# ============================================================
JOB_TITLES = [
    "Waiter",
    "Chef",
    "Teacher",
    "Doctor",
    "Vice President",
    "President",
]
JOB_SHIFTS = {
    "Waiter": 1,
    "Chef": 2,
    "Teacher": 3,
    "Doctor": 4,
    "Vice President": 5,
    "President": 6,
}
JOB_LEVEL_REQUIREMENTS = {
    "Doctor": 2,
    "Vice President": 5,
    "President": 10,
}
JOB_WAGES = {
    "Waiter": 1000,
    "Chef": 4000,
    "Teacher": 8000,
    "Doctor": 16000,
    "Vice President": 25000,
    "President": 60000,
}


def get_job_work_day(timestamp):
    local_now = datetime.fromtimestamp(timestamp)
    if local_now.hour < 1:
        local_now -= timedelta(days=1)
    return local_now.date().isoformat()


def get_missed_job_workday_count(user_data, job_title, from_day, through_day):
    elapsed_days = (through_day - from_day).days
    if elapsed_days <= 0:
        return 0

    shifts_worked = user_data.get("job_shifts_worked")
    completed_work_day = user_data.get("job_work_date")
    if (
        isinstance(shifts_worked, int)
        and not isinstance(shifts_worked, bool)
        and shifts_worked == JOB_SHIFTS[job_title]
        and user_data.get("job_work_job") == job_title
        and isinstance(completed_work_day, str)
    ):
        try:
            completed_date = date.fromisoformat(completed_work_day)
        except ValueError:
            completed_date = None

        if completed_date is not None and from_day < completed_date <= through_day:
            elapsed_days -= 1

    return elapsed_days


# ============================================================
# INTENTS
# ============================================================

intents = discord.Intents.all()


# ============================================================
# JSON HELPERS
# ============================================================

def load_json(path: Path, default):
    if not path.exists():
        return default

    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    except (json.JSONDecodeError, OSError) as error:
        print(f"[JSON] Could not load {path}: {error}")
        return default


def save_json(path: Path, data):
    """
    Atomically save JSON.

    The temporary file prevents the main JSON file from being
    left half-written if the process stops during saving.
    """

    temporary_path = path.with_suffix(path.suffix + ".tmp")

    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(
                data,
                file,
                indent=4,
                ensure_ascii=False
            )

        os.replace(temporary_path, path)
        return True

    except OSError as error:
        print(f"[JSON] Could not save {path}: {error}")

        try:
            if temporary_path.exists():
                temporary_path.unlink()
        except OSError:
            pass
        return False


# ============================================================
# SERVER SETTINGS
# ============================================================

server_settings = load_json(
    SETTINGS_FILE,
    {}
)


def get_default_server_settings():
    return {
        "colour": 0xffffff,
        "streamer": None,
        "assistantmini_premium": False,
        "giveaway_role_entries": {},
        "autoroles": [],
        "counting_channels": {},
        "automod_phrases": [],
        "automod_log_channel_id": None,
        "automod_owner_alerted": False,
        "log_ignored_roles": [],
        "reaction_role_messages": {},
        "verification": None,
        "modules": {
            module_name: module_name != "logging"
            for module_name in MODULE_LABELS
        }
    }


def get_server_settings(guild_id: int):
    guild_id_str = str(guild_id)

    if guild_id_str not in server_settings:
        server_settings[guild_id_str] = get_default_server_settings()
        save_json(
            SETTINGS_FILE,
            server_settings
        )

    return server_settings[guild_id_str]


def get_module_enabled(settings, module_name: str):
    if "modules" not in settings:
        return module_name != "logging"
    modules = settings["modules"]
    if not isinstance(modules, dict):
        return None

    enabled = modules.get(
        module_name,
        module_name != "logging"
    )
    return enabled if isinstance(enabled, bool) else None


def add_premium_footer(embed: discord.Embed, guild_id: int):
    settings = get_server_settings(guild_id)

    if settings.get("assistantmini_premium", False):
        return embed

    footer_text = embed.footer.text
    attribution = "⚡ Made by AssistantMini • Remove Watermark via Premium Subscription ⚡"

    if attribution not in (footer_text or ""):
        embed.set_footer(
            text=(
                f"{footer_text} • {attribution}"
                if footer_text
                else attribution
            )
        )

    return embed


# ============================================================
# GIVEAWAYS
# ============================================================

giveaways = load_json(
    GIVEAWAY_FILE,
    {}
)
economy_userdata = load_json(
    ECONOMY_USERDATA_FILE,
    {}
)
if not isinstance(economy_userdata, dict):
    raise ValueError(
        f"{ECONOMY_USERDATA_FILE} must contain a JSON object."
    )
economy_lock = asyncio.Lock()
guild_leveling_userdata = load_json(
    GUILD_LEVELING_USERDATA_FILE,
    {}
)
if not isinstance(guild_leveling_userdata, dict):
    raise ValueError(
        f"{GUILD_LEVELING_USERDATA_FILE} must contain a JSON object."
    )
guild_leveling_lock = asyncio.Lock()
counting_lock = asyncio.Lock()
automod_owner_alert_locks = {}


def get_guild_level_xp_required(level):
    return 100 + level * 50


def get_guild_level_total_experience(level):
    return level * 100 + 25 * level * (level - 1)


def get_guild_level_progress_from_total_experience(experience):
    low_level = 0
    high_level = experience // 100 + 1

    while low_level + 1 < high_level:
        middle_level = (low_level + high_level) // 2
        if get_guild_level_total_experience(middle_level) <= experience:
            low_level = middle_level
        else:
            high_level = middle_level

    level_experience = (
        experience - get_guild_level_total_experience(low_level)
    )
    return low_level, level_experience


def get_guild_leveling_progress(guild_id, user_id):
    guild_data = guild_leveling_userdata.get(str(guild_id), {})
    if not isinstance(guild_data, dict):
        guild_data = {}

    members = guild_data.get("members", {})
    if not isinstance(members, dict):
        members = {}

    user_data = members.get(str(user_id), {})
    if not isinstance(user_data, dict):
        user_data = {}

    return guild_data, members, user_data


def get_guild_level_rewards(guild_data):
    rewards = guild_data.get("level_roles", [])
    if not isinstance(rewards, list):
        return None

    validated_rewards = []
    role_ids = set()
    for reward in rewards:
        if not isinstance(reward, dict):
            return None

        role_id = reward.get("role_id")
        level = reward.get("level")
        if (
            not isinstance(role_id, str)
            or not role_id.isascii()
            or not role_id.isdigit()
            or not isinstance(level, int)
            or isinstance(level, bool)
            or level < 1
            or role_id in role_ids
        ):
            return None

        role_ids.add(role_id)
        validated_rewards.append({
            "role_id": role_id,
            "level": level,
        })

    return validated_rewards


async def assign_guild_level_rewards(
    member: discord.Member,
    rewards: list[dict],
    level: int,
    reason: str
) -> tuple[int, bool]:
    roles_to_add = []
    assignment_failed = False

    for reward in rewards:
        if reward["level"] > level:
            continue

        role = member.guild.get_role(int(reward["role_id"]))
        if role is None:
            print(
                f"[LEVELING] Configured reward role {reward['role_id']} "
                f"does not exist in guild {member.guild.id}."
            )
            assignment_failed = True
        elif role in member.roles:
            continue
        elif not role.is_assignable():
            print(
                f"[LEVELING] Cannot assign reward role {role.id} in guild "
                f"{member.guild.id}; check the bot's Manage Roles permission "
                "and role hierarchy."
            )
            assignment_failed = True
        else:
            roles_to_add.append(role)

    if roles_to_add:
        try:
            await member.add_roles(*roles_to_add, reason=reason)
        except discord.HTTPException as error:
            print(
                f"[LEVELING] Could not assign reward roles to member "
                f"{member.id} in guild {member.guild.id}: {error}"
            )
            return 0, False

    return len(roles_to_add), not assignment_failed


def get_account_created_at(user_data, now):
    created_at = user_data.get("created_at")
    if (
        isinstance(created_at, (int, float))
        and not isinstance(created_at, bool)
        and 0 <= created_at <= 253402300799
        and math.isfinite(created_at)
    ):
        return created_at

    return now


def get_bank_interest_day(timestamp):
    return get_job_work_day(timestamp)


def calculate_bank_interest(user_data, now):
    bank_balance = user_data.get("coins_banks", 0)
    if (
        not isinstance(bank_balance, int)
        or isinstance(bank_balance, bool)
        or bank_balance < 0
    ):
        return None

    current_day = get_bank_interest_day(now)
    last_interest_day = user_data.get("bank_interest_day")
    if last_interest_day is None:
        last_interest_day = get_bank_interest_day(
            get_account_created_at(user_data, now)
        )

    try:
        last_date = date.fromisoformat(last_interest_day)
        current_date = date.fromisoformat(current_day)
    except (TypeError, ValueError):
        return None

    elapsed_days = (current_date - last_date).days
    if elapsed_days < 0:
        return None

    updated_balance = bank_balance
    for _ in range(elapsed_days):
        updated_balance += int(
            updated_balance * BANK_DAILY_INTEREST_RATE
        )

    return {
        **user_data,
        "coins_banks": updated_balance,
        "bank_interest_day": current_day,
    }, updated_balance - bank_balance


def create_economy_user_data(now):
    return {
        "coins": STARTING_BALANCE,
        "coins_banks": 0,
        "bank_interest_day": get_bank_interest_day(now),
        "created_at": now,
        "last_daily": None,
        "level": 0,
        "level_exp": 0,
    }


def has_valid_level_progress(user_data):
    level = user_data.get("level", 0)
    experience = user_data.get("level_exp", 0)
    return (
        isinstance(level, int)
        and not isinstance(level, bool)
        and level >= 0
        and isinstance(experience, int)
        and not isinstance(experience, bool)
        and 0 <= experience < LEVEL_UP_EXPERIENCE
    )


def award_level_experience(user_data, amount=LEVEL_REWARD_EXPERIENCE):
    level = user_data.get("level", 0)
    experience = user_data.get("level_exp", 0) + amount
    level += experience // LEVEL_UP_EXPERIENCE
    experience %= LEVEL_UP_EXPERIENCE
    return {
        "level": level,
        "level_exp": experience,
    }


def initialize_economy_levels():
    changed = False
    for user_data in economy_userdata.values():
        if isinstance(user_data, dict):
            if "level" not in user_data:
                user_data["level"] = 0
                changed = True
            if "level_exp" not in user_data:
                user_data["level_exp"] = 0
                changed = True
            if "coins_banks" not in user_data:
                user_data["coins_banks"] = 0
                changed = True
            if "bank_interest_day" not in user_data:
                user_data["bank_interest_day"] = get_bank_interest_day(
                    time.time()
                )
                changed = True

    if changed and not save_json(ECONOMY_USERDATA_FILE, economy_userdata):
        raise RuntimeError(
            "Could not save existing EconomyMini account defaults."
        )


initialize_economy_levels()


async def apply_bank_interest_for_user(user_id, now=None):
    if now is None:
        now = time.time()

    async with economy_lock:
        user_data = economy_userdata.get(user_id)
        if user_data is None:
            return True
        if not isinstance(user_data, dict):
            print(
                f"[ECONOMY BANK] Invalid account for user {user_id}; "
                "interest was not applied."
            )
            return False

        result = calculate_bank_interest(user_data, now)
        if result is None:
            print(
                f"[ECONOMY BANK] Invalid bank balance or interest day "
                f"for user {user_id}; interest was not applied."
            )
            return False

        updated_user_data, interest_earned = result
        if updated_user_data == user_data:
            return True

        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data
        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            print(
                f"[ECONOMY BANK] Could not save interest for user "
                f"{user_id}; interest was not applied."
            )
            return False

        economy_userdata[user_id] = updated_user_data
        if interest_earned:
            print(
                f"[ECONOMY BANK] Applied {interest_earned:,} coins of "
                f"interest to user {user_id}."
            )

    return True


async def apply_due_bank_interest(now=None):
    if now is None:
        now = time.time()

    async with economy_lock:
        updated_economy_userdata = dict(economy_userdata)
        changed = False
        for user_id, user_data in economy_userdata.items():
            if not isinstance(user_data, dict):
                print(
                    f"[ECONOMY BANK] Invalid account for user {user_id}; "
                    "daily interest was skipped."
                )
                continue

            result = calculate_bank_interest(user_data, now)
            if result is None:
                print(
                    f"[ECONOMY BANK] Invalid bank balance or interest day "
                    f"for user {user_id}; daily interest was skipped."
                )
                continue

            updated_user_data, interest_earned = result
            if updated_user_data != user_data:
                updated_economy_userdata[user_id] = updated_user_data
                changed = True
                if interest_earned:
                    print(
                        f"[ECONOMY BANK] Applied {interest_earned:,} coins "
                        f"of interest to user {user_id}."
                    )

        if not changed:
            return True

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            print(
                "[ECONOMY BANK] Could not save daily interest; "
                "interest will be retried."
            )
            return False

        economy_userdata.clear()
        economy_userdata.update(updated_economy_userdata)

    return True


# giveaway_id -> asyncio.Task
giveaway_tasks = {}

# Prevent simultaneous entry modifications from racing.
giveaway_locks = {}

# Tracks persistent views that have already been registered.
registered_view_ids = set()


def award_coin_crate_purchase(user_id: int, entitlement_id: int):
    """Grant the configured reward for a single coin-crate entitlement."""

    user_key = str(user_id)
    user_data = economy_userdata.get(user_key, {})
    if not isinstance(user_data, dict):
        user_data = {}

    granted_entitlements = user_data.get("coin_crate_entitlements", [])
    if not isinstance(granted_entitlements, list):
        granted_entitlements = []

    entitlement_key = str(entitlement_id)
    if entitlement_key in granted_entitlements:
        return False

    now = time.time()
    balance = user_data.get("coins", STARTING_BALANCE)
    if not isinstance(balance, int) or isinstance(balance, bool) or balance < 0:
        balance = STARTING_BALANCE

    updated_user_data = {
        **user_data,
        "level": user_data.get("level", 0),
        "level_exp": user_data.get("level_exp", 0),
        "coins": balance + COIN_CRATE_REWARD,
        "created_at": get_account_created_at(user_data, now),
        "coin_crate_entitlements": [
            *granted_entitlements,
            entitlement_key,
        ],
    }

    updated_economy_userdata = dict(economy_userdata)
    updated_economy_userdata[user_key] = updated_user_data

    if not save_json(ECONOMY_USERDATA_FILE, updated_economy_userdata):
        return False

    economy_userdata[user_key] = updated_user_data
    print(
        f"[ECONOMY] Granted {COIN_CRATE_REWARD:,} coins to user "
        f"{user_id} for {COIN_CRATE_SKU_NAME} entitlement {entitlement_id}."
    )
    return True


def get_giveaway_lock(giveaway_id: str):
    if giveaway_id not in giveaway_locks:
        giveaway_locks[giveaway_id] = asyncio.Lock()

    return giveaway_locks[giveaway_id]


def prune_expired_giveaways(now=None):
    if now is None:
        now = time.time()

    retained_giveaways = {}
    for giveaway_id, giveaway in giveaways.items():
        completed_at = (
            giveaway.get("completed_at")
            if isinstance(giveaway, dict)
            else None
        )
        if (
            isinstance(completed_at, int)
            and not isinstance(completed_at, bool)
        ):
            is_expired = (
                0 <= completed_at <= now - COMPLETED_GIVEAWAY_RETENTION
            )
        elif (
            isinstance(completed_at, float)
            and math.isfinite(completed_at)
        ):
            is_expired = (
                0 <= completed_at
                and now - completed_at >= COMPLETED_GIVEAWAY_RETENTION
            )
        else:
            is_expired = False

        lock = giveaway_locks.get(giveaway_id)
        if lock is not None and lock.locked():
            is_expired = False

        if not is_expired:
            retained_giveaways[giveaway_id] = giveaway

    if len(retained_giveaways) == len(giveaways):
        return True

    if not save_json(GIVEAWAY_FILE, retained_giveaways):
        print("[GIVEAWAY] Could not save completed giveaway cleanup.")
        return False

    expired_ids = set(giveaways) - set(retained_giveaways)
    giveaways.clear()
    giveaways.update(retained_giveaways)
    for giveaway_id in expired_ids:
        giveaway_locks.pop(giveaway_id, None)

    return True


# ============================================================
# DURATION
# ============================================================

def parse_duration(duration: str):
    if not duration:
        return None

    duration = duration.strip().lower()

    match = re.fullmatch(
        r"(\d+)\s*([smhd])",
        duration
    )

    if not match:
        return None

    amount = int(match.group(1))
    unit = match.group(2)

    if amount <= 0:
        return None

    multipliers = {
        "s": 1,
        "m": 60,
        "h": 60 * 60,
        "d": 24 * 60 * 60
    }

    seconds = amount * multipliers[unit]

    if seconds > MAX_GIVEAWAY_DURATION:
        return None

    return seconds


def format_duration(seconds: int):
    if seconds % 86400 == 0:
        value = seconds // 86400
        return f"{value} day{'s' if value != 1 else ''}"

    if seconds % 3600 == 0:
        value = seconds // 3600
        return f"{value} hour{'s' if value != 1 else ''}"

    if seconds % 60 == 0:
        value = seconds // 60
        return f"{value} minute{'s' if value != 1 else ''}"

    return f"{seconds} second{'s' if seconds != 1 else ''}"


# ============================================================
# GIVEAWAY VALIDATION
# ============================================================

def validate_giveaway(giveaway_id: str, giveaway: dict):
    """
    Validate persistent giveaway data before attempting to use it.
    """

    required = {
        "id",
        "guild_id",
        "channel_id",
        "prize",
        "host_name",
        "end_time",
        "entries"
    }

    missing = required - set(giveaway.keys())

    if missing:
        print(
            f"[GIVEAWAY {giveaway_id}] "
            f"Missing fields: {sorted(missing)}"
        )
        return False

    try:
        int(giveaway["guild_id"])
        int(giveaway["channel_id"])
        float(giveaway["end_time"])

    except (TypeError, ValueError):
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "Invalid guild/channel/end_time data."
        )
        return False

    if not isinstance(giveaway["entries"], list):
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "entries is not a list."
        )
        return False

    completed_at = giveaway.get("completed_at")
    valid_completed_at = (
        isinstance(completed_at, int)
        and not isinstance(completed_at, bool)
        and 0 <= completed_at <= 253402300799
    ) or (
        isinstance(completed_at, float)
        and math.isfinite(completed_at)
        and 0 <= completed_at <= 253402300799
    )
    if completed_at is not None and not valid_completed_at:
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "Invalid completion timestamp."
        )
        return False

    entry_weights = giveaway.get(
        "entry_weights",
        {}
    )

    if not isinstance(entry_weights, dict):
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "entry_weights is not an object."
        )
        return False

    for user_id, weight in entry_weights.items():
        try:
            int(user_id)
            valid_weight = int(weight) >= 1

        except (TypeError, ValueError):
            valid_weight = False

        if not valid_weight:
            print(
                f"[GIVEAWAY {giveaway_id}] "
                f"Invalid entry weight for user {user_id!r}."
            )
            return False

    return True


def get_giveaway_ticket_count(giveaway: dict):
    entry_weights = giveaway.get(
        "entry_weights",
        {}
    )

    return sum(
        int(entry_weights.get(str(user_id), 1))
        for user_id in giveaway.get("entries", [])
    )


def get_active_giveaways_for_guild(guild_id: int):
    active_giveaways = []
    for giveaway_id, giveaway in giveaways.items():
        if not isinstance(giveaway, dict):
            print(
                f"[GIVEAWAY {giveaway_id}] Invalid saved giveaway data."
            )
            continue

        stored_guild_id = giveaway.get("guild_id")
        if isinstance(stored_guild_id, bool) or not isinstance(
            stored_guild_id,
            (str, int)
        ):
            print(
                f"[GIVEAWAY {giveaway_id}] Invalid saved guild ID."
            )
            continue

        try:
            belongs_to_guild = int(stored_guild_id) == guild_id
        except ValueError:
            print(
                f"[GIVEAWAY {giveaway_id}] Invalid saved guild ID."
            )
            continue

        if not belongs_to_guild or giveaway.get("completed_at") is not None:
            continue

        if not validate_giveaway(giveaway_id, giveaway):
            continue

        end_time = float(giveaway["end_time"])
        if not math.isfinite(end_time) or not 0 <= end_time <= 253402300799:
            print(
                f"[GIVEAWAY {giveaway_id}] Invalid saved end time."
            )
            continue

        if giveaway.get("id") != giveaway_id:
            print(
                f"[GIVEAWAY {giveaway_id}] Saved giveaway ID does not match "
                "its record key."
            )
            continue

        if (
            not isinstance(giveaway.get("prize"), str)
            or not isinstance(giveaway.get("host_name"), str)
        ):
            print(
                f"[GIVEAWAY {giveaway_id}] Invalid saved prize or host."
            )
            continue

        active_giveaways.append((giveaway_id, giveaway))

    active_giveaways.sort(
        key=lambda entry: (float(entry[1]["end_time"]), entry[0])
    )
    return active_giveaways


# ============================================================
# EMBEDS
# ============================================================

def create_giveaway_embed(giveaway: dict):
    guild_id = int(giveaway["guild_id"])

    colour = 0x44C2A1

    embed = discord.Embed(
        title="<:MAgiveawayprize:1557835856146989138>    Giveaway!",
        description=(
            "Click the button below to enter!"
        ),
        colour=discord.Colour(colour)
    )

    embed.add_field(
        name="Prize",
        value=giveaway["prize"][
            :MAX_FIELD_VALUE_LENGTH
        ],
        inline=False
    )

    embed.add_field(
        name="Host",
        value=giveaway["host_name"][
            :MAX_FIELD_VALUE_LENGTH
        ],
        inline=True
    )

    required_role_id = giveaway.get(
        "required_role_id"
    )

    if required_role_id:
        guild = client.get_guild(guild_id)

        role = None

        if guild:
            role = guild.get_role(
                int(required_role_id)
            )

        role_text = (
            role.mention
            if role
            else "Required role"
        )

        embed.add_field(
            name="Required Role",
            value=role_text,
            inline=True
        )

    embed.add_field(
        name="Entries",
        value=str(
            get_giveaway_ticket_count(giveaway)
        ),
        inline=True
    )

    end_timestamp = int(
        giveaway["end_time"]
    )

    embed.add_field(
        name="⏰ Ends",
        value=(
            f"<t:{end_timestamp}:R>\n"
            f"<t:{end_timestamp}:F>"
        ),
        inline=False
    )

    embed.set_footer(
        text=f"Giveaway ID: {giveaway['id']}"
    )

    return add_premium_footer(
        embed,
        guild_id
    )


def create_finished_embed(
    giveaway: dict,
    winner_id: int | None
):
    guild_id = int(giveaway["guild_id"])

    settings = get_server_settings(
        guild_id
    )

    embed = discord.Embed(
        title="<:MAgiveawayprize:1557835856146989138>    Giveaway Ended!",
        colour=discord.Colour(
            settings.get(
                "colour",
                0x44C2A1
            )
        )
    )

    embed.add_field(
        name="~ Prize ~",
        value=giveaway["prize"][
            :MAX_FIELD_VALUE_LENGTH
        ],
        inline=False
    )

    embed.add_field(
        name="Host",
        value=giveaway["host_name"][
            :MAX_FIELD_VALUE_LENGTH
        ],
        inline=True
    )

    embed.add_field(
        name="Entries",
        value=str(
            get_giveaway_ticket_count(giveaway)
        ),
        inline=True
    )

    if winner_id is None:
        winner_text = "No valid entries."

    else:
        winner_text = f"<@{winner_id}>"

    embed.add_field(
        name="Winner",
        value=winner_text,
        inline=False
    )

    embed.set_footer(
        text=f"Giveaway ID: {giveaway['id']}"
    )

    return add_premium_footer(
        embed,
        guild_id
    )


def create_cancelled_giveaway_embed(giveaway: dict):
    guild_id = int(giveaway["guild_id"])
    settings = get_server_settings(guild_id)
    embed = discord.Embed(
        title="Giveaway Cancelled",
        description="This giveaway ended without a prize draw.",
        colour=discord.Colour(
            settings.get("colour", 0x44C2A1)
        )
    )
    embed.add_field(
        name="Prize",
        value=giveaway["prize"][:MAX_FIELD_VALUE_LENGTH],
        inline=False
    )
    embed.add_field(
        name="Host",
        value=giveaway["host_name"][:MAX_FIELD_VALUE_LENGTH],
        inline=True
    )
    embed.add_field(
        name="Entries",
        value=str(get_giveaway_ticket_count(giveaway)),
        inline=True
    )
    embed.add_field(
        name="Result",
        value="Cancelled; no winner was selected.",
        inline=False
    )
    embed.set_footer(text=f"Giveaway ID: {giveaway['id']}")
    return add_premium_footer(embed, guild_id)


# ============================================================
# BOT
# ============================================================

class AssistantMiniCommandTree(app_commands.CommandTree):

    async def sync_wordle_command(self):
        command = self.get_command("am-wordle")
        if command is None:
            raise RuntimeError(
                "The /am-wordle application command is not registered locally."
            )

        application_id = self.client.application_id
        if application_id is None:
            raise RuntimeError(
                "Cannot sync /am-wordle before Discord provides the application ID."
            )

        registered_commands = await self.fetch_commands()
        existing_command = next(
            (
                registered
                for registered in registered_commands
                if registered.name == command.name
                and registered.type.value
                == discord.AppCommandType.chat_input.value
            ),
            None
        )
        payload = command.to_dict(self)

        if existing_command is None:
            await self._http.upsert_global_command(
                application_id,
                cast(ApplicationCommandPayload, payload)
            )
        else:
            await self._http.edit_global_command(
                application_id,
                existing_command.id,
                payload
            )

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        command = interaction.command
        if interaction.guild is None or command is None:
            return True

        module_name = COMMAND_MODULES.get(command.name)
        if module_name is None:
            return True

        settings = get_server_settings(interaction.guild.id)
        enabled = get_module_enabled(settings, module_name)
        if enabled is None:
            print(
                f"[MODULES] Invalid {module_name} module settings for guild "
                f"{interaction.guild.id}."
            )
            await interaction.response.send_message(
                "This module's settings are invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return False

        if not enabled:
            await interaction.response.send_message(
                f"The {MODULE_LABELS[module_name]} module is disabled in this server.",
                ephemeral=True
            )
            return False

        if module_name == "logging":
            log_channel_id = settings.get("log_channel_id")
            if not isinstance(log_channel_id, str) or not log_channel_id.isdigit():
                await interaction.response.send_message(
                    "Logging is not configured. An administrator must use "
                    "/log-channel before logging can be used.",
                    ephemeral=True
                )
                return False

        return True


class AssistantMini(discord.Client):

    def __init__(self):
        super().__init__(
            intents=intents
        )

        self.tree = AssistantMiniCommandTree(
            self
        )

        self.startup_complete = False
        self.premium_sync_task = None
        self.giveaway_cleanup_task = None
        self.bank_interest_task = None
        self.message_snapshot_cleanup_task = None

    async def setup_hook(self):
        """
        setup_hook runs once when the bot is starting.

        Persistent views are registered here rather than relying
        on on_ready(), which can fire repeatedly after reconnects.
        """

        prune_expired_giveaways()
        try:
            prune_expired_message_snapshots()
        except sqlite3.Error as error:
            print(
                f"[LOGGING] Could not prune expired message snapshots: "
                f"{error}"
            )
        self.message_snapshot_cleanup_task = asyncio.create_task(
            self.cleanup_message_snapshots()
        )
        self.giveaway_cleanup_task = asyncio.create_task(
            self.cleanup_giveaway_history()
        )
        self.bank_interest_task = asyncio.create_task(
            self.run_bank_interest_schedule()
        )

        for giveaway_id in list(giveaways.keys()):

            if not validate_giveaway(
                giveaway_id,
                giveaways[giveaway_id]
            ):
                continue

            if giveaways[giveaway_id].get("completed_at") is not None:
                continue

            try:
                self.add_view(
                    GiveawayView(giveaway_id)
                )

                registered_view_ids.add(
                    giveaway_id
                )

            except Exception as error:
                print(
                    f"[VIEW] Could not register "
                    f"{giveaway_id}: {error}"
                )

        self.add_view(VerificationView())

        try:
            await self.tree.sync()
        except discord.HTTPException as error:
            if error.code != 50240:
                raise

            await self.tree.sync_wordle_command()
            print(
                "[COMMANDS] Synced /am-wordle individually to preserve "
                "the Activity Entry Point command."
            )
        else:
            print(
                "[COMMANDS] Synced application commands."
            )

        self.premium_sync_task = asyncio.create_task(
            self.sync_premium_entitlements()
        )

        await recover_giveaways()

    async def cleanup_giveaway_history(self):
        while not self.is_closed():
            await asyncio.sleep(60)
            prune_expired_giveaways()

    async def cleanup_message_snapshots(self):
        while not self.is_closed():
            await asyncio.sleep(60)
            try:
                prune_expired_message_snapshots()
            except sqlite3.Error as error:
                print(
                    f"[LOGGING] Could not prune expired message snapshots: "
                    f"{error}"
                )

    async def run_bank_interest_schedule(self):
        while not self.is_closed():
            await apply_due_bank_interest()

            now = time.time()
            local_now = datetime.fromtimestamp(now)
            next_interest_time = local_now.replace(
                hour=1,
                minute=0,
                second=0,
                microsecond=0
            )
            if next_interest_time.timestamp() <= now:
                next_interest_time += timedelta(days=1)

            await asyncio.sleep(
                max(1, next_interest_time.timestamp() - now)
            )

    async def sync_premium_entitlements(self):
        while not self.is_closed():
            await self.wait_until_ready()

            try:
                skus = await self.fetch_skus()
                premium_skus = [
                    sku
                    for sku in skus
                    if sku.name.casefold() == PREMIUM_SKU_NAME.casefold()
                ]

                if len(premium_skus) != 1:
                    print(
                        f"[PREMIUM] Expected one SKU named "
                        f"{PREMIUM_SKU_NAME!r}, found "
                        f"{len(premium_skus)}; server settings were not changed."
                    )
                else:
                    premium_sku = premium_skus[0]
                    entitled_guild_ids = set()
                    now = discord.utils.utcnow()

                    async for entitlement in self.entitlements(
                        skus=[discord.Object(id=premium_sku.id)],
                        exclude_ended=True,
                        exclude_deleted=True
                    ):
                        if (
                            entitlement.guild_id is not None
                            and (
                                entitlement.starts_at is None
                                or entitlement.starts_at <= now
                            )
                            and not entitlement.is_expired()
                        ):
                            entitled_guild_ids.add(
                                entitlement.guild_id
                            )

                    changed = False

                    for guild in self.guilds:
                        settings = get_server_settings(guild.id)
                        has_premium = guild.id in entitled_guild_ids

                        if settings.get("assistantmini_premium") != has_premium:
                            settings["assistantmini_premium"] = has_premium
                            changed = True

                    if changed:
                        save_json(
                            SETTINGS_FILE,
                            server_settings
                        )

                    print(
                        f"[PREMIUM] Checked {len(self.guilds)} server(s); "
                        f"{sum(guild.id in entitled_guild_ids for guild in self.guilds)} "
                        "have AssistantMini Premium."
                    )

                coin_crate_skus = [
                    sku
                    for sku in skus
                    if sku.name.casefold() == COIN_CRATE_SKU_NAME.casefold()
                ]

                if coin_crate_skus:
                    coin_crate_sku = coin_crate_skus[0]
                    now = discord.utils.utcnow()

                    async for entitlement in self.entitlements(
                        skus=[discord.Object(id=coin_crate_sku.id)],
                        exclude_ended=True,
                        exclude_deleted=True
                    ):
                        if entitlement.user_id is None:
                            continue
                        if entitlement.starts_at is not None and entitlement.starts_at > now:
                            continue
                        if entitlement.is_expired():
                            continue

                        async with economy_lock:
                            award_coin_crate_purchase(
                                entitlement.user_id,
                                entitlement.id
                            )

            except discord.DiscordException as error:
                print(
                    f"[PREMIUM] Could not check SKU entitlements: {error}"
                )

            await asyncio.sleep(PREMIUM_SYNC_INTERVAL)


client = AssistantMini()


# ============================================================
# GIVEAWAY VIEW
# ============================================================

class GiveawayEnterButton(discord.ui.Button):

    def __init__(self, giveaway_id: str):
        super().__init__(
            label="Enter Giveaway",
            emoji="🎉",
            style=discord.ButtonStyle.primary,
            custom_id=f"giveaway_enter:{giveaway_id}"
        )
        self.giveaway_id = giveaway_id

    async def callback(
        self,
        interaction: discord.Interaction
    ) -> None:
        await enter_giveaway(
            interaction,
            self.giveaway_id
        )


class GiveawayView(discord.ui.View):

    def __init__(
        self,
        giveaway_id: str
    ):
        super().__init__(
            timeout=None
        )

        self.add_item(
            GiveawayEnterButton(giveaway_id)
        )


class VerificationButton(discord.ui.Button):

    def __init__(self):
        super().__init__(
            label="Verify",
            style=discord.ButtonStyle.success,
            custom_id="verification:verify"
        )

    async def callback(
        self,
        interaction: discord.Interaction
    ) -> None:
        await complete_verification(interaction)


class VerificationView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(VerificationButton())


class CaptchaPromptButton(discord.ui.Button):

    def __init__(
        self,
        guild_id: int,
        member_id: int,
        challenge_id: str
    ):
        super().__init__(
            label="Enter CAPTCHA",
            style=discord.ButtonStyle.primary
        )
        self.guild_id = guild_id
        self.member_id = member_id
        self.challenge_id = challenge_id

    async def callback(
        self,
        interaction: discord.Interaction
    ) -> None:
        if (
            interaction.guild_id != self.guild_id
            or interaction.user.id != self.member_id
        ):
            await interaction.response.send_message(
                "This CAPTCHA belongs to another member.",
                ephemeral=True
            )
            return

        key = (self.guild_id, self.member_id)
        challenge = captcha_challenges.get(key)
        if (
            challenge is None
            or challenge.get("id") != self.challenge_id
            or challenge.get("expires_at", 0) <= time.time()
        ):
            if challenge is not None and challenge.get("id") == self.challenge_id:
                captcha_challenges.pop(key, None)
            await interaction.response.send_message(
                "This CAPTCHA has expired. Click Verify to start a new one.",
                ephemeral=True
            )
            return

        await interaction.response.send_modal(
            CaptchaAnswerModal(
                self.guild_id,
                self.member_id,
                self.challenge_id
            )
        )


class CaptchaPromptView(discord.ui.View):

    def __init__(
        self,
        guild_id: int,
        member_id: int,
        challenge_id: str
    ):
        super().__init__(timeout=CAPTCHA_EXPIRY_SECONDS)
        self.guild_id = guild_id
        self.member_id = member_id
        self.challenge_id = challenge_id
        self.add_item(
            CaptchaPromptButton(guild_id, member_id, challenge_id)
        )

    async def on_timeout(self) -> None:
        key = (self.guild_id, self.member_id)
        challenge = captcha_challenges.get(key)
        if challenge is not None and challenge.get("id") == self.challenge_id:
            captcha_challenges.pop(key, None)


class CaptchaAnswerModal(discord.ui.Modal):

    def __init__(
        self,
        guild_id: int,
        member_id: int,
        challenge_id: str
    ):
        super().__init__(
            title="CAPTCHA verification",
            timeout=CAPTCHA_EXPIRY_SECONDS
        )
        self.guild_id = guild_id
        self.member_id = member_id
        self.challenge_id = challenge_id
        self.answer_input = discord.ui.TextInput(
            label=f"Enter the {CAPTCHA_LENGTH}-character code",
            min_length=CAPTCHA_LENGTH,
            max_length=CAPTCHA_LENGTH,
            required=True
        )
        self.add_item(self.answer_input)

    async def on_submit(
        self,
        interaction: discord.Interaction
    ) -> None:
        if (
            interaction.guild_id != self.guild_id
            or interaction.user.id != self.member_id
        ):
            await interaction.response.send_message(
                "This CAPTCHA belongs to another member.",
                ephemeral=True
            )
            return

        key = (self.guild_id, self.member_id)
        challenge = captcha_challenges.get(key)
        if (
            challenge is None
            or challenge.get("id") != self.challenge_id
            or challenge.get("expires_at", 0) <= time.time()
        ):
            if challenge is not None and challenge.get("id") == self.challenge_id:
                captcha_challenges.pop(key, None)
            await interaction.response.send_message(
                "This CAPTCHA has expired. Click Verify to start a new one.",
                ephemeral=True
            )
            return

        answer = self.answer_input.value.strip().upper()
        if not secrets.compare_digest(answer, challenge["answer"]):
            challenge["attempts"] += 1
            attempts_remaining = CAPTCHA_MAX_ATTEMPTS - challenge["attempts"]
            if attempts_remaining == 0:
                captcha_challenges.pop(key, None)
                await interaction.response.send_message(
                    "You used all attempts. Click Verify to start a new CAPTCHA.",
                    ephemeral=True
                )
                return

            await interaction.response.send_message(
                f"That code wasn't correct. You have {attempts_remaining} "
                "attempts remaining.",
                ephemeral=True
            )
            return

        captcha_challenges.pop(key, None)
        await complete_verification(
            interaction,
            captcha_passed=True
        )


# ============================================================
# GIVEAWAY RECOVERY
# ============================================================

async def recover_giveaways():
    """
    Recover every giveaway after a restart.

    Active giveaways get a timer.

    Expired giveaways are processed immediately.
    """

    if client.startup_complete:
        return

    client.startup_complete = True

    prune_expired_giveaways()

    print(
        f"[RECOVERY] Checking {len(giveaways)} giveaway(s)."
    )

    for giveaway_id in list(giveaways.keys()):

        giveaway = giveaways.get(
            giveaway_id
        )

        if giveaway is None:
            continue

        if not validate_giveaway(
            giveaway_id,
            giveaway
        ):
            continue

        if giveaway.get("completed_at") is not None:
            continue

        start_giveaway_task(
            giveaway_id
        )

    print("[RECOVERY] Giveaway recovery complete.")


# ============================================================
# GIVEAWAY TASK
# ============================================================

def start_giveaway_task(
    giveaway_id: str
):
    existing = giveaway_tasks.get(
        giveaway_id
    )

    if existing and not existing.done():
        return

    task = asyncio.create_task(
        giveaway_worker(giveaway_id)
    )

    giveaway_tasks[giveaway_id] = task


async def giveaway_worker(
    giveaway_id: str
):
    """
    Reliable giveaway worker.

    If something temporary fails, the worker retries instead
    of simply disappearing.
    """

    while giveaway_id in giveaways:

        giveaway = giveaways.get(
            giveaway_id
        )

        if giveaway is None:
            break

        if not validate_giveaway(
            giveaway_id,
            giveaway
        ):
            break

        remaining = (
            float(giveaway["end_time"])
            - time.time()
        )

        if remaining > 0:

            try:
                await asyncio.sleep(
                    min(remaining, 60)
                )

            except asyncio.CancelledError:
                raise

            continue

        # Giveaway has expired.
        success = await finish_giveaway(
            giveaway_id
        )

        if success:
            break

        # Something failed.
        # Keep the giveaway and retry.
        print(
            f"[GIVEAWAY {giveaway_id}] "
            f"Completion failed. Retrying in "
            f"{RETRY_DELAY}s."
        )

        try:
            await asyncio.sleep(
                RETRY_DELAY
            )

        except asyncio.CancelledError:
            raise

    giveaway_tasks.pop(
        giveaway_id,
        None
    )


# ============================================================
# ENTER GIVEAWAY
# ============================================================

async def enter_giveaway(
    interaction: discord.Interaction,
    giveaway_id: str
):
    giveaway = giveaways.get(
        giveaway_id
    )

    if giveaway is None:
        await interaction.response.send_message(
            "❌ This giveaway is no longer active.",
            ephemeral=True
        )
        return

    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ Giveaways can only be entered inside a server.",
            ephemeral=True
        )
        return

    try:
        giveaway_guild_id = int(
            giveaway["guild_id"]
        )

    except (KeyError, TypeError, ValueError):
        await interaction.response.send_message(
            "❌ This giveaway's data is invalid.",
            ephemeral=True
        )
        return

    if giveaway_guild_id != interaction.guild.id:
        await interaction.response.send_message(
            "❌ This giveaway does not belong to this server.",
            ephemeral=True
        )
        return

    lock = get_giveaway_lock(
        giveaway_id
    )

    async with lock:

        # Reload it after acquiring the lock.
        giveaway = giveaways.get(
            giveaway_id
        )

        if giveaway is None:
            await interaction.response.send_message(
                "❌ This giveaway is no longer active.",
                ephemeral=True
            )
            return

        if giveaway.get("completed_at") is not None:
            await interaction.response.send_message(
                "❌ This giveaway is no longer active.",
                ephemeral=True
            )
            return

        # ----------------------------------------------------
        # Expiry check
        # ----------------------------------------------------

        if time.time() >= float(
            giveaway["end_time"]
        ):
            start_giveaway_task(
                giveaway_id
            )

            await interaction.response.send_message(
                "❌ This giveaway has ended.",
                ephemeral=True
            )
            return

        # ----------------------------------------------------
        # Required role
        # ----------------------------------------------------

        required_role_id = giveaway.get(
            "required_role_id"
        )

        if required_role_id:

            role = interaction.guild.get_role(
                int(required_role_id)
            )

            if role is None:
                await interaction.response.send_message(
                    "❌ The required role no longer exists.",
                    ephemeral=True
                )
                return

            member = interaction.user

            if not isinstance(member, discord.Member):
                await interaction.response.send_message(
                    "❌ Unable to validate your server roles.",
                    ephemeral=True
                )
                return

            if role not in member.roles:
                await interaction.response.send_message(
                    f"❌ You need {role.mention} "
                    "to enter this giveaway.",
                    ephemeral=True
                )
                return

        # ----------------------------------------------------
        # Duplicate entry
        # ----------------------------------------------------

        user_id = interaction.user.id

        entries = giveaway.setdefault(
            "entries",
            []
        )

        if user_id in entries:
            await interaction.response.send_message(
                "⚠️ You are already entered.",
                ephemeral=True
            )
            return

        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "❌ Unable to validate your server roles.",
                ephemeral=True
            )
            return

        role_entry_counts = get_server_settings(
            interaction.guild.id
        ).get(
            "giveaway_role_entries",
            {}
        )

        if not isinstance(role_entry_counts, dict):
            print(
                f"[GIVEAWAY] Invalid role-entry settings "
                f"for guild {interaction.guild.id}."
            )
            await interaction.response.send_message(
                "❌ Giveaway role-entry settings are invalid. "
                "Please contact an administrator.",
                ephemeral=True
            )
            return

        member_role_ids = {
            role.id
            for role in interaction.user.roles
        }
        ticket_count = 1

        for role_id, configured_tickets in role_entry_counts.items():
            try:
                role_id_int = int(role_id)
                configured_tickets_int = int(configured_tickets)

            except (TypeError, ValueError):
                print(
                    f"[GIVEAWAY] Invalid role-entry setting "
                    f"{role_id!r}: {configured_tickets!r}."
                )
                await interaction.response.send_message(
                    "❌ Giveaway role-entry settings are invalid. "
                    "Please contact an administrator.",
                    ephemeral=True
                )
                return

            if configured_tickets_int < 2:
                print(
                    f"[GIVEAWAY] Invalid ticket count "
                    f"{configured_tickets_int} for role {role_id_int}."
                )
                await interaction.response.send_message(
                    "❌ Giveaway role-entry settings are invalid. "
                    "Please contact an administrator.",
                    ephemeral=True
                )
                return

            if role_id_int in member_role_ids:
                ticket_count = max(
                    ticket_count,
                    configured_tickets_int
                )

        # ----------------------------------------------------
        # Add entry
        # ----------------------------------------------------

        entries.append(
            user_id
        )

        entry_weights = giveaway.setdefault(
            "entry_weights",
            {}
        )
        entry_weights[str(user_id)] = ticket_count

        save_json(
            GIVEAWAY_FILE,
            giveaways
        )

    # --------------------------------------------------------
    # Respond
    # --------------------------------------------------------

    await interaction.response.send_message(
        f"✅ You have been entered into the giveaway "
        f"with **{ticket_count}** ticket"
        f"{'s' if ticket_count != 1 else ''}!",
        ephemeral=True
    )

    # --------------------------------------------------------
    # Update message
    # --------------------------------------------------------

    await update_giveaway_message(
        giveaway_id
    )


# ============================================================
# UPDATE GIVEAWAY MESSAGE
# ============================================================

async def update_giveaway_message(
    giveaway_id: str
):
    giveaway = giveaways.get(
        giveaway_id
    )

    if giveaway is None:
        return

    message_id = giveaway.get(
        "message_id"
    )

    if not message_id:
        return

    guild = client.get_guild(
        int(giveaway["guild_id"])
    )

    if guild is None:
        return

    channel = guild.get_channel(
        int(giveaway["channel_id"])
    )

    if channel is None:
        return

    if not isinstance(
        channel,
        discord.abc.Messageable
    ):
        return

    try:
        message = await channel.fetch_message(
            int(message_id)
        )

        await message.edit(
            embed=create_giveaway_embed(
                giveaway
            ),
            view=GiveawayView(
                giveaway_id
            )
        )

    except discord.NotFound:
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "Original message no longer exists."
        )

    except discord.Forbidden:
        print(
            f"[GIVEAWAY {giveaway_id}] "
            "No permission to update message."
        )

    except discord.HTTPException as error:
        print(
            f"[GIVEAWAY {giveaway_id}] "
            f"Could not update message: {error}"
        )


# ============================================================
# FINISH GIVEAWAY
# ============================================================

async def finish_giveaway(
    giveaway_id: str
):
    """
    Returns:

        True  = giveaway completed and retained for rerolls
        False = temporary/permanent operation failed;
                keep it in storage and retry
    """

    giveaway = giveaways.get(
        giveaway_id
    )

    if giveaway is None:
        return True

    if giveaway.get("completed_at") is not None:
        return True

    lock = get_giveaway_lock(
        giveaway_id
    )

    async with lock:

        giveaway = giveaways.get(
            giveaway_id
        )

        if giveaway is None:
            return True

        if giveaway.get("completed_at") is not None:
            return True

        # ----------------------------------------------------
        # Already announced?
        # ----------------------------------------------------

        # This prevents duplicate announcements if the bot
        # restarts after the winner announcement.
        announcement_id = giveaway.get(
            "announcement_message_id"
        )

        # ----------------------------------------------------
        # Validate guild
        # ----------------------------------------------------

        try:
            guild_id = int(
                giveaway["guild_id"]
            )
            channel_id = int(
                giveaway["channel_id"]
            )

        except (KeyError, TypeError, ValueError):
            print(
                f"[GIVEAWAY {giveaway_id}] "
                "Invalid guild/channel data."
            )
            return False

        guild = client.get_guild(
            guild_id
        )

        if guild is None:
            try:
                guild = await client.fetch_guild(
                    guild_id
                )
            except discord.HTTPException as error:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    f"Could not fetch guild: {error}"
                )
                return False

        # ----------------------------------------------------
        # Find channel
        # ----------------------------------------------------

        channel = guild.get_channel(
            channel_id
        )

        if channel is None:
            try:
                channel = await guild.fetch_channel(
                    channel_id
                )

            except discord.NotFound:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    "Channel no longer exists."
                )
                return False

            except discord.Forbidden:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    "No permission to access channel."
                )
                return False

            except discord.HTTPException as error:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    f"Channel fetch failed: {error}"
                )
                return False

        if not isinstance(
            channel,
            discord.abc.Messageable
        ):
            print(
                f"[GIVEAWAY {giveaway_id}] "
                "Channel is not message-capable."
            )
            return False

        # ----------------------------------------------------
        # Choose winner
        # ----------------------------------------------------

        entries = list(
            dict.fromkeys(
                giveaway.get(
                    "entries",
                    []
                )
            )
        )

        entry_weights = giveaway.get(
            "entry_weights",
            {}
        )

        winner_id = giveaway.get(
            "winner_id"
        )

        if winner_id is None:

            if entries:
                winner_id = random.choices(
                    entries,
                    weights=[
                        int(
                            entry_weights.get(
                                str(user_id),
                                1
                            )
                        )
                        for user_id in entries
                    ],
                    k=1
                )[0]

            giveaway["winner_id"] = (
                winner_id
            )

            save_json(
                GIVEAWAY_FILE,
                giveaways
            )

        # ----------------------------------------------------
        # Finished embed
        # ----------------------------------------------------

        finished_embed = create_finished_embed(
            giveaway,
            winner_id
        )

        # ----------------------------------------------------
        # Edit original giveaway
        # ----------------------------------------------------

        message_id = giveaway.get(
            "message_id"
        )

        if message_id:

            try:
                message = await channel.fetch_message(
                    int(message_id)
                )

                await message.edit(
                    embed=finished_embed,
                    view=None
                )

            except discord.NotFound:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    "Original giveaway message is gone."
                )

                # That's okay. We can still announce the result.

            except discord.Forbidden:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    "Cannot edit original message."
                )

                return False

            except discord.HTTPException as error:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    f"Could not edit giveaway: {error}"
                )

                return False

        # ----------------------------------------------------
        # Winner announcement
        # ----------------------------------------------------

        if announcement_id is None:

            try:

                if winner_id is not None:

                    announcement = await channel.send(
                        f"🎉 Congratulations <@{winner_id}>! "
                        f"You won **{giveaway['prize']}**!"
                    )

                else:

                    announcement = await channel.send(
                        f"🎉 The giveaway for "
                        f"**{giveaway['prize']}** has ended, "
                        "but nobody entered."
                    )

                # Save the announcement ID immediately.
                giveaway[
                    "announcement_message_id"
                ] = announcement.id

                save_json(
                    GIVEAWAY_FILE,
                    giveaways
                )

            except discord.Forbidden:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    "Cannot announce winner."
                )
                return False

            except discord.HTTPException as error:
                print(
                    f"[GIVEAWAY {giveaway_id}] "
                    f"Announcement failed: {error}"
                )
                return False

        # ----------------------------------------------------
        # COMPLETED
        # ----------------------------------------------------

        giveaway["completed_at"] = time.time()
        if not save_json(GIVEAWAY_FILE, giveaways):
            giveaway.pop("completed_at", None)
            return False

        print(
            f"[GIVEAWAY {giveaway_id}] "
            "Completed successfully and retained for rerolls."
        )

        return True


# ============================================================
# BOT READY
# ============================================================

@client.event
async def on_ready():

    user = client.user
    if user is None:
        print("Logged in as unknown user.")
        return

    print(
        f"Logged in as {user} "
        f"({user.id})"
    )

    print(
        f"Connected to {len(client.guilds)} server(s)."
    )


@client.event
async def on_member_join(member: discord.Member) -> None:
    settings = get_server_settings(member.guild.id)
    enabled = get_module_enabled(settings, "autorole")
    if enabled is None:
        print(
            f"[AUTOROLE] Invalid module settings for guild "
            f"{member.guild.id}; roles were not assigned."
        )
        return
    if not enabled:
        return

    role_ids = get_autorole_ids(settings)
    if role_ids is None:
        print(
            f"[AUTOROLE] Invalid saved role list for guild "
            f"{member.guild.id}; roles were not assigned."
        )
        return

    roles_to_assign = []
    for role_id in role_ids:
        role = member.guild.get_role(int(role_id))
        if role is None:
            print(
                f"[AUTOROLE] Configured role {role_id} no longer exists in "
                f"guild {member.guild.id}."
            )
        elif not role.is_assignable():
            print(
                f"[AUTOROLE] Cannot assign role {role.id} in guild "
                f"{member.guild.id}; check the bot's Manage Roles permission "
                "and role hierarchy."
            )
        elif role not in member.roles:
            roles_to_assign.append(role)

    if not roles_to_assign:
        return

    try:
        await member.add_roles(
            *roles_to_assign,
            reason="AutoRole: member joined the server."
        )
    except discord.HTTPException as error:
        print(
            f"[AUTOROLE] Could not assign roles to member {member.id} in "
            f"guild {member.guild.id}: {error}"
        )


@client.event
async def on_entitlement_create(entitlement: discord.Entitlement):
    if entitlement.user_id is None:
        return

    if entitlement.is_expired():
        return

    try:
        skus = await client.fetch_skus()
    except discord.DiscordException as error:
        print(
            f"[ECONOMY] Could not identify entitlement "
            f"{entitlement.id}: {error}"
        )
        return

    sku = next(
        (
            item
            for item in skus
            if item.id == entitlement.sku_id
        ),
        None
    )
    if sku is None or sku.name.casefold() != COIN_CRATE_SKU_NAME.casefold():
        return

    async with economy_lock:
        award_coin_crate_purchase(
            entitlement.user_id,
            entitlement.id
        )


# ============================================================
# VERIFICATION
# ============================================================

def get_verification_config(settings):
    config = settings.get("verification")
    if config is None:
        return None

    if (
        not isinstance(config, dict)
        or not isinstance(config.get("channel_id"), str)
        or not config["channel_id"].isdigit()
        or not isinstance(config.get("role_id"), str)
        or not config["role_id"].isdigit()
        or config.get("type") not in VERIFICATION_TYPES
    ):
        return None

    return config


def save_verification_config(guild_id: int, config: dict) -> bool:
    guild_id_str = str(guild_id)
    updated_settings = {
        **get_server_settings(guild_id),
        "verification": config,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }

    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


def create_captcha_image(answer: str) -> BytesIO:
    width = 360
    height = 140
    image = Image.new("RGB", (width, height), (248, 249, 255))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=46)

    for _ in range(100):
        x = random.randrange(width)
        y = random.randrange(height)
        draw.point(
            (x, y),
            fill=(random.randrange(175, 225), random.randrange(175, 225), 235)
        )

    for _ in range(6):
        draw.line(
            (
                random.randrange(width),
                random.randrange(height),
                random.randrange(width),
                random.randrange(height)
            ),
            fill=(random.randrange(155, 195), random.randrange(155, 195), 220),
            width=2
        )

    text_bounds = draw.textbbox((0, 0), answer, font=font, stroke_width=1)
    text_width = text_bounds[2] - text_bounds[0]
    text_height = text_bounds[3] - text_bounds[1]
    draw.text(
        (
            (width - text_width) / 2 - text_bounds[0],
            (height - text_height) / 2 - text_bounds[1]
        ),
        answer,
        fill=(35, 48, 76),
        font=font,
        stroke_width=1,
        stroke_fill=(35, 48, 76)
    )

    output = BytesIO()
    image.save(output, format="PNG")
    output.seek(0)
    return output


async def send_captcha_challenge(
    interaction: discord.Interaction,
    guild_id: int,
    member_id: int
) -> None:
    key = (guild_id, member_id)
    challenge = captcha_challenges.get(key)
    is_new_challenge = False
    if (
        challenge is None
        or challenge.get("expires_at", 0) <= time.time()
    ):
        is_new_challenge = True
        answer = "".join(
            secrets.choice(CAPTCHA_CHARACTERS)
            for _ in range(CAPTCHA_LENGTH)
        )
        challenge_id = uuid.uuid4().hex
        challenge = {
            "id": challenge_id,
            "answer": answer,
            "attempts": 0,
            "expires_at": time.time() + CAPTCHA_EXPIRY_SECONDS,
        }
        captcha_challenges[key] = challenge
    else:
        answer = challenge["answer"]
        challenge_id = challenge["id"]

    embed = discord.Embed(
        title="Visual verification",
        description=(
            "Enter the 6-character code shown below. This challenge expires "
            "in 5 minutes. If you have difficulty reading it, please contact "
            "a moderator."
        ),
        colour=discord.Colour.blue()
    )
    embed.set_image(url="attachment://verification-captcha.png")

    try:
        image = create_captcha_image(answer)
        await interaction.response.send_message(
            embed=embed,
            file=discord.File(image, filename="verification-captcha.png"),
            view=CaptchaPromptView(guild_id, member_id, challenge_id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except (discord.HTTPException, OSError) as error:
        current_challenge = captcha_challenges.get(key)
        if (
            is_new_challenge
            and current_challenge is not None
            and current_challenge.get("id") == challenge_id
        ):
            captcha_challenges.pop(key, None)
        print(
            f"[VERIFICATION] Could not create or send a CAPTCHA for member "
            f"{member_id} in guild {guild_id}: {error}"
        )
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "I couldn't create the CAPTCHA. Please try again.",
                ephemeral=True
            )


async def complete_verification(
    interaction: discord.Interaction,
    captcha_passed: bool = False
) -> None:
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        await interaction.response.send_message(
            "Verification can only be completed in a server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    enabled = get_module_enabled(settings, "verification")
    if enabled is None:
        print(
            f"[VERIFICATION] Invalid module settings for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Verification settings are invalid. Please contact a server administrator.",
            ephemeral=True
        )
        return
    if not enabled:
        await interaction.response.send_message(
            "Verification is currently disabled in this server.",
            ephemeral=True
        )
        return

    if settings.get("verification") is None:
        await interaction.response.send_message(
            "Verification is not configured in this server.",
            ephemeral=True
        )
        return

    config = get_verification_config(settings)
    if config is None:
        print(
            f"[VERIFICATION] Invalid verification settings for guild "
            f"{guild.id}."
        )
        await interaction.response.send_message(
            "Verification is not configured correctly. Please contact a server administrator.",
            ephemeral=True
        )
        return

    if interaction.channel_id != int(config["channel_id"]):
        await interaction.response.send_message(
            "This verification message is no longer active. Please use the "
            "current message in the configured verification channel.",
            ephemeral=True
        )
        return

    if captcha_passed and config["type"] != "captcha":
        await interaction.response.send_message(
            "The verification setup has changed. Please start verification again.",
            ephemeral=True
        )
        return

    role = guild.get_role(int(config["role_id"]))
    if role is None:
        print(
            f"[VERIFICATION] Configured role {config['role_id']} no longer "
            f"exists in guild {guild.id}."
        )
        await interaction.response.send_message(
            "The verified role is unavailable. Please contact a server administrator.",
            ephemeral=True
        )
        return

    if role in member.roles:
        await interaction.response.send_message(
            "You are already verified.",
            ephemeral=True
        )
        return

    if not role.is_assignable():
        print(
            f"[VERIFICATION] Cannot assign role {role.id} in guild "
            f"{guild.id}; check the bot's Manage Roles permission and role "
            "hierarchy."
        )
        await interaction.response.send_message(
            "I can't assign the verified role. Please contact a server administrator.",
            ephemeral=True
        )
        return

    if config["type"] == "captcha" and not captcha_passed:
        await send_captcha_challenge(
            interaction,
            guild.id,
            member.id
        )
        return

    try:
        await member.add_roles(
            role,
            reason="Member completed server verification"
        )
    except discord.HTTPException as error:
        print(
            f"[VERIFICATION] Could not assign role {role.id} to member "
            f"{member.id} in guild {guild.id}: {error}"
        )
        await interaction.response.send_message(
            "I couldn't assign your verified role. Please contact a server administrator.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"You are verified and now have the {role.mention} role.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


@client.tree.command(
    name="verification-setup",
    description="Set up the server's verification message."
)
@app_commands.describe(
    channel="The channel where new members will verify.",
    verification_type="The verification method to use.",
    verified_role="The role members receive when they verify."
)
@app_commands.choices(
    verification_type=[
        app_commands.Choice(name=label, value=type_name)
        for type_name, label in VERIFICATION_TYPES.items()
    ]
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def verification_setup_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    verification_type: app_commands.Choice[str],
    verified_role: discord.Role
):
    guild = interaction.guild
    if (
        guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to configure verification.",
            ephemeral=True
        )
        return

    bot_member = guild.me
    if bot_member is None:
        await interaction.response.send_message(
            "I couldn't verify my permissions in that server. Please try again.",
            ephemeral=True
        )
        return

    permissions = channel.permissions_for(bot_member)
    if not (
        permissions.view_channel
        and permissions.send_messages
        and permissions.embed_links
    ):
        await interaction.response.send_message(
            "I need permission to view, send messages, and embed links in "
            f"{channel.mention} before it can be used for verification.",
            ephemeral=True
        )
        return

    if verified_role.id == guild.id or not verified_role.is_assignable():
        await interaction.response.send_message(
            "I can't assign that role. Make sure it isn't managed or the "
            "@everyone role, is below my highest role, and that I have Manage Roles permission.",
            ephemeral=True
        )
        return

    config = {
        "channel_id": str(channel.id),
        "role_id": str(verified_role.id),
        "type": verification_type.value,
    }
    previous_settings = get_server_settings(guild.id)
    had_previous_config = "verification" in previous_settings
    previous_config = previous_settings.get("verification")
    if not save_verification_config(guild.id, config):
        await interaction.response.send_message(
            "I couldn't save the verification settings. Please try again.",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="Server Verification",
        description="Interact with the button below to verify in our Server which gains access to all channels and voice channels.\n"
        "This is to ensure that you are a human and not a bot and will not store any personal information.\n\n"
        "Keep in mind that by verifing you automatically agree to the rules of this server.",
        colour=discord.Colour.green()
    )

    try:
        await channel.send(
            embed=embed,
            view=VerificationView(),
            allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.HTTPException as error:
        print(
            f"[VERIFICATION] Could not send the setup message in channel "
            f"{channel.id} for guild {guild.id}: {error}"
        )
        rollback_settings = {
            **get_server_settings(guild.id),
        }
        if had_previous_config:
            rollback_settings["verification"] = previous_config
        else:
            rollback_settings.pop("verification", None)
        rollback_server_settings = {
            **server_settings,
            str(guild.id): rollback_settings,
        }
        if save_json(SETTINGS_FILE, rollback_server_settings):
            server_settings[str(guild.id)] = rollback_settings
        else:
            print(
                f"[VERIFICATION] Could not roll back failed setup for guild "
                f"{guild.id}."
            )
        await interaction.response.send_message(
            "I couldn't send the verification message. Check my channel "
            "permissions and try again.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Verification is set up in {channel.mention} using the "
        f"{verification_type.name}. Members who verify will receive "
        f"{verified_role.mention}.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


# ============================================================
# Counting
# ============================================================

def get_counting_channels(settings):
    channels = settings.get("counting_channels", {})
    if not isinstance(channels, dict):
        return None

    for channel_id, state in channels.items():
        if not isinstance(channel_id, str) or not channel_id.isdigit():
            return None
        if (
            not isinstance(state, dict)
            or not isinstance(state.get("count"), int)
            or isinstance(state.get("count"), bool)
            or state["count"] < 0
            or "last_user_id" not in state
            or (
                state.get("last_user_id") is not None
                and (
                    not isinstance(state.get("last_user_id"), str)
                    or not state["last_user_id"].isdigit()
                )
            )
        ):
            return None

    return channels


def save_counting_channels(guild_id: int, channels: dict) -> bool:
    guild_id_str = str(guild_id)
    updated_settings = {
        **get_server_settings(guild_id),
        "counting_channels": channels,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }

    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


async def require_counting_admin(
    interaction: discord.Interaction
) -> bool:
    if (
        interaction.guild is not None
        and isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    ):
        return True

    await interaction.response.send_message(
        "You need the Administrator permission to manage counting channels.",
        ephemeral=True
    )
    return False


@client.tree.command(
    name="counting-channel",
    description="Set a channel where members can count together."
)
@app_commands.describe(channel="The text channel to use for counting.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def counting_channel_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if not await require_counting_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    bot_member = guild.me
    if bot_member is None:
        await interaction.response.send_message(
            "I couldn't verify my permissions in that server. Please try again.",
            ephemeral=True
        )
        return

    permissions = channel.permissions_for(bot_member)
    if not permissions.send_messages or not permissions.add_reactions:
        await interaction.response.send_message(
            "I need permission to send messages and add reactions in "
            f"{channel.mention} before it can be used for counting.",
            ephemeral=True
        )
        return

    async with counting_lock:
        settings = get_server_settings(guild.id)
        channels = get_counting_channels(settings)
        if channels is None:
            print(
                f"[COUNTING] Invalid counting channel settings for guild "
                f"{guild.id}."
            )
            await interaction.response.send_message(
                "Counting settings are invalid. Please contact support.",
                ephemeral=True
            )
            return

        channel_id = str(channel.id)
        if channel_id in channels:
            await interaction.response.send_message(
                f"{channel.mention} is already a counting channel.",
                ephemeral=True
            )
            return

        limit = 5 if settings.get("assistantmini_premium") is True else 1
        if len(channels) >= limit:
            await interaction.response.send_message(
                f"This server has reached its limit of {limit} counting "
                f"channel{'s' if limit != 1 else ''}. "
                + (
                    "Premium servers can set up to 5 counting channels."
                    if limit == 1
                    else "Remove a counting channel before adding another."
                ),
                ephemeral=True
            )
            return

        updated_channels = {
            **channels,
            channel_id: {
                "count": 0,
                "last_user_id": None,
            },
        }
        if not save_counting_channels(guild.id, updated_channels):
            await interaction.response.send_message(
                "I couldn't save the counting channel settings. Please try again.",
                ephemeral=True
            )
            return

    await interaction.response.send_message(
        f"{channel.mention} is now a counting channel. The next number is 1 "
        f"({len(updated_channels)}/{limit} configured).",
        ephemeral=True
    )


@client.tree.command(
    name="counting-channel-remove",
    description="Remove a channel from the counting game."
)
@app_commands.describe(channel="The counting channel to remove.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def counting_channel_remove_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if not await require_counting_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    async with counting_lock:
        settings = get_server_settings(guild.id)
        channels = get_counting_channels(settings)
        if channels is None:
            print(
                f"[COUNTING] Invalid counting channel settings for guild "
                f"{guild.id}."
            )
            await interaction.response.send_message(
                "Counting settings are invalid. Please contact support.",
                ephemeral=True
            )
            return

        channel_id = str(channel.id)
        if channel_id not in channels:
            await interaction.response.send_message(
                f"{channel.mention} is not a counting channel.",
                ephemeral=True
            )
            return

        updated_channels = dict(channels)
        del updated_channels[channel_id]
        if not save_counting_channels(guild.id, updated_channels):
            await interaction.response.send_message(
                "I couldn't save the counting channel settings. Please try again.",
                ephemeral=True
            )
            return

    await interaction.response.send_message(
        f"{channel.mention} is no longer a counting channel.",
        ephemeral=True
    )


# ============================================================
# Module Reaction Roles
# ============================================================

reaction_role_locks = {}
reaction_role_setup_sessions: dict[int, dict] = {}
reaction_role_user_selection_locks: dict[tuple[int, int], asyncio.Lock] = {}
reaction_role_user_selections: dict[tuple[int, int], str] = {}
REACTION_ROLE_SETUP_TIMEOUT = 15 * 60


def get_reaction_role_messages(settings) -> dict | None:
    messages = settings.get("reaction_role_messages", {})
    if (
        not isinstance(messages, dict)
        or any(
            not isinstance(message_id, str)
            or not message_id.isdigit()
            or not isinstance(message_data, dict)
            for message_id, message_data in messages.items()
        )
    ):
        return None
    return messages


def save_reaction_role_messages(guild_id: int, messages: dict) -> bool:
    guild_id_str = str(guild_id)
    updated_settings = {
        **get_server_settings(guild_id),
        "reaction_role_messages": messages,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }
    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


def get_autorole_ids(settings) -> list[str] | None:
    role_ids = settings.get("autoroles", [])
    if (
        not isinstance(role_ids, list)
        or any(
            not isinstance(role_id, str)
            or not role_id.isdigit()
            or len(role_id) > 20
            for role_id in role_ids
        )
    ):
        return None
    return role_ids


def save_autorole_ids(guild_id: int, role_ids: list[str]) -> bool:
    guild_id_str = str(guild_id)
    updated_settings = {
        **get_server_settings(guild_id),
        "autoroles": role_ids,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }
    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


def reaction_role_emoji_key(
    emoji: discord.PartialEmoji | discord.Emoji | str
) -> str:
    if isinstance(emoji, str):
        return f"unicode:{emoji}"
    if emoji.id is not None:
        return f"custom:{emoji.id}"
    return f"unicode:{emoji.name}"


def create_reaction_role_embed(
    title: str,
    custom_description: str,
    mappings: list[dict],
    guild_id: int,
    role_ids: list[str] | None = None
) -> discord.Embed:
    mappings_by_role = {
        mapping["role_id"]: mapping
        for mapping in mappings
    }
    if role_ids is None:
        role_ids = [
            mapping["role_id"]
            for mapping in mappings
        ]

    role_lines = [
        f"{mappings_by_role[role_id]['emoji']} - <@&{role_id}>"
        if role_id in mappings_by_role
        else f"❔ - <@&{role_id}>"
        for role_id in role_ids
    ]
    description_parts = []
    if custom_description.strip():
        description_parts.append(custom_description.strip())
    else:
        description_parts.append(
            "Select the corresponding Emoji to gain the Roles!"
        )
    if role_lines:
        description_parts.append("\n".join(role_lines))

    embed = discord.Embed(
        title=title,
        description="\n\n".join(description_parts),
        colour=discord.Colour(0xffffff)
    )
    add_premium_footer(embed, guild_id)
    return embed


def reaction_role_selection_prompt() -> str:
    return (
        "Choose roles one at a time in the order you want them shown. "
        "Add another role, remove the last role, or set the title and "
        "description to continue."
    )


class ReactionRoleRoleSelect(discord.ui.RoleSelect):

    def __init__(self, setup_view):
        self.setup_view = setup_view
        super().__init__(
            placeholder=f"Choose Role {len(setup_view.roles) + 1}",
            min_values=1,
            max_values=1,
            row=0
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await self.setup_view.verify_admin(interaction):
            return

        role = self.values[0]
        if role is None:
            await interaction.response.send_message(
                "I couldn't resolve that role. Please choose it again.",
                ephemeral=True
            )
            return

        if any(
            selected_role.id == role.id
            for selected_role in self.setup_view.roles
        ):
            await interaction.response.send_message(
                f"{role.mention} is already in this reaction role message.",
                ephemeral=True
            )
            return

        guild = interaction.guild
        bot_member = guild.me if guild is not None else None
        if (
            guild is None
            or bot_member is None
            or role.is_default()
            or role.managed
            or role >= bot_member.top_role
        ):
            await interaction.response.send_message(
                "I can't assign that role. Choose a role below my highest "
                "role that isn't managed by an integration.",
                ephemeral=True
            )
            return

        selected_role_ids = [
            str(selected_role.id)
            for selected_role in self.setup_view.roles
        ]
        selected_role_ids.append(str(role.id))
        role_list_description = create_reaction_role_embed(
            "",
            "",
            [],
            guild.id,
            selected_role_ids
        ).description
        if (
            role_list_description is None
            or len(role_list_description) > 4096
        ):
            await interaction.response.send_message(
                "The selected roles exceed Discord's 4,096-character embed "
                "description limit. Remove some roles and try again.",
                ephemeral=True
            )
            return

        self.setup_view.roles.append(role)
        self.setup_view.remove_role_button.disabled = False
        self.setup_view.details_button.disabled = False
        self.placeholder = f"Choose Role {len(self.setup_view.roles) + 1}"
        await interaction.response.edit_message(
            content=reaction_role_selection_prompt(),
            embed=self.setup_view.selection_embed(),
            allowed_mentions=discord.AllowedMentions.none(),
            view=self.setup_view
        )


class ReactionRoleDetailsModal(discord.ui.Modal):

    def __init__(self, setup_view):
        super().__init__(title="Reaction Role Details")
        self.setup_view = setup_view
        self.title_input = discord.ui.TextInput(
            label="Title",
            placeholder="Enter the title for this Reaction Role message",
            max_length=256
        )
        self.description_input = discord.ui.TextInput(
            label="Description above the role list",
            placeholder="Optional description shown above the role list",
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=4000
        )
        self.add_item(self.title_input)
        self.add_item(self.description_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await self.setup_view.verify_admin(interaction):
            return

        title = str(self.title_input.value).strip()
        if not title:
            await interaction.response.send_message(
                "The title must contain between 1 and 256 characters.",
                ephemeral=True
            )
            return

        description = create_reaction_role_embed(
            title,
            str(self.description_input.value),
            [],
            self.setup_view.guild_id,
            [str(role.id) for role in self.setup_view.roles]
        ).description
        if description is None or len(description) > 4096:
            await interaction.response.send_message(
                "The description and selected role list exceed Discord's "
                "4,096-character embed limit. Shorten the description or "
                "remove some roles, then try again.",
                ephemeral=True
            )
            return

        await self.setup_view.publish(
            interaction,
            title,
            str(self.description_input.value).strip()
        )


class CustomEmbedModal(discord.ui.Modal):

    def __init__(self):
        super().__init__(title="Create Embed")
        self.title_input = discord.ui.TextInput(
            label="Title",
            placeholder="Enter the embed title",
            max_length=256
        )
        self.description_input = discord.ui.TextInput(
            label="Description",
            placeholder="Enter the embed description",
            style=discord.TextStyle.paragraph,
            max_length=4000
        )
        self.colour_input = discord.ui.TextInput(
            label="Colour (hex)",
            placeholder="Optional, e.g. #5865F2",
            required=False,
            max_length=7
        )
        self.footer_input = discord.ui.TextInput(
            label="Footer",
            placeholder="Optional footer text",
            required=False,
            max_length=2048
        )
        self.add_item(self.title_input)
        self.add_item(self.description_input)
        self.add_item(self.colour_input)
        self.add_item(self.footer_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if (
            interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "You need the Administrator permission to create embeds.",
                ephemeral=True
            )
            return

        title = str(self.title_input.value).strip()
        description = str(self.description_input.value).strip()
        footer = str(self.footer_input.value).strip()
        colour_value = str(self.colour_input.value or "").strip()

        if not title or not description:
            await interaction.response.send_message(
                "The title and description cannot be empty.",
                ephemeral=True
            )
            return

        if len(title) + len(description) + len(footer) > 6000:
            await interaction.response.send_message(
                "The title, description, and footer must total no more than "
                "6,000 characters.",
                ephemeral=True
            )
            return

        colour = None
        if colour_value:
            if colour_value.startswith("#"):
                hex_value = colour_value[1:]
            else:
                hex_value = colour_value
            if (
                len(hex_value) != 6
                or any(
                    character not in "0123456789abcdefABCDEF"
                    for character in hex_value
                )
            ):
                await interaction.response.send_message(
                    "Colour must be a six-digit hex value, such as #5865F2.",
                    ephemeral=True
                )
                return
            try:
                colour = discord.Colour.from_str(f"#{hex_value}")
            except ValueError:
                await interaction.response.send_message(
                    "Colour must be a six-digit hex value, such as #5865F2.",
                    ephemeral=True
                )
                return

        embed = discord.Embed(
            title=title,
            description=description,
            colour=colour
        )
        if footer:
            embed.set_footer(text=footer)

        channel = interaction.channel
        if not isinstance(channel, discord.abc.Messageable):
            await interaction.response.send_message(
                "I couldn't find a channel where I can post this embed.",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none()
            )
        except discord.Forbidden as error:
            print(
                f"[EMBED] Cannot post a custom embed in channel "
                f"{channel.id}: {error}"
            )
            await interaction.followup.send(
                "I couldn't post the embed here. Check that I have "
                "permission to send messages and embed links in this channel.",
                ephemeral=True
            )
            return
        except discord.HTTPException as error:
            print(
                f"[EMBED] Could not post a custom embed in channel "
                f"{channel.id}: {error}"
            )
            await interaction.followup.send(
                "I couldn't post the embed. Please try again later.",
                ephemeral=True
            )
            return

        try:
            await interaction.delete_original_response()
        except discord.HTTPException as error:
            print(
                f"[EMBED] Posted the embed in channel {channel.id}, but "
                f"could not dismiss its interaction response: {error}"
            )
            await interaction.followup.send(
                "The embed was posted, but I couldn't dismiss the private "
                "interaction response.",
                ephemeral=True
            )


class ReactionRoleRemoveLastButton(discord.ui.Button):

    def __init__(self, setup_view):
        self.setup_view = setup_view
        super().__init__(
            label="Remove Last Role",
            style=discord.ButtonStyle.secondary,
            disabled=True,
            row=1
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await self.setup_view.verify_admin(interaction):
            return
        if not self.setup_view.roles:
            await interaction.response.send_message(
                "There are no selected roles to remove.",
                ephemeral=True
            )
            return

        removed_role = self.setup_view.roles.pop()
        role_select = next(
            item
            for item in self.setup_view.children
            if isinstance(item, ReactionRoleRoleSelect)
        )
        role_select.placeholder = f"Choose Role {len(self.setup_view.roles) + 1}"
        self.disabled = not self.setup_view.roles
        self.setup_view.details_button.disabled = not self.setup_view.roles
        await interaction.response.edit_message(
            content=(
                f"Removed {removed_role.mention}.\n\n"
                f"{reaction_role_selection_prompt()}"
            ),
            embed=self.setup_view.selection_embed(),
            allowed_mentions=discord.AllowedMentions.none(),
            view=self.setup_view
        )


class ReactionRoleDetailsButton(discord.ui.Button):

    def __init__(self, setup_view):
        self.setup_view = setup_view
        super().__init__(
            label="Set Title & Description",
            style=discord.ButtonStyle.success,
            disabled=True,
            row=1
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await self.setup_view.verify_admin(interaction):
            return
        if not self.setup_view.roles:
            await interaction.response.send_message(
                "Choose at least one role first.",
                ephemeral=True
            )
            return
        await interaction.response.send_modal(
            ReactionRoleDetailsModal(self.setup_view)
        )


class ReactionRoleModeSelect(discord.ui.Select):

    def __init__(self, setup_view):
        self.setup_view = setup_view
        super().__init__(
            placeholder="Choose how members can select roles",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label="Multiple roles",
                    value="multiple",
                    description="Members can choose any number of roles.",
                    default=True
                ),
                discord.SelectOption(
                    label="One role only",
                    value="single",
                    description=(
                        "A new choice removes the member's previous reaction."
                    )
                ),
            ],
            row=2
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await self.setup_view.verify_admin(interaction):
            return

        self.setup_view.selection_mode = self.values[0]
        for option in self.options:
            option.default = option.value == self.setup_view.selection_mode
        await interaction.response.edit_message(
            content=(
                f"{reaction_role_selection_prompt()}\n\n"
                "Role selection mode: **"
                + (
                    "One role only"
                    if self.setup_view.selection_mode == "single"
                    else "Multiple roles"
                )
                + "**."
            ),
            embed=self.setup_view.selection_embed(),
            view=self.setup_view
        )


class ReactionRoleSetupView(discord.ui.View):

    def __init__(self, interaction: discord.Interaction):
        super().__init__(timeout=15 * 60)
        guild = interaction.guild
        if guild is None:
            raise ValueError("Reaction Role setup requires a server.")
        self.guild_id = guild.id
        self.channel = interaction.channel
        self.requester_id = interaction.user.id
        self.roles = []
        self.selection_mode = "multiple"
        self.setup_message: discord.InteractionMessage | None = None
        self.remove_role_button = ReactionRoleRemoveLastButton(self)
        self.details_button = ReactionRoleDetailsButton(self)
        self.add_item(ReactionRoleRoleSelect(self))
        self.add_item(self.remove_role_button)
        self.add_item(self.details_button)
        self.add_item(ReactionRoleModeSelect(self))

    def selection_embed(self) -> discord.Embed:
        description = (
            "Selected roles in order:\n"
            + "\n".join(role.mention for role in self.roles)
            if self.roles
            else "No roles selected yet."
        )
        embed = discord.Embed(
            description=description,
            colour=discord.Colour(0xffffff)
        )
        embed.add_field(
            name="Role selection",
            value=(
                "One role only"
                if self.selection_mode == "single"
                else "Multiple roles"
            ),
            inline=False
        )
        return embed

    async def verify_admin(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if (
            interaction.user.id == self.requester_id
            and interaction.guild is not None
            and isinstance(interaction.user, discord.Member)
            and interaction.user.guild_permissions.administrator
        ):
            return True

        await interaction.response.send_message(
            "Only the administrator who started this setup can use it.",
            ephemeral=True
        )
        return False

    async def publish(
        self,
        interaction: discord.Interaction,
        title: str,
        description: str
    ) -> None:
        if not await self.verify_admin(interaction):
            return

        guild = interaction.guild
        channel = self.channel
        if guild is None or not isinstance(
            channel,
            (discord.TextChannel, discord.Thread)
        ):
            await interaction.response.send_message(
                "Run /reaction-role-new in a text channel or thread.",
                ephemeral=True
            )
            return

        bot_member = guild.me
        if bot_member is None:
            await interaction.response.send_message(
                "I couldn't verify my permissions in this server. Please try "
                "again.",
                ephemeral=True
            )
            return

        permissions = channel.permissions_for(bot_member)
        can_send_messages = (
            permissions.send_messages_in_threads
            if isinstance(channel, discord.Thread)
            else permissions.send_messages
        )
        if (
            not can_send_messages
            or not permissions.embed_links
            or not permissions.read_message_history
            or not permissions.manage_roles
            or (
                self.selection_mode == "single"
                and not permissions.manage_messages
            )
        ):
            await interaction.response.send_message(
                "I need permission to send messages, embed links, read "
                "message history, and manage roles in this channel. "
                + (
                    "One-role mode also requires Manage Messages."
                    if self.selection_mode == "single"
                    and not permissions.manage_messages
                    else ""
                ),
                ephemeral=True
            )
            return

        if not self.roles:
            await interaction.response.send_message(
                "Choose at least one role before continuing.",
                ephemeral=True
            )
            return

        for role in self.roles:
            if (
                guild.get_role(role.id) is None
                or role.is_default()
                or role.managed
                or role >= bot_member.top_role
            ):
                await interaction.response.send_message(
                    "One of the selected roles can no longer be assigned. "
                    "Restart setup and choose roles below my highest role.",
                    ephemeral=True
                )
                return

        role_ids = [str(role.id) for role in self.roles]
        embed = create_reaction_role_embed(
            title,
            description,
            [],
            guild.id,
            role_ids
        )
        if embed.description is None or len(embed.description) > 4096:
            await interaction.response.send_message(
                "The description and selected role list exceed Discord's "
                "4,096-character embed limit. Shorten the description or "
                "remove some roles, then try again.",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        lock = reaction_role_locks.setdefault(guild.id, asyncio.Lock())
        async with lock:
            settings = get_server_settings(guild.id)
            messages = get_reaction_role_messages(settings)
            if messages is None:
                print(
                    f"[REACTION ROLES] Invalid saved message settings for "
                    f"guild {guild.id}."
                )
                await interaction.followup.send(
                    "Reaction Role settings are invalid. Please contact a "
                    "server administrator.",
                    ephemeral=True
                )
                return

            active_setup_count = sum(
                session["guild_id"] == guild.id
                for session in reaction_role_setup_sessions.values()
            )
            limit = (
                PREMIUM_MAX_REACTION_ROLE_MESSAGES
                if settings.get("assistantmini_premium") is True
                else MAX_REACTION_ROLE_MESSAGES
            )
            if len(messages) + active_setup_count >= limit:
                await interaction.followup.send(
                    f"This server has reached its limit of {limit} Reaction "
                    "Role messages. Remove one with /reaction-role-remove "
                    "before creating another.",
                    ephemeral=True
                )
                return

            current_role = self.roles[0]
            prompt = (
                f"Now react to this message with the desired emoji for "
                f"{current_role.mention}.\n"
            )
            prompt += (
                "Use a unique emoji for each role."
                if self.selection_mode == "single"
                else (
                    "If reusing an emoji already on this message, remove "
                    "your reaction first and add it again."
                )
            )
            try:
                message = await channel.send(
                    content=prompt,
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not publish in channel "
                    f"{channel.id} for guild {guild.id}: {error}"
                )
                await interaction.followup.send(
                    "I couldn't publish the Reaction Role message. Check my "
                    "channel permissions and try again.",
                    ephemeral=True
                )
                return

            session = {
                "guild_id": guild.id,
                "requester_id": self.requester_id,
                "channel": channel,
                "message": message,
                "title": title,
                "description": description,
                "selection_mode": self.selection_mode,
                "role_ids": role_ids,
                "mappings": [],
                "next_role_index": 0,
                "requester_reacted_keys": set(),
                "early_reactions": {},
                "lock": asyncio.Lock(),
            }
            reaction_role_setup_sessions[message.id] = session
            asyncio.create_task(
                expire_reaction_role_setup(message.id)
            )

        self.stop()
        if self.setup_message is not None:
            try:
                await self.setup_message.edit(
                    content=(
                        f"Emoji setup started in {channel.mention}. "
                        "Continue in the posted message."
                    ),
                    embed=None,
                    view=None,
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not close the setup controls "
                    f"for guild {guild.id}: {error}"
                )
        await interaction.followup.send(
            f"Posted the emoji setup message in {channel.mention}. React to "
            "it with the emoji for each role in order; the completed message "
            "will then be registered. Selection mode: "
            f"{'one role only' if self.selection_mode == 'single' else 'multiple roles'}.",
            ephemeral=True
        )


async def expire_reaction_role_setup(message_id: int) -> None:
    await asyncio.sleep(REACTION_ROLE_SETUP_TIMEOUT)
    session = reaction_role_setup_sessions.get(message_id)
    if session is None:
        return

    async with session["lock"]:
        if reaction_role_setup_sessions.get(message_id) is not session:
            return
        reaction_role_setup_sessions.pop(message_id, None)
        try:
            await session["message"].delete()
        except discord.NotFound:
            return
        except discord.HTTPException as error:
            print(
                f"[REACTION ROLES] Could not delete expired setup message "
                f"{message_id}: {error}"
            )
            try:
                await session["message"].edit(
                    content="This Reaction Role setup expired. Run "
                    "/reaction-role-new to start again.",
                    embed=None,
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as edit_error:
                print(
                    f"[REACTION ROLES] Could not mark expired setup message "
                    f"{message_id}: {edit_error}"
                )


def reaction_role_setup_prompt(session: dict) -> str:
    role_id = session["role_ids"][session["next_role_index"]]
    prompt = (
        f"Now react to this message with the desired emoji for "
        f"<@&{role_id}>.\n"
    )
    return prompt + (
        "Use a unique emoji for each role."
        if session.get("selection_mode") == "single"
        else (
            "If reusing an emoji already on this message, remove your "
            "reaction first and add it again."
        )
    )


async def register_reaction_role_setup(session: dict) -> bool:
    guild_id = session["guild_id"]
    lock = reaction_role_locks.setdefault(guild_id, asyncio.Lock())
    async with lock:
        settings = get_server_settings(guild_id)
        messages = get_reaction_role_messages(settings)
        if messages is None:
            print(
                f"[REACTION ROLES] Invalid saved message settings for guild "
                f"{guild_id}; completed setup was not registered."
            )
            return False

        limit = (
            PREMIUM_MAX_REACTION_ROLE_MESSAGES
            if settings.get("assistantmini_premium") is True
            else MAX_REACTION_ROLE_MESSAGES
        )
        if len(messages) >= limit:
            print(
                f"[REACTION ROLES] Message limit reached for guild "
                f"{guild_id}; completed setup was not registered."
            )
            return False

        message = session["message"]
        updated_messages = {
            **messages,
            str(message.id): {
                "channel_id": str(session["channel"].id),
                "title": session["title"],
                "description": session["description"],
                "selection_mode": session["selection_mode"],
                "mappings": session["mappings"],
                "setup_reaction_user_id": str(session["requester_id"]),
                "setup_reaction_keys": sorted(
                    session["requester_reacted_keys"]
                ),
            },
        }
        if not save_reaction_role_messages(guild_id, updated_messages):
            print(
                f"[REACTION ROLES] Could not save completed setup message "
                f"{message.id} in guild {guild_id}."
            )
            return False
    return True


async def handle_reaction_role_setup_event(
    payload: discord.RawReactionActionEvent,
    add_reaction: bool
) -> bool:
    session = reaction_role_setup_sessions.get(payload.message_id)
    if session is None:
        return False

    async with session["lock"]:
        if reaction_role_setup_sessions.get(payload.message_id) is not session:
            return True
        emoji_key = reaction_role_emoji_key(payload.emoji)
        if payload.user_id != session["requester_id"]:
            if client.user is None or payload.user_id != client.user.id:
                reacting_users = session["early_reactions"].setdefault(
                    emoji_key,
                    set()
                )
                if add_reaction:
                    if session.get("selection_mode") == "single":
                        for existing_emoji_key, existing_users in list(
                            session["early_reactions"].items()
                        ):
                            if (
                                existing_emoji_key != emoji_key
                                and payload.user_id in existing_users
                            ):
                                old_reaction = next(
                                    (
                                        reaction
                                        for reaction
                                        in session["message"].reactions
                                        if reaction_role_emoji_key(
                                            reaction.emoji
                                        ) == existing_emoji_key
                                    ),
                                    None
                                )
                                member = (
                                    payload.member
                                    if isinstance(
                                        payload.member,
                                        discord.Member
                                    )
                                    else None
                                )
                                if member is None:
                                    try:
                                        member = await session[
                                            "message"
                                        ].guild.fetch_member(payload.user_id)
                                    except discord.NotFound:
                                        return True
                                    except discord.HTTPException as error:
                                        print(
                                            f"[REACTION ROLES] Could not find "
                                            f"member {payload.user_id} while "
                                            f"enforcing one-role setup in "
                                            f"guild {session['guild_id']}: "
                                            f"{error}"
                                        )
                                        return True
                                if old_reaction is not None:
                                    try:
                                        await session["message"].remove_reaction(
                                            old_reaction.emoji,
                                            member
                                        )
                                    except discord.HTTPException as error:
                                        print(
                                            f"[REACTION ROLES] Could not "
                                            f"remove the previous setup "
                                            f"reaction from member "
                                            f"{payload.user_id} on message "
                                            f"{payload.message_id}: {error}"
                                        )
                                        return True
                                existing_users.discard(payload.user_id)
                                if not existing_users:
                                    session["early_reactions"].pop(
                                        existing_emoji_key,
                                        None
                                    )
                    reacting_users.add(payload.user_id)
                else:
                    reacting_users.discard(payload.user_id)
                    if not reacting_users:
                        session["early_reactions"].pop(emoji_key, None)
            return True

        if not add_reaction:
            session["requester_reacted_keys"].discard(emoji_key)
            return True

        if session["next_role_index"] >= len(session["role_ids"]):
            return True

        used_emoji_keys = {
            mapping["emoji_key"]
            for mapping in session["mappings"]
        }
        used_emoji_keys.update(session["early_reactions"])
        if (
            emoji_key not in used_emoji_keys
            and len(used_emoji_keys) >= MAX_REACTIONS_PER_MESSAGE
        ):
            try:
                await session["message"].edit(
                    content=(
                        reaction_role_setup_prompt(session)
                        + "\nThis message already has 20 different emojis. "
                        "Choose one that is already on the message."
                    ),
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not update setup message "
                    f"{payload.message_id}: {error}"
                )
            return True

        role_id = session["role_ids"][session["next_role_index"]]
        if (
            session.get("selection_mode") == "single"
            and any(
                mapping["emoji_key"] == emoji_key
                for mapping in session["mappings"]
            )
        ):
            try:
                await session["message"].edit(
                    content=(
                        reaction_role_setup_prompt(session)
                        + "\nOne-role mode requires a different emoji for "
                        "each role. Remove your reaction and choose another "
                        "emoji."
                    ),
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not update setup message "
                    f"{payload.message_id}: {error}"
                )
            return True

        mapping = {
            "emoji": str(payload.emoji),
            "emoji_key": emoji_key,
            "role_id": role_id,
        }
        updated_mappings = [*session["mappings"], mapping]
        embed = create_reaction_role_embed(
            session["title"],
            session["description"],
            updated_mappings,
            session["guild_id"],
            session["role_ids"]
        )
        if embed.description is None or len(embed.description) > 4096:
            try:
                await session["message"].edit(
                    content=(
                        reaction_role_setup_prompt(session)
                        + "\nThat emoji would exceed the embed description "
                        "limit. Choose a shorter emoji."
                    ),
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not update setup message "
                    f"{payload.message_id}: {error}"
                )
            return True

        session["mappings"].append(mapping)
        session["next_role_index"] += 1
        session["requester_reacted_keys"].add(emoji_key)
        is_complete = (
            session["next_role_index"] == len(session["role_ids"])
        )
        if is_complete and not await register_reaction_role_setup(session):
            reaction_role_setup_sessions.pop(payload.message_id, None)
            try:
                await session["message"].delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not delete unregistered setup "
                    f"message {payload.message_id}: {error}"
                )
                try:
                    await session["message"].edit(
                        content=(
                            "Setup failed while saving. This message does "
                            "not assign roles; run /reaction-role-new again."
                        ),
                        embed=None,
                        allowed_mentions=discord.AllowedMentions.none()
                    )
                except discord.HTTPException as edit_error:
                    print(
                        f"[REACTION ROLES] Could not mark failed setup "
                        f"message {payload.message_id}: {edit_error}"
                    )
            return True

        if is_complete:
            guild = session["message"].guild
            role_ids_by_emoji: dict[str, set[str]] = {}
            for role_mapping in session["mappings"]:
                role_ids_by_emoji.setdefault(
                    role_mapping["emoji_key"],
                    set()
                ).add(role_mapping["role_id"])
            if guild is not None:
                for early_emoji_key, reacting_users in session[
                    "early_reactions"
                ].items():
                    early_role_ids = role_ids_by_emoji.get(early_emoji_key)
                    if not early_role_ids:
                        continue
                    for user_id in reacting_users:
                        await update_reaction_role_member(
                            guild,
                            user_id,
                            early_role_ids,
                            True
                        )
            else:
                print(
                    f"[REACTION ROLES] Could not resolve guild for setup "
                    f"message {payload.message_id}; early reactions were "
                    "not assigned."
                )

        if is_complete:
            reaction_role_setup_sessions.pop(payload.message_id, None)
        try:
            await session["message"].edit(
                content=(
                    None
                    if is_complete
                    else reaction_role_setup_prompt(session)
                ),
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none()
            )
        except discord.HTTPException as error:
            print(
                f"[REACTION ROLES] Could not update setup message "
                f"{payload.message_id}: {error}"
            )
            if not is_complete:
                reaction_role_setup_sessions.pop(payload.message_id, None)
                try:
                    await session["message"].delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException as delete_error:
                    print(
                        f"[REACTION ROLES] Could not delete incomplete setup "
                        f"message {payload.message_id}: {delete_error}"
                    )
    return True


@client.tree.command(
    name="reaction-role-new",
    description="Create a reaction role message with a custom title and description."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def reaction_role_new_command(interaction: discord.Interaction):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to create Reaction Role "
            "messages.",
            ephemeral=True
        )
        return

    view = ReactionRoleSetupView(interaction)
    await interaction.response.send_message(
        content=reaction_role_selection_prompt(),
        embed=view.selection_embed(),
        view=view,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )
    view.setup_message = await interaction.original_response()


@client.tree.command(
    name="embed",
    description="Create a custom embed in this channel."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def embed_command(interaction: discord.Interaction):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to create embeds.",
            ephemeral=True
        )
        return

    await interaction.response.send_modal(CustomEmbedModal())


@client.tree.command(
    name="reaction-role-remove",
    description="Remove a Reaction Role message and free its server slot."
)
@app_commands.describe(message_id="The ID of the Reaction Role message.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def reaction_role_remove_command(
    interaction: discord.Interaction,
    message_id: str
):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to remove Reaction Role "
            "messages.",
            ephemeral=True
        )
        return

    if not message_id.isdigit():
        await interaction.response.send_message(
            "Enter the numeric ID of a Reaction Role message.",
            ephemeral=True
        )
        return

    guild = interaction.guild
    lock = reaction_role_locks.setdefault(guild.id, asyncio.Lock())
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with lock:
        settings = get_server_settings(guild.id)
        messages = get_reaction_role_messages(settings)
        if messages is None:
            print(
                f"[REACTION ROLES] Invalid saved message settings for guild "
                f"{guild.id}."
            )
            await interaction.followup.send(
                "Reaction Role settings are invalid. Please contact a server "
                "administrator.",
                ephemeral=True
            )
            return

        entry = messages.get(message_id)
        if entry is None:
            await interaction.followup.send(
                "That message is not a registered Reaction Role message in "
                "this server.",
                ephemeral=True
            )
            return

        updated_messages = dict(messages)
        del updated_messages[message_id]
        if not save_reaction_role_messages(guild.id, updated_messages):
            await interaction.followup.send(
                "I couldn't update the Reaction Role settings. Please try "
                "again.",
                ephemeral=True
            )
            return

        channel_id = entry.get("channel_id")
        channel = None
        deletion_error = None
        if not isinstance(channel_id, str) or not channel_id.isdigit():
            deletion_error = ValueError("Invalid saved channel ID.")
        else:
            channel = guild.get_channel_or_thread(int(channel_id))
            if channel is None:
                try:
                    channel = await guild.fetch_channel(int(channel_id))
                except discord.NotFound:
                    channel = None
                except discord.HTTPException as error:
                    deletion_error = error

        if (
            deletion_error is None
            and isinstance(channel, (discord.TextChannel, discord.Thread))
        ):
            try:
                message = await channel.fetch_message(int(message_id))
                await message.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as error:
                deletion_error = error
                print(
                    f"[REACTION ROLES] Could not delete message "
                    f"{message_id} in guild {guild.id}: {error}"
                )
        elif deletion_error is None and channel is not None:
            deletion_error = TypeError(
                "The saved Reaction Role message is not in a text channel."
            )

    if deletion_error is not None:
        print(
            f"[REACTION ROLES] Tracking for message {message_id} was removed, "
            f"but its channel message could not be deleted: {deletion_error}"
        )
        await interaction.followup.send(
            "The message was removed from Reaction Role tracking, but I "
            "couldn't delete it. Please delete the public message manually.",
            ephemeral=True
        )
        return

    await interaction.followup.send(
        f"Reaction Role message `{message_id}` was removed "
        f"({len(updated_messages)} message(s) remain).",
        ephemeral=True
    )


@client.tree.command(
    name="reaction-role-list",
    description="List this server's Reaction Role messages."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def reaction_role_list_command(
    interaction: discord.Interaction
):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to list Reaction Role "
            "messages.",
            ephemeral=True
        )
        return

    guild = interaction.guild
    lock = reaction_role_locks.setdefault(guild.id, asyncio.Lock())
    async with lock:
        settings = get_server_settings(guild.id)
        messages = get_reaction_role_messages(settings)
        if messages is None:
            print(
                f"[REACTION ROLES] Invalid saved message settings for "
                f"guild {guild.id}."
            )
            await interaction.response.send_message(
                "Reaction Role settings are invalid. Please contact an "
                "administrator.",
                ephemeral=True
            )
            return

        list_entries = []
        if messages:
            for message_id, message_data in sorted(
                messages.items(),
                key=lambda entry: int(entry[0])
            ):
                title = message_data.get("title")
                if not isinstance(title, str) or not title.strip():
                    title = "Reaction Role Message"
                title = discord.utils.escape_markdown(title.strip())[:256]

                channel_id = message_data.get("channel_id")
                channel = None
                if isinstance(channel_id, str) and channel_id.isdecimal():
                    channel = guild.get_channel_or_thread(int(channel_id))
                    channel_label = (
                        channel.mention
                        if channel is not None
                        else f"Channel ID: `{channel_id}`"
                    )
                    jump_link = (
                        f"https://discord.com/channels/{guild.id}/"
                        f"{channel_id}/{message_id}"
                    )
                    message_link = f"[Open message]({jump_link})"
                else:
                    print(
                        f"[REACTION ROLES] Invalid channel ID for message "
                        f"{message_id} in guild {guild.id}."
                    )
                    channel_label = "Channel unavailable"
                    message_link = "Message link unavailable"

                list_entries.append((
                    title,
                    (
                        f"Channel: {channel_label}\n"
                        f"Message ID: `{message_id}`\n"
                        f"{message_link}"
                    )
                ))

    if not list_entries:
        embed = discord.Embed(
            title="Reaction Role Messages",
            description=(
                "There are no registered Reaction Role messages in this "
                "server."
            ),
            colour=discord.Colour(0xffffff)
        )
        add_premium_footer(embed, guild.id)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    page_size = 10
    page_count = (len(list_entries) + page_size - 1) // page_size
    for page_index in range(page_count):
        embed = discord.Embed(
            title=(
                f"Reaction Role Messages ({page_index + 1}/{page_count})"
                if page_count > 1
                else "Reaction Role Messages"
            ),
            colour=discord.Colour(0xffffff)
        )
        for title, entry_description in list_entries[
            page_index * page_size:(page_index + 1) * page_size
        ]:
            embed.add_field(
                name=title,
                value=entry_description,
                inline=False
            )
        add_premium_footer(embed, guild.id)
        if page_index == 0:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True
            )
        else:
            await interaction.followup.send(
                embed=embed,
                ephemeral=True
            )


@client.tree.command(
    name="autorole-add",
    description="Give a role to members when they join this server."
)
@app_commands.describe(role="The role to assign to new members.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def autorole_add_command(
    interaction: discord.Interaction,
    role: discord.Role
):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to configure AutoRole.",
            ephemeral=True
        )
        return

    if not role.is_assignable():
        await interaction.response.send_message(
            "I can't assign that role. Make sure it isn't managed and is "
            "below my highest role, and that I have Manage Roles permission.",
            ephemeral=True
        )
        return

    settings = get_server_settings(interaction.guild.id)
    role_ids = get_autorole_ids(settings)
    if role_ids is None:
        print(
            f"[AUTOROLE] Invalid saved role list for guild "
            f"{interaction.guild.id}."
        )
        await interaction.response.send_message(
            "AutoRole's saved settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    role_id = str(role.id)
    if role_id in role_ids:
        await interaction.response.send_message(
            f"{role.mention} is already assigned to new members.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
        return

    if not save_autorole_ids(interaction.guild.id, [*role_ids, role_id]):
        await interaction.response.send_message(
            "I couldn't save the AutoRole settings. Please try again.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"New members will now receive {role.mention}.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


@client.tree.command(
    name="autorole-list",
    description="List roles assigned automatically to new members."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def autorole_list_command(interaction: discord.Interaction):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to view AutoRole settings.",
            ephemeral=True
        )
        return

    role_ids = get_autorole_ids(get_server_settings(interaction.guild.id))
    if role_ids is None:
        print(
            f"[AUTOROLE] Invalid saved role list for guild "
            f"{interaction.guild.id}."
        )
        await interaction.response.send_message(
            "AutoRole's saved settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    if not role_ids:
        await interaction.response.send_message(
            "No AutoRoles are configured for this server.",
            ephemeral=True
        )
        return

    role_lines = []
    for role_id in role_ids:
        role = interaction.guild.get_role(int(role_id))
        role_lines.append(
            role.mention if role is not None else f"Deleted role ({role_id})"
        )

    page_size = 50
    pages = [
        role_lines[index:index + page_size]
        for index in range(0, len(role_lines), page_size)
    ]
    for page_number, page in enumerate(pages, start=1):
        embed = discord.Embed(
            title="AutoRoles",
            description="\n".join(page),
            colour=discord.Colour(0xffffff)
        )
        if len(pages) > 1:
            embed.set_footer(text=f"Page {page_number} of {len(pages)}")

        if page_number == 1:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none()
            )
        else:
            await interaction.followup.send(
                embed=embed,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none()
            )


@client.tree.command(
    name="autorole-remove",
    description="Stop automatically assigning a role to new members."
)
@app_commands.describe(role="The role to stop assigning.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def autorole_remove_command(
    interaction: discord.Interaction,
    role: discord.Role
):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to configure AutoRole.",
            ephemeral=True
        )
        return

    role_ids = get_autorole_ids(get_server_settings(interaction.guild.id))
    if role_ids is None:
        print(
            f"[AUTOROLE] Invalid saved role list for guild "
            f"{interaction.guild.id}."
        )
        await interaction.response.send_message(
            "AutoRole's saved settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    role_id = str(role.id)
    if role_id not in role_ids:
        await interaction.response.send_message(
            f"{role.mention} is not configured as an AutoRole.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
        return

    updated_role_ids = [
        configured_role_id
        for configured_role_id in role_ids
        if configured_role_id != role_id
    ]
    if not save_autorole_ids(interaction.guild.id, updated_role_ids):
        await interaction.response.send_message(
            "I couldn't save the AutoRole settings. Please try again.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"{role.mention} will no longer be assigned to new members.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


async def handle_reaction_role_event(
    payload: discord.RawReactionActionEvent,
    add_role: bool
) -> None:
    guild = client.get_guild(payload.guild_id) if payload.guild_id else None
    if guild is None or client.user is None or payload.user_id == client.user.id:
        return

    settings = get_server_settings(guild.id)
    messages = get_reaction_role_messages(settings)
    if messages is None:
        print(
            f"[REACTION ROLES] Invalid saved message settings for guild "
            f"{guild.id}; reaction was ignored."
        )
        return

    entry = messages.get(str(payload.message_id))
    if not isinstance(entry, dict):
        return

    emoji_key = reaction_role_emoji_key(payload.emoji)
    if not add_role and await consume_reaction_role_setup_reaction(
        guild.id,
        payload.message_id,
        payload.user_id,
        emoji_key
    ):
        return

    enabled = get_module_enabled(settings, "reaction_roles")
    if enabled is not True:
        if enabled is None:
            print(
                f"[REACTION ROLES] Invalid module settings for guild "
                f"{guild.id}; reaction was ignored."
            )
        return

    mappings = entry.get("mappings")
    if not isinstance(mappings, list):
        print(
            f"[REACTION ROLES] Invalid role mappings for message "
            f"{payload.message_id}."
        )
        return

    role_ids: set[str] = set()
    for mapping in mappings:
        if (
            isinstance(mapping, dict)
            and mapping.get("emoji_key") == emoji_key
        ):
            role_id = mapping.get("role_id")
            if isinstance(role_id, str) and role_id.isdigit():
                role_ids.add(role_id)
    if not role_ids:
        return

    selection_mode = entry.get("selection_mode", "multiple")
    if selection_mode == "single" and len(role_ids) != 1:
        print(
            f"[REACTION ROLES] One-role message {payload.message_id} has "
            f"ambiguous emoji mappings for {emoji_key}; reaction was ignored."
        )
        return

    member = (
        payload.member
        if isinstance(payload.member, discord.Member)
        else None
    )
    if selection_mode == "single" and not await enforce_single_role_selection(
        guild,
        payload,
        mappings,
        emoji_key,
        add_role,
        member
    ):
        return

    await update_reaction_role_member(
        guild,
        payload.user_id,
        role_ids,
        add_role,
        member
    )


async def enforce_single_role_selection(
    guild: discord.Guild,
    payload: discord.RawReactionActionEvent,
    mappings: list[dict],
    emoji_key: str,
    add_role: bool,
    member: discord.Member | None
) -> bool:
    selection_key = (payload.message_id, payload.user_id)
    lock = reaction_role_user_selection_locks.setdefault(
        selection_key,
        asyncio.Lock()
    )
    async with lock:
        previous_emoji_key = reaction_role_user_selections.get(selection_key)
        if not add_role:
            if previous_emoji_key == emoji_key:
                reaction_role_user_selections.pop(selection_key, None)
            return True

        if previous_emoji_key == emoji_key:
            return True

        mapped_emoji_keys = {
            mapping.get("emoji_key")
            for mapping in mappings
            if isinstance(mapping, dict)
            and isinstance(mapping.get("emoji_key"), str)
        }
        previous_emoji_keys = (
            {previous_emoji_key}
            if previous_emoji_key is not None
            else set()
        )

        message = None
        channel = guild.get_channel_or_thread(payload.channel_id)
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            try:
                channel = await guild.fetch_channel(payload.channel_id)
            except discord.NotFound:
                print(
                    f"[REACTION ROLES] Could not find channel "
                    f"{payload.channel_id} while enforcing one-role mode "
                    f"for message {payload.message_id}."
                )
                return False
            except discord.HTTPException as error:
                print(
                    f"[REACTION ROLES] Could not fetch channel "
                    f"{payload.channel_id} while enforcing one-role mode "
                    f"for message {payload.message_id}: {error}"
                )
                return False
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            print(
                f"[REACTION ROLES] Channel {payload.channel_id} does not "
                f"support reaction-role messages."
            )
            return False

        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.NotFound:
            print(
                f"[REACTION ROLES] Could not find message "
                f"{payload.message_id} while enforcing one-role mode."
            )
            return False
        except discord.HTTPException as error:
            print(
                f"[REACTION ROLES] Could not fetch message "
                f"{payload.message_id} while enforcing one-role mode: "
                f"{error}"
            )
            return False

        if previous_emoji_key is None:
            for reaction in message.reactions:
                candidate_emoji_key = reaction_role_emoji_key(
                    reaction.emoji
                )
                if (
                    candidate_emoji_key == emoji_key
                    or candidate_emoji_key not in mapped_emoji_keys
                ):
                    continue
                try:
                    async for reactor in reaction.users(limit=None):
                        if reactor.id == payload.user_id:
                            previous_emoji_keys.add(candidate_emoji_key)
                            break
                except discord.HTTPException as error:
                    print(
                        f"[REACTION ROLES] Could not inspect reactions on "
                        f"message {payload.message_id} for member "
                        f"{payload.user_id}: {error}"
                    )
                    return False

        if previous_emoji_keys:
            bot_member = guild.me
            if (
                bot_member is None
                or not message.channel.permissions_for(
                    bot_member
                ).manage_messages
            ):
                print(
                    f"[REACTION ROLES] Missing Manage Messages while "
                    f"enforcing one-role mode on message "
                    f"{payload.message_id}; new role was not assigned."
                )
                return False

            if member is None:
                member = guild.get_member(payload.user_id)
            if member is None:
                try:
                    member = await guild.fetch_member(payload.user_id)
                except discord.NotFound:
                    return False
                except discord.HTTPException as error:
                    print(
                        f"[REACTION ROLES] Could not find member "
                        f"{payload.user_id} while enforcing one-role mode "
                        f"for message {payload.message_id}: {error}"
                    )
                    return False

            reactions_by_key = {
                reaction_role_emoji_key(reaction.emoji): reaction
                for reaction in message.reactions
            }
            for old_emoji_key in previous_emoji_keys:
                old_reaction = reactions_by_key.get(old_emoji_key)
                if old_reaction is None:
                    continue
                try:
                    await message.remove_reaction(old_reaction.emoji, member)
                except discord.NotFound:
                    continue
                except discord.HTTPException as error:
                    print(
                        f"[REACTION ROLES] Could not remove previous "
                        f"reaction from member {payload.user_id} on message "
                        f"{payload.message_id}: {error}"
                    )
                    return False

        reaction_role_user_selections[selection_key] = emoji_key
    return True


async def update_reaction_role_member(
    guild: discord.Guild,
    user_id: int,
    role_ids: set[str],
    add_role: bool,
    member: discord.Member | None = None
) -> None:
    if not add_role or member is None:
        member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            return
        except discord.HTTPException as error:
            print(
                f"[REACTION ROLES] Could not find member {user_id} "
                f"in guild {guild.id}: {error}"
            )
            return

    for role_id in role_ids:
        role = guild.get_role(int(role_id))
        if role is None or role.managed:
            continue
        try:
            if add_role:
                await member.add_roles(
                    role,
                    reason="Reaction Role reaction added."
                )
            else:
                await member.remove_roles(
                    role,
                    reason="Reaction Role reaction removed."
                )
        except discord.HTTPException as error:
            action = "assign" if add_role else "remove"
            print(
                f"[REACTION ROLES] Could not {action} role {role.id} for "
                f"member {member.id} in guild {guild.id}: {error}"
            )


async def consume_reaction_role_setup_reaction(
    guild_id: int,
    message_id: int,
    user_id: int,
    emoji_key: str
) -> bool:
    lock = reaction_role_locks.setdefault(guild_id, asyncio.Lock())
    async with lock:
        settings = get_server_settings(guild_id)
        messages = get_reaction_role_messages(settings)
        if messages is None:
            print(
                f"[REACTION ROLES] Invalid saved message settings for guild "
                f"{guild_id}; setup reaction could not be checked."
            )
            return False

        message_id_str = str(message_id)
        entry = messages.get(message_id_str)
        if not isinstance(entry, dict):
            return False
        if entry.get("selection_mode") == "single":
            return False
        setup_user_id = entry.get("setup_reaction_user_id")
        setup_reaction_keys = entry.get("setup_reaction_keys")
        if (
            setup_user_id != str(user_id)
            or not isinstance(setup_reaction_keys, list)
            or emoji_key not in setup_reaction_keys
        ):
            return False

        updated_entry = {
            **entry,
            "setup_reaction_keys": [
                key
                for key in setup_reaction_keys
                if key != emoji_key
            ],
        }
        updated_messages = {
            **messages,
            message_id_str: updated_entry,
        }
        if not save_reaction_role_messages(guild_id, updated_messages):
            print(
                f"[REACTION ROLES] Could not clear setup reaction state for "
                f"message {message_id} in guild {guild_id}."
            )
        return True


@client.event
async def on_raw_reaction_add(
    payload: discord.RawReactionActionEvent
) -> None:
    if await handle_reaction_role_setup_event(payload, True):
        return
    await handle_reaction_role_event(payload, True)


@client.event
async def on_raw_reaction_remove(
    payload: discord.RawReactionActionEvent
) -> None:
    if await handle_reaction_role_setup_event(payload, False):
        return
    await handle_reaction_role_event(payload, False)


async def unregister_deleted_reaction_role_message(
    guild_id: int,
    message_id: int
) -> None:
    lock = reaction_role_locks.setdefault(guild_id, asyncio.Lock())
    async with lock:
        settings = get_server_settings(guild_id)
        messages = get_reaction_role_messages(settings)
        if messages is None:
            print(
                f"[REACTION ROLES] Invalid saved message settings for guild "
                f"{guild_id}; deleted message was not unregistered."
            )
            return

        message_id_str = str(message_id)
        if message_id_str not in messages:
            return

        updated_messages = dict(messages)
        del updated_messages[message_id_str]
        if not save_reaction_role_messages(guild_id, updated_messages):
            print(
                f"[REACTION ROLES] Could not unregister deleted message "
                f"{message_id_str} in guild {guild_id}."
            )


# ============================================================
# Module Giveaways
# ============================================================

@client.tree.command(
    name="giveaway-create",
    description="Create a new giveaway."
)
@app_commands.describe(
    prize="The prize being given away.",
    duration="Duration such as 30s, 10m, 2h or 7d.",
    host_name="The name of the giveaway host.",
    channel="The channel where the giveaway will be posted.",
    required_role="Optional role required to enter."
)
@app_commands.default_permissions(
    administrator=True
)
async def giveaway_create(
    interaction: discord.Interaction,
    prize: str,
    duration: str,
    host_name: str,
    channel: discord.TextChannel,
    required_role: discord.Role | None = None
):

    # --------------------------------------------------------
    # Server check
    # --------------------------------------------------------

    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ This command can only be used in a server.",
            ephemeral=True
        )
        return

    # --------------------------------------------------------
    # Administrator check
    # --------------------------------------------------------

    if not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "❌ This command can only be used by a server member.",
            ephemeral=True
        )
        return

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ You need the **Administrator** permission "
            "to create giveaways.",
            ephemeral=True
        )
        return

    # --------------------------------------------------------
    # Prize
    # --------------------------------------------------------

    prize = prize.strip()

    if not prize:
        await interaction.response.send_message(
            "❌ The prize cannot be empty.",
            ephemeral=True
        )
        return

    if len(prize) > MAX_FIELD_VALUE_LENGTH:
        await interaction.response.send_message(
            f"❌ The prize must be "
            f"{MAX_FIELD_VALUE_LENGTH} characters or fewer.",
            ephemeral=True
        )
        return

    # --------------------------------------------------------
    # Host
    # --------------------------------------------------------

    host_name = host_name.strip()

    if not host_name:
        await interaction.response.send_message(
            "❌ The host name cannot be empty.",
            ephemeral=True
        )
        return

    if len(host_name) > MAX_FIELD_VALUE_LENGTH:
        await interaction.response.send_message(
            f"❌ The host name must be "
            f"{MAX_FIELD_VALUE_LENGTH} characters or fewer.",
            ephemeral=True
        )
        return

    # --------------------------------------------------------
    # Duration
    # --------------------------------------------------------

    duration_seconds = parse_duration(
        duration
    )

    if duration_seconds is None:
        await interaction.response.send_message(
            "❌ Invalid duration.\n\n"
            "Examples:\n"
            "`30s`\n"
            "`10m`\n"
            "`2h`\n"
            "`7d`\n\n"
            "Maximum duration is 30 days.",
            ephemeral=True
        )
        return

    # --------------------------------------------------------
    # Get bot member
    # --------------------------------------------------------

    bot_member = interaction.guild.me

    if bot_member is None:
        if client.user is None:
            await interaction.response.send_message(
                "❌ I couldn't determine my permissions "
                "in that channel.",
                ephemeral=True
            )
            return

        try:
            bot_member = await interaction.guild.fetch_member(
                client.user.id
            )
        except discord.HTTPException:
            await interaction.response.send_message(
                "❌ I couldn't determine my permissions "
                "in that channel.",
                ephemeral=True
            )
            return

    # --------------------------------------------------------
    # Permissions
    # --------------------------------------------------------

    permissions = channel.permissions_for(
        bot_member
    )

    required_permissions = {
        "view_channel": "View Channel",
        "send_messages": "Send Messages",
        "embed_links": "Embed Links",
        "read_message_history": "Read Message History"
    }

    for attribute, display_name in required_permissions.items():

        if not getattr(
            permissions,
            attribute
        ):
            await interaction.response.send_message(
                f"❌ I need **{display_name}** "
                f"permission in {channel.mention}.",
                ephemeral=True
            )
            return

    # --------------------------------------------------------
    # Defer
    # --------------------------------------------------------

    await interaction.response.defer(
        ephemeral=True
    )

    # --------------------------------------------------------
    # Create ID
    # --------------------------------------------------------

    giveaway_id = uuid.uuid4().hex

    end_time = (
        time.time()
        + duration_seconds
    )

    giveaway = {
        "id": giveaway_id,
        "guild_id": interaction.guild.id,
        "channel_id": channel.id,

        # Set after Discord successfully creates the message.
        "message_id": None,

        "prize": prize,
        "host_name": host_name,

        "duration": duration,
        "duration_seconds": duration_seconds,

        "end_time": end_time,

        "required_role_id": (
            required_role.id
            if required_role
            else None
        ),

        "entries": [],
        "entry_weights": {},

        # These are filled in when the giveaway finishes.
        "winner_id": None,
        "announcement_message_id": None
    }

    # --------------------------------------------------------
    # Save giveaway
    # --------------------------------------------------------

    giveaways[giveaway_id] = giveaway

    save_json(
        GIVEAWAY_FILE,
        giveaways
    )

    # --------------------------------------------------------
    # Send giveaway message
    # --------------------------------------------------------

    try:

        message = await channel.send(
            embed=create_giveaway_embed(
                giveaway
            ),
            view=GiveawayView(
                giveaway_id
            )
        )

    except discord.Forbidden:

        giveaways.pop(
            giveaway_id,
            None
        )

        save_json(
            GIVEAWAY_FILE,
            giveaways
        )

        await interaction.followup.send(
            "❌ I couldn't send the giveaway message. "
            "Please check my channel permissions.",
            ephemeral=True
        )

        return

    except discord.HTTPException as error:

        giveaways.pop(
            giveaway_id,
            None
        )

        save_json(
            GIVEAWAY_FILE,
            giveaways
        )

        await interaction.followup.send(
            f"❌ Discord returned an error:\n"
            f"`{error}`",
            ephemeral=True
        )

        return

    # --------------------------------------------------------
    # Save message ID
    # --------------------------------------------------------

    giveaway["message_id"] = message.id

    save_json(
        GIVEAWAY_FILE,
        giveaways
    )

    # --------------------------------------------------------
    # Start worker
    # --------------------------------------------------------

    start_giveaway_task(
        giveaway_id
    )

    # --------------------------------------------------------
    # Confirmation
    # --------------------------------------------------------

    role_text = (
        required_role.mention
        if required_role
        else "None"
    )

    await interaction.followup.send(
        "✅ **Giveaway created!**\n\n"
        f"**Prize:** {prize}\n"
        f"**Duration:** "
        f"{format_duration(duration_seconds)}\n"
        f"**Host:** {host_name}\n"
        f"**Channel:** {channel.mention}\n"
        f"**Required role:** {role_text}",
        ephemeral=True
    )


async def giveaway_id_autocomplete(
    interaction: discord.Interaction,
    current: str
) -> list[app_commands.Choice[str]]:
    guild = interaction.guild
    if (
        guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        return []

    query = current.casefold().strip()
    choices = []
    for giveaway_id, giveaway in get_active_giveaways_for_guild(guild.id):
        prize = giveaway["prize"]
        if (
            query
            and query not in giveaway_id.casefold()
            and query not in prize.casefold()
        ):
            continue

        channel = guild.get_channel_or_thread(int(giveaway["channel_id"]))
        channel_name = (
            channel.name
            if channel is not None
            else f"channel {giveaway['channel_id']}"
        )
        prize_label = discord.utils.escape_mentions(prize).replace("\n", " ")
        choice_name = (
            f"{prize_label[:55]} | {channel_name[:25]} | "
            f"{giveaway_id[:12]}"
        )
        choices.append(
            app_commands.Choice(name=choice_name[:100], value=giveaway_id)
        )
        if len(choices) == 25:
            break

    return choices


@client.tree.command(
    name="giveaway-list",
    description="List this server's active giveaways."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def giveaway_list_command(interaction: discord.Interaction):
    guild = interaction.guild
    if (
        guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to list giveaways.",
            ephemeral=True
        )
        return

    active_giveaways = get_active_giveaways_for_guild(guild.id)
    if not active_giveaways:
        embed = discord.Embed(
            title="Active Giveaways",
            description="There are no active giveaways in this server.",
            colour=discord.Colour(0xffffff)
        )
        add_premium_footer(embed, guild.id)
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True
        )
        return

    page_size = 15
    page_count = (len(active_giveaways) + page_size - 1) // page_size
    for page_index in range(page_count):
        page_giveaways = active_giveaways[
            page_index * page_size:(page_index + 1) * page_size
        ]
        embed = discord.Embed(
            title=(
                f"Active Giveaways ({page_index + 1}/{page_count})"
                if page_count > 1
                else "Active Giveaways"
            ),
            colour=discord.Colour(0xffffff)
        )
        for giveaway_id, giveaway in page_giveaways:
            channel = guild.get_channel_or_thread(
                int(giveaway["channel_id"])
            )
            channel_label = (
                channel.mention
                if channel is not None
                else f"Channel ID: `{giveaway['channel_id']}`"
            )
            prize_label = discord.utils.escape_markdown(
                discord.utils.escape_mentions(giveaway["prize"])
            ).replace("\n", " ")
            embed.add_field(
                name=prize_label[:256] or "Giveaway",
                value=(
                    f"Giveaway ID: `{giveaway_id}`\n"
                    f"Channel: {channel_label}\n"
                    f"Ends: <t:{int(float(giveaway['end_time']))}:R>"
                ),
                inline=False
            )

        add_premium_footer(embed, guild.id)
        if page_index == 0:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True
            )
        else:
            await interaction.followup.send(
                embed=embed,
                ephemeral=True
            )


@client.tree.command(
    name="giveaway-end",
    description="Cancel an active giveaway without drawing a winner."
)
@app_commands.describe(
    giveaway_id="Select an active giveaway by its prize, channel, or ID."
)
@app_commands.autocomplete(giveaway_id=giveaway_id_autocomplete)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def giveaway_end_command(
    interaction: discord.Interaction,
    giveaway_id: str
):
    guild = interaction.guild
    if (
        guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to end giveaways.",
            ephemeral=True
        )
        return

    giveaway_id = giveaway_id.strip().lower()
    await interaction.response.defer(ephemeral=True, thinking=True)

    lock = get_giveaway_lock(giveaway_id)
    async with lock:
        giveaway = giveaways.get(giveaway_id)
        if (
            giveaway is None
            or not isinstance(giveaway, dict)
            or giveaway.get("completed_at") is not None
        ):
            await interaction.followup.send(
                "That giveaway is not active in this server.",
                ephemeral=True
            )
            return

        if not validate_giveaway(giveaway_id, giveaway):
            await interaction.followup.send(
                "The saved giveaway data is invalid. Please contact an "
                "administrator.",
                ephemeral=True
            )
            return

        if (
            not isinstance(giveaway.get("prize"), str)
            or not giveaway["prize"]
            or not isinstance(giveaway.get("host_name"), str)
            or not giveaway["host_name"]
        ):
            await interaction.followup.send(
                "The saved giveaway data is invalid. Please contact an "
                "administrator.",
                ephemeral=True
            )
            return

        if int(giveaway["guild_id"]) != guild.id:
            await interaction.followup.send(
                "That giveaway is not active in this server.",
                ephemeral=True
            )
            return

        cancelled_at = time.time()
        cancelled_giveaway = {
            **giveaway,
            "cancelled_at": cancelled_at,
            "completed_at": cancelled_at,
            "winner_id": None,
        }
        giveaways[giveaway_id] = cancelled_giveaway
        if not save_json(GIVEAWAY_FILE, giveaways):
            giveaways[giveaway_id] = giveaway
            await interaction.followup.send(
                "The giveaway could not be cancelled because its status "
                "could not be saved. Please try again.",
                ephemeral=True
            )
            return

        task = giveaway_tasks.get(giveaway_id)
        if task is not None and not task.done():
            task.cancel()
        giveaway_tasks.pop(giveaway_id, None)

        public_update_succeeded = False
        public_update_error = None
        channel = guild.get_channel_or_thread(
            int(cancelled_giveaway["channel_id"])
        )
        if channel is None:
            try:
                channel = await guild.fetch_channel(
                    int(cancelled_giveaway["channel_id"])
                )
            except discord.NotFound as error:
                public_update_error = error
            except discord.Forbidden as error:
                public_update_error = error
            except discord.HTTPException as error:
                public_update_error = error

        if isinstance(channel, discord.abc.Messageable):
            message = None
            message_id = cancelled_giveaway.get("message_id")
            if isinstance(message_id, (int, str)) and str(message_id).isdigit():
                try:
                    message = await channel.fetch_message(int(message_id))
                except discord.NotFound:
                    pass
                except discord.Forbidden as error:
                    public_update_error = error
                except discord.HTTPException as error:
                    public_update_error = error

            if message is not None:
                try:
                    await message.edit(
                        embed=create_cancelled_giveaway_embed(
                            cancelled_giveaway
                        ),
                        view=None
                    )
                    public_update_succeeded = True
                except discord.NotFound as error:
                    public_update_error = error
                except discord.Forbidden as error:
                    public_update_error = error
                except discord.HTTPException as error:
                    public_update_error = error

            if not public_update_succeeded:
                cancellation_notice = (
                    f"Giveaway cancelled: **"
                    f"{discord.utils.escape_mentions(cancelled_giveaway['prize'])}**. "
                    f"No winner was selected. Giveaway ID: `{giveaway_id}`."
                )
                try:
                    await channel.send(
                        cancellation_notice,
                        allowed_mentions=discord.AllowedMentions.none()
                    )
                    public_update_succeeded = True
                except discord.Forbidden as error:
                    public_update_error = error
                except discord.HTTPException as error:
                    public_update_error = error

        if public_update_succeeded:
            await interaction.followup.send(
                f"Giveaway `{giveaway_id}` was cancelled. No winner was "
                "selected, and its history will be retained for 48 hours.",
                ephemeral=True
            )
        else:
            print(
                f"[GIVEAWAY {giveaway_id}] Cancellation was saved, but the "
                f"public post could not be updated: {public_update_error}"
            )
            await interaction.followup.send(
                f"Giveaway `{giveaway_id}` was cancelled and no winner will "
                "be selected, but I couldn't update or announce the "
                "cancellation in its channel. Please update the public post "
                "manually.",
                ephemeral=True
            )


@client.tree.command(
    name="giveaway-reroll",
    description="Pick a replacement winner for a completed giveaway."
)
@app_commands.describe(
    giveaway_id="The Giveaway ID shown in the giveaway embed footer."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def giveaway_reroll_command(
    interaction: discord.Interaction,
    giveaway_id: str
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.",
            ephemeral=True
        )
        return

    giveaway_id = giveaway_id.strip().lower()
    if not giveaway_id:
        await interaction.response.send_message(
            "Enter the Giveaway ID shown in the giveaway embed footer.",
            ephemeral=True
        )
        return

    if not prune_expired_giveaways():
        await interaction.response.send_message(
            "Completed giveaway history could not be updated. Please try again later.",
            ephemeral=True
        )
        return

    giveaway = giveaways.get(giveaway_id)
    if giveaway is None:
        await interaction.response.send_message(
            "That giveaway was not found or its 48-hour reroll period has expired.",
            ephemeral=True
        )
        return

    if not validate_giveaway(giveaway_id, giveaway):
        await interaction.response.send_message(
            "The saved giveaway data is invalid. Please contact an administrator.",
            ephemeral=True
        )
        return

    if int(giveaway["guild_id"]) != interaction.guild.id:
        await interaction.response.send_message(
            "That giveaway does not belong to this server.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)

    lock = get_giveaway_lock(giveaway_id)
    async with lock:
        giveaway = giveaways.get(giveaway_id)
        if giveaway is None or not validate_giveaway(giveaway_id, giveaway):
            await interaction.followup.send(
                "The saved giveaway data is unavailable or invalid.",
                ephemeral=True
            )
            return

        if giveaway.get("cancelled_at") is not None:
            await interaction.followup.send(
                "Cancelled giveaways cannot be rerolled.",
                ephemeral=True
            )
            return

        completed_at = giveaway.get("completed_at")
        if (
            not isinstance(completed_at, (int, float))
            or isinstance(completed_at, bool)
            or time.time() - completed_at >= COMPLETED_GIVEAWAY_RETENTION
        ):
            await interaction.followup.send(
                "That giveaway has not finished or its 48-hour reroll period has expired.",
                ephemeral=True
            )
            return

        if float(giveaway["end_time"]) > time.time():
            await interaction.followup.send(
                "That giveaway has not finished yet.",
                ephemeral=True
            )
            return

        entries = []
        for entry in giveaway["entries"]:
            if (
                not isinstance(entry, int)
                or isinstance(entry, bool)
                or entry <= 0
            ):
                await interaction.followup.send(
                    "The giveaway contains invalid entrant data. Please contact an administrator.",
                    ephemeral=True
                )
                return
            if entry not in entries:
                entries.append(entry)

        if not entries:
            await interaction.followup.send(
                "This giveaway has no entrants to reroll.",
                ephemeral=True
            )
            return

        try:
            old_winner_id = (
                int(giveaway["winner_id"])
                if giveaway.get("winner_id") is not None
                else None
            )
        except (TypeError, ValueError):
            await interaction.followup.send(
                "The saved winner data is invalid. Please contact an administrator.",
                ephemeral=True
            )
            return

        eligible_entries = [
            entry for entry in entries if entry != old_winner_id
        ]
        if eligible_entries:
            entries = eligible_entries

        entry_weights = giveaway.get("entry_weights", {})
        try:
            weights = [
                int(entry_weights.get(str(entry), 1))
                for entry in entries
            ]
        except (TypeError, ValueError):
            await interaction.followup.send(
                "The saved entrant weights are invalid. Please contact an administrator.",
                ephemeral=True
            )
            return

        if any(weight < 1 for weight in weights):
            await interaction.followup.send(
                "The saved entrant weights are invalid. Please contact an administrator.",
                ephemeral=True
            )
            return

        new_winner_id = random.choices(
            entries,
            weights=weights,
            k=1
        )[0]

        channel = interaction.guild.get_channel(
            int(giveaway["channel_id"])
        )
        if channel is None:
            try:
                channel = await interaction.guild.fetch_channel(
                    int(giveaway["channel_id"])
                )
            except discord.NotFound:
                await interaction.followup.send(
                    "The giveaway channel no longer exists.",
                    ephemeral=True
                )
                return
            except discord.Forbidden:
                await interaction.followup.send(
                    "I do not have permission to access the giveaway channel.",
                    ephemeral=True
                )
                return
            except discord.HTTPException as error:
                await interaction.followup.send(
                    f"Could not access the giveaway channel: {error}",
                    ephemeral=True
                )
                return

        if not isinstance(channel, discord.abc.Messageable):
            await interaction.followup.send(
                "The giveaway channel cannot receive messages.",
                ephemeral=True
            )
            return

        message_id = giveaway.get("message_id")
        if message_id is None:
            await interaction.followup.send(
                "The original giveaway message ID is missing.",
                ephemeral=True
            )
            return

        try:
            original_message = await channel.fetch_message(int(message_id))
        except discord.NotFound:
            await interaction.followup.send(
                "The original giveaway message no longer exists, so its result cannot be updated.",
                ephemeral=True
            )
            return
        except discord.Forbidden:
            await interaction.followup.send(
                "I do not have permission to update the original giveaway message.",
                ephemeral=True
            )
            return
        except discord.HTTPException as error:
            await interaction.followup.send(
                f"Could not retrieve the original giveaway message: {error}",
                ephemeral=True
            )
            return

        previous_winner_id = giveaway.get("winner_id")
        giveaway["winner_id"] = new_winner_id
        if not save_json(GIVEAWAY_FILE, giveaways):
            giveaway["winner_id"] = previous_winner_id
            await interaction.followup.send(
                "The new winner could not be saved. Please try again later.",
                ephemeral=True
            )
            return

        try:
            await original_message.edit(
                embed=create_finished_embed(giveaway, new_winner_id),
                view=None
            )
        except discord.Forbidden:
            giveaway["winner_id"] = previous_winner_id
            if not save_json(GIVEAWAY_FILE, giveaways):
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the previous "
                    "winner after an edit permission failure."
                )
            await interaction.followup.send(
                "I do not have permission to update the original giveaway result.",
                ephemeral=True
            )
            return
        except discord.HTTPException as error:
            giveaway["winner_id"] = previous_winner_id
            if not save_json(GIVEAWAY_FILE, giveaways):
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the previous "
                    "winner after an edit failure."
                )
            await interaction.followup.send(
                f"Could not update the giveaway result: {error}",
                ephemeral=True
            )
            return

        try:
            announcement = await channel.send(
                f"The giveaway has been rerolled! "
                f"Congratulations <@{new_winner_id}>! "
                f"You won **{giveaway['prize']}**!"
            )
        except discord.Forbidden:
            giveaway["winner_id"] = previous_winner_id
            if not save_json(GIVEAWAY_FILE, giveaways):
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the previous "
                    "winner after an announcement permission failure."
                )
            try:
                await original_message.edit(
                    embed=create_finished_embed(
                        giveaway,
                        previous_winner_id
                    ),
                    view=None
                )
            except discord.HTTPException as error:
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the original "
                    f"result embed: {error}"
                )
            await interaction.followup.send(
                "I do not have permission to announce the new winner.",
                ephemeral=True
            )
            return
        except discord.HTTPException as error:
            giveaway["winner_id"] = previous_winner_id
            if not save_json(GIVEAWAY_FILE, giveaways):
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the previous "
                    "winner after an announcement failure."
                )
            try:
                await original_message.edit(
                    embed=create_finished_embed(
                        giveaway,
                        previous_winner_id
                    ),
                    view=None
                )
            except discord.HTTPException as restore_error:
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not restore the original "
                    f"result embed: {restore_error}"
                )
            await interaction.followup.send(
                f"Could not announce the new winner: {error}",
                ephemeral=True
            )
            return

        previous_announcement_id = giveaway.get("announcement_message_id")
        previous_announcement_warning = None
        if previous_announcement_id is not None:
            try:
                previous_announcement = await channel.fetch_message(
                    int(previous_announcement_id)
                )
                await previous_announcement.edit(
                    content=(
                        "This giveaway result was rerolled. "
                        "See the latest announcement for the replacement winner."
                    )
                )
            except discord.NotFound:
                print(
                    f"[GIVEAWAY {giveaway_id}] Previous winner announcement "
                    "no longer exists."
                )
            except discord.Forbidden:
                previous_announcement_warning = (
                    " I could not edit the previous winner announcement."
                )
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not update the previous "
                    "winner announcement."
                )
            except discord.HTTPException as error:
                previous_announcement_warning = (
                    " I could not edit the previous winner announcement."
                )
                print(
                    f"[GIVEAWAY {giveaway_id}] Could not update the previous "
                    f"winner announcement: {error}"
                )

        giveaway["announcement_message_id"] = announcement.id
        if not save_json(GIVEAWAY_FILE, giveaways):
            giveaway["announcement_message_id"] = previous_announcement_id
            await interaction.followup.send(
                f"The new winner <@{new_winner_id}> was announced, but the "
                "announcement reference could not be saved.",
                ephemeral=True
            )
            return

    await interaction.followup.send(
        f"Giveaway rerolled. The new winner is <@{new_winner_id}>."
        f"{previous_announcement_warning or ''}",
        ephemeral=True
    )


# ============================================================
# GIVEAWAY ROLE ENTRIES
# ============================================================

@client.tree.command(
    name="giveaway-role-entry",
    description="Give a server role multiple tickets in giveaways."
)
@app_commands.describe(
    role="The role that receives multiple giveaway tickets.",
    tickets="The total number of tickets members with this role receive."
)
@app_commands.default_permissions(
    administrator=True
)
async def giveaway_role_entry(
    interaction: discord.Interaction,
    role: discord.Role,
    tickets: int
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ This command can only be used in a server.",
            ephemeral=True
        )
        return

    if not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "❌ This command can only be used by a server member.",
            ephemeral=True
        )
        return

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ You need the **Administrator** permission "
            "to configure giveaway role entries.",
            ephemeral=True
        )
        return

    if tickets < 2:
        await interaction.response.send_message(
            "❌ The ticket count must be at least 2.",
            ephemeral=True
        )
        return

    settings = get_server_settings(
        interaction.guild.id
    )
    role_entry_counts = settings.setdefault(
        "giveaway_role_entries",
        {}
    )

    if not isinstance(role_entry_counts, dict):
        print(
            f"[GIVEAWAY] Invalid role-entry settings "
            f"for guild {interaction.guild.id}."
        )
        await interaction.response.send_message(
            "❌ Giveaway role-entry settings are invalid. "
            "Please contact support.",
            ephemeral=True
        )
        return

    role_id = str(role.id)
    is_new_role = role_id not in role_entry_counts
    role_limit = (
        10
        if settings.get("assistantmini_premium", False)
        else 2
    )

    if is_new_role and len(role_entry_counts) >= role_limit:
        premium_status = (
            "Premium servers can configure up to 10 roles."
            if role_limit == 2
            else "This server has reached the 10-role limit."
        )
        await interaction.response.send_message(
            f"❌ This server has reached its {role_limit}-role limit. "
            f"{premium_status}",
            ephemeral=True
        )
        return

    role_entry_counts[role_id] = tickets
    save_json(
        SETTINGS_FILE,
        server_settings
    )

    await interaction.response.send_message(
        f"✅ Members with {role.mention} will receive "
        f"**{tickets} total entries** in giveaways. "
        f"This server has {len(role_entry_counts)}/{role_limit} "
        "extra role entries. Join Premium version to add up to 10 roles.",
        ephemeral=True
    )

# ============================================================
# Giveaway Role Entry Remove Command
# ============================================================


@client.tree.command(
    name="giveaway-role-entry-remove",
    description="Remove a role's extra giveaway tickets."
)
@app_commands.describe(
    role="The role to remove from giveaway role entries."
)
@app_commands.default_permissions(
    administrator=True
)
async def giveaway_role_entry_remove(
    interaction: discord.Interaction,
    role: discord.Role
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ This command can only be used in a server.",
            ephemeral=True
        )
        return

    if not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "❌ This command can only be used by a server member.",
            ephemeral=True
        )
        return

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ You need the **Administrator** permission "
            "to configure giveaway role entries.",
            ephemeral=True
        )
        return

    settings = get_server_settings(
        interaction.guild.id
    )
    role_entry_counts = settings.get(
        "giveaway_role_entries",
        {}
    )

    if not isinstance(role_entry_counts, dict):
        print(
            f"[GIVEAWAY] Invalid role-entry settings "
            f"for guild {interaction.guild.id}."
        )
        await interaction.response.send_message(
            "❌ Giveaway role-entry settings are invalid. "
            "Please contact support.",
            ephemeral=True
        )
        return

    removed_tickets = role_entry_counts.pop(
        str(role.id),
        None
    )

    if removed_tickets is None:
        await interaction.response.send_message(
            f"❌ {role.mention} does not have a giveaway role-entry bonus.",
            ephemeral=True
        )
        return

    save_json(
        SETTINGS_FILE,
        server_settings
    )

    role_limit = (
        10
        if settings.get("assistantmini_premium", False)
        else 2
    )

    await interaction.response.send_message(
        f"✅ Removed the giveaway role-entry bonus for {role.mention}. "
        f"This server now has {len(role_entry_counts)}/{role_limit} "
        "configured roles.",
        ephemeral=True
    )

# ============================================================
# Giveaway Role Entry List Command
# ============================================================


@client.tree.command(
    name="giveaway-role-entry-list",
    description="List the roles with additional giveaway entries."
)
@app_commands.default_permissions(
    administrator=True
)
async def giveaway_role_entry_list(
    interaction: discord.Interaction
):
    async def send_embed(embed: discord.Embed):
        if interaction.guild is not None:
            add_premium_footer(
                embed,
                interaction.guild.id
            )

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True
        )

    if interaction.guild is None:
        await send_embed(discord.Embed(
            title="Giveaway role entries unavailable",
            description="This command can only be used in a server.",
            colour=discord.Colour(0xffffff)
        ))
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await send_embed(discord.Embed(
            title="Administrator permission required",
            description=(
                "You need the Administrator permission to view "
                "giveaway role entries."
            ),
            colour=discord.Colour(0xffffff)
        ))
        return

    settings = get_server_settings(interaction.guild.id)
    role_entry_counts = settings.get("giveaway_role_entries", {})
    if not isinstance(role_entry_counts, dict):
        print(
            f"[GIVEAWAY] Invalid role-entry settings "
            f"for guild {interaction.guild.id}."
        )
        await send_embed(discord.Embed(
            title="Giveaway role entries unavailable",
            description=(
                "The saved giveaway role-entry settings are invalid. "
                "Please contact support."
            ),
            colour=discord.Colour(0xffffff)
        ))
        return

    embed = discord.Embed(
        title="Giveaway Role Entries",
        colour=discord.Colour(0xffffff)
    )
    if not role_entry_counts:
        embed.description = "No roles have additional giveaway entries set."
    else:
        role_lines = []
        for role_id, tickets in role_entry_counts.items():
            try:
                role_id_int = int(role_id)
                tickets_int = int(tickets)
            except (TypeError, ValueError):
                print(
                    f"[GIVEAWAY] Invalid role-entry record "
                    f"for guild {interaction.guild.id}: "
                    f"{role_id!r}={tickets!r}."
                )
                continue

            role = interaction.guild.get_role(role_id_int)
            role_label = (
                role.mention
                if role is not None
                else f"Deleted role (ID: {role_id_int})"
            )
            role_lines.append(
                f"{role_label}: {tickets_int} total entries"
            )

        embed.description = (
            "\n".join(role_lines)
            if role_lines
            else "No valid role-entry settings were found."
        )

    await send_embed(embed)


# ============================================================
# Dashboard Command
# ============================================================

@client.tree.command(
    name="dashboard",
    description="Open the Mini Assistants Dashboard."
)
async def dashboard_command(
    interaction: discord.Interaction
):

    embed = discord.Embed(
        title="Mini Assistants Dashboard",
        description=(
            "[Open the Bots Official Dashboard]"
            "(https://constelinbox.wixsite.com/miniassistants-dashb)"
        ),
        colour=discord.Colour(0xffffff)
    )

    if interaction.guild:
        add_premium_footer(
            embed,
            interaction.guild.id
        )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


async def send_economy_embed(
    interaction: discord.Interaction,
    embed: discord.Embed
):
    if interaction.guild is not None:
        add_premium_footer(
            embed,
            interaction.guild.id
        )

    command = interaction.command

    await interaction.response.send_message(
        embed=embed,
        ephemeral=(
            command is not None
            and command.name in PRIVATE_ECONOMY_EMBED_COMMANDS
        )
    )

# ============================================================
# Module Economy
# ============================================================


@client.tree.command(
    name="economy-daily",
    description="Claim your daily currency reward."
)
async def daily_command(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)
    now = time.time()

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Daily reward unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        balance = user_data.get("coins", STARTING_BALANCE)
        last_daily = user_data.get("last_daily")
        if (
            not isinstance(balance, int)
            or isinstance(balance, bool)
            or balance < 0
            or not has_valid_level_progress(user_data)
            or (
                last_daily is not None
                and (
                    not isinstance(last_daily, (int, float))
                    or isinstance(last_daily, bool)
                    or (
                        isinstance(last_daily, float)
                        and not math.isfinite(last_daily)
                    )
                    or last_daily < 0
                    or last_daily > 253402300799
                )
            )
        ):
            embed = discord.Embed(
                title="Daily reward unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if last_daily is not None:
            remaining = DAILY_COOLDOWN - (now - last_daily)
            if remaining > 0:
                remaining_seconds = math.ceil(remaining)
                hours, remainder = divmod(remaining_seconds, 60 * 60)
                minutes, seconds = divmod(remainder, 60)
                time_parts = []
                if hours:
                    time_parts.append(
                        f"{hours} hour{'s' if hours != 1 else ''}"
                    )
                if minutes:
                    time_parts.append(
                        f"{minutes} minute{'s' if minutes != 1 else ''}"
                    )
                if seconds or not time_parts:
                    time_parts.append(
                        f"{seconds} second{'s' if seconds != 1 else ''}"
                    )

                embed = discord.Embed(
                    title="Daily reward already claimed",
                    description=(
                        f"You can claim again in {', '.join(time_parts)}."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

        updated_user_data = {
            **user_data,
            **award_level_experience(user_data),
            "coins": balance + DAILY_REWARD,
            "created_at": get_account_created_at(user_data, now),
            "last_daily": now
        }
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Daily reward unavailable",
                description=(
                    "Your reward could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    embed = discord.Embed(
        title="Daily reward claimed",
        description=(
            f"You received {CURRENCY_SYMBOL} {DAILY_REWARD:,}.\n"
            f"Your new balance is "
            f"{CURRENCY_SYMBOL} {updated_user_data['coins']:,}."
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)
# ============================================================
# Weekly Command
# ============================================================


@client.tree.command(
    name="economy-weekly",
    description="Claim your weekly currency reward."
)
async def weekly_command(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)
    now = time.time()

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Weekly reward unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        balance = user_data.get("coins", STARTING_BALANCE)
        last_weekly = user_data.get("last_weekly")
        if (
            not isinstance(balance, int)
            or isinstance(balance, bool)
            or balance < 0
            or not has_valid_level_progress(user_data)
            or (
                last_weekly is not None
                and (
                    not isinstance(last_weekly, (int, float))
                    or isinstance(last_weekly, bool)
                    or (
                        isinstance(last_weekly, float)
                        and not math.isfinite(last_weekly)
                    )
                    or last_weekly < 0
                    or last_weekly > 253402300799
                )
            )
        ):
            embed = discord.Embed(
                title="Weekly reward unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if last_weekly is not None:
            remaining = WEEKLY_COOLDOWN - (now - last_weekly)
            if remaining > 0:
                remaining_seconds = math.ceil(remaining)
                days, remainder = divmod(remaining_seconds, 24 * 60 * 60)
                hours, remainder = divmod(remainder, 60 * 60)
                minutes, seconds = divmod(remainder, 60)
                time_parts = []
                if days:
                    time_parts.append(
                        f"{days} day{'s' if days != 1 else ''}"
                    )
                if hours:
                    time_parts.append(
                        f"{hours} hour{'s' if hours != 1 else ''}"
                    )
                if minutes:
                    time_parts.append(
                        f"{minutes} minute{'s' if minutes != 1 else ''}"
                    )
                if seconds or not time_parts:
                    time_parts.append(
                        f"{seconds} second{'s' if seconds != 1 else ''}"
                    )

                embed = discord.Embed(
                    title="Weekly reward already claimed",
                    description=(
                        f"You can claim again in {', '.join(time_parts)}."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

        updated_user_data = {
            **user_data,
            **award_level_experience(user_data),
            "coins": balance + WEEKLY_REWARD,
            "created_at": get_account_created_at(user_data, now),
            "last_weekly": now
        }
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Weekly reward unavailable",
                description=(
                    "Your reward could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    embed = discord.Embed(
        title="Weekly reward claimed",
        description=(
            f"You received {CURRENCY_SYMBOL} {WEEKLY_REWARD:,}.\n"
            f"Your new balance is "
            f"{CURRENCY_SYMBOL} {updated_user_data['coins']:,}."
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)


# ============================================================
# Wallet Command
# ============================================================


@client.tree.command(
    name="economy-wallet",
    description="Check your current currency balance."
)
async def wallet_command(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)
    now = time.time()
    async with economy_lock:
        if user_id not in economy_userdata:
            user_data = create_economy_user_data(now)
            updated_economy_userdata = dict(economy_userdata)
            updated_economy_userdata[user_id] = user_data
            if not save_json(
                ECONOMY_USERDATA_FILE,
                updated_economy_userdata
            ):
                embed = discord.Embed(
                    title="Wallet unavailable",
                    description=(
                        "Your starting balance could not be saved. "
                        "Please try again later."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

            economy_userdata[user_id] = user_data

        else:
            user_data = economy_userdata[user_id]
            if isinstance(user_data, dict):
                created_at = get_account_created_at(user_data, now)
                if user_data.get("created_at") != created_at:
                    user_data = {
                        **user_data,
                        "created_at": created_at
                    }
                    updated_economy_userdata = dict(economy_userdata)
                    updated_economy_userdata[user_id] = user_data
                    if not save_json(
                        ECONOMY_USERDATA_FILE,
                        updated_economy_userdata
                    ):
                        embed = discord.Embed(
                            title="Wallet unavailable",
                            description=(
                                "Your account date could not be saved. "
                                "Please try again later."
                            ),
                            colour=discord.Colour(0xffffff)
                        )
                        await send_economy_embed(interaction, embed)
                        return

                    economy_userdata[user_id] = user_data

        balance = (
            user_data.get("coins")
            if isinstance(user_data, dict)
            else None
        )

    if (
        not isinstance(balance, int)
        or isinstance(balance, bool)
        or balance < 0
    ):
        embed = discord.Embed(
            title="Wallet unavailable",
            description=(
                "Your saved economy data is invalid. "
                "Please contact a server administrator."
            ),
            colour=discord.Colour(0xffffff)
        )
    else:
        embed = discord.Embed(
            title=f"{interaction.user.display_name}'s Wallet",
            description=f"Your balance is {CURRENCY_SYMBOL} {balance:,}.",
            colour=discord.Colour(0xffffff)
        )

    await send_economy_embed(interaction, embed)


async def transfer_economy_bank(
    interaction: discord.Interaction,
    amount: int,
    deposit: bool
):
    user_id = str(interaction.user.id)
    now = time.time()

    if not await apply_bank_interest_for_user(user_id, now):
        embed = discord.Embed(
            title="Bank transaction unavailable",
            description=(
                "Your bank interest could not be processed. "
                "Please try again later."
            ),
            colour=discord.Colour(0xffffff)
        )
        await send_economy_embed(interaction, embed)
        return

    async with economy_lock:
        user_data = economy_userdata.get(user_id)
        if user_data is None:
            user_data = create_economy_user_data(now)
        elif not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Bank transaction unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        wallet_balance = user_data.get("coins")
        bank_balance = user_data.get("coins_banks", 0)
        if (
            not isinstance(wallet_balance, int)
            or isinstance(wallet_balance, bool)
            or wallet_balance < 0
            or not isinstance(bank_balance, int)
            or isinstance(bank_balance, bool)
            or bank_balance < 0
        ):
            embed = discord.Embed(
                title="Bank transaction unavailable",
                description=(
                    "Your saved wallet or bank balance is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if deposit and amount > wallet_balance:
            embed = discord.Embed(
                title="Deposit unavailable",
                description="You do not have enough coins in your wallet.",
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if not deposit and amount > bank_balance:
            embed = discord.Embed(
                title="Withdrawal unavailable",
                description="You do not have enough coins in your bank.",
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        updated_wallet_balance = (
            wallet_balance - amount
            if deposit
            else wallet_balance + amount
        )
        updated_bank_balance = (
            bank_balance + amount
            if deposit
            else bank_balance - amount
        )
        updated_user_data = {
            **user_data,
            "coins": updated_wallet_balance,
            "coins_banks": updated_bank_balance,
            "created_at": get_account_created_at(user_data, now),
        }
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data
        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Bank transaction unavailable",
                description=(
                    "Your transaction could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    action = "deposited" if deposit else "withdrew"
    embed = discord.Embed(
        title="Bank deposit complete" if deposit else "Bank withdrawal complete",
        description=(
            f"You {action} {CURRENCY_SYMBOL} {amount:,}.\n"
            f"Wallet balance: {CURRENCY_SYMBOL} {updated_wallet_balance:,}\n"
            f"Bank balance: {CURRENCY_SYMBOL} {updated_bank_balance:,}"
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)


@client.tree.command(
    name="economy-bank-deposit",
    description="Deposit coins from your wallet into your bank."
)
@app_commands.describe(coins="The number of coins to deposit.")
async def economy_bank_deposit_command(
    interaction: discord.Interaction,
    coins: app_commands.Range[int, 1, 9007199254740991]
):
    await transfer_economy_bank(interaction, coins, deposit=True)


@client.tree.command(
    name="economy-bank-withdraw",
    description="Withdraw coins from your bank into your wallet."
)
@app_commands.describe(coins="The number of coins to withdraw.")
async def economy_bank_withdraw_command(
    interaction: discord.Interaction,
    coins: app_commands.Range[int, 1, 9007199254740991]
):
    await transfer_economy_bank(interaction, coins, deposit=False)


@client.tree.command(
    name="economy-bank",
    description="Check how many coins you have stored in your bank."
)
async def economy_bank_command(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)
    now = time.time()

    if not await apply_bank_interest_for_user(user_id, now):
        embed = discord.Embed(
            title="Bank unavailable",
            description=(
                "Your bank interest could not be processed. "
                "Please try again later."
            ),
            colour=discord.Colour(0xffffff)
        )
        await send_economy_embed(interaction, embed)
        return

    async with economy_lock:
        user_data = economy_userdata.get(user_id)
        if user_data is None:
            user_data = create_economy_user_data(now)
            updated_economy_userdata = dict(economy_userdata)
            updated_economy_userdata[user_id] = user_data
            if not save_json(
                ECONOMY_USERDATA_FILE,
                updated_economy_userdata
            ):
                embed = discord.Embed(
                    title="Bank unavailable",
                    description=(
                        "Your starting balance could not be saved. "
                        "Please try again later."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return
            economy_userdata[user_id] = user_data

        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Bank unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        bank_balance = user_data.get("coins_banks", 0)
        if (
            not isinstance(bank_balance, int)
            or isinstance(bank_balance, bool)
            or bank_balance < 0
        ):
            embed = discord.Embed(
                title="Bank unavailable",
                description=(
                    "Your saved bank balance is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

    embed = discord.Embed(
        title=f"{interaction.user.display_name}'s Bank",
        description=(
            f"Bank balance: {CURRENCY_SYMBOL} {bank_balance:,}.\n"
            f"Daily interest rate: {BANK_DAILY_INTEREST_RATE:.0%}.\n"
            f"Potential interest at the next 1 AM: "
            f"{CURRENCY_SYMBOL} "
            f"{int(bank_balance * BANK_DAILY_INTEREST_RATE):,}."
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)


# ============================================================
# Coin Flip Command
# ============================================================


@client.tree.command(
    name="economy-coin-flip",
    description="Bet coins on a random coin flip."
)
@app_commands.describe(
    amount="The number of coins to bet.",
    side="Choose heads or tails."
)
@app_commands.choices(
    side=[
        app_commands.Choice(name="Heads", value="heads"),
        app_commands.Choice(name="Tails", value="tails")
    ]
)
async def coin_flip_command(
    interaction: discord.Interaction,
    amount: app_commands.Range[int, 1],
    side: app_commands.Choice[str]
):
    user_id = str(interaction.user.id)
    now = time.time()

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Coin flip unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        balance = user_data.get("coins", STARTING_BALANCE)
        if (
            not isinstance(balance, int)
            or isinstance(balance, bool)
            or balance < 0
        ):
            embed = discord.Embed(
                title="Coin flip unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if amount > balance:
            embed = discord.Embed(
                title="Coin flip unavailable",
                description=(
                    f"You only have {CURRENCY_SYMBOL} {balance:,}, so you cannot "
                    f"bet {CURRENCY_SYMBOL} {amount:,}."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        result = random.choice(("heads", "tails"))
        won = side.value == result
        new_balance = (
            balance + amount
            if won
            else balance - amount
        )
        updated_user_data = {
            **user_data,
            "coins": new_balance,
            "created_at": get_account_created_at(user_data, now)
        }
        if user_id not in economy_userdata:
            updated_user_data.setdefault("last_daily", None)
            updated_user_data.setdefault("level", 0)
            updated_user_data.setdefault("level_exp", 0)

        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Coin flip unavailable",
                description=(
                    "Your bet could not be saved. Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    outcome = "won" if won else "lost"
    embed = discord.Embed(
        title=f"The coin landed on {result.title()}",
        description=(
            f"You chose {side.name} and {outcome}.\n"
            f"**Bet:** {CURRENCY_SYMBOL} {amount:,}\n"
            f"{'**Payout**' if won else '**Lost**'}: {CURRENCY_SYMBOL} {amount * 2 if won else amount:,}\n"
            f"Your new balance is {CURRENCY_SYMBOL} {new_balance:,}."
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)


# ============================================================
# Economy Pay Command
# ============================================================


@client.tree.command(
    name="economy-pay",
    description="Transfer coins to another server member."
)
@app_commands.describe(
    user="The member to receive the coins.",
    amount="The number of coins to transfer."
)
async def economy_pay_command(
    interaction: discord.Interaction,
    user: discord.Member,
    amount: app_commands.Range[int, 1]
):
    if interaction.guild is None:
        embed = discord.Embed(
            title="Transfer unavailable",
            description="This command can only be used in a server.",
            colour=discord.Colour(0xffffff)
        )
        await send_economy_embed(interaction, embed)
        return

    if user.id == interaction.user.id:
        embed = discord.Embed(
            title="Transfer unavailable",
            description="You cannot transfer coins to yourself.",
            colour=discord.Colour(0xffffff)
        )
        await send_economy_embed(interaction, embed)
        return

    sender_id = str(interaction.user.id)
    recipient_id = str(user.id)

    async with economy_lock:
        sender_data = economy_userdata.get(sender_id, {})
        recipient_data = economy_userdata.get(recipient_id, {})
        if (
            not isinstance(sender_data, dict)
            or not isinstance(recipient_data, dict)
        ):
            embed = discord.Embed(
                title="Transfer unavailable",
                description=(
                    "Saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        sender_balance = sender_data.get("coins", STARTING_BALANCE)
        recipient_balance = recipient_data.get("coins", STARTING_BALANCE)
        if (
            not isinstance(sender_balance, int)
            or isinstance(sender_balance, bool)
            or sender_balance < 0
            or not isinstance(recipient_balance, int)
            or isinstance(recipient_balance, bool)
            or recipient_balance < 0
        ):
            embed = discord.Embed(
                title="Transfer unavailable",
                description=(
                    "Saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if amount > sender_balance:
            embed = discord.Embed(
                title="Transfer unavailable",
                description=(
                    f"You have {CURRENCY_SYMBOL}{sender_balance:,} and cannot "
                    f"transfer {CURRENCY_SYMBOL}{amount:,} coins."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        now = time.time()
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[sender_id] = {
            **sender_data,
            "coins": sender_balance - amount,
            "created_at": get_account_created_at(sender_data, now),
        }
        updated_economy_userdata[recipient_id] = {
            **recipient_data,
            "coins": recipient_balance + amount,
            "created_at": get_account_created_at(recipient_data, now),
        }

        if sender_id not in economy_userdata:
            updated_economy_userdata[sender_id].setdefault(
                "last_daily",
                None
            )
            updated_economy_userdata[sender_id].setdefault("level", 0)
            updated_economy_userdata[sender_id].setdefault("level_exp", 0)
        if recipient_id not in economy_userdata:
            updated_economy_userdata[recipient_id].setdefault(
                "last_daily",
                None
            )
            updated_economy_userdata[recipient_id].setdefault("level", 0)
            updated_economy_userdata[recipient_id].setdefault("level_exp", 0)

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Transfer unavailable",
                description=(
                    "Your transfer could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata.update(updated_economy_userdata)

    embed = discord.Embed(
        title="Coin transfer complete",
        description=(
            f"{interaction.user.display_name} transferred {CURRENCY_SYMBOL}{amount:,}"
            f"to {user.display_name}.\n"
            f"Your new balance is "
            f"{CURRENCY_SYMBOL}{sender_balance - amount:,}."
        ),
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)

# ============================================================
# Economy Job Apply Command
# ============================================================


@client.tree.command(
    name="economy-job-apply",
    description="Apply for an economy job."
)
@app_commands.choices(
    job=[
        app_commands.Choice(
            name=(
                f"{job_title} (${JOB_WAGES[job_title]:,} /Day) "
                + (
                    f"({JOB_SHIFTS[job_title]} "
                    f"shift{'s' if JOB_SHIFTS[job_title] != 1 else ''} "
                    "Req. /Day)"
                )
                + (
                    f" [Lv{JOB_LEVEL_REQUIREMENTS[job_title]}+ Req.]"
                    if job_title in JOB_LEVEL_REQUIREMENTS
                    else ""
                )
            ),
            value=job_title
        )
        for job_title in JOB_TITLES
    ]
)
async def economy_job_apply_command(
    interaction: discord.Interaction,
    job: app_commands.Choice[str]
):
    user_id = str(interaction.user.id)
    now = time.time()

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Job application unavailable",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if user_data.get("job"):
            embed = discord.Embed(
                title="Already employed",
                description=(
                    f"You already work as a **{user_data['job']}**. "
                    "Use `/economy job quit` before applying for another job."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        level = user_data.get("level", 0)
        if (
            not isinstance(level, int)
            or isinstance(level, bool)
            or level < 0
        ):
            embed = discord.Embed(
                title="Job application unavailable",
                description=(
                    "Your saved level data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        required_level = JOB_LEVEL_REQUIREMENTS.get(job.value, 0)
        if level < required_level:
            embed = discord.Embed(
                title="Level requirement not met",
                description=(
                    f"You must be level {required_level} or higher to apply "
                    f"for **{job.value}**. Your current level is {level}."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        work_day = get_job_work_day(now)
        if user_data.get("job_work_date") == work_day:
            shifts_worked = user_data.get("job_shifts_worked", 0)
            if (
                not isinstance(shifts_worked, int)
                or isinstance(shifts_worked, bool)
                or shifts_worked < 0
            ):
                embed = discord.Embed(
                    title="Job application unavailable",
                    description=(
                        "Your saved shift progress is invalid. "
                        "Please contact a server administrator."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

            if (
                shifts_worked > 0
                and user_data.get("job_work_job") != job.value
            ):
                embed = discord.Embed(
                    title="Job application unavailable",
                    description=(
                        "You have already worked another job during today's "
                        "shift period. You can apply for a different job after "
                        "the 1am reset."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

        updated_user_data = {
            **user_data,
            "level": user_data.get("level", 0),
            "level_exp": user_data.get("level_exp", 0),
            "coins": user_data.get("coins", STARTING_BALANCE),
            "created_at": get_account_created_at(user_data, now),
            "job": job.value,
            "job_last_reviewed_work_day": (
                date.fromisoformat(work_day) - timedelta(days=1)
            ).isoformat(),
            "job_missed_shift_warnings": 0,
        }
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Job application unavailable",
                description=(
                    "Your application could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    embed = discord.Embed(
        title="Job application successful",
        description=f"You are now employed as a **{job.value}**.",
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)
# ============================================================
# Economy Job Work Command
# ============================================================
# ============================================================
# Economy Work Shift Command
# ============================================================


async def economy_job_work_impl(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)
    now = time.time()
    work_day = get_job_work_day(now)

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Unable to work",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        job_title = user_data.get("job")
        if job_title not in JOB_TITLES:
            embed = discord.Embed(
                title="No current job",
                description=(
                    "Apply for an economy job before working a shift."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        balance = user_data.get("coins", STARTING_BALANCE)
        if (
            not isinstance(balance, int)
            or isinstance(balance, bool)
            or balance < 0
            or not has_valid_level_progress(user_data)
        ):
            embed = discord.Embed(
                title="Unable to work",
                description=(
                    "Your saved coin balance is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if user_data.get("job_work_date") == work_day:
            shifts_worked = user_data.get("job_shifts_worked", 0)
            work_job = user_data.get("job_work_job")
            if (
                not isinstance(shifts_worked, int)
                or isinstance(shifts_worked, bool)
                or shifts_worked < 0
                or shifts_worked > JOB_SHIFTS[job_title]
                or (
                    shifts_worked > 0
                    and work_job != job_title
                )
            ):
                embed = discord.Embed(
                    title="Unable to work",
                    description=(
                        "Your saved shift progress is invalid. "
                        "Please contact a server administrator."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return
        else:
            shifts_worked = 0

        required_shifts = JOB_SHIFTS[job_title]
        through_date = date.fromisoformat(work_day) - timedelta(days=1)
        reviewed_work_day = user_data.get("job_last_reviewed_work_day")
        if reviewed_work_day is None:
            reviewed_date = through_date
        else:
            try:
                reviewed_date = date.fromisoformat(reviewed_work_day)
            except (TypeError, ValueError):
                embed = discord.Embed(
                    title="Unable to work",
                    description=(
                        "Your saved job attendance data is invalid. "
                        "Please contact a server administrator."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

        missed_warnings = user_data.get("job_missed_shift_warnings", 0)
        if (
            not isinstance(missed_warnings, int)
            or isinstance(missed_warnings, bool)
            or missed_warnings < 0
        ):
            embed = discord.Embed(
                title="Unable to work",
                description=(
                    "Your saved job attendance data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if reviewed_date > through_date:
            embed = discord.Embed(
                title="Unable to work",
                description=(
                    "Your saved job attendance data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        missed_days = get_missed_job_workday_count(
            user_data,
            job_title,
            reviewed_date,
            through_date
        )
        updated_missed_warnings = missed_warnings + missed_days
        warning_notice = ""

        if updated_missed_warnings >= 3:
            fired_user_data = {
                **user_data,
                "job_last_reviewed_work_day": through_date.isoformat(),
                "job_missed_shift_warnings": updated_missed_warnings,
            }
            del fired_user_data["job"]
            updated_economy_userdata = dict(economy_userdata)
            updated_economy_userdata[user_id] = fired_user_data

            if not save_json(
                ECONOMY_USERDATA_FILE,
                updated_economy_userdata
            ):
                embed = discord.Embed(
                    title="Unable to update job status",
                    description=(
                        "Your job attendance could not be saved. "
                        "Please try again later."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

            economy_userdata[user_id] = fired_user_data
            embed = discord.Embed(
                title="Fired from your job",
                description=(
                    f"You have been fired from your **{job_title}** job "
                    "for missing the required shifts on three days. "
                    "You can apply for another job with "
                    "`/economy-job-apply`."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if missed_days:
            warning_numbers = ", ".join(
                str(number)
                for number in range(
                    missed_warnings + 1,
                    updated_missed_warnings + 1
                )
            )
            remaining_warnings = 3 - updated_missed_warnings
            warning_notice = (
                f"Warning{'s' if missed_days != 1 else ''} "
                f"{warning_numbers} of 3: You missed the required shifts "
                f"on {missed_days} workday"
                f"{'s' if missed_days != 1 else ''}. Missing shifts on "
                f"{remaining_warnings} more day"
                f"{'s' if remaining_warnings != 1 else ''} will result "
                "in being fired."
            )

        if (
            missed_days
            or reviewed_date != through_date
            or "job_missed_shift_warnings" not in user_data
        ):
            reviewed_user_data = {
                **user_data,
                "job_last_reviewed_work_day": through_date.isoformat(),
                "job_missed_shift_warnings": updated_missed_warnings,
            }
            updated_economy_userdata = dict(economy_userdata)
            updated_economy_userdata[user_id] = reviewed_user_data

            if not save_json(
                ECONOMY_USERDATA_FILE,
                updated_economy_userdata
            ):
                embed = discord.Embed(
                    title="Unable to update job attendance",
                    description=(
                        "Your job attendance could not be saved. "
                        "Please try again later."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

            economy_userdata[user_id] = reviewed_user_data
            user_data = reviewed_user_data

        if shifts_worked >= required_shifts:
            description = (
                f"You have completed all {required_shifts} shifts for "
                f"your **{job_title}** job. You can work again after 1am."
            )
            if warning_notice:
                description = f"{warning_notice}\n\n{description}"
            embed = discord.Embed(
                title="Daily shifts complete",
                description=description,
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if required_shifts > 1 and shifts_worked > 0:
            last_shift_at = user_data.get("job_last_shift_at")
            if last_shift_at is not None and (
                not isinstance(last_shift_at, (int, float))
                or isinstance(last_shift_at, bool)
                or last_shift_at < 0
                or last_shift_at > 253402300799
                or not math.isfinite(last_shift_at)
            ):
                embed = discord.Embed(
                    title="Unable to work",
                    description=(
                        "Your saved shift timing is invalid. "
                        "Please contact a server administrator."
                    ),
                    colour=discord.Colour(0xffffff)
                )
                await send_economy_embed(interaction, embed)
                return

            if last_shift_at is not None:
                remaining = 60 * 60 - (now - last_shift_at)
                if remaining > 0:
                    remaining_seconds = math.ceil(remaining)
                    hours, remainder = divmod(remaining_seconds, 60 * 60)
                    minutes, seconds = divmod(remainder, 60)
                    wait_parts = []
                    if hours:
                        wait_parts.append(
                            f"{hours} hour{'s' if hours != 1 else ''}"
                        )
                    if minutes:
                        wait_parts.append(
                            f"{minutes} minute{'s' if minutes != 1 else ''}"
                        )
                    if seconds:
                        wait_parts.append(
                            f"{seconds} second{'s' if seconds != 1 else ''}"
                        )
                    description = (
                        "You can work your next shift in "
                        f"{' '.join(wait_parts)}."
                    )
                    if warning_notice:
                        description = f"{warning_notice}\n\n{description}"
                    embed = discord.Embed(
                        title="Next shift not ready",
                        description=description,
                        colour=discord.Colour(0xffffff)
                    )
                    await send_economy_embed(interaction, embed)
                    return

        shifts_worked += 1
        updated_balance = balance
        completed_day = shifts_worked == required_shifts
        if completed_day:
            updated_balance += JOB_WAGES[job_title]

        updated_user_data = {
            **user_data,
            **award_level_experience(user_data),
            "coins": updated_balance,
            "created_at": get_account_created_at(user_data, now),
            "job_work_date": work_day,
            "job_shifts_worked": shifts_worked,
            "job_work_job": job_title,
            "job_last_shift_at": now,
        }
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Unable to work",
                description=(
                    "Your shift could not be saved. Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    if completed_day:
        description = (
            f"You completed shift {shifts_worked} of {required_shifts} for "
            f"your **{job_title}** job and earned {JOB_WAGES[job_title]} "
            f"coins for the day. Your new balance is {updated_balance} coins. "
            "You can work again after 1am."
        )
    else:
        description = (
            f"You completed shift {shifts_worked} of {required_shifts} for "
            f"your **{job_title}** job. Your daily wage of "
            f"{JOB_WAGES[job_title]} coins is paid after your final shift."
        )
    if warning_notice:
        description = f"{warning_notice}\n\n{description}"

    embed = discord.Embed(
        title="Shift completed",
        description=description,
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)


@client.tree.command(
    name="economy-work-shift",
    description="Work a shift at your current economy job."
)
async def economy_work_shift_command(
    interaction: discord.Interaction
):
    await economy_job_work_impl(interaction)


# ============================================================
# Economy Job Quit Command
# ============================================================


@client.tree.command(
    name="economy-job-quit",
    description="Quit your current economy job."
)
async def economy_job_quit_command(
    interaction: discord.Interaction
):
    user_id = str(interaction.user.id)

    async with economy_lock:
        user_data = economy_userdata.get(user_id, {})
        if not isinstance(user_data, dict):
            embed = discord.Embed(
                title="Unable to quit job",
                description=(
                    "Your saved economy data is invalid. "
                    "Please contact a server administrator."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        if not user_data.get("job"):
            embed = discord.Embed(
                title="No current job",
                description="You do not currently have an economy job.",
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        updated_user_data = dict(user_data)
        del updated_user_data["job"]
        updated_economy_userdata = dict(economy_userdata)
        updated_economy_userdata[user_id] = updated_user_data

        if not save_json(
            ECONOMY_USERDATA_FILE,
            updated_economy_userdata
        ):
            embed = discord.Embed(
                title="Unable to quit job",
                description=(
                    "Your job status could not be saved. "
                    "Please try again later."
                ),
                colour=discord.Colour(0xffffff)
            )
            await send_economy_embed(interaction, embed)
            return

        economy_userdata[user_id] = updated_user_data

    embed = discord.Embed(
        title="Job quit",
        description="You have quit your economy job.",
        colour=discord.Colour(0xffffff)
    )
    await send_economy_embed(interaction, embed)

# ============================================================
# Guild Level Commands
# ============================================================


async def update_admin_guild_level(
    interaction: discord.Interaction,
    user: discord.Member,
    action: str,
    amount: int
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.",
            ephemeral=True
        )
        return

    guild_id = str(interaction.guild.id)
    user_id = str(user.id)

    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        members = guild_data.get("members", {})
        excluded_channels = guild_data.get("excluded_channels", [])
        if (
            not isinstance(members, dict)
            or not isinstance(excluded_channels, list)
            or any(not isinstance(channel_id, str) for channel_id in excluded_channels)
        ):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        level_rewards = get_guild_level_rewards(guild_data)
        if level_rewards is None:
            print(
                f"[LEVELING] Invalid level reward settings for guild "
                f"{guild_id}; level role assignment was skipped."
            )

        user_data = members.get(user_id, {})
        if not isinstance(user_data, dict):
            await interaction.response.send_message(
                "Saved user level data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        level = user_data.get("level", 0)
        experience = user_data.get("xp", 0)
        last_xp_at = user_data.get("last_xp_at")
        if (
            not isinstance(level, int)
            or isinstance(level, bool)
            or level < 0
            or not isinstance(experience, int)
            or isinstance(experience, bool)
            or not 0 <= experience < get_guild_level_xp_required(level)
            or (
                last_xp_at is not None
                and (
                    not isinstance(last_xp_at, (int, float))
                    or isinstance(last_xp_at, bool)
                    or not math.isfinite(last_xp_at)
                    or not 0 <= last_xp_at <= 253402300799
                )
            )
        ):
            await interaction.response.send_message(
                "Saved user level data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        if action == "set":
            updated_level = amount
            updated_experience = 0
        else:
            total_experience = (
                get_guild_level_total_experience(level) + experience
            )
            if action == "add":
                total_experience += amount
            else:
                total_experience = max(0, total_experience - amount)
            updated_level, updated_experience = (
                get_guild_level_progress_from_total_experience(
                    total_experience
                )
            )

        updated_user_data = {
            **user_data,
            "level": updated_level,
            "xp": updated_experience,
            "last_xp_at": last_xp_at,
        }
        updated_guild_data = {
            **guild_data,
            "excluded_channels": excluded_channels,
            "members": {
                **members,
                user_id: updated_user_data,
            },
        }
        updated_guild_leveling_userdata = {
            **guild_leveling_userdata,
            guild_id: updated_guild_data,
        }
        if not save_json(
            GUILD_LEVELING_USERDATA_FILE,
            updated_guild_leveling_userdata
        ):
            await interaction.response.send_message(
                "The user's level data could not be saved. Please try again later.",
                ephemeral=True
            )
            return

        guild_leveling_userdata[guild_id] = updated_guild_data

    embed = discord.Embed(
        description=(
            f"{user.mention} is now level {updated_level} with "
            f"{updated_experience} XP."
        ),
        colour=discord.Colour(0xffffff)
    )
    embed.set_author(
        name=f"{user.display_name}'s Level",
        icon_url=user.display_avatar.url
    )
    add_premium_footer(embed, interaction.guild.id)
    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )
    if updated_level > level and level_rewards:
        _, roles_assigned = await assign_guild_level_rewards(
            user,
            level_rewards,
            updated_level,
            f"Level rewards for reaching level {updated_level}."
        )
        if not roles_assigned:
            await interaction.followup.send(
                "The level was updated, but I couldn't assign all eligible "
                "level reward roles. Check the bot's role hierarchy and "
                "server leveling data.",
                ephemeral=True
            )


@client.tree.command(
    name="level",
    description="Show your level and experience in this server."
)
@app_commands.guild_only()
async def guild_level_command(interaction: discord.Interaction):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    guild_id = str(interaction.guild.id)
    user_id = str(interaction.user.id)

    async with guild_leveling_lock:
        guild_data, members, user_data = get_guild_leveling_progress(
            guild_id,
            user_id
        )
        level = user_data.get("level", 0)
        experience = user_data.get("xp", 0)
        last_xp_at = user_data.get("last_xp_at")
        if (
            not isinstance(level, int)
            or isinstance(level, bool)
            or level < 0
            or not isinstance(experience, int)
            or isinstance(experience, bool)
            or not 0 <= experience < get_guild_level_xp_required(level)
            or (
                last_xp_at is not None
                and (
                    not isinstance(last_xp_at, (int, float))
                    or isinstance(last_xp_at, bool)
                    or not math.isfinite(last_xp_at)
                    or not 0 <= last_xp_at <= 253402300799
                )
            )
        ):
            await interaction.response.send_message(
                "Your saved level data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        if user_id not in members:
            updated_guild_data = {
                **guild_data,
                "excluded_channels": guild_data.get("excluded_channels", []),
                "members": {
                    **members,
                    user_id: {
                        "level": 0,
                        "xp": 0,
                        "last_xp_at": None,
                    },
                },
            }
            updated_guild_leveling_userdata = {
                **guild_leveling_userdata,
                guild_id: updated_guild_data,
            }
            if not save_json(
                GUILD_LEVELING_USERDATA_FILE,
                updated_guild_leveling_userdata
            ):
                await interaction.response.send_message(
                    "Your level data could not be saved. Please try again later.",
                    ephemeral=True
                )
                return
            guild_leveling_userdata[guild_id] = updated_guild_data

    required_experience = get_guild_level_xp_required(level)
    remaining_experience = required_experience - experience
    embed = discord.Embed(
        description=(
            f"**Level:** {level}\n"
            f"`Experience: {experience}/{required_experience}`\n"
            f"{remaining_experience} experience needed to reach level "
            f"{level + 1}."
        ),
        colour=discord.Colour(0xffffff)
    )
    embed.set_author(
        name=f"{interaction.user.display_name}'s Level",
        icon_url=interaction.user.display_avatar.url
    )
    add_premium_footer(embed, interaction.guild.id)
    await interaction.response.send_message(embed=embed)


@client.tree.command(
    name="level-leaderboard",
    description="Show this server's top 10 members by level."
)
@app_commands.guild_only()
async def guild_level_leaderboard_command(
    interaction: discord.Interaction
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    guild_id = str(guild.id)
    async with guild_leveling_lock:
        _, saved_members, _ = get_guild_leveling_progress(
            guild_id,
            str(interaction.user.id)
        )
        ranked_users = []
        for user_id, user_data in saved_members.items():
            if not user_id.isdecimal() or not isinstance(user_data, dict):
                print(
                    f"[LEVELING] Skipping invalid leaderboard entry "
                    f"{user_id!r} in guild {guild_id}."
                )
                continue

            level = user_data.get("level", 0)
            experience = user_data.get("xp", 0)
            if (
                not isinstance(level, int)
                or isinstance(level, bool)
                or level < 0
                or not isinstance(experience, int)
                or isinstance(experience, bool)
                or not 0 <= experience < get_guild_level_xp_required(level)
            ):
                print(
                    f"[LEVELING] Skipping invalid level progress for user "
                    f"{user_id} in guild {guild_id}."
                )
                continue

            ranked_users.append((int(user_id), level, experience))

    ranked_users.sort(key=lambda entry: (-entry[1], -entry[2], entry[0]))

    leaderboard_lines = []
    for user_id, level, experience in ranked_users:
        member = guild.get_member(user_id)
        if member is None:
            try:
                member = await guild.fetch_member(user_id)
            except discord.NotFound:
                continue
            except discord.Forbidden as error:
                print(
                    f"[LEVELING] Could not verify leaderboard member "
                    f"{user_id} in guild {guild_id}: {error}"
                )
                await interaction.response.send_message(
                    "The leaderboard could not be verified right now. "
                    "Please try again later.",
                    ephemeral=True
                )
                return
            except discord.HTTPException as error:
                print(
                    f"[LEVELING] Could not verify leaderboard member "
                    f"{user_id} in guild {guild_id}: {error}"
                )
                await interaction.response.send_message(
                    "The leaderboard could not be verified right now. "
                    "Please try again later.",
                    ephemeral=True
                )
                return

        display_name = discord.utils.escape_markdown(member.display_name)
        leaderboard_lines.append(
            f"#{len(leaderboard_lines) + 1} {display_name} | "
            f"Level {level} ({experience} XP)"
        )
        if len(leaderboard_lines) == 10:
            break

    embed = discord.Embed(
        title="Level Leaderboard",
        description=(
            "\n".join(leaderboard_lines)
            if leaderboard_lines
            else "No server members are available to rank yet."
        ),
        colour=discord.Colour(0xffffff)
    )
    add_premium_footer(embed, guild.id)
    await interaction.response.send_message(
        embed=embed,
        ephemeral=False
    )
# ============================================================
# Module Levelling
# ============================================================


@client.tree.command(
    name="level-set",
    description="Set a member's level and reset their current-level XP."
)
@app_commands.describe(
    user="The server member whose level to update.",
    level="The level to set."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_set_command(
    interaction: discord.Interaction,
    user: discord.Member,
    level: app_commands.Range[int, 0, 9007199254740991]
):
    await update_admin_guild_level(interaction, user, "set", level)


@client.tree.command(
    name="level-xp-add",
    description="Add level XP to a server member."
)
@app_commands.describe(
    user="The server member whose XP to increase.",
    amount="The amount of XP to add."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_xp_add_command(
    interaction: discord.Interaction,
    user: discord.Member,
    amount: app_commands.Range[int, 1, 9007199254740991]
):
    await update_admin_guild_level(interaction, user, "add", amount)


@client.tree.command(
    name="level-xp-remove",
    description="Remove level XP from a server member."
)
@app_commands.describe(
    user="The server member whose XP to decrease.",
    amount="The amount of XP to remove."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_xp_remove_command(
    interaction: discord.Interaction,
    user: discord.Member,
    amount: app_commands.Range[int, 1, 9007199254740991]
):
    await update_admin_guild_level(interaction, user, "remove", amount)


@client.tree.command(
    name="level-role-add",
    description="Reward a role when members reach a level."
)
@app_commands.describe(
    role="The role to grant at the selected level.",
    level="The level members must reach to earn this role."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_role_add_command(
    interaction: discord.Interaction,
    role: discord.Role,
    level: app_commands.Range[int, 1, 9007199254740991]
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to manage level rewards.",
            ephemeral=True
        )
        return

    if not role.is_assignable():
        await interaction.response.send_message(
            "I can't assign that role. Make sure I have Manage Roles "
            "permission and the role is below my highest role.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    guild_id = str(guild.id)
    error_message = None
    rewards = None
    saved_members = {}
    limit = MAX_LEVEL_ROLE_REWARDS
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            error_message = (
                "Saved server leveling data is invalid. Please contact a "
                "server administrator."
            )
        else:
            rewards = get_guild_level_rewards(guild_data)
            members = guild_data.get("members", {})
            settings = get_server_settings(guild.id)
            if not isinstance(settings, dict):
                error_message = (
                    "Saved server settings are invalid. Please contact a "
                    "server administrator."
                )
            else:
                limit = (
                    PREMIUM_MAX_LEVEL_ROLE_REWARDS
                    if settings.get("assistantmini_premium") is True
                    else MAX_LEVEL_ROLE_REWARDS
                )

            if error_message is None and (
                rewards is None or not isinstance(members, dict)
            ):
                error_message = (
                    "Saved server leveling settings are invalid. Please "
                    "contact a server administrator."
                )
            elif error_message is None and rewards is not None and any(
                reward["role_id"] == str(role.id)
                for reward in rewards
            ):
                error_message = (
                    f"{role.mention} already has a level reward. Remove it "
                    "before adding a different level."
                )
            elif (
                error_message is None
                and rewards is not None
                and len(rewards) >= limit
            ):
                error_message = (
                    f"This server has reached its limit of {limit} level "
                    "rewards. Remove one before adding another."
                )
            elif error_message is None and rewards is not None:
                updated_rewards = [
                    *rewards,
                    {
                        "role_id": str(role.id),
                        "level": level,
                    },
                ]
                updated_guild_data = {
                    **guild_data,
                    "level_roles": updated_rewards,
                }
                updated_guild_leveling_userdata = {
                    **guild_leveling_userdata,
                    guild_id: updated_guild_data,
                }
                if not save_json(
                    GUILD_LEVELING_USERDATA_FILE,
                    updated_guild_leveling_userdata
                ):
                    error_message = (
                        "The level reward could not be saved. Please try "
                        "again later."
                    )
                else:
                    guild_leveling_userdata[guild_id] = updated_guild_data
                    saved_members = dict(members)
                    rewards = updated_rewards

    if error_message is not None:
        await interaction.followup.send(error_message, ephemeral=True)
        return
    if rewards is None:
        await interaction.followup.send(
            "Saved level reward settings are invalid. Please contact a "
            "server administrator.",
            ephemeral=True
        )
        return

    current_members = list(guild.members)
    member_scan_complete = True
    if not guild.chunked:
        try:
            current_members = [
                member
                async for member in guild.fetch_members(limit=None)
            ]
        except discord.HTTPException as error:
            print(
                f"[LEVELING] Could not fetch all members in guild "
                f"{guild.id} while applying a new reward: {error}"
            )
            member_scan_complete = False

    assigned_count = 0
    assignment_failed_count = 0
    for member in current_members:
        user_data = saved_members.get(str(member.id), {})
        if not isinstance(user_data, dict):
            print(
                f"[LEVELING] Invalid saved level data for member "
                f"{member.id} in guild {guild.id}; reward was not assigned."
            )
            continue

        member_level = user_data.get("level", 0)
        if (
            not isinstance(member_level, int)
            or isinstance(member_level, bool)
            or member_level < 0
        ):
            print(
                f"[LEVELING] Invalid saved level for member {member.id} "
                f"in guild {guild.id}; reward was not assigned."
            )
            continue
        if member_level < level:
            continue

        assigned, success = await assign_guild_level_rewards(
            member,
            rewards,
            member_level,
            f"Level {level} reward configured."
        )
        assigned_count += assigned
        if not success:
            assignment_failed_count += 1

    response = (
        f"Added {role.mention} as a level {level} reward and assigned "
        f"{assigned_count} eligible reward role(s) to current members."
    )
    if not member_scan_complete:
        response += (
            "\nI couldn't check every current member. The rule is saved, "
            "but some qualifying members may need the role assigned manually."
        )
    if assignment_failed_count:
        response += (
            f"\nI couldn't assign all configured rewards for "
            f"{assignment_failed_count} member(s). Check the bot's role "
            "hierarchy and server leveling data."
        )
    await interaction.followup.send(
        response,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


@client.tree.command(
    name="level-role-list",
    description="List this server's level role rewards."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_role_list_command(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to manage level rewards.",
            ephemeral=True
        )
        return

    guild_id = str(guild.id)
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a "
                "server administrator.",
                ephemeral=True
            )
            return

        rewards = get_guild_level_rewards(guild_data)
        if rewards is None:
            print(
                f"[LEVELING] Invalid level reward settings for guild "
                f"{guild.id}."
            )
            await interaction.response.send_message(
                "Saved level reward settings are invalid. Please contact a "
                "server administrator.",
                ephemeral=True
            )
            return

    settings = get_server_settings(guild.id)
    if not isinstance(settings, dict):
        await interaction.response.send_message(
            "Saved server settings are invalid. Please contact a server "
            "administrator.",
            ephemeral=True
        )
        return

    limit = (
        PREMIUM_MAX_LEVEL_ROLE_REWARDS
        if settings.get("assistantmini_premium") is True
        else MAX_LEVEL_ROLE_REWARDS
    )
    if not rewards:
        response = "No level role rewards are configured for this server."
    else:
        reward_lines = []
        for reward in sorted(
            rewards,
            key=lambda item: (item["level"], int(item["role_id"]))
        ):
            role = guild.get_role(int(reward["role_id"]))
            role_text = (
                role.mention
                if role is not None
                else f"Deleted role (`{reward['role_id']}`)"
            )
            reward_lines.append(
                f"Level {reward['level']}: {role_text}"
            )
        response = (
            f"**Level role rewards ({len(rewards)}/{limit}):**\n"
            + "\n".join(reward_lines)
            + "\nMembers keep roles they've already earned if a reward is "
            "removed."
        )

    await interaction.response.send_message(
        response,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


@client.tree.command(
    name="level-role-remove",
    description="Remove a role from this server's level rewards."
)
@app_commands.describe(role="The reward role to remove.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_role_remove_command(
    interaction: discord.Interaction,
    role: discord.Role
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to manage level rewards.",
            ephemeral=True
        )
        return

    guild_id = str(guild.id)
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a "
                "server administrator.",
                ephemeral=True
            )
            return

        rewards = get_guild_level_rewards(guild_data)
        if rewards is None:
            print(
                f"[LEVELING] Invalid level reward settings for guild "
                f"{guild.id}."
            )
            await interaction.response.send_message(
                "Saved level reward settings are invalid. Please contact a "
                "server administrator.",
                ephemeral=True
            )
            return

        role_id = str(role.id)
        if not any(
            reward["role_id"] == role_id
            for reward in rewards
        ):
            await interaction.response.send_message(
                f"{role.mention} is not configured as a level reward.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none()
            )
            return

        updated_rewards = [
            reward
            for reward in rewards
            if reward["role_id"] != role_id
        ]
        updated_guild_data = {
            **guild_data,
            "level_roles": updated_rewards,
        }
        updated_guild_leveling_userdata = {
            **guild_leveling_userdata,
            guild_id: updated_guild_data,
        }
        if not save_json(
            GUILD_LEVELING_USERDATA_FILE,
            updated_guild_leveling_userdata
        ):
            await interaction.response.send_message(
                "The level reward could not be removed. Please try again later.",
                ephemeral=True
            )
            return

        guild_leveling_userdata[guild_id] = updated_guild_data

    await interaction.response.send_message(
        f"Removed {role.mention} from level rewards. Members keep roles "
        "they've already earned.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


# ============================================================
# Guild Level Channel Exclude Commands
# ============================================================


@client.tree.command(
    name="level-channel-exclude",
    description="Exclude a channel from level experience."
)
@app_commands.describe(
    channel="The channel where messages will not earn level experience."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_channel_exclude_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.",
            ephemeral=True
        )
        return

    guild_id = str(interaction.guild.id)
    channel_id = str(channel.id)
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        excluded_channels = guild_data.get("excluded_channels", [])
        if (
            not isinstance(excluded_channels, list)
            or any(not isinstance(item, str) for item in excluded_channels)
        ):
            await interaction.response.send_message(
                "Saved excluded-channel data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        if channel_id in excluded_channels:
            await interaction.response.send_message(
                f"{channel.mention} is already excluded from level experience.",
                ephemeral=True
            )
            return

        updated_guild_data = {
            **guild_data,
            "excluded_channels": [*excluded_channels, channel_id],
            "members": guild_data.get("members", {}),
        }
        updated_guild_leveling_userdata = {
            **guild_leveling_userdata,
            guild_id: updated_guild_data,
        }
        if not save_json(
            GUILD_LEVELING_USERDATA_FILE,
            updated_guild_leveling_userdata
        ):
            await interaction.response.send_message(
                "The channel exclusion could not be saved. Please try again later.",
                ephemeral=True
            )
            return

        guild_leveling_userdata[guild_id] = updated_guild_data

    await interaction.response.send_message(
        f"{channel.mention} is now excluded from level experience.",
        ephemeral=True
    )

# ============================================================
# Guild Level Channel Exclude Remove Commands
# ============================================================


@client.tree.command(
    name="level-channel-exclude-remove",
    description="Allow messages in a channel to earn level experience."
)
@app_commands.describe(
    channel="The channel to allow to earn level experience."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_channel_exclude_remove_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.",
            ephemeral=True
        )
        return

    guild_id = str(interaction.guild.id)
    channel_id = str(channel.id)
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        excluded_channels = guild_data.get("excluded_channels", [])
        if (
            not isinstance(excluded_channels, list)
            or any(not isinstance(item, str) for item in excluded_channels)
        ):
            await interaction.response.send_message(
                "Saved excluded-channel data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        if channel_id not in excluded_channels:
            await interaction.response.send_message(
                f"{channel.mention} is not excluded from level experience.",
                ephemeral=True
            )
            return

        updated_guild_data = {
            **guild_data,
            "excluded_channels": [
                item for item in excluded_channels if item != channel_id
            ],
            "members": guild_data.get("members", {}),
        }
        updated_guild_leveling_userdata = {
            **guild_leveling_userdata,
            guild_id: updated_guild_data,
        }
        if not save_json(
            GUILD_LEVELING_USERDATA_FILE,
            updated_guild_leveling_userdata
        ):
            await interaction.response.send_message(
                "The channel exclusion could not be removed. Please try again later.",
                ephemeral=True
            )
            return

        guild_leveling_userdata[guild_id] = updated_guild_data

    await interaction.response.send_message(
        f"{channel.mention} can now earn level experience from messages.",
        ephemeral=True
    )


# ============================================================
# Guild Level Channel Exclude List Commands
# ============================================================


@client.tree.command(
    name="level-channel-exclude-list",
    description="Show channels excluded from level experience."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def level_channel_exclude_list_command(
    interaction: discord.Interaction
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    if (
        not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.",
            ephemeral=True
        )
        return

    guild_id = str(interaction.guild.id)
    async with guild_leveling_lock:
        guild_data = guild_leveling_userdata.get(guild_id, {})
        if not isinstance(guild_data, dict):
            await interaction.response.send_message(
                "Saved server leveling data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        excluded_channels = guild_data.get("excluded_channels", [])
        if (
            not isinstance(excluded_channels, list)
            or any(not isinstance(channel_id, str) for channel_id in excluded_channels)
        ):
            await interaction.response.send_message(
                "Saved excluded-channel data is invalid. Please contact a server administrator.",
                ephemeral=True
            )
            return

        channel_lines = [
            f"<#{channel_id}>"
            for channel_id in excluded_channels
        ]

    if not channel_lines:
        channel_lines = ["No channels are excluded from level experience."]

    page_descriptions = []
    current_lines = []
    current_length = 0
    for line in channel_lines:
        line_length = len(line) + (1 if current_lines else 0)
        if current_lines and current_length + line_length > 3900:
            page_descriptions.append("\n".join(current_lines))
            current_lines = []
            current_length = 0
            line_length = len(line)
        current_lines.append(line)
        current_length += line_length
    page_descriptions.append("\n".join(current_lines))

    embeds = []
    for page_number, description in enumerate(page_descriptions, start=1):
        title = "Channels Excluded from Level XP"
        if len(page_descriptions) > 1:
            title += f" ({page_number}/{len(page_descriptions)})"
        embed = discord.Embed(
            title=title,
            description=description,
            colour=discord.Colour(0xffffff)
        )
        add_premium_footer(embed, interaction.guild.id)
        embeds.append(embed)

    await interaction.response.send_message(
        embed=embeds[0],
        ephemeral=True
    )
    for embed in embeds[1:]:
        await interaction.followup.send(
            embed=embed,
            ephemeral=True
        )


# ============================================================
# Module Economy
# ============================================================


@client.tree.command(
    name="economy-profile",
    description="Show an economy profile."
)
@app_commands.describe(
    user="The user whose EconomyMini profile you want to see."
)
async def economy_profile_command(
    interaction: discord.Interaction,
    user: discord.User
):
    user_data = economy_userdata.get(str(user.id))
    if not isinstance(user_data, dict) or not user_data:
        await interaction.response.send_message(
            "User does not have an EconomyMini Profile Yet"
        )
        return

    embed = discord.Embed(
        description=f"**Wallet Balance:** {CURRENCY_SYMBOL} {user_data.get('coins', 0):,}\n"
        f"**Bank Balance:** {CURRENCY_SYMBOL} {user_data.get('coins_banks', 0):,}\n"
        f"**Economy Member Since:** `{time.strftime('%B %Y', time.localtime(user_data.get('created_at', time.time())))}`\n\n"
        f"**Current Job Role:** `{user_data.get('job', 'Unemployed')}`\n"
        f"**EconomyMini Level:** `{user_data.get('level', 0)}` - "
        f"`{user_data.get('level_exp', 0)}/{LEVEL_UP_EXPERIENCE} (To Lvl {user_data.get('level', 0) + 1})` ",
        colour=discord.Colour(0xffffff)
    )
    embed.set_author(
        name=f"{user.display_name}'s EconomyMini Profile",
        icon_url=user.display_avatar.url
    )
    embed.add_field(
        name="",
        value=f"> **Items - Coming Soon!**",
        inline=False
    )

    await send_economy_embed(interaction, embed)


@client.tree.command(
    name="economy-leaderboard",
    description="Show the global EconomyMini coin leaderboard."
)
@app_commands.guild_only()
async def economy_leaderboard_command(
    interaction: discord.Interaction
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    ranked_users = []
    for user_id, user_data in economy_userdata.items():
        if not user_id.isdecimal() or not isinstance(user_data, dict):
            print(
                f"[ECONOMY] Skipping invalid leaderboard account "
                f"{user_id!r}."
            )
            continue

        wallet_coins = user_data.get("coins", STARTING_BALANCE)
        bank_coins = user_data.get("coins_banks", 0)
        if (
            not isinstance(wallet_coins, int)
            or isinstance(wallet_coins, bool)
            or wallet_coins < 0
            or not isinstance(bank_coins, int)
            or isinstance(bank_coins, bool)
            or bank_coins < 0
        ):
            print(
                f"[ECONOMY] Skipping invalid wallet or bank balance for user "
                f"{user_id}."
            )
            continue

        ranked_users.append((int(user_id), wallet_coins + bank_coins))

    ranked_users.sort(key=lambda entry: (-entry[1], entry[0]))
    ranked_users = ranked_users[:10]

    if not ranked_users:
        embed = discord.Embed(
            title="Economy Leaderboard",
            description="No EconomyMini players are available to rank.",
            colour=discord.Colour(0xffffff)
        )
        add_premium_footer(embed, interaction.guild.id)
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True
        )
        return

    async def resolve_user(user_id: int):
        user = client.get_user(user_id)
        if user is None:
            try:
                user = await client.fetch_user(user_id)
            except discord.NotFound:
                print(
                    f"[ECONOMY] Could not resolve leaderboard user "
                    f"{user_id}: Discord user not found."
                )
            except discord.Forbidden:
                print(
                    f"[ECONOMY] Could not resolve leaderboard user "
                    f"{user_id}: request forbidden."
                )
            except discord.HTTPException as error:
                print(
                    f"[ECONOMY] Could not resolve leaderboard user "
                    f"{user_id}: {error}"
                )
        return user

    users = await asyncio.gather(
        *(resolve_user(user_id) for user_id, _ in ranked_users)
    )
    leaderboard_lines = []
    for rank, ((user_id, coins), user) in enumerate(
        zip(ranked_users, users),
        start=1
    ):
        display_name = (
            discord.utils.escape_markdown(user.display_name)
            if user is not None
            else f"User ID {user_id}"
        )
        leaderboard_lines.append(
            f"#{rank} {display_name} | {CURRENCY_SYMBOL} {coins:,}"
        )

    embed = discord.Embed(
        title="Economy Leaderboard",
        description="\n".join(leaderboard_lines),
        colour=discord.Colour(0xffffff)
    )
    add_premium_footer(embed, interaction.guild.id)

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


# ============================================================
# Module Management Commands
# ============================================================

def create_module_embed(
    title: str,
    description: str,
    guild_id: int | None = None
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        colour=discord.Colour(0xffffff)
    )
    if guild_id is not None:
        add_premium_footer(embed, guild_id)
    return embed


async def send_module_embed(
    interaction: discord.Interaction,
    title: str,
    description: str,
    view: discord.ui.View | None = None
):
    embed = create_module_embed(
        title,
        description,
        interaction.guild.id if interaction.guild is not None else None
    )

    if view is None:
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True
        )
    else:
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
            view=view
        )


async def require_module_admin(
    interaction: discord.Interaction
) -> bool:
    if (
        interaction.guild is not None
        and isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    ):
        return True

    await interaction.response.send_message(
        "You need the Administrator permission to manage server modules.",
        ephemeral=True
    )
    return False


async def require_automod_admin(
    interaction: discord.Interaction
) -> bool:
    if (
        interaction.guild is not None
        and isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    ):
        return True

    await interaction.response.send_message(
        "You need the Administrator permission to manage AutoMod.",
        ephemeral=True
    )
    return False


def get_automod_phrases(settings) -> list[str] | None:
    phrases = settings.get("automod_phrases", [])
    if (
        not isinstance(phrases, list)
        or any(
            not isinstance(phrase, str) or not phrase.strip()
            for phrase in phrases
        )
    ):
        return None
    return phrases


def find_automod_phrase(content: str, phrases: list[str]) -> str | None:
    for phrase in phrases:
        if re.search(
            rf"(?<!\w){re.escape(phrase)}(?!\w)",
            content,
            re.IGNORECASE
        ):
            return phrase
    return None


async def notify_automod_owner_without_log_channel(
    guild: discord.Guild
) -> None:
    lock = automod_owner_alert_locks.setdefault(guild.id, asyncio.Lock())
    async with lock:
        settings = get_server_settings(guild.id)
        alerted = settings.get("automod_owner_alerted", False)
        if alerted is True:
            return
        if not isinstance(alerted, bool):
            print(
                f"[AUTOMOD] Invalid owner-alert state for guild {guild.id}; "
                "attempting to notify the owner."
            )

        settings["automod_owner_alerted"] = True
        if not save_automod_settings(guild.id, automod_owner_alerted=True):
            print(
                f"[AUTOMOD] Could not save the owner-alert state for guild "
                f"{guild.id}; the owner will still be notified."
            )

        owner = guild.owner
        if owner is None:
            owner_id = guild.owner_id
            if owner_id is None:
                print(
                    f"[AUTOMOD] Guild {guild.id} has no available owner ID; "
                    "could not report the missing log channel."
                )
                return
            try:
                owner = await client.fetch_user(owner_id)
            except discord.HTTPException as error:
                print(
                    f"[AUTOMOD] Could not find the owner of guild "
                    f"{guild.id} to report the missing log channel: {error}"
                )
                return

        try:
            await owner.send(
                f"AutoMod detected a restricted-word message in **{guild.name}**, "
                "but no AutoMod log channel is configured. Set one with "
                "/automod-log-channel.",
                allowed_mentions=discord.AllowedMentions.none()
            )
        except discord.HTTPException as error:
            print(
                f"[AUTOMOD] Could not notify the owner of guild {guild.id} "
                f"about the missing log channel: {error}"
            )
            return


def get_module_states(settings) -> dict[str, bool] | None:
    states = {}
    for module_name in MODULE_LABELS:
        enabled = get_module_enabled(settings, module_name)
        if enabled is None:
            return None
        states[module_name] = enabled
    return states


def save_module_state(
    guild_id: int,
    module_name: str,
    enabled: bool
) -> str | None:
    guild_id_str = str(guild_id)
    settings = get_server_settings(guild_id)
    modules = settings.get("modules", {})
    if not isinstance(modules, dict):
        print(
            f"[MODULES] Invalid module settings for guild {guild_id_str}."
        )
        return "Module settings are invalid. Please contact support."

    current_state = modules.get(
        module_name,
        module_name != "logging"
    )
    if not isinstance(current_state, bool):
        print(
            f"[MODULES] Invalid {module_name} module state for guild "
            f"{guild_id_str}."
        )
        return "This module's settings are invalid. Please contact support."

    if module_name == "logging" and enabled:
        log_channel_id = settings.get("log_channel_id")
        guild = client.get_guild(guild_id)
        channel = (
            guild.get_channel(int(log_channel_id))
            if (
                guild is not None
                and isinstance(log_channel_id, str)
                and log_channel_id.isdigit()
            )
            else None
        )
        if not isinstance(channel, discord.TextChannel):
            return (
                "Set a valid log channel first with /log-channel, then "
                "enable the Logging module."
            )

    updated_settings = {
        **settings,
        "modules": {
            **modules,
            module_name: enabled,
        },
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }
    if not save_json(SETTINGS_FILE, updated_server_settings):
        return "The module setting could not be saved. Please try again later."

    server_settings[guild_id_str] = updated_settings
    return None


def save_logging_setting(
    guild_id: int,
    setting_name: str,
    value
) -> bool:
    guild_id_str = str(guild_id)
    settings = get_server_settings(guild_id)
    if not isinstance(settings, dict):
        print(f"[LOGGING] Invalid settings for guild {guild_id_str}.")
        return False

    updated_settings = {
        **settings,
        setting_name: value,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }
    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


def save_automod_settings(guild_id: int, **updates) -> bool:
    guild_id_str = str(guild_id)
    settings = get_server_settings(guild_id)
    if not isinstance(settings, dict):
        print(f"[AUTOMOD] Invalid settings for guild {guild_id_str}.")
        return False

    updated_settings = {
        **settings,
        **updates,
    }
    updated_server_settings = {
        **server_settings,
        guild_id_str: updated_settings,
    }
    if not save_json(SETTINGS_FILE, updated_server_settings):
        return False

    server_settings[guild_id_str] = updated_settings
    return True


def is_logging_excluded(settings, channel_id: int) -> bool | None:
    excluded_channels = settings.get("log_excluded_channels", [])
    if (
        not isinstance(excluded_channels, list)
        or any(
            not isinstance(item, str) or not item.isdigit()
            for item in excluded_channels
        )
    ):
        return None
    return str(channel_id) in excluded_channels


def get_logging_ignored_role_ids(settings) -> list[str] | None:
    role_ids = settings.get("log_ignored_roles", [])
    if (
        not isinstance(role_ids, list)
        or any(
            not isinstance(role_id, str)
            or not role_id.isascii()
            or not role_id.isdigit()
            for role_id in role_ids
        )
        or len(role_ids) != len(set(role_ids))
    ):
        return None
    return role_ids


async def is_logging_role_ignored(
    guild: discord.Guild,
    settings,
    author_id,
    member: discord.Member | None = None
) -> bool | None:
    ignored_role_ids = get_logging_ignored_role_ids(settings)
    if ignored_role_ids is None:
        print(
            f"[LOGGING] Invalid ignored-role list for guild {guild.id}; "
            "message logging was skipped."
        )
        return None
    if not ignored_role_ids:
        return False

    if (
        not isinstance(author_id, str)
        or not author_id.isascii()
        or not author_id.isdigit()
    ):
        return None

    author_user_id = int(author_id)
    if member is None or member.id != author_user_id:
        member = guild.get_member(author_user_id)
    if member is None:
        try:
            member = await guild.fetch_member(author_user_id)
        except discord.NotFound:
            return False
        except discord.HTTPException as error:
            print(
                f"[LOGGING] Could not fetch message author "
                f"{author_user_id} in guild {guild.id} to check ignored "
                f"roles: {error}"
            )
            return None

    return any(
        str(role.id) in ignored_role_ids
        for role in member.roles
    )


message_log_cache_connection = None


def get_message_log_cache_connection():
    global message_log_cache_connection

    if message_log_cache_connection is None:
        message_log_cache_connection = sqlite3.connect(
            MESSAGE_LOG_CACHE_FILE
        )
        message_log_cache_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS message_snapshots (
                guild_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                author_id TEXT NOT NULL,
                author_name TEXT NOT NULL,
                content TEXT NOT NULL,
                attachments TEXT NOT NULL,
                expires_at REAL NOT NULL,
                PRIMARY KEY (guild_id, message_id)
            )
            """
        )
        message_log_cache_connection.execute(
            "CREATE INDEX IF NOT EXISTS message_snapshots_expiry "
            "ON message_snapshots (expires_at)"
        )
        message_log_cache_connection.commit()

    return message_log_cache_connection


def create_message_snapshot(message: discord.Message) -> dict:
    return {
        "channel_id": str(message.channel.id),
        "author_id": str(message.author.id),
        "author_name": str(message.author),
        "content": message.content,
        "attachments": [
            {
                "filename": attachment.filename,
                "url": attachment.url,
            }
            for attachment in message.attachments
        ],
    }


def message_snapshot_contains_gif(snapshot: dict) -> bool:
    if "gif" in snapshot.get("content", "").lower():
        return True

    return any(
        "gif" in value.lower()
        for attachment in snapshot.get("attachments", [])
        if isinstance(attachment, dict)
        for value in (
            attachment.get("filename", ""),
            attachment.get("url", "")
        )
        if isinstance(value, str)
    )


def prune_expired_message_snapshots() -> None:
    connection = get_message_log_cache_connection()
    connection.execute(
        "DELETE FROM message_snapshots WHERE expires_at <= ?",
        (time.time(),)
    )
    connection.commit()


def store_message_snapshot(
    guild_id: int,
    message_id: int,
    snapshot: dict
) -> None:
    connection = get_message_log_cache_connection()
    now = time.time()
    connection.execute(
        """
        INSERT INTO message_snapshots (
            guild_id, message_id, channel_id, author_id, author_name,
            content, attachments, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, message_id) DO UPDATE SET
            channel_id = excluded.channel_id,
            author_id = excluded.author_id,
            author_name = excluded.author_name,
            content = excluded.content,
            attachments = excluded.attachments,
            expires_at = excluded.expires_at
        """,
        (
            str(guild_id),
            str(message_id),
            snapshot["channel_id"],
            snapshot["author_id"],
            snapshot["author_name"],
            snapshot["content"],
            json.dumps(snapshot["attachments"], ensure_ascii=False),
            now + MESSAGE_LOG_CACHE_RETENTION,
        )
    )
    connection.commit()


def get_message_snapshot(
    guild_id: int,
    message_id: int
) -> dict | None:
    connection = get_message_log_cache_connection()
    prune_expired_message_snapshots()
    row = connection.execute(
        """
        SELECT channel_id, author_id, author_name, content, attachments
        FROM message_snapshots
        WHERE guild_id = ? AND message_id = ?
        """,
        (str(guild_id), str(message_id))
    ).fetchone()
    connection.commit()
    if row is None:
        return None

    try:
        attachments = json.loads(row[4])
    except json.JSONDecodeError as error:
        print(
            f"[LOGGING] Invalid cached attachments for message {message_id}: "
            f"{error}"
        )
        return None

    if not isinstance(attachments, list):
        print(
            f"[LOGGING] Invalid cached attachment data for message "
            f"{message_id}."
        )
        return None

    return {
        "channel_id": row[0],
        "author_id": row[1],
        "author_name": row[2],
        "content": row[3],
        "attachments": attachments,
    }


def delete_message_snapshot(guild_id: int, message_id: int) -> None:
    connection = get_message_log_cache_connection()
    connection.execute(
        "DELETE FROM message_snapshots WHERE guild_id = ? AND message_id = ?",
        (str(guild_id), str(message_id))
    )
    connection.commit()


async def send_message_log(
    guild: discord.Guild,
    embed: discord.Embed
) -> bool:
    settings = get_server_settings(guild.id)
    log_channel_id = settings.get("log_channel_id")
    if not isinstance(log_channel_id, str) or not log_channel_id.isdigit():
        print(
            f"[LOGGING] No valid log channel is configured for guild "
            f"{guild.id}."
        )
        return False

    channel = guild.get_channel(int(log_channel_id))
    if channel is None:
        try:
            channel = await guild.fetch_channel(int(log_channel_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[LOGGING] Could not fetch log channel {log_channel_id} "
                f"for guild {guild.id}: {error}"
            )
            return False

    if not isinstance(channel, discord.TextChannel):
        print(
            f"[LOGGING] Configured log channel {log_channel_id} is not a "
            f"text channel in guild {guild.id}."
        )
        return False

    try:
        await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.HTTPException as error:
        print(
            f"[LOGGING] Could not send a message log to channel "
            f"{log_channel_id} in guild {guild.id}: {error}"
        )
        return False
    return True


def add_message_content_fields(
    embed: discord.Embed,
    title: str,
    snapshot: dict
) -> None:
    content = snapshot["content"] or "(No text content.)"
    for index, start in enumerate(range(0, len(content), 1024), start=1):
        field_title = title if index == 1 else f"{title} (continued)"
        embed.add_field(
            name=field_title,
            value=content[start:start + 1024],
            inline=False
        )

    attachments = snapshot["attachments"]
    if attachments:
        attachment_text = "\n".join(
            f"[{attachment['filename']}]({attachment['url']})"
            for attachment in attachments
            if (
                isinstance(attachment, dict)
                and isinstance(attachment.get("filename"), str)
                and isinstance(attachment.get("url"), str)
            )
        )
        if len(attachment_text) > 700:
            attachment_text = attachment_text[:697] + "..."
        if attachment_text:
            embed.add_field(
                name=f"{title} Attachments",
                value=attachment_text,
                inline=False
            )


def create_message_log_embed(
    event_name: str,
    guild_id: int,
    message_id: int,
    snapshot: dict,
    after: dict | None = None
) -> discord.Embed:
    embed = discord.Embed(
        title=f"Message {event_name}",
        description=(
            f"**Author:** {snapshot['author_name']} "
            f"(`{snapshot['author_id']}`)\n"
            f"**Channel:** <#{snapshot['channel_id']}>\n"
            f"[Jump to message](https://discord.com/channels/{guild_id}/"
            f"{snapshot['channel_id']}/{message_id})"
        ),
        colour=discord.Colour(0xffffff)
    )
    add_message_content_fields(embed, "Original Message", snapshot)
    if after is not None:
        add_message_content_fields(embed, "Updated Message", after)
    add_premium_footer(embed, guild_id)
    return embed


class ModuleToggleButton(discord.ui.Button):

    def __init__(
        self,
        module_name: str,
        enabled: bool
    ):
        self.module_name = module_name
        self.module_label = MODULE_LABELS[module_name]
        super().__init__(
            label="",
            style=discord.ButtonStyle.success
        )
        self.set_enabled(enabled)

    def set_enabled(self, enabled: bool) -> None:
        self.label = (
            f"{self.module_label}: {'Active' if enabled else 'Disabled'}"
        )
        self.style = (
            discord.ButtonStyle.success
            if enabled
            else discord.ButtonStyle.danger
        )

    async def callback(
        self,
        interaction: discord.Interaction
    ) -> None:
        if not isinstance(self.view, ModuleToggleView):
            print("[MODULES] Module toggle button has no valid view.")
            await interaction.response.send_message(
                "This module control is unavailable. Please run /modules again.",
                ephemeral=True
            )
            return

        await self.view.toggle_module(interaction, self.module_name)


class ModuleToggleView(discord.ui.View):

    def __init__(self, states: dict[str, bool]):
        super().__init__(timeout=15 * 60)
        for module_name, enabled in states.items():
            self.add_item(
                ModuleToggleButton(module_name, enabled)
            )

    async def toggle_module(
        self,
        interaction: discord.Interaction,
        module_name: str
    ) -> None:
        if not await require_module_admin(interaction):
            return

        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "This control can only be used in a server.",
                ephemeral=True
            )
            return

        settings = get_server_settings(guild.id)
        states = get_module_states(settings)
        if states is None:
            print(
                f"[MODULES] Invalid module state for guild {guild.id}."
            )
            await interaction.response.send_message(
                "Module settings are invalid. Please contact support.",
                ephemeral=True
            )
            return

        enabled = not states[module_name]
        error = save_module_state(guild.id, module_name, enabled)
        if error is not None:
            await interaction.response.send_message(
                error,
                ephemeral=True
            )
            return

        states[module_name] = enabled
        for item in self.children:
            if (
                isinstance(item, ModuleToggleButton)
                and item.module_name == module_name
            ):
                item.set_enabled(enabled)
                break

        status_lines = [
            f"**{MODULE_LABELS[name]}:** "
            f"{'Active' if state else 'Disabled'}"
            for name, state in states.items()
        ]
        embed = create_module_embed(
            "Server Modules",
            "\n".join(status_lines),
            guild.id
        )
        await interaction.response.edit_message(
            embed=embed,
            view=self
        )


async def set_module_enabled(
    interaction: discord.Interaction,
    module_name: str,
    enabled: bool
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    error = save_module_state(guild.id, module_name, enabled)
    if error is not None:
        await interaction.response.send_message(
            error,
            ephemeral=True
        )
        return

    state_label = "enabled" if enabled else "disabled"
    await send_module_embed(
        interaction,
        "Module setting updated",
        f"The {MODULE_LABELS[module_name]} module is now {state_label}."
    )


@client.tree.command(
    name="modules",
    description="Show the module status for this server."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def modules_command(interaction: discord.Interaction):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    states = get_module_states(settings)
    if states is None:
        print(f"[MODULES] Invalid module state for guild {guild.id}.")
        await interaction.response.send_message(
            "Module settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    status_lines = [
        f"**{MODULE_LABELS[module_name]}:** "
        f"{'Active' if enabled else 'Disabled'}"
        for module_name, enabled in states.items()
    ]

    await send_module_embed(
        interaction,
        "Server Modules",
        "\n".join(status_lines),
        view=ModuleToggleView(states)
    )


@client.tree.command(
    name="module-giveaways",
    description="Enable or disable the Giveaways module."
)
@app_commands.describe(enabled="Whether the Giveaways module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_giveaways_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "giveaways", enabled)


@client.tree.command(
    name="module-levelling",
    description="Enable or disable the Levelling module."
)
@app_commands.describe(enabled="Whether the Levelling module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_levelling_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "levelling", enabled)


@client.tree.command(
    name="module-economy",
    description="Enable or disable the Economy module."
)
@app_commands.describe(enabled="Whether the Economy module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_economy_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "economy", enabled)


@client.tree.command(
    name="module-logging",
    description="Enable or disable the Logging module."
)
@app_commands.describe(enabled="Whether the Logging module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_logging_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "logging", enabled)


@client.tree.command(
    name="module-counting",
    description="Enable or disable the Counting module."
)
@app_commands.describe(enabled="Whether the Counting module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_counting_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "counting", enabled)


@client.tree.command(
    name="module-automod",
    description="Enable or disable the AutoMod module."
)
@app_commands.describe(enabled="Whether the AutoMod module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_automod_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "automod", enabled)


@client.tree.command(
    name="module-reaction-roles",
    description="Enable or disable the Reaction Roles module."
)
@app_commands.describe(enabled="Whether the Reaction Roles module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_reaction_roles_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "reaction_roles", enabled)


@client.tree.command(
    name="module-autorole",
    description="Enable or disable the AutoRole module."
)
@app_commands.describe(enabled="Whether the AutoRole module is enabled.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def module_autorole_command(
    interaction: discord.Interaction,
    enabled: bool
):
    await set_module_enabled(interaction, "autorole", enabled)


@client.tree.command(
    name="automod-phrases-add",
    description="Add restricted words for this server."
)
@app_commands.describe(
    phrases="Separate words with commas, periods, slashes, or vertical bars."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def automod_phrases_add_command(
    interaction: discord.Interaction,
    phrases: str
):
    if not await require_automod_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    additions = [
        phrase.strip()
        for phrase in AUTOMOD_ENTRY_SPLIT_PATTERN.split(phrases)
        if phrase.strip()
    ]
    if not additions:
        await interaction.response.send_message(
            "Enter at least one word to restrict.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    current_phrases = get_automod_phrases(settings)
    if current_phrases is None:
        print(f"[AUTOMOD] Invalid restricted-word list for guild {guild.id}.")
        await interaction.response.send_message(
            "AutoMod's saved restricted-word list is invalid. Please contact support.",
            ephemeral=True
        )
        return

    current_phrases = list(current_phrases)
    existing = {phrase.casefold() for phrase in current_phrases}
    added = []
    for phrase in additions:
        normalized = phrase.casefold()
        if normalized not in existing:
            current_phrases.append(phrase)
            existing.add(normalized)
            added.append(phrase)

    if not added:
        await interaction.response.send_message(
            "All of those words are already restricted.",
            ephemeral=True
        )
        return

    if not save_automod_settings(guild.id, automod_phrases=current_phrases):
        await interaction.response.send_message(
            "The restricted words could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Added {len(added)} restricted word(s).",
        ephemeral=True
    )


@client.tree.command(
    name="automod-phrases-remove",
    description="Remove a word from this server's restricted list."
)
@app_commands.describe(word="The restricted word to remove.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def automod_phrases_remove_command(
    interaction: discord.Interaction,
    word: str
):
    if not await require_automod_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    current_phrases = get_automod_phrases(settings)
    if current_phrases is None:
        print(f"[AUTOMOD] Invalid restricted-word list for guild {guild.id}.")
        await interaction.response.send_message(
            "AutoMod's saved restricted-word list is invalid. Please contact support.",
            ephemeral=True
        )
        return

    normalized_word = word.strip().casefold()
    if not normalized_word:
        await interaction.response.send_message(
            "Enter the restricted word to remove.",
            ephemeral=True
        )
        return

    remaining_phrases = [
        phrase
        for phrase in current_phrases
        if phrase.casefold() != normalized_word
    ]
    if len(remaining_phrases) == len(current_phrases):
        await interaction.response.send_message(
            f"`{word.strip()}` is not in the restricted-word list.",
            ephemeral=True
        )
        return

    if not save_automod_settings(
        guild.id,
        automod_phrases=remaining_phrases
    ):
        await interaction.response.send_message(
            "The restricted words could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Removed `{word.strip()}` from the restricted-word list.",
        ephemeral=True
    )


@client.tree.command(
    name="automod-phrases-list",
    description="List this server's restricted words."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def automod_phrases_list_command(interaction: discord.Interaction):
    if not await require_automod_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    current_phrases = get_automod_phrases(get_server_settings(guild.id))
    if current_phrases is None:
        print(f"[AUTOMOD] Invalid restricted-word list for guild {guild.id}.")
        await interaction.response.send_message(
            "AutoMod's saved restricted-word list is invalid. Please contact support.",
            ephemeral=True
        )
        return

    if not current_phrases:
        await interaction.response.send_message(
            "This server has no restricted words configured.",
            ephemeral=True
        )
        return

    chunks = []
    current_chunk = "Restricted words:\n"
    for phrase in current_phrases:
        line = f"- {phrase}\n"
        if len(current_chunk) + len(line) > 1900:
            chunks.append(current_chunk.rstrip())
            current_chunk = ""
        current_chunk += line
    if current_chunk:
        chunks.append(current_chunk.rstrip())

    await interaction.response.send_message(
        chunks[0],
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )
    for chunk in chunks[1:]:
        await interaction.followup.send(
            chunk,
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )


@client.tree.command(
    name="automod-log-channel",
    description="Set the channel for AutoMod restricted-word reports."
)
@app_commands.describe(channel="The channel that will receive AutoMod reports.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def automod_log_channel_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if not await require_automod_admin(interaction):
        return

    guild = interaction.guild
    if guild is None or channel.guild.id != guild.id:
        await interaction.response.send_message(
            "Choose a text channel from this server.",
            ephemeral=True
        )
        return

    bot_member = guild.me
    if bot_member is None:
        await interaction.response.send_message(
            "I couldn't verify my permissions in that server. Please try again.",
            ephemeral=True
        )
        return

    permissions = channel.permissions_for(bot_member)
    if not permissions.send_messages or not permissions.embed_links:
        await interaction.response.send_message(
            "I need permission to send messages and embed links in "
            f"{channel.mention} before it can receive AutoMod reports.",
            ephemeral=True
        )
        return

    if not save_automod_settings(
        guild.id,
        automod_log_channel_id=str(channel.id),
        automod_owner_alerted=False
    ):
        await interaction.response.send_message(
            "The AutoMod log channel could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"AutoMod reports will be sent to {channel.mention}.",
        ephemeral=True
    )


@client.tree.command(
    name="purge",
    description="Delete all or a chosen number of unpinned messages here."
)
@app_commands.describe(
    message_count="How many unpinned messages to delete; omit to clear the channel."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def purge_command(
    interaction: discord.Interaction,
    message_count: int | None = None
):
    guild = interaction.guild
    member = interaction.user
    if (
        guild is None
        or not isinstance(member, discord.Member)
        or not member.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "You need the Administrator permission to purge messages.",
            ephemeral=True
        )
        return

    if message_count is not None and message_count < 1:
        await interaction.response.send_message(
            "Message Count must be at least 1.",
            ephemeral=True
        )
        return

    channel = interaction.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "This command can only be used in a text channel or thread.",
            ephemeral=True
        )
        return

    bot_member = guild.me
    if bot_member is None:
        await interaction.response.send_message(
            "I couldn't verify my permissions in this server. Please try again.",
            ephemeral=True
        )
        return

    permissions = channel.permissions_for(bot_member)
    if not permissions.manage_messages or not permissions.read_message_history:
        await interaction.response.send_message(
            "I need Manage Messages and Read Message History permissions in "
            "this channel to purge messages.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    selected_count = 0

    def should_delete(message: discord.Message) -> bool:
        nonlocal selected_count
        if message.pinned:
            return False
        if message_count is not None and selected_count >= message_count:
            return False
        selected_count += 1
        return True

    try:
        deleted_messages = await channel.purge(
            limit=None,
            check=should_delete,
            reason=f"/purge command used by user {member.id}"
        )
    except discord.Forbidden as error:
        print(
            f"[PURGE] Missing permission while purging channel "
            f"{channel.id} in guild {guild.id}: {error}"
        )
        await interaction.followup.send(
            "I couldn't purge messages because Discord denied the request. "
            "Check my channel permissions and try again.",
            ephemeral=True
        )
        return
    except discord.HTTPException as error:
        print(
            f"[PURGE] Discord API error while purging channel "
            f"{channel.id} in guild {guild.id}: {error}"
        )
        await interaction.followup.send(
            "Discord couldn't complete the purge. Some messages may have "
            "been deleted; please check the channel.",
            ephemeral=True
        )
        return

    await interaction.followup.send(
        f"Deleted {len(deleted_messages)} unpinned message(s).",
        ephemeral=True
    )


@client.tree.command(
    name="log-channel",
    description="Set the channel where edited and deleted messages are logged."
)
@app_commands.describe(channel="The channel that will receive message logs.")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_channel_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None or channel.guild.id != guild.id:
        await interaction.response.send_message(
            "Choose a text channel from this server.",
            ephemeral=True
        )
        return

    if not save_logging_setting(guild.id, "log_channel_id", str(channel.id)):
        await interaction.response.send_message(
            "The log channel could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Message logs will be sent to {channel.mention}.",
        ephemeral=True
    )


@client.tree.command(
    name="log-exclude-channel",
    description="Toggle edited and deleted message logging for a channel."
)
@app_commands.describe(
    channel="The channel to include or exclude from message logging."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_channel_exclude_command(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None or channel.guild.id != guild.id:
        await interaction.response.send_message(
            "Choose a text channel from this server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    excluded_channels = settings.get("log_excluded_channels", [])
    if (
        not isinstance(excluded_channels, list)
        or any(
            not isinstance(channel_id, str) or not channel_id.isdigit()
            for channel_id in excluded_channels
        )
    ):
        print(
            f"[LOGGING] Invalid excluded channel list for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Saved excluded-channel settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    channel_id = str(channel.id)
    is_excluded = channel_id in excluded_channels
    updated_excluded_channels = (
        [
            item for item in excluded_channels
            if item != channel_id
        ]
        if is_excluded
        else [*excluded_channels, channel_id]
    )

    if not save_logging_setting(
        guild.id,
        "log_excluded_channels",
        updated_excluded_channels
    ):
        await interaction.response.send_message(
            "The channel logging setting could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        (
            f"Message logging is now enabled for {channel.mention}."
            if is_excluded
            else f"{channel.mention} is now excluded from message logging."
        ),
        ephemeral=True
    )


@client.tree.command(
    name="log-channel-exclude-list",
    description="Show channels excluded from edited and deleted message logging."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_channel_exclude_list_command(
    interaction: discord.Interaction
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    excluded_channels = settings.get("log_excluded_channels", [])
    if (
        not isinstance(excluded_channels, list)
        or any(
            not isinstance(channel_id, str) or not channel_id.isdigit()
            for channel_id in excluded_channels
        )
    ):
        print(
            f"[LOGGING] Invalid excluded channel list for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Saved excluded-channel settings are invalid. Please contact support.",
            ephemeral=True
        )
        return

    channel_list = (
        "\n".join(f"<#{channel_id}>" for channel_id in excluded_channels)
        if excluded_channels
        else "No channels are excluded."
    )
    embed = create_module_embed(
        "Logging Channel Exclusions",
        channel_list,
        guild.id
    )
    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


@client.tree.command(
    name="log-role-ignore",
    description="Ignore a role's messages in edited and deleted message logs."
)
@app_commands.describe(
    role="The role whose edited and deleted messages will not be logged."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_role_ignore_command(
    interaction: discord.Interaction,
    role: discord.Role
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None or role.guild.id != guild.id:
        await interaction.response.send_message(
            "Choose a role from this server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    if not isinstance(settings, dict):
        await interaction.response.send_message(
            "Saved server settings are invalid. Please contact a server "
            "administrator.",
            ephemeral=True
        )
        return

    ignored_role_ids = get_logging_ignored_role_ids(settings)
    if ignored_role_ids is None:
        print(
            f"[LOGGING] Invalid ignored-role list for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Saved ignored-role settings are invalid. Please contact a "
            "server administrator.",
            ephemeral=True
        )
        return

    role_id = str(role.id)
    if role_id in ignored_role_ids:
        await interaction.response.send_message(
            f"{role.mention} is already excluded from message logging.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
        return

    updated_role_ids = [*ignored_role_ids, role_id]
    if not save_logging_setting(
        guild.id,
        "log_ignored_roles",
        updated_role_ids
    ):
        await interaction.response.send_message(
            "The ignored role could not be saved. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Edited and deleted messages from {role.mention} members will no "
        "longer be logged in any channel.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


@client.tree.command(
    name="log-role-list",
    description="List roles excluded from edited and deleted message logs."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_role_list_command(interaction: discord.Interaction):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    if not isinstance(settings, dict):
        await interaction.response.send_message(
            "Saved server settings are invalid. Please contact a server "
            "administrator.",
            ephemeral=True
        )
        return

    ignored_role_ids = get_logging_ignored_role_ids(settings)
    if ignored_role_ids is None:
        print(
            f"[LOGGING] Invalid ignored-role list for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Saved ignored-role settings are invalid. Please contact a "
            "server administrator.",
            ephemeral=True
        )
        return

    if not ignored_role_ids:
        await interaction.response.send_message(
            "No roles are excluded from message logging.",
            ephemeral=True
        )
        return

    role_lines = []
    for role_id in ignored_role_ids:
        role = guild.get_role(int(role_id))
        role_lines.append(
            f"- {role.mention}"
            if role is not None
            else f"- Deleted role (`{role_id}`)"
        )

    chunks = []
    current_chunk = "Roles excluded from edited and deleted message logs:\n"
    for line in role_lines:
        line_with_newline = f"{line}\n"
        if len(current_chunk) + len(line_with_newline) > 1900:
            chunks.append(current_chunk.rstrip())
            current_chunk = ""
        current_chunk += line_with_newline
    if current_chunk:
        chunks.append(current_chunk.rstrip())

    await interaction.response.send_message(
        chunks[0],
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )
    for chunk in chunks[1:]:
        await interaction.followup.send(
            chunk,
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )


@client.tree.command(
    name="log-role-remove",
    description="Allow a role's messages to be logged again."
)
@app_commands.describe(
    role="The role to remove from the message logging exclusions."
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def log_role_remove_command(
    interaction: discord.Interaction,
    role: discord.Role
):
    if not await require_module_admin(interaction):
        return

    guild = interaction.guild
    if guild is None or role.guild.id != guild.id:
        await interaction.response.send_message(
            "Choose a role from this server.",
            ephemeral=True
        )
        return

    settings = get_server_settings(guild.id)
    if not isinstance(settings, dict):
        await interaction.response.send_message(
            "Saved server settings are invalid. Please contact a server "
            "administrator.",
            ephemeral=True
        )
        return

    ignored_role_ids = get_logging_ignored_role_ids(settings)
    if ignored_role_ids is None:
        print(
            f"[LOGGING] Invalid ignored-role list for guild {guild.id}."
        )
        await interaction.response.send_message(
            "Saved ignored-role settings are invalid. Please contact a "
            "server administrator.",
            ephemeral=True
        )
        return

    role_id = str(role.id)
    if role_id not in ignored_role_ids:
        await interaction.response.send_message(
            f"{role.mention} is not excluded from message logging.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )
        return

    updated_role_ids = [
        item
        for item in ignored_role_ids
        if item != role_id
    ]
    if not save_logging_setting(
        guild.id,
        "log_ignored_roles",
        updated_role_ids
    ):
        await interaction.response.send_message(
            "The ignored role could not be removed. Please try again later.",
            ephemeral=True
        )
        return

    await interaction.response.send_message(
        f"Edited and deleted messages from {role.mention} members can now "
        "be logged.",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none()
    )


# ============================================================
# Help Command
# ============================================================


@client.tree.command(
    name="help",
    description="Show AssistantMini's Help commands."
)
async def help_command(
    interaction: discord.Interaction
):

    if interaction.guild:

        settings = get_server_settings(
            interaction.guild.id
        )

        colour = settings.get(
            "colour",
            0xffffff
        )

    else:
        colour = 0xffffff

    embed = discord.Embed(
        title="AssistantMini Help",
        description="Available commands:",
        colour=discord.Colour(
            colour
        )
    )

    embed.add_field(
        name="/dashboard",
        value="Open the Mini Assistants Dashboard.",
        inline=False
    )

    embed.add_field(
        name="Economy commands",
        value=(
            "`/economy-daily`, `/economy-weekly`, `/economy-bank`, "
            "`/economy-bank-deposit`, `/economy-bank-withdraw`, "
            "`/economy-coin-flip`, `/economy-pay`, `/economy-leaderboard`."
        ),
        inline=False
    )

    if interaction.guild:
        add_premium_footer(
            embed,
            interaction.guild.id
        )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )

# ============================================================
# Admin Help Command
# ===========================================================


@client.tree.command(
    name="help-admin",
    description="Show AssistantMini's ADMIN Help commands 1."
)
async def admin_help_command(
    interaction: discord.Interaction
):

    if interaction.guild:

        settings = get_server_settings(
            interaction.guild.id
        )

        colour = settings.get(
            "colour",
            0xffffff
        )

    else:
        colour = 0xffffff

    embed = discord.Embed(
        title="AssistantMini Admin Help",
        description="Available commands:",
        colour=discord.Colour(
            colour
        )
    )

    embed.add_field(
        name="/modules",
        value="Show module status and toggle modules with the buttons. Administrators only.\n"
        "Use /module-giveaways, /module-levelling, /module-economy, "
        "/module-logging, /module-counting, /module-automod, or "
        "/module-reaction-roles.",
        inline=False
    )

    embed.add_field(
        name="Moderation and AutoMod commands",
        value=(
            "`/purge`, `/module-automod`, `/automod-phrases-add`, "
            "`/automod-phrases-remove`, `/automod-phrases-list`, "
            "`/automod-log-channel`."
        ),
        inline=False
    )
    embed.add_field(
        name="/counting-channel",
        value=(
            "Set a text channel for counting. Administrators only; "
            "1 channel per server, or 5 with Premium.\n"
            "/counting-channel-remove"
        ),
        inline=False
    )

    embed.add_field(
        name="/reaction-role-new",
        value=(
            "Select roles in order, then use a modal to set the title and "
            "custom description. React to the posted prompt with an emoji "
            "for each role, and choose whether members can take one or "
            "multiple roles. One-role mode requires Manage Messages. "
            "Administrators only; 10 messages per server, or 20 with "
            "Premium. Use /reaction-role-list to view message IDs and "
            "/reaction-role-remove to delete one."
        ),
        inline=False
    )

    embed.add_field(
        name="/log-channel",
        value="Choose the channel for edited and deleted message logs. Administrators only.\n"
        "`/log-exclude-channel`, `/log-channel-exclude-list`, "
        "`/log-role-ignore`, `/log-role-list`, `/log-role-remove`. "
        "Ignored roles are excluded in every channel.",
        inline=False
    )

    embed.add_field(
        name="/giveaway-create",
        value=(
            "Create a giveaway.\n"
            "Administrators only.\n"
            "`/giveaway-list`, `/giveaway-end`, `/giveaway-reroll`, "
            "`/giveaway-role-entry` (2 Per Server/10 Premium), "
            "`/giveaway-role-entry-remove`, `/giveaway-role-entry-list`."
        ),
        inline=False
    )

    embed.add_field(
        name="/level-channel-exclude",
        value="Add channels excluded from level experience. Administrators only.\n"
        "`/level-leaderboard`, `/level-channel-exclude-remove`, "
        "`/level-channel-exclude-list`, "
        "`/level-set`, `/level-xp-add`, `/level-xp-remove`.\n"
        "Level rewards: `/level-role-add`, `/level-role-list`, "
        "`/level-role-remove` (10 rewards per server, 20 with Premium).",
        inline=False
    )

    embed.add_field(
        name="/dashboard",
        value="Open the Mini Assistants current Dashboard.",
        inline=False
    )

    if interaction.guild:
        add_premium_footer(
            embed,
            interaction.guild.id
        )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


# ============================================================
# Pre Made Rules Chat Command
# ===========================================================
@client.event
async def on_raw_message_edit(payload: discord.RawMessageUpdateEvent):
    if payload.guild_id is None:
        return

    guild = client.get_guild(payload.guild_id)
    if guild is None:
        return

    settings = get_server_settings(guild.id)
    enabled = get_module_enabled(settings, "logging")
    if enabled is None:
        print(
            f"[LOGGING] Invalid module settings for guild {guild.id}; "
            "message edit was not logged."
        )
        return
    if not enabled:
        return

    excluded = is_logging_excluded(settings, payload.channel_id)
    if excluded is None:
        print(
            f"[LOGGING] Invalid excluded channel list for guild {guild.id}; "
            "message edit was not logged."
        )
        return
    if excluded:
        return

    try:
        original = get_message_snapshot(guild.id, payload.message_id)
    except sqlite3.Error as error:
        print(
            f"[LOGGING] Could not read snapshot for edited message "
            f"{payload.message_id}: {error}"
        )
        original = None

    cached_message = payload.cached_message
    if original is None and cached_message is not None:
        if cached_message.author.bot:
            return
        original = create_message_snapshot(cached_message)

    raw_author = payload.data.get("author", {})
    raw_author_id = (
        raw_author.get("id")
        if isinstance(raw_author, dict)
        else None
    )
    raw_author_name = (
        raw_author.get("username")
        if isinstance(raw_author, dict)
        else None
    )
    if original is None:
        original = {
            "channel_id": str(payload.channel_id),
            "author_id": str(raw_author_id or "Unavailable"),
            "author_name": raw_author_name or "Unavailable",
            "content": "(No message snapshot was retained before this edit.)",
            "attachments": [],
        }

    current_bot_id = (
        str(client.user.id)
        if client.user is not None
        else None
    )
    if (
        original["author_id"] == current_bot_id
        or (
            isinstance(raw_author_id, str)
            and raw_author_id == current_bot_id
        )
    ):
        return

    updated = dict(original)
    updated["channel_id"] = str(payload.channel_id)
    content = payload.data.get("content")
    if isinstance(content, str):
        updated["content"] = content
    raw_attachments = payload.data.get("attachments")
    if isinstance(raw_attachments, list):
        updated["attachments"] = [
            {
                "filename": item.get("filename", "Attachment"),
                "url": item.get("url", ""),
            }
            for item in raw_attachments
            if isinstance(item, dict)
        ]

    if isinstance(raw_author_id, str) and raw_author_id.isdigit():
        updated["author_id"] = str(raw_author_id)
    if isinstance(raw_author_name, str) and raw_author_name:
        updated["author_name"] = raw_author_name

    contains_gif = (
        message_snapshot_contains_gif(original)
        or message_snapshot_contains_gif(updated)
    )
    try:
        store_message_snapshot(guild.id, payload.message_id, updated)
    except sqlite3.Error as error:
        print(
            f"[LOGGING] Could not save updated snapshot for message "
            f"{payload.message_id}: {error}"
        )

    if contains_gif:
        return

    role_ignored = await is_logging_role_ignored(
        guild,
        settings,
        updated.get("author_id")
    )
    if role_ignored is None:
        print(
            f"[LOGGING] Could not verify ignored roles for edited message "
            f"{payload.message_id}; message was not logged."
        )
        return
    if role_ignored:
        return

    embed = create_message_log_embed(
        "Edited",
        guild.id,
        payload.message_id,
        original,
        updated
    )
    await send_message_log(guild, embed)


@client.event
async def on_raw_message_delete(payload: discord.RawMessageDeleteEvent):
    if payload.guild_id is None:
        return

    reaction_role_setup_sessions.pop(payload.message_id, None)
    for selection_key in list(reaction_role_user_selections):
        if selection_key[0] == payload.message_id:
            reaction_role_user_selections.pop(selection_key, None)
            reaction_role_user_selection_locks.pop(selection_key, None)
    guild = client.get_guild(payload.guild_id)
    if guild is None:
        return

    await unregister_deleted_reaction_role_message(
        guild.id,
        payload.message_id
    )

    settings = get_server_settings(guild.id)
    enabled = get_module_enabled(settings, "logging")
    if enabled is None:
        print(
            f"[LOGGING] Invalid module settings for guild {guild.id}; "
            "message deletion was not logged."
        )
        return
    if not enabled:
        return

    excluded = is_logging_excluded(settings, payload.channel_id)
    if excluded is None:
        print(
            f"[LOGGING] Invalid excluded channel list for guild {guild.id}; "
            "message deletion was not logged."
        )
        return
    if excluded:
        return

    try:
        snapshot = get_message_snapshot(guild.id, payload.message_id)
    except sqlite3.Error as error:
        print(
            f"[LOGGING] Could not read snapshot for deleted message "
            f"{payload.message_id}: {error}"
        )
        snapshot = None

    message = payload.cached_message
    if message is not None and message.author.bot:
        return

    if snapshot is None and message is not None:
        snapshot = create_message_snapshot(message)

    author_id = (
        snapshot.get("author_id")
        if isinstance(snapshot, dict)
        else None
    )
    member = (
        message.author
        if message is not None
        and isinstance(message.author, discord.Member)
        else None
    )
    role_ignored = await is_logging_role_ignored(
        guild,
        settings,
        author_id,
        member
    )
    if role_ignored is not False:
        if role_ignored is None:
            print(
                f"[LOGGING] Could not verify ignored roles for deleted "
                f"message {payload.message_id}; message was not logged."
            )
        try:
            delete_message_snapshot(guild.id, payload.message_id)
        except sqlite3.Error as error:
            print(
                f"[LOGGING] Could not remove snapshot for deleted message "
                f"{payload.message_id}: {error}"
            )
        return

    if snapshot is not None:
        embed = create_message_log_embed(
            "Deleted",
            guild.id,
            payload.message_id,
            snapshot
        )
    else:
        channel = guild.get_channel_or_thread(payload.channel_id)
        channel_mention = (
            channel.mention
            if channel is not None
            else f"<#{payload.channel_id}>"
        )
        embed = discord.Embed(
            title="Message Deleted",
            description=(
                "**Author:** Unavailable (message was not cached)\n"
                f"**Channel:** {channel_mention}\n"
                f"**Message ID:** `{payload.message_id}`\n"
                "Message content is unavailable because no 48-hour "
                "snapshot was retained."
            ),
            colour=discord.Colour(0xffffff),
            timestamp=discord.utils.utcnow()
        )
        add_premium_footer(embed, guild.id)

    log_sent = await send_message_log(guild, embed)
    if log_sent:
        try:
            delete_message_snapshot(guild.id, payload.message_id)
        except sqlite3.Error as error:
            print(
                f"[LOGGING] Could not remove snapshot for deleted message "
                f"{payload.message_id}: {error}"
            )


async def process_counting_message(message: discord.Message) -> None:
    if (
        message.guild is None
        or message.author.bot
        or message.webhook_id is not None
    ):
        return

    guild_id = message.guild.id
    settings = get_server_settings(guild_id)
    enabled = get_module_enabled(settings, "counting")
    if enabled is None:
        print(
            f"[COUNTING] Invalid module settings for guild {guild_id}; "
            "message was not counted."
        )
        return
    if not enabled:
        return

    channels = get_counting_channels(settings)
    if channels is None:
        print(
            f"[COUNTING] Invalid counting channel settings for guild "
            f"{guild_id}; message was not counted."
        )
        return

    channel_id = str(message.channel.id)
    if channel_id not in channels:
        return

    async with counting_lock:
        settings = get_server_settings(guild_id)
        enabled = get_module_enabled(settings, "counting")
        if enabled is not True:
            if enabled is None:
                print(
                    f"[COUNTING] Invalid module settings for guild "
                    f"{guild_id}; message was not counted."
                )
            return

        channels = get_counting_channels(settings)
        if channels is None:
            print(
                f"[COUNTING] Invalid counting channel settings for guild "
                f"{guild_id}; message was not counted."
            )
            return

        state = channels.get(channel_id)
        if state is None:
            return

        expected = state["count"] + 1
        user_id = str(message.author.id)
        if re.fullmatch(r"[0-9]+", message.content) is None:
            reset_reason = "the message was not just a number"
        elif state["last_user_id"] == user_id:
            reset_reason = "the same person counted twice in a row"
        elif int(message.content) != expected:
            reset_reason = f"the correct next number was {expected}"
        else:
            reset_reason = None

        if reset_reason is None:
            updated_state = {
                "count": expected,
                "last_user_id": user_id,
            }
            reaction = "✅"
        else:
            updated_state = {
                "count": 0,
                "last_user_id": None,
            }
            reaction = "❌"

        updated_channels = {
            **channels,
            channel_id: updated_state,
        }
        if not save_counting_channels(guild_id, updated_channels):
            print(
                f"[COUNTING] Could not save state for channel "
                f"{channel_id} in guild {guild_id}; message was not counted."
            )
            try:
                await message.channel.send(
                    "Counting is paused because I couldn't save the game "
                    "state. Please contact a server administrator."
                )
            except discord.HTTPException as error:
                print(
                    f"[COUNTING] Could not report a save failure in channel "
                    f"{channel_id}: {error}"
                )
            return

        try:
            await message.add_reaction(reaction)
        except discord.HTTPException as error:
            print(
                f"[COUNTING] Could not add {reaction} to message "
                f"{message.id}: {error}"
            )

        if reset_reason is not None:
            try:
                await message.channel.send(
                    f"The count reset because {reset_reason}. "
                    "The count is now 0; the next number is 1.",
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                print(
                    f"[COUNTING] Could not announce the reset in channel "
                    f"{channel_id}: {error}"
                )


async def process_automod_message(message: discord.Message) -> bool:
    guild = message.guild
    if guild is None or message.author.bot:
        return False

    settings = get_server_settings(guild.id)
    enabled = get_module_enabled(settings, "automod")
    if enabled is None:
        print(
            f"[AUTOMOD] Invalid module settings for guild {guild.id}; "
            "message was not checked."
        )
        return False
    if not enabled:
        return False

    phrases = get_automod_phrases(settings)
    if phrases is None:
        print(
            f"[AUTOMOD] Invalid restricted-word list for guild {guild.id}; "
            "message was not checked."
        )
        return False

    matched_phrase = find_automod_phrase(message.content, phrases)
    if matched_phrase is None:
        return False

    deletion_succeeded = False
    bot_member = guild.me
    if bot_member is None:
        print(
            f"[AUTOMOD] Could not verify bot permissions in guild {guild.id}; "
            f"message {message.id} was not deleted."
        )
    elif not message.channel.permissions_for(bot_member).manage_messages:
        print(
            f"[AUTOMOD] Missing Manage Messages permission in channel "
            f"{message.channel.id}; message {message.id} was not deleted."
        )
    else:
        try:
            await message.delete()
            deletion_succeeded = True
        except discord.HTTPException as error:
            print(
                f"[AUTOMOD] Could not delete restricted-word message "
                f"{message.id} in guild {guild.id}: {error}"
            )

    log_channel_id = settings.get("automod_log_channel_id")
    log_channel = None
    if isinstance(log_channel_id, str) and log_channel_id.isdigit():
        log_channel = guild.get_channel(int(log_channel_id))
        if log_channel is None:
            try:
                log_channel = await guild.fetch_channel(int(log_channel_id))
            except discord.HTTPException as error:
                print(
                    f"[AUTOMOD] Could not resolve log channel "
                    f"{log_channel_id} for guild {guild.id}: {error}"
                )

    if not isinstance(log_channel, discord.TextChannel):
        print(
            f"[AUTOMOD] No usable log channel is configured for guild "
            f"{guild.id}; notifying its owner."
        )
        await notify_automod_owner_without_log_channel(guild)
        return True

    report = discord.Embed(
        title=(
            "AutoMod restricted-word message deleted"
            if deletion_succeeded
            else "AutoMod restricted-word message could not be deleted"
        ),
        description=(
            f"**Member:** {message.author.mention} (`{message.author.id}`)\n"
            f"**Channel:** <#{message.channel.id}>"
        ),
        colour=discord.Colour.red()
    )
    report.add_field(
        name="Restricted word",
        value=matched_phrase[:1024],
        inline=True
    )
    report.add_field(
        name="Message",
        value=message.content[:1024] or "[No text content]",
        inline=False
    )
    report.add_field(
        name="Message link",
        value=(
            f"[Jump to message](https://discord.com/channels/{guild.id}/"
            f"{message.channel.id}/{message.id})"
        ),
        inline=False
    )

    try:
        await log_channel.send(
            embed=report,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.HTTPException as error:
        print(
            f"[AUTOMOD] Could not send a report for message {message.id} "
            f"to channel {log_channel.id}: {error}"
        )

    return True


@client.event
async def on_message(message: discord.Message):
    if await process_automod_message(message):
        return

    await process_counting_message(message)

    if message.guild is not None and not message.author.bot:
        settings = get_server_settings(message.guild.id)
        logging_enabled = get_module_enabled(settings, "logging")
        if logging_enabled is None:
            print(
                f"[LOGGING] Invalid module settings for guild "
                f"{message.guild.id}; message snapshot was not saved."
            )
        elif logging_enabled:
            excluded = is_logging_excluded(settings, message.channel.id)
            if excluded is None:
                print(
                    f"[LOGGING] Invalid excluded channel list for guild "
                    f"{message.guild.id}; message snapshot was not saved."
                )
            elif not excluded:
                try:
                    store_message_snapshot(
                        message.guild.id,
                        message.id,
                        create_message_snapshot(message)
                    )
                except sqlite3.Error as error:
                    print(
                        f"[LOGGING] Could not save snapshot for message "
                        f"{message.id}: {error}"
                    )

    leveling_enabled = True
    if message.guild is not None and not message.author.bot:
        leveling_enabled = get_module_enabled(
            get_server_settings(message.guild.id),
            "levelling"
        )
        if leveling_enabled is None:
            print(
                f"[MODULES] Invalid levelling module settings for guild "
                f"{message.guild.id}; message XP was not awarded."
            )

    if (
        message.guild is not None
        and not message.author.bot
        and leveling_enabled is True
    ):
        guild_id = str(message.guild.id)
        user_id = str(message.author.id)
        now = time.time()
        pending_level_rewards = None
        pending_reward_level = None

        async with guild_leveling_lock:
            guild_data, members, user_data = get_guild_leveling_progress(
                guild_id,
                user_id
            )
            excluded_channels = guild_data.get("excluded_channels", [])
            if not isinstance(excluded_channels, list):
                print(
                    f"[LEVELING] Invalid excluded channel list for guild "
                    f"{guild_id}; message XP was not awarded."
                )
            else:
                level = user_data.get("level", 0)
                experience = user_data.get("xp", 0)
                last_xp_at = user_data.get("last_xp_at")
                if (
                    not isinstance(level, int)
                    or isinstance(level, bool)
                    or level < 0
                    or not isinstance(experience, int)
                    or isinstance(experience, bool)
                    or not 0 <= experience < get_guild_level_xp_required(level)
                    or (
                        last_xp_at is not None
                        and (
                            not isinstance(last_xp_at, (int, float))
                            or isinstance(last_xp_at, bool)
                            or not math.isfinite(last_xp_at)
                            or not 0 <= last_xp_at <= 253402300799
                        )
                    )
                ):
                    print(
                        f"[LEVELING] Invalid level data for user {user_id} "
                        f"in guild {guild_id}; message XP was not awarded."
                    )
                else:
                    updated_user_data = dict(user_data)
                    updated_user_data.setdefault("level", 0)
                    updated_user_data.setdefault("xp", 0)
                    updated_user_data.setdefault("last_xp_at", None)
                    should_save = user_id not in members

                    if str(message.channel.id) not in excluded_channels:
                        if (
                            last_xp_at is None
                            or now - last_xp_at >= GUILD_LEVEL_XP_COOLDOWN
                        ):
                            updated_user_data["xp"] += random.randint(
                                GUILD_LEVEL_XP_MIN,
                                GUILD_LEVEL_XP_MAX
                            )
                            while (
                                updated_user_data["xp"]
                                >= get_guild_level_xp_required(
                                    updated_user_data["level"]
                                )
                            ):
                                updated_user_data["xp"] -= (
                                    get_guild_level_xp_required(
                                        updated_user_data["level"]
                                    )
                                )
                                updated_user_data["level"] += 1
                            updated_user_data["last_xp_at"] = now
                            should_save = True

                    if should_save:
                        updated_guild_data = {
                            **guild_data,
                            "excluded_channels": excluded_channels,
                            "members": {
                                **members,
                                user_id: updated_user_data,
                            },
                        }
                        updated_guild_leveling_userdata = {
                            **guild_leveling_userdata,
                            guild_id: updated_guild_data,
                        }
                        if save_json(
                            GUILD_LEVELING_USERDATA_FILE,
                            updated_guild_leveling_userdata
                        ):
                            guild_leveling_userdata[guild_id] = (
                                updated_guild_data
                            )
                            if (
                                should_save
                                and updated_user_data["level"] >= 1
                            ):
                                level_rewards = get_guild_level_rewards(
                                    updated_guild_data
                                )
                                if level_rewards is None:
                                    print(
                                        f"[LEVELING] Invalid level reward "
                                        f"settings for guild {guild_id}; "
                                        "role assignment was skipped."
                                    )
                                else:
                                    pending_level_rewards = level_rewards
                                    pending_reward_level = (
                                        updated_user_data["level"]
                                    )

        if (
            pending_level_rewards
            and pending_reward_level is not None
            and isinstance(message.author, discord.Member)
        ):
            await assign_guild_level_rewards(
                message.author,
                pending_level_rewards,
                pending_reward_level,
                f"Level rewards for reaching level {pending_reward_level}."
            )

    if message.content.lower().startswith("!prerules"):
        if message.guild is None or not isinstance(message.author, discord.Member):
            await message.channel.send(
                "❌ You need administrator permission to use this command."
            )
            return

        if not message.author.guild_permissions.administrator:
            await message.channel.send(
                "❌ You need administrator permission to use this command."
            )
            return

        embed = discord.Embed(
            title="⟡ ݁₊  Server Rules ₊ ݁⟡",
            description="**01 • Respect our Community!**\n"
            "We take hate speech or troll of any kind seriously and appropriate action will be taken. This includes but is not limited to Homophobia, Transphobia, or any form of Racial or Religious Discrimination.\n\n"
            "**02 • Self Promotion**\n"
            "We love our fellow content creators but try not to self promote in our channels without written permission from our Moderation Team of which can be contacted via our access ports.\n\n"
            "**03 • Stick to Common Sense**\n"
            "Many channels such as General and Media related channels will have specific rules which may not be listed in writing but still enforced by Mods such as No NSFW, Political or extremist conversations! These are enforced to the best of our ability and discretion.\n\n"
            "**04 • Our Moderation Team**\n"
            "Our Moderation Team is here to help and assist you with any issues you may have. If you have queries about their actions or decisions please contact them via our access ports. Please do not argue with them in public channels as this will be considered a violation of Rule 01.\n\n"
            "**05 • Follow Discord ToS**\n"
            "Whilst in our server please follow Discord Terms of Service which can be found on their website.",
            colour=discord.Colour(
                0xffffff
            )
        )
        add_premium_footer(
            embed,
            message.guild.id
        )
        await message.channel.send(
            embed=embed
        )


# ============================================================
# WORDLE ACTIVITY
# ============================================================


@client.tree.command(
    name="am-wordle",
    description="Launch the AssistantMini Wordle Activity."
)
@app_commands.guild_only()
async def am_wordle_command(interaction: discord.Interaction):
    try:
        await interaction.response.launch_activity()
    except discord.HTTPException as error:
        print(
            f"[WORDLE] Could not launch the Activity in guild "
            f"{interaction.guild_id}: {error}"
        )
        message = (
            "I couldn't launch the Wordle Activity. Make sure Activities are "
            "enabled and configured for the AssistantMini application."
        )
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


# ============================================================
# COMMAND ERROR HANDLER
# ============================================================


@client.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError
):

    print(
        f"[COMMAND ERROR] {error}"
    )

    command_name = (
        interaction.command.name
        if interaction.command is not None
        else ""
    )
    error_message = (
        "An unexpected error occurred."
        if command_name == "modules" or command_name.startswith("module-")
        else "❌ An unexpected error occurred."
    )

    try:

        if interaction.response.is_done():

            await interaction.followup.send(
                error_message,
                ephemeral=True
            )

        else:

            await interaction.response.send_message(
                error_message,
                ephemeral=True
            )

    except discord.HTTPException:
        pass


# ============================================================
# START
# ============================================================

if __name__ == "__main__":
    client.run(TOKEN)
