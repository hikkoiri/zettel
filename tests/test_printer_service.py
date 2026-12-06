from io import BytesIO
import unittest
from unittest.mock import ANY, call, patch

from PIL import Image

import printer_service
import settings


class PrinterServiceTests(unittest.TestCase):
    @patch("printer_service.Network")
    def test_prints_text_and_cuts(self, network):
        printer = network.return_value

        printer_service.print_text("hello\nworld")

        network.assert_called_once_with(
            settings.PRINTER_IP,
            timeout=settings.PRINTER_TIMEOUT,
            profile=settings.PRINTER_PROFILE,
        )
        printer.text.assert_called_once_with("hello\nworld")
        printer.cut.assert_called_once_with()
        printer.close.assert_called_once_with()

    @patch("printer_service.Network")
    def test_prints_each_requested_text_copy_and_cuts_after_each(self, network):
        printer_service.print_text("note", copies=3)

        printer = network.return_value
        self.assertEqual(
            printer.mock_calls,
            [
                call.text("note"),
                call.cut(),
                call.text("note"),
                call.cut(),
                call.text("note"),
                call.cut(),
                call.close(),
            ],
        )

    @patch("printer_service.Network")
    def test_prints_requested_copies_without_cutting_when_disabled(self, network):
        printer_service.print_text("note", copies=2, cut_after_print=False)

        printer = network.return_value
        self.assertEqual(
            printer.mock_calls,
            [
                call.text("note"),
                call.text("\n\n"),
                call.text("note"),
                call.text("\n\n"),
                call.close(),
            ],
        )
        printer.cut.assert_not_called()

    @patch("printer_service.Network")
    def test_prints_shopping_list_items_and_cuts(self, network):
        printer_service.print_shopping_list(["Milk", "Eggs"])

        printer = network.return_value
        printer.text.assert_has_calls(
            [
                call("Shopping list\n\n"),
                call("[ ] Milk\n"),
                call("[ ] Eggs\n"),
            ]
        )
        printer.cut.assert_called_once_with()
        printer.close.assert_called_once_with()

    @patch("printer_service.Network")
    def test_prints_shopping_list_copies_with_a_cut_between_each(self, network):
        printer_service.print_shopping_list(["Milk"], copies=2)

        printer = network.return_value
        printer.text.assert_has_calls(
            [
                call("Shopping list\n\n"),
                call("[ ] Milk\n"),
                call("Shopping list\n\n"),
                call("[ ] Milk\n"),
            ]
        )
        self.assertEqual(printer.cut.call_count, 2)

    @patch("printer_service.Network")
    def test_removes_printer_control_characters(self, network):
        printer_service.print_text("hello\x1bworld")

        network.return_value.text.assert_called_once_with("hello world")

    @patch("printer_service.Network")
    def test_prints_max_size_qr_fitted_to_printer_and_cuts(self, network):
        content = "https://example.com/" + "a" * 100
        network.return_value.profile.profile_data = {
            "media": {"width": {"pixels": "512"}}
        }

        printer_service.print_qr_code(content)

        printer = network.return_value
        printer.qr.assert_not_called()
        printer.image.assert_called_once_with(ANY, center=True)
        qr_image = printer.image.call_args.args[0]
        self.assertEqual(qr_image.size, (512, 512))
        printer.text.assert_has_calls([call("\n"), call("\n"), call("\n")])
        printer.cut.assert_called_once_with()
        printer.close.assert_called_once_with()

    @patch("printer_service.Network")
    def test_prints_each_requested_qr_copy_with_a_cut(self, network):
        printer_service.print_qr_code("note", copies=2)

        printer = network.return_value
        self.assertEqual(printer.image.call_count, 2)
        self.assertEqual(printer.cut.call_count, 2)

    @patch("printer_service.Network")
    def test_prints_image_and_cuts(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), "white").save(image_buffer, format="PNG")
        network.return_value.profile.profile_data = {
            "media": {"width": {"pixels": "512"}}
        }

        printer_service.print_image(image_buffer.getvalue())

        printer = network.return_value
        printer.image.assert_called_once_with(ANY, center=True)
        printed_image = printer.image.call_args.args[0]
        self.assertEqual(printed_image.mode, "RGB")
        self.assertEqual(printed_image.size, (2, 2))
        printer.cut.assert_called_once_with()
        printer.close.assert_called_once_with()

    @patch("printer_service.Network")
    def test_prints_transparent_images_with_white_background(self, network):
        image_buffer = BytesIO()
        Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(
            image_buffer,
            format="PNG",
        )

        printer_service.print_image(image_buffer.getvalue())

        printed_image = network.return_value.image.call_args.args[0]
        self.assertEqual(printed_image.getpixel((0, 0)), (255, 255, 255))

    @patch("printer_service.Network")
    def test_prints_jpeg_images(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), "blue").save(image_buffer, format="JPEG")

        printer_service.print_image(image_buffer.getvalue())

        printed_image = network.return_value.image.call_args.args[0]
        self.assertEqual(printed_image.mode, "RGB")
        self.assertEqual(printed_image.size, (2, 2))

    @patch("printer_service.Network")
    def test_accepts_mpo_jpeg_images(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), "blue").save(image_buffer, format="JPEG")
        image_data = image_buffer.getvalue()
        mpo_image = Image.open(BytesIO(image_data))
        mpo_image.load()
        mpo_image.format = "MPO"

        with patch("printer_service.Image.open", return_value=mpo_image):
            printer_service.print_image(image_data)

        printed_image = network.return_value.image.call_args.args[0]
        self.assertEqual(printed_image.mode, "RGB")
        self.assertEqual(printed_image.size, (2, 2))

    @patch("printer_service.Network")
    def test_resizes_images_to_printer_width(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (10, 20), "black").save(image_buffer, format="PNG")
        network.return_value.profile.profile_data = {
            "media": {"width": {"pixels": "5"}}
        }

        printer_service.print_image(image_buffer.getvalue())

        printed_image = network.return_value.image.call_args.args[0]
        self.assertEqual(printed_image.size, (5, 10))

    @patch("printer_service.Network")
    def test_prints_image_copies_without_cuts_when_disabled(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), "white").save(image_buffer, format="PNG")

        printer_service.print_image(
            image_buffer.getvalue(),
            copies=2,
            cut_after_print=False,
        )

        printer = network.return_value
        self.assertEqual(printer.image.call_count, 2)
        printer.cut.assert_not_called()

    def test_rejects_empty_and_overlong_text_before_connecting(self):
        with patch("printer_service.Network") as network:
            for text in (" \n\t", "x" * (printer_service.MAX_TEXT_LENGTH + 1)):
                with self.subTest(text_length=len(text)):
                    with self.assertRaises(ValueError):
                        printer_service.print_text(text)

            network.assert_not_called()

    def test_rejects_copy_counts_outside_allowed_range_before_connecting(self):
        with patch("printer_service.Network") as network:
            for copies in (0, printer_service.MAX_PRINT_COPIES + 1, True):
                with self.subTest(copies=copies):
                    with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                        printer_service.print_text("note", copies=copies)

            network.assert_not_called()

    def test_rejects_empty_shopping_list_before_connecting(self):
        with patch("printer_service.Network") as network:
            with self.assertRaisesRegex(ValueError, "shopping list is empty"):
                printer_service.print_shopping_list([])

            network.assert_not_called()

    def test_rejects_qr_payloads_that_exceed_encoding_capacity(self):
        with patch("printer_service.Network") as network, patch.object(
            printer_service,
            "MAX_TEXT_LENGTH",
            1000,
        ):
            with self.assertRaisesRegex(ValueError, "too long to encode"):
                printer_service.print_qr_code("\U0001f600" * 626)

            network.assert_not_called()

    def test_rejects_invalid_images_before_connecting(self):
        with patch("printer_service.Network") as network:
            with self.assertRaisesRegex(ValueError, "valid PNG"):
                printer_service.print_image(b"not an image")

            network.assert_not_called()

    @patch("printer_service.Network")
    def test_accepts_large_images_and_resizes_them_to_printer_width(self, network):
        image_buffer = BytesIO()
        Image.new("RGB", (3000, 3000), "black").save(
            image_buffer,
            format="PNG",
            compress_level=0,
        )
        self.assertGreater(len(image_buffer.getvalue()), 5 * 1024 * 1024)
        network.return_value.profile.profile_data = {
            "media": {"width": {"pixels": "512"}}
        }

        printer_service.print_image(image_buffer.getvalue())

        printed_image = network.return_value.image.call_args.args[0]
        self.assertEqual(printed_image.size, (512, 512))

    @patch("printer_service.Network")
    def test_closes_printer_if_print_fails(self, network):
        printer = network.return_value
        printer.text.side_effect = OSError("printer offline")

        with self.assertRaises(OSError):
            printer_service.print_text("hello")

        printer.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
