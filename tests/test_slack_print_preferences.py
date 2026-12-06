from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import slack_print_preferences


class SlackPrintPreferencesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_patcher = patch.object(
            slack_print_preferences,
            "DATABASE_PATH",
            Path(self.temp_dir.name) / "shopping_list.db",
        )
        self.database_patcher.start()

    def tearDown(self):
        self.database_patcher.stop()
        self.temp_dir.cleanup()

    def test_new_users_get_one_copy_with_cut_enabled(self):
        self.assertEqual(
            slack_print_preferences.get_preferences("U_TEST"),
            {"copies": 1, "cut_after_print": True},
        )

    def test_saved_settings_persist_per_user(self):
        slack_print_preferences.save_preferences("U_TEST", 4, False)

        self.assertEqual(
            slack_print_preferences.get_preferences("U_TEST"),
            {"copies": 4, "cut_after_print": False},
        )
        self.assertEqual(
            slack_print_preferences.get_preferences("U_OTHER"),
            {"copies": 1, "cut_after_print": True},
        )

    def test_rejects_copy_counts_outside_allowed_range(self):
        for copies in (0, 21, True):
            with self.subTest(copies=copies):
                with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                    slack_print_preferences.save_preferences(
                        "U_TEST",
                        copies,
                        True,
                    )


if __name__ == "__main__":
    unittest.main()
