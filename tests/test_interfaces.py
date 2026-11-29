from io import BytesIO
import re
import threading
import unittest
from unittest.mock import Mock, call, patch

from escpos.exceptions import DeviceNotFoundError
from PIL import Image

import settings
import web_app


class WebAppTests(unittest.TestCase):
    def _csrf_token(self, client):
        page = client.get("/")
        return re.search(
            rb'name="csrf_token" value="([^"]+)"',
            page.data,
        ).group(1).decode()

    def test_print_form_requires_csrf_token(self):
        client = web_app.app.test_client()

        with patch("web_app.print_text") as print_text:
            response = client.post("/print", data={"text": "note"})

        self.assertEqual(response.status_code, 302)
        print_text.assert_not_called()

    def test_print_form_submits_text_with_csrf_token(self):
        client = web_app.app.test_client()
        token = self._csrf_token(client)

        with patch("web_app.print_text") as print_text:
            response = client.post(
                "/print",
                data={"text": "note", "csrf_token": token},
            )

        self.assertEqual(response.status_code, 302)
        print_text.assert_called_once_with("note")

    def test_ajax_print_success_returns_toast_message(self):
        client = web_app.app.test_client()
        token = self._csrf_token(client)

        with patch("web_app.print_text") as print_text:
            response = client.post(
                "/print",
                data={"text": "note", "csrf_token": token},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"message": "Your text was sent to the printer."},
        )
        print_text.assert_called_once_with("note")

    def test_ajax_printer_error_returns_error_detail(self):
        client = web_app.app.test_client()
        token = self._csrf_token(client)

        with patch(
            "web_app.print_text",
            side_effect=DeviceNotFoundError("Could not reach printer."),
        ), self.assertLogs("web_app", level="ERROR"):
            response = client.post(
                "/print",
                data={"text": "keep this note", "csrf_token": token},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json(),
            {"error": "Device not found (Could not reach printer.)"},
        )

    def test_ajax_qr_mode_prints_qr_code(self):
        client = web_app.app.test_client()
        token = self._csrf_token(client)

        with patch("web_app.print_qr_code") as print_qr_code:
            response = client.post(
                "/print",
                data={
                    "mode": "qr",
                    "text": "https://example.com",
                    "csrf_token": token,
                },
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"message": "Your QR code was sent to the printer."},
        )
        print_qr_code.assert_called_once_with("https://example.com")

    def test_ajax_image_mode_prints_uploaded_image(self):
        client = web_app.app.test_client()
        token = self._csrf_token(client)
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), "white").save(image_buffer, format="JPEG")

        printed_images = []
        with patch(
            "web_app.print_image",
            side_effect=lambda image: printed_images.append(image.read()),
        ) as print_image:
            response = client.post(
                "/print",
                data={
                    "mode": "image",
                    "image": (BytesIO(image_buffer.getvalue()), "note.jpg"),
                    "csrf_token": token,
                },
                headers={"X-Requested-With": "XMLHttpRequest"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"message": "Your image was sent to the printer."},
        )
        print_image.assert_called_once()
        self.assertEqual(printed_images, [image_buffer.getvalue()])

    def test_image_picker_lists_jpg_extensions(self):
        response = web_app.app.test_client().get("/")

        self.assertIn(b'accept=".jpg,.jpeg,image/png,image/jpeg', response.data)
        self.assertIn(b"PNG, JPG/JPEG", response.data)

    def test_ajax_image_upload_above_old_limit_is_accepted(self):
        client = web_app.app.test_client()
        image_data = b"x" * (5 * 1024 * 1024 + 1)
        captured_images = []

        def capture_image(image):
            try:
                captured_images.append(image.read())
            finally:
                image.close()

        with patch(
            "web_app.print_image",
            side_effect=capture_image,
        ) as print_image:
            response = client.post(
                "/print",
                data={
                    "mode": "image",
                    "image": (BytesIO(image_data), "large.png"),
                    "csrf_token": self._csrf_token(client),
                },
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
        response.request.environ["wsgi.input"].close()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"message": "Your image was sent to the printer."},
        )
        print_image.assert_called_once()
        self.assertEqual(captured_images, [image_data])


class SlackAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(settings, "SLACK_BOT_TOKEN", "xoxb-test"):
            with patch(
                "slack_bolt.app.app.WebClient.auth_test",
                return_value={
                    "ok": True,
                    "user_id": "U_TEST",
                    "team_id": "T_TEST",
                    "bot_id": "B_TEST",
                },
            ):
                import slack_app
                import run

        cls.slack_app = slack_app
        cls.runner = run

    def test_slack_direct_message_acknowledges_prints_without_reply(self):
        ack, client = Mock(), Mock()
        with patch.object(self.slack_app, "print_text") as print_text:
            self.slack_app.handle_message(
                {"channel_type": "im", "channel": "D_TEST", "ts": "123.456", "text": "note"},
                ack,
                client,
            )

        ack.assert_called_once_with()
        print_text.assert_called_once_with("note")
        self.assertEqual(
            client.method_calls,
            [
                call.reactions_add(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_remove(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_add(
                    name="white_check_mark",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
            ],
        )

    def test_slack_qr_prefix_prints_a_qr_code(self):
        ack, client = Mock(), Mock()
        with patch.object(self.slack_app, "print_qr_code") as print_qr_code:
            self.slack_app.handle_message(
                {
                    "channel_type": "im",
                    "channel": "D_TEST",
                    "ts": "123.456",
                    "text": "qr: <https://example.com/path?a=1&b=2|example link>",
                },
                ack,
                client,
            )

        print_qr_code.assert_called_once_with("https://example.com/path?a=1&b=2")
        client.reactions_add.assert_any_call(
            name="white_check_mark",
            channel="D_TEST",
            timestamp="123.456",
        )

    def test_slack_text_prints_url_without_link_markup(self):
        ack, client = Mock(), Mock()
        with patch.object(self.slack_app, "print_text") as print_text:
            self.slack_app.handle_message(
                {
                    "channel_type": "im",
                    "channel": "D_TEST",
                    "ts": "123.456",
                    "text": "Visit <https://example.com|example link>",
                },
                ack,
                client,
            )

        print_text.assert_called_once_with("Visit https://example.com")

    def test_slack_image_attachment_is_downloaded_and_printed(self):
        ack, client = Mock(), Mock()
        image_data = BytesIO(b"validated image")
        with patch.object(
            self.slack_app,
            "_download_slack_image",
            return_value=image_data,
        ) as download_image, patch.object(self.slack_app, "print_image") as print_image:
            self.slack_app.handle_message(
                {
                    "channel_type": "im",
                    "channel": "D_TEST",
                    "ts": "123.456",
                    "text": "",
                    "subtype": "file_share",
                    "files": [{"id": "F_TEST"}],
                },
                ack,
                client,
            )

        download_image.assert_called_once_with(client, {"id": "F_TEST"})
        print_image.assert_called_once_with(image_data)
        client.reactions_add.assert_any_call(
            name="white_check_mark",
            channel="D_TEST",
            timestamp="123.456",
        )

    def test_slack_image_download_uses_private_slack_url(self):
        response = Mock()
        response.read.side_effect = [b"data", b""]
        response_context = Mock()
        response_context.__enter__ = Mock(return_value=response)
        response_context.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response_context
        client = Mock()
        client.files_info.return_value = {
            "file": {
                "mimetype": "image/png",
                "size": 4,
                "url_private_download": "https://files.slack.com/files-pri/F_TEST/image.png",
            }
        }

        with patch.object(self.slack_app, "build_opener", return_value=opener), patch.object(
            settings,
            "SLACK_BOT_TOKEN",
            "xoxb-test",
        ):
            image_data = self.slack_app._download_slack_image(
                client,
                {"id": "F_TEST"},
            )

        self.assertEqual(image_data.read(), b"data")
        image_data.close()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer xoxb-test")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], settings.PRINTER_TIMEOUT)

    def test_slack_image_download_rejects_non_slack_hosts(self):
        client = Mock()
        client.files_info.return_value = {
            "file": {
                "mimetype": "image/png",
                "size": 4,
                "url_private_download": "https://example.com/image.png",
            }
        }

        with patch.object(self.slack_app, "build_opener") as build_opener:
            with self.assertRaisesRegex(ValueError, "invalid image URL"):
                self.slack_app._download_slack_image(
                    client,
                    {"id": "F_TEST"},
                )

        build_opener.assert_not_called()

    def test_slack_image_download_allows_large_file_metadata(self):
        response = Mock()
        response.read.side_effect = [b"data", b""]
        response_context = Mock()
        response_context.__enter__ = Mock(return_value=response)
        response_context.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response_context
        client = Mock()
        client.files_info.return_value = {
            "file": {
                "mimetype": "image/png",
                "size": 20 * 1024 * 1024,
                "url_private_download": "https://files.slack.com/files-pri/F_TEST/image.png",
            }
        }

        with patch.object(self.slack_app, "build_opener", return_value=opener):
            image_file = self.slack_app._download_slack_image(
                client,
                {"id": "F_TEST"},
            )

        self.assertEqual(image_file.read(), b"data")
        image_file.close()

    def test_slack_print_error_adds_cross_and_posts_in_thread(self):
        ack, client = Mock(), Mock()
        with patch.object(
            self.slack_app,
            "print_text",
            side_effect=ValueError("Invalid text."),
        ):
            self.slack_app.handle_message(
                {"channel_type": "im", "channel": "D_TEST", "ts": "123.456", "text": ""},
                ack,
                client,
            )

        self.assertEqual(
            client.method_calls,
            [
                call.reactions_add(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_remove(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_add(
                    name="x",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.chat_postMessage(
                    channel="D_TEST",
                    thread_ts="123.456",
                    text="```Invalid text.```",
                ),
            ],
        )

    def test_slack_printer_error_is_shown_in_thread(self):
        ack, client = Mock(), Mock()
        with patch.object(
            self.slack_app,
            "print_text",
            side_effect=OSError("printer offline"),
        ), self.assertLogs("slack_app", level="ERROR"):
            self.slack_app.handle_message(
                {"channel_type": "im", "channel": "D_TEST", "ts": "123.456", "text": "note"},
                ack,
                client,
            )

        client.reactions_add.assert_any_call(
            name="x",
            channel="D_TEST",
            timestamp="123.456",
        )
        client.chat_postMessage.assert_called_once_with(
            channel="D_TEST",
            thread_ts="123.456",
            text="```printer offline```",
        )

    def test_slack_device_not_found_adds_cross_and_posts_in_thread(self):
        ack, client = Mock(), Mock()
        with patch.object(
            self.slack_app,
            "print_text",
            side_effect=DeviceNotFoundError("Could not reach printer."),
        ), self.assertLogs("slack_app", level="ERROR"):
            self.slack_app.handle_message(
                {"channel_type": "im", "channel": "D_TEST", "ts": "123.456", "text": "note"},
                ack,
                client,
            )

        self.assertEqual(
            client.method_calls,
            [
                call.reactions_add(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_remove(
                    name="hourglass_flowing_sand",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.reactions_add(
                    name="x",
                    channel="D_TEST",
                    timestamp="123.456",
                ),
                call.chat_postMessage(
                    channel="D_TEST",
                    thread_ts="123.456",
                    text="```Device not found (Could not reach printer.)```",
                ),
            ],
        )

    def test_slack_bot_ignores_channel_and_bot_messages(self):
        ack, client = Mock(), Mock()
        messages = (
            {"channel_type": "channel", "text": "channel text"},
            {"channel_type": "im", "text": "bot text", "bot_id": "B_TEST"},
        )

        with patch.object(self.slack_app, "print_text") as print_text:
            for event in messages:
                self.slack_app.handle_message(event, ack, client)

        self.assertEqual(ack.call_count, len(messages))
        print_text.assert_not_called()
        client.reactions_add.assert_not_called()

    def test_socket_mode_handler_uses_configured_app_token(self):
        with patch.object(settings, "SLACK_BOT_TOKEN", "xoxb-test"), patch.object(
            settings,
            "SLACK_APP_TOKEN",
            "xapp-test",
        ), patch.object(self.slack_app, "SocketModeHandler") as handler_factory:
            handler = self.slack_app.create_socket_mode_handler()

        handler_factory.assert_called_once_with(self.slack_app.app, "xapp-test")
        self.assertIs(handler, handler_factory.return_value)

    def test_runner_starts_web_and_socket_mode(self):
        handler = Mock()
        web_started = threading.Event()

        with patch.object(
            self.runner,
            "create_socket_mode_handler",
            return_value=handler,
        ), patch.object(
            self.runner.web_app,
            "run",
            side_effect=lambda **kwargs: web_started.set(),
        ) as web_run, patch.object(
            settings,
            "WEB_HOST",
            "127.0.0.1",
        ), patch.object(settings, "WEB_PORT", 5500):
            self.runner.main()
            self.assertTrue(web_started.wait(timeout=1))

        web_run.assert_called_once_with(
            host="127.0.0.1",
            port=5500,
            threaded=True,
            use_reloader=False,
        )
        handler.start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
