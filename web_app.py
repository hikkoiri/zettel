import hmac
import logging
import secrets
import sqlite3

from escpos.exceptions import Error as EscposError
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from waitress import serve

from printer_service import (
    MAX_PRINT_COPIES,
    MAX_TEXT_LENGTH,
    print_image,
    print_qr_code,
    print_shopping_list,
    print_text,
)
import shopping_list_service
import settings


app = Flask(__name__)
app.config["SECRET_KEY"] = secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Strict"
logger = logging.getLogger(__name__)


def _is_ajax_request() -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _valid_csrf_token() -> bool:
    csrf_token = session.get("csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    return bool(csrf_token) and hmac.compare_digest(csrf_token, submitted_token)


def _print_options() -> tuple[int, bool]:
    try:
        copies = int(request.form.get("copies", "1"))
    except (TypeError, ValueError) as error:
        raise ValueError("Enter a whole number of copies.") from error
    if not 1 <= copies <= MAX_PRINT_COPIES:
        raise ValueError(f"Choose between 1 and {MAX_PRINT_COPIES} copies.")
    return copies, request.form.get("cut_after_print") == "on"


@app.get("/")
def index():
    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return render_template(
        "index.html",
        max_text_length=MAX_TEXT_LENGTH,
        max_print_copies=MAX_PRINT_COPIES,
    )


@app.get("/shopping-list")
def shopping_list_page():
    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return render_template(
        "shopping_list.html",
        items=shopping_list_service.list_items(),
        max_item_length=shopping_list_service.MAX_ITEM_LENGTH,
        max_print_copies=MAX_PRINT_COPIES,
    )


@app.post("/shopping-list/add")
def add_shopping_item():
    if not _valid_csrf_token():
        flash("The form expired. Reload the page and try again.", "error")
        return redirect(url_for("shopping_list_page"))

    try:
        shopping_list_service.add_item(request.form.get("name", ""))
    except ValueError as error:
        flash(str(error), "error")
    except sqlite3.Error:
        logger.exception("Could not save a shopping list item")
        flash("Could not save the grocery item. Try again.", "error")
    else:
        flash("Grocery item added.", "success")
    return redirect(url_for("shopping_list_page"))


@app.post("/shopping-list/remove/<int:item_id>")
def remove_shopping_item(item_id: int):
    if not _valid_csrf_token():
        flash("The form expired. Reload the page and try again.", "error")
        return redirect(url_for("shopping_list_page"))

    try:
        shopping_list_service.remove_item(item_id)
    except ValueError as error:
        flash(str(error), "error")
    except sqlite3.Error:
        logger.exception("Could not remove a shopping list item")
        flash("Could not remove the grocery item. Try again.", "error")
    else:
        flash("Grocery item removed.", "success")
    return redirect(url_for("shopping_list_page"))


@app.post("/shopping-list/print")
def print_saved_shopping_list():
    if not _valid_csrf_token():
        flash("The form expired. Reload the page and try again.", "error")
        return redirect(url_for("shopping_list_page"))

    try:
        copies, cut_after_print = _print_options()
        items = shopping_list_service.list_items()
        print_shopping_list(
            [item["name"] for item in items],
            copies=copies,
            cut_after_print=cut_after_print,
        )
    except ValueError as error:
        flash(str(error), "error")
    except sqlite3.Error:
        logger.exception("Could not load the shopping list for printing")
        flash("Could not load the shopping list. Try again.", "error")
    except (OSError, EscposError) as error:
        logger.exception("Could not print the shopping list")
        flash(str(error) or "Could not reach the printer.", "error")
    else:
        flash("Shopping list printed. Items remain saved on your list.", "success")
    return redirect(url_for("shopping_list_page"))


@app.post("/print")
def print_message():
    is_ajax_request = _is_ajax_request()
    if not _valid_csrf_token():
        if is_ajax_request:
            return jsonify(error="The form expired. Reload the page and try again."), 400
        flash("The form expired. Reload the page and try again.", "error")
        return redirect(url_for("index"))

    text = request.form.get("text", "")
    mode = request.form.get("mode", "text")
    if mode == "shopping-list":
        return redirect(url_for("shopping_list_page"))

    try:
        copies, cut_after_print = _print_options()
        if mode == "text":
            print_text(text, copies=copies, cut_after_print=cut_after_print)
        elif mode == "qr":
            print_qr_code(text, copies=copies, cut_after_print=cut_after_print)
        elif mode == "image":
            uploaded_image = request.files.get("image")
            if uploaded_image is None or not uploaded_image.filename:
                raise ValueError("Choose an image to print.")
            print_image(
                uploaded_image.stream,
                copies=copies,
                cut_after_print=cut_after_print,
            )
        else:
            raise ValueError("Choose text, QR code, or image.")
    except ValueError as error:
        if is_ajax_request:
            return jsonify(error=str(error)), 400
        flash(str(error), "error")
    except (OSError, EscposError) as error:
        logger.exception("Could not print the submitted text")
        if is_ajax_request:
            return jsonify(error=str(error) or "Could not reach the printer."), 503
        flash("Could not reach the printer. Check its connection and try again.", "error")
    else:
        message = {
            "text": "Your text was sent to the printer.",
            "qr": "Your QR code was sent to the printer.",
            "image": "Your image was sent to the printer.",
        }[mode]
        if is_ajax_request:
            return jsonify(message=message)
        flash(message, "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    serve(app, host=settings.WEB_HOST, port=settings.WEB_PORT)
