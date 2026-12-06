from contextlib import closing, contextmanager
import sqlite3
from pathlib import Path
from typing import Iterator, TypedDict

from printer_service import MAX_PRINT_COPIES


DATABASE_PATH = Path(__file__).resolve().with_name("shopping_list.db")
DEFAULT_COPIES = 1
DEFAULT_CUT_AFTER_PRINT = True


class PrintPreferences(TypedDict):
    copies: int
    cut_after_print: bool


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(DATABASE_PATH, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS slack_print_preferences (
                    user_id TEXT PRIMARY KEY,
                    copies INTEGER NOT NULL CHECK (copies BETWEEN 1 AND 20),
                    cut_after_print INTEGER NOT NULL
                        CHECK (cut_after_print IN (0, 1))
                )
                """
            )
            yield connection


def _validate_preferences(user_id: str, copies: int, cut_after_print: bool) -> None:
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("A valid Slack user is required.")
    if (
        isinstance(copies, bool)
        or not isinstance(copies, int)
        or not 1 <= copies <= MAX_PRINT_COPIES
    ):
        raise ValueError(f"Choose between 1 and {MAX_PRINT_COPIES} copies.")
    if not isinstance(cut_after_print, bool):
        raise ValueError("Cut after printing must be enabled or disabled.")


def get_preferences(user_id: str) -> PrintPreferences:
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("A valid Slack user is required.")

    with _connection() as connection:
        row = connection.execute(
            """
            SELECT copies, cut_after_print
            FROM slack_print_preferences
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    if row is None:
        return {
            "copies": DEFAULT_COPIES,
            "cut_after_print": DEFAULT_CUT_AFTER_PRINT,
        }
    return {
        "copies": row["copies"],
        "cut_after_print": bool(row["cut_after_print"]),
    }


def save_preferences(
    user_id: str,
    copies: int,
    cut_after_print: bool,
) -> None:
    _validate_preferences(user_id, copies, cut_after_print)
    with _connection() as connection:
        connection.execute(
            """
            INSERT INTO slack_print_preferences (user_id, copies, cut_after_print)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                copies = excluded.copies,
                cut_after_print = excluded.cut_after_print
            """,
            (user_id, copies, int(cut_after_print)),
        )
