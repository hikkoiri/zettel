import logging
import re
import shutil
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
    print_text,
)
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


def _replace_processing_reaction(client, reaction, name):
    client.reactions_remove(name=PENDING_REACTION, **reaction)
    client.reactions_add(name=name, **reaction)


def _plain_slack_text(text):
    return SLACK_LINK_PATTERN.sub(r"\1", text)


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
        message_text = _plain_slack_text(event.get("text") or "")
        files = event.get("files") or []
        is_qr_request = message_text.lstrip().casefold().startswith(SLACK_QR_PREFIX)
        if files and is_qr_request:
            raise ValueError("Send either QR content or an image, not both.")
        if files:
            if len(files) != 1:
                raise ValueError("Send one image at a time.")
            with _download_slack_image(client, files[0]) as image_file:
                print_image(image_file)
        elif is_qr_request:
            print_qr_code(message_text.lstrip()[len(SLACK_QR_PREFIX):].lstrip())
        else:
            print_text(message_text)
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
