import logging
import re
import shutil
import sqlite3
import tempfile
from typing import BinaryIO
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from escpos.exceptions import Error as EscposError
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk.errors import SlackApiError

from printer_service import (
    print_image,
    print_qr_code,
    print_shopping_list,
    print_text,
)
import shopping_list_service
import slack_print_preferences
import settings


logger = logging.getLogger(__name__)
app = App(token=settings.SLACK_BOT_TOKEN)
PENDING_REACTION = "hourglass_flowing_sand"
SUCCESS_REACTION = "white_check_mark"
ERROR_REACTION = "x"
SLACK_QR_PREFIX = "qr:"
SLACK_LINK_PATTERN = re.compile(
    r"<((?:https?://|mailto:)[^>|]+)(?:\|[^>]*)?>"
)
MAX_HOME_ITEMS = 90


def _replace_processing_reaction(client, reaction, name):
    client.reactions_remove(name=PENDING_REACTION, **reaction)
    client.reactions_add(name=name, **reaction)


def _plain_slack_text(text):
    return SLACK_LINK_PATTERN.sub(r"\1", text)


def _shopping_home_view(items, preferences, notice=None):
    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Shopping list"},
        },
        {
            "type": "actions",
            "block_id": "shopping_list_controls",
            "elements": [
                {
                    "type": "button",
                    "action_id": "shopping_add_item",
                    "text": {"type": "plain_text", "text": "Add grocery"},
                },
                {
                    "type": "button",
                    "action_id": "shopping_print_list",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Print list"},
                },
                {
                    "type": "button",
                    "action_id": "shopping_print_settings",
                    "text": {"type": "plain_text", "text": "Print settings"},
                },
            ],
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "plain_text",
                    "text": "Shared with the website. Printing keeps items saved.",
                }
            ],
        },
    ]
    if notice:
        blocks.append(
            {
                "type": "section",
                "text": {"type": "plain_text", "text": notice[:3000]},
            }
        )
    if preferences is None:
        settings_text = "Print settings could not be loaded."
    else:
        copies = preferences["copies"]
        copy_label = "copy" if copies == 1 else "copies"
        cut_status = "on" if preferences["cut_after_print"] else "off"
        settings_text = (
            f"Print settings: {copies} {copy_label}; cut after each copy is {cut_status}."
        )
    blocks.append(
        {
            "type": "context",
            "elements": [{"type": "plain_text", "text": settings_text}],
        }
    )

    if items is None:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "plain_text",
                    "text": "The saved shopping list could not be loaded.",
                },
            }
        )
    elif not items:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "plain_text",
                    "text": "Your list is empty. Add a grocery to get started.",
                },
            }
        )
    else:
        for item in items[:MAX_HOME_ITEMS]:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "plain_text", "text": item["name"]},
                    "accessory": {
                        "type": "button",
                        "action_id": "shopping_remove_item",
                        "value": str(item["id"]),
                        "text": {"type": "plain_text", "text": "Remove"},
                        "confirm": {
                            "title": {
                                "type": "plain_text",
                                "text": "Remove grocery?",
                            },
                            "text": {
                                "type": "plain_text",
                                "text": f"Remove {item['name']} from your list?",
                            },
                            "confirm": {
                                "type": "plain_text",
                                "text": "Remove",
                            },
                            "deny": {"type": "plain_text", "text": "Keep"},
                        },
                    },
                }
            )
        if len(items) > MAX_HOME_ITEMS:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {
                            "type": "plain_text",
                            "text": (
                                f"Showing {MAX_HOME_ITEMS} of {len(items)} items. "
                                "Use the website to manage the full list."
                            ),
                        }
                    ],
                }
            )

    return {
        "type": "home",
        "callback_id": "shopping_list_home",
        "blocks": blocks,
    }


def _publish_shopping_home(client, user_id, notice=None):
    items = None
    preferences = None
    try:
        items = shopping_list_service.list_items()
    except sqlite3.Error:
        logger.exception("Could not load the saved shopping list for Slack")
    try:
        preferences = slack_print_preferences.get_preferences(user_id)
    except sqlite3.Error:
        logger.exception("Could not load Slack print settings")
    client.views_publish(
        user_id=user_id,
        view=_shopping_home_view(items, preferences, notice),
    )


def _shopping_add_modal():
    return {
        "type": "modal",
        "callback_id": "shopping_add_item_modal",
        "title": {"type": "plain_text", "text": "Add grocery"},
        "submit": {"type": "plain_text", "text": "Add"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "shopping_item",
                "label": {"type": "plain_text", "text": "Grocery"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "name",
                    "max_length": shopping_list_service.MAX_ITEM_LENGTH,
                    "placeholder": {
                        "type": "plain_text",
                        "text": "For example, apples",
                    },
                },
            }
        ],
    }


def _shopping_print_settings_modal(preferences):
    cut_option = {
        "text": {
            "type": "plain_text",
            "text": "Cut after each print",
        },
        "value": "cut_after_print",
    }
    return {
        "type": "modal",
        "callback_id": "shopping_print_settings_modal",
        "title": {"type": "plain_text", "text": "Print settings"},
        "submit": {"type": "plain_text", "text": "Save"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "print_copies",
                "label": {"type": "plain_text", "text": "Copies (1-20)"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "copies",
                    "initial_value": str(preferences["copies"]),
                    "max_length": 2,
                    "min_length": 1,
                },
            },
            {
                "type": "input",
                "block_id": "cut_after_print",
                "label": {"type": "plain_text", "text": "Cut after printing"},
                "optional": True,
                "element": {
                    "type": "checkboxes",
                    "action_id": "enabled",
                    "options": [cut_option],
                    "initial_options": (
                        [cut_option] if preferences["cut_after_print"] else []
                    ),
                },
            },
        ],
    }


def _validate_slack_file_url(url):
    if not isinstance(url, str):
        raise ValueError("Slack returned an invalid image URL.")
    try:
        parsed_url = urlsplit(url)
        port = parsed_url.port
    except ValueError as error:
        raise ValueError("Slack returned an invalid image URL.") from error
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "files.slack.com"
        or port not in (None, 443)
        or parsed_url.username
        or parsed_url.password
    ):
        raise ValueError("Slack returned an invalid image URL.")
    return url


class _SlackFileRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        _validate_slack_file_url(new_url)
        return super().redirect_request(
            request,
            file_pointer,
            code,
            message,
            headers,
            new_url,
        )


def _download_slack_image(client, file):
    file_id = file.get("id")
    if not file_id:
        raise ValueError("Could not identify the image uploaded to Slack.")

    metadata = client.files_info(file=file_id)["file"]
    mimetype = metadata.get("mimetype")
    if not isinstance(mimetype, str) or not mimetype.startswith("image/"):
        raise ValueError("Attach a PNG, JPG/JPEG, GIF, BMP, or WebP image.")
    if metadata.get("is_external"):
        raise ValueError("Upload the image directly to Slack before printing it.")

    url = metadata.get("url_private_download") or metadata.get("url_private")
    if not url:
        raise ValueError("Slack did not provide a download link for the image.")
    _validate_slack_file_url(url)

    request = Request(
        url,
        headers={"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"},
    )
    opener = build_opener(_SlackFileRedirectHandler)
    image_file: BinaryIO = tempfile.SpooledTemporaryFile(
        max_size=1024 * 1024,
        mode="w+b",
    )
    try:
        with opener.open(request, timeout=settings.PRINTER_TIMEOUT) as response:
            shutil.copyfileobj(response, image_file, length=64 * 1024)
        image_file.seek(0)
    except URLError as error:
        image_file.close()
        raise ValueError("Could not download the image from Slack.") from error
    except Exception:
        image_file.close()
        raise
    return image_file


def _post_error(client, event, error_message):
    safe_message = error_message.replace("```", "`\u200b``")
    client.chat_postMessage(
        channel=event["channel"],
        thread_ts=event["ts"],
        text=f"```{safe_message}```",
    )


@app.event("app_home_opened")
def handle_app_home_opened(event, client):
    if event.get("tab") == "home":
        _publish_shopping_home(client, event["user"])


@app.action("shopping_print_settings")
def open_shopping_print_settings_modal(ack, body, client):
    ack()
    user_id = body["user"]["id"]
    try:
        preferences = slack_print_preferences.get_preferences(user_id)
    except sqlite3.Error:
        logger.exception("Could not load Slack print settings for modal")
        _publish_shopping_home(
            client,
            user_id,
            notice="Could not load print settings. Try again.",
        )
        return
    client.views_open(
        trigger_id=body["trigger_id"],
        view=_shopping_print_settings_modal(preferences),
    )


@app.view("shopping_print_settings_modal")
def handle_shopping_print_settings_submission(ack, body, view, client):
    values = view.get("state", {}).get("values", {})
    try:
        raw_copies = values["print_copies"]["copies"].get("value")
        copies = int(raw_copies)
    except (AttributeError, KeyError, TypeError, ValueError):
        ack(
            response_action="errors",
            errors={"print_copies": "Enter a whole number between 1 and 20."},
        )
        return

    selected_options = (
        values.get("cut_after_print", {})
        .get("enabled", {})
        .get("selected_options", [])
        or []
    )
    cut_after_print = any(
        option.get("value") == "cut_after_print"
        for option in selected_options
    )

    user_id = body["user"]["id"]
    try:
        slack_print_preferences.save_preferences(
            user_id,
            copies,
            cut_after_print,
        )
    except ValueError as error:
        ack(
            response_action="errors",
            errors={"print_copies": str(error)},
        )
        return
    except sqlite3.Error:
        logger.exception("Could not save Slack print settings")
        ack(
            response_action="errors",
            errors={"print_copies": "Could not save print settings. Try again."},
        )
        return

    ack()
    _publish_shopping_home(
        client,
        user_id,
        notice="Print settings saved.",
    )


@app.action("shopping_add_item")
def open_shopping_add_modal(ack, body, client):
    ack()
    client.views_open(
        trigger_id=body["trigger_id"],
        view=_shopping_add_modal(),
    )


@app.view("shopping_add_item_modal")
def handle_shopping_add_submission(ack, body, view, client):
    item_name = view["state"]["values"]["shopping_item"]["name"].get("value")
    try:
        shopping_list_service.add_item(item_name)
    except ValueError as error:
        ack(
            response_action="errors",
            errors={"shopping_item": str(error)},
        )
        return
    except sqlite3.Error:
        logger.exception("Could not save a grocery item from Slack")
        ack(
            response_action="errors",
            errors={"shopping_item": "Could not save the grocery item. Try again."},
        )
        return

    ack()
    _publish_shopping_home(
        client,
        body["user"]["id"],
        notice="Grocery item added.",
    )


@app.action("shopping_remove_item")
def remove_shopping_item_from_home(ack, body, client):
    ack()
    user_id = body["user"]["id"]
    try:
        item_id = int(body["actions"][0].get("value", ""))
    except (TypeError, ValueError):
        _publish_shopping_home(client, user_id, notice="Choose a valid grocery item.")
        return

    try:
        shopping_list_service.remove_item(item_id)
    except ValueError as error:
        notice = str(error)
    except sqlite3.Error:
        logger.exception("Could not remove a grocery item from Slack")
        notice = "Could not remove the grocery item. Try again."
    else:
        notice = "Grocery item removed."
    _publish_shopping_home(client, user_id, notice=notice)


@app.action("shopping_print_list")
def print_shopping_list_from_home(ack, body, client):
    ack()
    user_id = body["user"]["id"]
    try:
        preferences = slack_print_preferences.get_preferences(user_id)
        items = shopping_list_service.list_items()
        print_shopping_list(
            [item["name"] for item in items],
            copies=preferences["copies"],
            cut_after_print=preferences["cut_after_print"],
        )
    except ValueError as error:
        notice = str(error)
    except sqlite3.Error:
        logger.exception("Could not load Slack shopping list or print settings")
        notice = "Could not load the shopping list or print settings. Try again."
    except (OSError, EscposError) as error:
        logger.exception("Could not print the shopping list from Slack")
        notice = str(error) or "Could not reach the printer."
    else:
        notice = "Shopping list printed. Items remain saved on your list."
    _publish_shopping_home(client, user_id, notice=notice)


@app.event("message")
def handle_message(event, ack, client):
    ack()
    if (
        event.get("channel_type") != "im"
        or event.get("bot_id")
        or event.get("subtype") not in (None, "file_share")
    ):
        return

    reaction = {
        "channel": event["channel"],
        "timestamp": event["ts"],
    }
    client.reactions_add(name=PENDING_REACTION, **reaction)
    try:
        preferences = slack_print_preferences.get_preferences(event["user"])
        message_text = _plain_slack_text(event.get("text") or "")
        files = event.get("files") or []
        is_qr_request = message_text.lstrip().casefold().startswith(SLACK_QR_PREFIX)
        if files and is_qr_request:
            raise ValueError("Send either QR content or an image, not both.")
        if files:
            if len(files) != 1:
                raise ValueError("Send one image at a time.")
            with _download_slack_image(client, files[0]) as image_file:
                print_image(
                    image_file,
                    copies=preferences["copies"],
                    cut_after_print=preferences["cut_after_print"],
                )
        elif is_qr_request:
            print_qr_code(
                message_text.lstrip()[len(SLACK_QR_PREFIX):].lstrip(),
                copies=preferences["copies"],
                cut_after_print=preferences["cut_after_print"],
            )
        else:
            print_text(
                message_text,
                copies=preferences["copies"],
                cut_after_print=preferences["cut_after_print"],
            )
    except ValueError as error:
        _replace_processing_reaction(client, reaction, ERROR_REACTION)
        _post_error(client, event, str(error))
    except SlackApiError:
        logger.exception("Could not access the Slack image")
        _replace_processing_reaction(client, reaction, ERROR_REACTION)
        _post_error(
            client,
            event,
            "Could not access the Slack image. Check that the app has the files:read scope.",
        )
    except sqlite3.Error:
        logger.exception("Could not load the Slack user's print settings")
        _replace_processing_reaction(client, reaction, ERROR_REACTION)
        _post_error(
            client,
            event,
            "Could not load print settings. Try again.",
        )
    except (OSError, EscposError) as error:
        logger.exception("Could not print the Slack direct message")
        _replace_processing_reaction(client, reaction, ERROR_REACTION)
        _post_error(client, event, str(error) or "Could not reach the printer.")
    else:
        _replace_processing_reaction(client, reaction, SUCCESS_REACTION)


def create_socket_mode_handler():
    if not settings.SLACK_BOT_TOKEN:
        raise RuntimeError("Set SLACK_BOT_TOKEN to run the Slack app.")
    if not settings.SLACK_APP_TOKEN:
        raise RuntimeError("Set SLACK_APP_TOKEN to run the Slack app in Socket Mode.")
    return SocketModeHandler(app, settings.SLACK_APP_TOKEN)


if __name__ == "__main__":
    create_socket_mode_handler().start()
