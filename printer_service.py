from contextlib import contextmanager
from io import BytesIO
import unicodedata
from typing import BinaryIO, Callable, Iterator

from PIL import Image, UnidentifiedImageError
from escpos.printer import Network
import qrcode

import settings


MAX_TEXT_LENGTH = settings.MAX_TEXT_LENGTH
MAX_PRINT_COPIES = 20
# Leave room below the maximum QR byte-mode capacity for printer-safe sizing.
MAX_QR_CONTENT_BYTES = 2_500
SUPPORTED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "MPO", "GIF", "BMP", "WEBP"})


@contextmanager
def _network_printer() -> Iterator[Network]:
    printer = Network(
        settings.PRINTER_IP,
        timeout=settings.PRINTER_TIMEOUT,
        profile=settings.PRINTER_PROFILE,
    )
    try:
        yield printer
    finally:
        printer.close()


def _clean_text(text: str) -> str:
    if not isinstance(text, str):
        raise ValueError("Text must be a string.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"Text must be {MAX_TEXT_LENGTH} characters or fewer.")

    cleaned = "".join(
        " " if unicodedata.category(char) == "Cc" and char != "\n" else char
        for char in text
    )
    if not cleaned.strip():
        raise ValueError("Enter some text to print.")
    return cleaned


def _validate_print_options(copies: int, cut_after_print: bool) -> None:
    if (
        isinstance(copies, bool)
        or not isinstance(copies, int)
        or not 1 <= copies <= MAX_PRINT_COPIES
    ):
        raise ValueError(f"Choose between 1 and {MAX_PRINT_COPIES} copies.")
    if not isinstance(cut_after_print, bool):
        raise ValueError("Cut after printing must be enabled or disabled.")


def _print_copies(
    printer: Network,
    print_copy: Callable[[], None],
    copies: int,
    cut_after_print: bool,
) -> None:
    for _ in range(copies):
        print_copy()
        if cut_after_print:
            printer.cut()
        else:
            printer.text("\n\n")


def print_text(
    text: str,
    copies: int = 1,
    cut_after_print: bool = True,
) -> None:
    """Print a validated text message using the configured network printer."""
    _validate_print_options(copies, cut_after_print)
    cleaned = _clean_text(text)
    with _network_printer() as printer:
        _print_copies(
            printer,
            lambda: printer.text(cleaned),
            copies,
            cut_after_print,
        )


def print_shopping_list(
    items: list[str],
    copies: int = 1,
    cut_after_print: bool = True,
) -> None:
    """Print a shopping list without removing its saved items."""
    _validate_print_options(copies, cut_after_print)
    cleaned_items = [_clean_text(item) for item in items]
    if not cleaned_items:
        raise ValueError("Your shopping list is empty.")

    with _network_printer() as printer:
        def print_copy() -> None:
            printer.text("Shopping list\n\n")
            for item in cleaned_items:
                printer.text(f"[ ] {item}\n")

        _print_copies(printer, print_copy, copies, cut_after_print)


def print_qr_code(
    content: str,
    copies: int = 1,
    cut_after_print: bool = True,
) -> None:
    """Print a QR code containing validated text."""
    _validate_print_options(copies, cut_after_print)
    cleaned = _clean_text(content)
    try:
        content_size = len(cleaned.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("QR content must be valid Unicode text.") from error
    if content_size > MAX_QR_CONTENT_BYTES:
        raise ValueError("QR content is too long to encode. Use a shorter value.")

    qr_code = qrcode.QRCode(
        box_size=16,
        border=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
    )
    qr_code.add_data(cleaned)
    qr_code.make(fit=True)
    qr_image = qr_code.make_image().get_image().convert("RGB")

    with _network_printer() as printer:
        qr_image = _fit_image_to_printer(
            qr_image,
            printer,
            resampling=Image.Resampling.NEAREST,
        )

        def print_copy() -> None:
            printer.text("\n")
            printer.image(qr_image, center=True)
            printer.text("\n")
            printer.text("\n")

        _print_copies(printer, print_copy, copies, cut_after_print)


def _load_image(image_data: bytes | BinaryIO) -> Image.Image:
    if isinstance(image_data, bytes):
        if not image_data:
            raise ValueError("Choose a valid image to print.")
        image_source = BytesIO(image_data)
    elif hasattr(image_data, "read"):
        image_source = image_data
    else:
        raise ValueError("Choose a valid image to print.")

    try:
        with Image.open(image_source) as image:
            if image.format not in SUPPORTED_IMAGE_FORMATS:
                raise ValueError(
                    f"Detected image format {image.format or 'unknown'} is not "
                    "supported. Use a PNG, JPG/JPEG, GIF, BMP, or WEBP image."
                )
            image.load()
            if "A" in image.getbands() or "transparency" in image.info:
                rgba_image = image.convert("RGBA")
                white_background = Image.new("RGB", image.size, "white")
                white_background.paste(
                    rgba_image,
                    mask=rgba_image.getchannel("A"),
                )
                return white_background
            return image.convert("RGB")
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
    ) as error:
        raise ValueError(
            "Choose a valid PNG, JPG/JPEG, GIF, BMP, or WEBP image."
        ) from error


def _fit_image_to_printer(
    image: Image.Image,
    printer: Network,
    resampling: Image.Resampling = Image.Resampling.LANCZOS,
) -> Image.Image:
    try:
        configured_width = printer.profile.profile_data["media"]["width"]["pixels"]
    except (AttributeError, KeyError, TypeError, ValueError):
        return image
    if not isinstance(configured_width, (int, str)):
        return image
    try:
        max_width = int(configured_width)
    except ValueError:
        return image
    if max_width <= 0:
        raise ValueError("The printer profile has an invalid image width.")
    if image.width <= max_width:
        return image

    resized_height = max(1, round(image.height * max_width / image.width))
    return image.resize(
        (max_width, resized_height),
        resampling,
    )


def print_image(
    image_data: bytes | BinaryIO,
    copies: int = 1,
    cut_after_print: bool = True,
) -> None:
    """Validate, convert, and print an image supplied as bytes or a stream."""
    _validate_print_options(copies, cut_after_print)
    image = _load_image(image_data)
    with _network_printer() as printer:
        image = _fit_image_to_printer(image, printer)
        _print_copies(
            printer,
            lambda: printer.image(image, center=True),
            copies,
            cut_after_print,
        )
