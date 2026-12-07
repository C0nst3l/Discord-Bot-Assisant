from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dg_wordle import (
    _create_game,
    _load_game,
    _save_game,
    get_daily_answer,
    load_words,
    normalize_word_list,
    render_board,
    score_guess,
    select_daily_word,
)


class WordleScoringTests(unittest.TestCase):
    def test_duplicate_letters_only_match_available_answer_letters(self):
        self.assertEqual(
            score_guess("alley", "apple"),
            ["correct", "present", "absent", "present", "absent"],
        )

    def test_exact_guess_is_all_correct(self):
        self.assertEqual(
            score_guess("grape", "grape"),
            ["correct"] * 5,
        )

    def test_renders_six_guess_board(self):
        image = render_board(["grape"], "grape")
        self.assertEqual(image.size, (340, 484))


class WordleWordListTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_words(self):
        self.assertEqual(
            normalize_word_list(["Apple", "apple", "grape "]),
            ["apple", "grape"],
        )

    def test_rejects_non_five_letter_entries(self):
        with self.assertRaises(ValueError):
            normalize_word_list(["four"])

    def test_loads_word_list_from_module_sibling_data_folder(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            module_directory = root / "assistantmini"
            fallback_directory = module_directory / "assistantminidata"
            fallback_directory.mkdir(parents=True)
            (fallback_directory / "dg_wordle_words.json").write_text(
                '["apple"]',
                encoding="utf-8",
            )
            with patch("dg_wordle.__file__", str(module_directory / "dg_wordle.py")):
                with patch("dg_wordle.DATA_DIRECTORY", root / "missing"):
                    self.assertEqual(load_words(), ["apple"])

    def test_loads_word_list_beside_flattened_module(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "dg_wordle_words.json").write_text(
                '["apple"]',
                encoding="utf-8",
            )
            with patch("dg_wordle.__file__", str(root / "dg_wordle.py")):
                with patch("dg_wordle.DATA_DIRECTORY", root / "missing"):
                    with patch("dg_wordle.Path.cwd", return_value=root):
                        self.assertEqual(load_words(), ["apple"])

    def test_daily_word_is_selected_deterministically_from_list_order(self):
        words = ["apple", "grape", "peach"]
        day = date(2026, 12, 7)
        self.assertEqual(
            select_daily_word(words, day),
            words[day.toordinal() % len(words)],
        )


class WordleStorageTests(unittest.TestCase):
    def test_daily_answer_and_game_progress_persist(self):
        words = ["apple", "grape", "peach"]
        day = date(2026, 12, 7)
        with TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            database_file = data_directory / "dg_wordle.db"
            with patch("dg_wordle.DATA_DIRECTORY", data_directory), patch(
                "dg_wordle.DATABASE_FILE",
                database_file,
            ), patch(
                "dg_wordle._word_list_candidates",
                return_value=[data_directory / "dg_wordle_words.json"],
            ):
                answer = get_daily_answer(words, day)
                self.assertEqual(
                    get_daily_answer(list(reversed(words)), day),
                    answer,
                )

                game = _create_game(1234, day, answer)
                game["guesses"].append("grape")
                _save_game(1234, day, game)
                self.assertEqual(_load_game(1234, day), game)


if __name__ == "__main__":
    unittest.main()
