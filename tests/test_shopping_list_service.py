from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import shopping_list_service


class ShoppingListServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "shopping_list.db"
        self.database_patcher = patch.object(
            shopping_list_service,
            "DATABASE_PATH",
            self.database_path,
        )
        self.database_patcher.start()

    def tearDown(self):
        self.database_patcher.stop()
        self.temp_dir.cleanup()

    def test_items_persist_across_operations_and_can_be_removed(self):
        milk_id = shopping_list_service.add_item("  Milk  ")
        eggs_id = shopping_list_service.add_item("Eggs")

        self.assertEqual(
            shopping_list_service.list_items(),
            [
                {"id": milk_id, "name": "Milk"},
                {"id": eggs_id, "name": "Eggs"},
            ],
        )

        shopping_list_service.remove_item(milk_id)

        self.assertEqual(
            shopping_list_service.list_items(),
            [{"id": eggs_id, "name": "Eggs"}],
        )

    def test_normalizes_control_characters_in_item_names(self):
        shopping_list_service.add_item("Milk\nand eggs")

        self.assertEqual(
            shopping_list_service.list_items()[0]["name"],
            "Milk and eggs",
        )

    def test_rejects_empty_and_overlong_item_names(self):
        for item in (" \n ", "x" * (shopping_list_service.MAX_ITEM_LENGTH + 1)):
            with self.subTest(length=len(item)):
                with self.assertRaises(ValueError):
                    shopping_list_service.add_item(item)

        self.assertEqual(shopping_list_service.list_items(), [])

    def test_rejects_removing_an_item_that_is_not_saved(self):
        with self.assertRaisesRegex(ValueError, "no longer on the list"):
            shopping_list_service.remove_item(42)


if __name__ == "__main__":
    unittest.main()
