import math
import os

from dotenv import load_dotenv


load_dotenv()


def _positive_int(name: str, default: int) -> int:
    value = os.getenv(name, str(default))
    try:
        parsed = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer.") from error
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return parsed


def _positive_float(name: str, default: float) -> float:
    value = os.getenv(name, str(default))
    try:
        parsed = float(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive number.") from error
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"{name} must be a positive number.")
    return parsed


def _required_string(name: str, default: str) -> str:
    value = os.getenv(name, default).strip()
    if not value:
        raise ValueError(f"{name} must not be empty.")
    return value


def _port(name: str, default: int) -> int:
    value = _positive_int(name, default)
    if value > 65535:
        raise ValueError(f"{name} must be between 1 and 65535.")
    return value


PRINTER_IP = _required_string("PRINTER_IP", "10.0.7.1")
PRINTER_PROFILE = _required_string("PRINTER_PROFILE", "TM-T88V")
PRINTER_TIMEOUT = _positive_float("PRINTER_TIMEOUT", 60)

MAX_TEXT_LENGTH = _positive_int("MAX_TEXT_LENGTH", 1000)

WEB_HOST = _required_string("WEB_HOST", "127.0.0.1")
WEB_PORT = _port("WEB_PORT", 5000)

SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN", "").strip() or None
SLACK_APP_TOKEN = os.getenv("SLACK_APP_TOKEN", "").strip() or None
