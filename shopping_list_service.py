from contextlib import closing, contextmanager
import sqlite3
from pathlib import Path
import unicodedata
from typing import Iterator


DATABASE_PATH = Path(__file__).resolve().with_name("shopping_list.db")
MAX_ITEM_LENGTH = 100


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(DATABASE_PATH, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS shopping_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            yield connection


def _clean_item(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("Enter a grocery item.")

    cleaned = "".join(
        " " if unicodedata.category(char) == "Cc" else char
        for char in name
    ).strip()
    if not cleaned:
        raise ValueError("Enter a grocery item.")
    if len(cleaned) > MAX_ITEM_LENGTH:
        raise ValueError(
            f"Grocery items must be {MAX_ITEM_LENGTH} characters or fewer."
        )
    return cleaned


def list_items() -> list[dict[str, int | str]]:
    with _connection() as connection:
        rows = connection.execute(
            "SELECT id, name FROM shopping_items ORDER BY id"
        ).fetchall()
    return [{"id": row["id"], "name": row["name"]} for row in rows]


def add_item(name: str) -> int:
    cleaned = _clean_item(name)
    with _connection() as connection:
        cursor = connection.execute(
            "INSERT INTO shopping_items (name) VALUES (?)",
            (cleaned,),
        )
        item_id = cursor.lastrowid
    if item_id is None:
        raise RuntimeError("The grocery item was not saved.")
    return item_id


def remove_item(item_id: int) -> None:
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
        raise ValueError("Choose a valid grocery item.")
    with _connection() as connection:
        cursor = connection.execute(
            "DELETE FROM shopping_items WHERE id = ?",
            (item_id,),
        )
        if cursor.rowcount == 0:
            raise ValueError("That grocery item is no longer on the list.")
