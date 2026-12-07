import os
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from wordle_service import api as wordle_api


class WordleApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_database_path = wordle_api.DATABASE_PATH
        self.previous_secret = os.environ.get("WORDLE_SECRET_KEY")
        wordle_api.DATABASE_PATH = (
            Path(self.temporary_directory.name) / "wordle-test.db"
        )
        os.environ["WORDLE_SECRET_KEY"] = "test-only-secret-key"
        self.identity = wordle_api.Identity(
            user_id="1001",
            guild_id="2001",
            display_name="Test player",
        )
        wordle_api.app.dependency_overrides[
            wordle_api.get_current_identity
        ] = lambda: self.identity
        self.client = TestClient(wordle_api.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        wordle_api.app.dependency_overrides.clear()
        wordle_api.DATABASE_PATH = self.previous_database_path
        if self.previous_secret is None:
            os.environ.pop("WORDLE_SECRET_KEY", None)
        else:
            os.environ["WORDLE_SECRET_KEY"] = self.previous_secret
        self.temporary_directory.cleanup()

    def test_daily_game_saves_win_and_leaderboard_stats(self):
        game_response = self.client.get("/api/game")
        self.assertEqual(game_response.status_code, 200)
        self.assertEqual(game_response.json()["attempts"], 0)

        answer = wordle_api.get_daily_word(
            game_response.json()["date"],
            b"test-only-secret-key",
        )
        guess_response = self.client.post(
            "/api/game/guess",
            json={"guess": answer.lower()},
        )
        self.assertEqual(guess_response.status_code, 200)
        self.assertTrue(guess_response.json()["won"])
        self.assertEqual(guess_response.json()["attempts"], 1)

        leaderboard = self.client.get("/api/leaderboard").json()["entries"]
        self.assertEqual(len(leaderboard), 1)
        self.assertEqual(leaderboard[0]["user_id"], "1001")
        self.assertEqual(leaderboard[0]["wins"], 1)
        self.assertEqual(leaderboard[0]["average_winning_attempts"], 1.0)

    def test_leaderboard_is_scoped_to_guild(self):
        game = self.client.get("/api/game").json()
        answer = wordle_api.get_daily_word(
            game["date"],
            b"test-only-secret-key",
        )
        self.client.post("/api/game/guess", json={"guess": answer})

        self.identity = self.identity.model_copy(update={"guild_id": "3001"})
        response = self.client.get("/api/leaderboard")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["entries"], [])

    def test_average_attempts_uses_winning_games_only(self):
        with wordle_api.database_session() as connection:
            for puzzle_date, attempts, won in (
                ("2026-01-01", 2, 1),
                ("2026-01-02", 4, 1),
                ("2026-01-03", 6, 0),
            ):
                connection.execute(
                    """
                    INSERT INTO wordle_games
                        (guild_id, user_id, puzzle_date, attempts, won,
                         completed, started_at, completed_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        self.identity.guild_id,
                        self.identity.user_id,
                        puzzle_date,
                        attempts,
                        won,
                        "2026-01-01T00:00:00+00:00",
                        "2026-01-01T00:10:00+00:00",
                    ),
                )

        entry = self.client.get("/api/leaderboard").json()["entries"][0]
        self.assertEqual(entry["games_played"], 3)
        self.assertEqual(entry["wins"], 2)
        self.assertEqual(entry["average_winning_attempts"], 3.0)

    def test_rejects_non_dictionary_guesses_without_spending_attempt(self):
        response = self.client.post(
            "/api/game/guess",
            json={"guess": "ZZZZZ"},
        )
        self.assertEqual(response.status_code, 400)
        game = self.client.get("/api/game").json()
        self.assertEqual(game["attempts"], 0)

    def test_sixth_incorrect_guess_completes_game(self):
        puzzle_date = self.client.get("/api/game").json()["date"]
        answer = wordle_api.get_daily_word(
            puzzle_date,
            b"test-only-secret-key",
        )
        wrong_guesses = sorted(wordle_api.VALID_GUESSES - {answer})[:6]

        for index, guess in enumerate(wrong_guesses):
            response = self.client.post(
                "/api/game/guess",
                json={"guess": guess},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["completed"], index == 5)
            self.assertFalse(response.json()["won"])

        rejected = self.client.post(
            "/api/game/guess",
            json={"guess": wrong_guesses[0]},
        )
        self.assertEqual(rejected.status_code, 409)

    def test_duplicate_letters_are_scored_without_reusing_answer_letters(self):
        results = wordle_api.check_guess("SHEEP", "SPEED")
        self.assertEqual(
            results,
            ["correct", "absent", "correct", "correct", "present"],
        )

    def test_every_daily_answer_is_an_accepted_guess(self):
        self.assertLessEqual(
            set(wordle_api.ANSWER_WORDS),
            wordle_api.VALID_GUESSES,
        )


if __name__ == "__main__":
    unittest.main()
