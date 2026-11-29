import hmac
import logging
import secrets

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
    MAX_TEXT_LENGTH,
    print_image,
    print_qr_code,
    print_text,
)
import settings


app = Flask(__name__)
app.config["SECRET_KEY"] = secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Strict"
logger = logging.getLogger(__name__)


def _is_ajax_request() -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


@app.get("/")
def index():
    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return render_template(
        "index.html",
        max_text_length=MAX_TEXT_LENGTH,
    )


@app.post("/print")
def print_message():
    is_ajax_request = _is_ajax_request()
    csrf_token = session.get("csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    if not csrf_token or not hmac.compare_digest(csrf_token, submitted_token):
        if is_ajax_request:
            return jsonify(error="The form expired. Reload the page and try again."), 400
        flash("The form expired. Reload the page and try again.", "error")
        return redirect(url_for("index"))

    text = request.form.get("text", "")
    mode = request.form.get("mode", "text")
    try:
        if mode == "text":
            print_text(text)
        elif mode == "qr":
            print_qr_code(text)
        elif mode == "image":
            uploaded_image = request.files.get("image")
            if uploaded_image is None or not uploaded_image.filename:
                raise ValueError("Choose an image to print.")
            print_image(uploaded_image.stream)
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
